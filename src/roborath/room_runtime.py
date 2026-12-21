"""Room-scoped conversation, common feature routing and opt-out aware callbacks."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import hashlib
import json
import logging
import os
import re
import time

from engagement import Line, plan
from formatting import sentence_clip, validate_final_output, without_raw_links
from market import SOURCE, market_question, regional_question
from news import fetch_news, format_news_reply, is_news_query
from operator_settings import (PLATFORMS, ambient_enabled, changed, feature_enabled, get, health,
                               num, read_secret, room_settings)
from shortlinks import shorten_sources
from text_metrics import content_counts
from web_lookup import lookup, needs_lookup

LOG = logging.getLogger("roborath.channels")
DIRECT = re.compile(r"^!rr(?:\s+|$)", re.I)
PRIVATE = re.compile(r"\b(?:chat logs?|transcript|memories|remember|recall|what did .{1,35} say|who said|summari[sz]e .{0,20}chat)\b", re.I)
# Don't let a synthetic model response become a client command or a mass ping.
UNSAFE = re.compile(r"^(?:[./!]|SKIP\b)|@(?:everyone|here)\b|<@|<#[0-9]|<t:", re.I)
# Mixed-audience backstop in addition to the model instruction. Unknown ages
# and proactive messages never use the adult route.
EXPLICIT = re.compile(r"\b(?:cock|pussy|dick|cumshot|blowjob|dildo|clitoris|orgasms?|semen|masturbat\w*|penetrat\w*|ejaculat\w*)\b",re.I)
UNDERAGE = re.compile(r"\b(?:underage|minor|teen(?:ager)?|schoolgirl|schoolboy|(?:i am|i'm|im|age)\s*(?:[1-9]|1[0-7])|(?:[1-9]|1[0-7])\s*(?:yo|y/o|years? old))\b",re.I)


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def public_answer(text, *, adult=False):
    text = " ".join(validate_final_output(text).split())
    if UNSAFE.search(text) or re.search(r"[\x00-\x08\x0b-\x1f\x7f]",text):
        return ""
    if not adult and EXPLICIT.search(text):
        return ""
    return text


def locked(db):
    return bool(db.execute("SELECT 1 FROM rr_runtime_flags WHERE key IN ('muted','powered_off') AND value='1'").fetchone())


def market_window(question):
    match = re.search(r"\b(5|20)\b", re.sub(r"(?i)banks[- ]?5", "banks", question))
    return int(match[1]) if match else 1


async def market_reply(bridge, question):
    if not feature_enabled(bridge.db, "market"):
        return "Market lookup is off."
    report = await bridge.market.chat(market_window(question))
    if not report:
        return "No recent market data available."
    link = await shorten_sources(SOURCE,bridge.http,limit=1)
    return report + ". Prices alone cannot predict war. " + link


async def add_market(bridge, reply, question, profile, budget=370):
    if (profile != "rath" or not regional_question(question) or market_question(question)
            or not feature_enabled(bridge.db, "market")
            or get(bridge.db, "market_context", "1") != "1"
            or re.search(r"\b(?:joke|roast|rap|unavailable|couldn.t verify)\b",question+" "+reply,re.I)):
        return reply
    note = await bridge.market.context()
    if not note:
        return reply
    # Never sacrifice the factual answer or its source link for a quote.
    full = reply + " | " + note
    if len(full.encode()) <= budget:
        return full
    try:
        short = sentence_clip(reply, budget-len(note.encode())-3)
    except ValueError:
        return reply
    if short.startswith(("Too long.", "My answer ran over", "Sources:")) or len(short)<50:
        return reply
    return short+" | "+note


def twitch_lines(db, room_id, stream, days, now):
    def iso(t):
        return datetime.fromtimestamp(t, timezone.utc).isoformat()

    def lines(cursor):
        return [Line(u, body, datetime.fromisoformat(when).timestamp())
                for u,body,when in reversed(cursor.fetchall())]
    common = """m.deleted_utc IS NULL AND m.twitch_user_id!='1591621882'
        AND NOT EXISTS(SELECT 1 FROM transcript_optouts o WHERE o.twitch_user_id=m.twitch_user_id)
        AND NOT EXISTS(SELECT 1 FROM rr_invoke_rules r WHERE r.user_id=m.twitch_user_id AND allowed=0)"""
    recent = lines(db.execute(f"""SELECT m.twitch_user_id,m.text,m.created_utc FROM transcript_messages m
        WHERE m.stream_id=? AND m.created_utc>=? AND {common}
        ORDER BY m.created_utc DESC,m.rowid DESC LIMIT 12""",(stream,iso(now-120))))
    older = []
    if days and room_id and recent:
        older = lines(db.execute(f"""SELECT m.twitch_user_id,m.text,m.created_utc FROM transcript_messages m
            JOIN transcript_sessions s ON s.stream_id=m.stream_id
            WHERE s.broadcaster_id=? AND m.created_utc>=? AND m.created_utc<? AND {common}
            ORDER BY m.created_utc DESC LIMIT 200""",(room_id,iso(now-86400*days),iso(now-120))))
    return recent, older


async def interjection(bridge, scope, profile, planned, stream):
    if planned.kind == "literal":
        return public_answer(planned.reply)
    if not bridge.router:
        return ""
    prompt = planned.prompt
    context = planned.context
    if scope.startswith("twitch:"):
        context += bridge.stream_context()
    if profile == "rath" and regional_question(planned.context) and feature_enabled(bridge.db,"market") and get(bridge.db,"market_context","1")=="1":
        note = await bridge.market.context()
        if note:
            context += "\nOptional dated market observation: " + note
            prompt += " Use prices only when useful. No claims of causation or predictions."
    result = await asyncio.wait_for(bridge.router.complete(
        prompt + " Use at most 180 characters, no links, no quotations or claims about who said what.",
        origin=scope.split(":",1)[0], voice_profile=profile, proactive=True,
        max_tokens=115, conversation_context=context, public_chat_context=context, stream_id=stream,
    ),timeout=22)
    answer = public_answer(result.text)
    if not answer or re.search(r"https?://|@\w",answer):
        return ""
    return sentence_clip(answer, 300) if len(answer.encode())<=300 else ""


def twitch_eligible(adapter, scope, stream, user):
    b = adapter.bridge
    return bool(
        adapter.ws and adapter.channel and scope == "twitch:"+adapter.channel
        and b.live_stream and b.live_stream.get("id")==stream
        and time.monotonic() < b.live_verified_until and not locked(b.db)
        and ambient_enabled(b.db) and b.access.invokes.access(user) is not False
        and not b.transcript.is_opted_out(user) and feature_enabled(b.db,"interjections")
        and room_settings(b.db,scope,adapter.voice_profile())["enabled"]
    )


def plan_twitch(adapter, payload, stream):
    b = adapter.bridge
    scope,user = "twitch:"+adapter.channel,payload["chatter_user_id"]
    if (payload.get("reply_parent_user_id") or payload.get("_notice_sent") or payload.get("_privacy_reply")
            or payload["message"]["text"].lstrip().startswith("!")
            or payload["chatter_user_login"].casefold() in {"streamelements","nightbot","streamlabs","moobot","fossabot"}
            or not twitch_eligible(adapter,scope,stream,user)):
        return None
    profile = adapter.voice_profile()
    settings = room_settings(b.db, scope, profile)
    if settings["mode"] == "off" and not b.db.execute("SELECT 1 FROM rr_triggers WHERE scope=? AND enabled=1",(scope,)).fetchone():
        return None
    now = time.time()
    recent,older = twitch_lines(b.db, adapter.room_id,stream,settings["history"],now)
    if not recent or recent[-1].user != user or recent[-1].text.strip() != payload["message"]["text"].strip():
        return None
    planned = plan(b.db, scope=scope, profile=profile, message_id=payload["message_id"],
                   recent=recent, older=older, settings=settings, now=now)
    if not planned:
        return None
    if profile in ("rollers","afterhours") and planned.kind == "conversation":
        # Keep the zero-cost local music reaction when the room just erupted.
        from crowd import Crowd
        crowd = Crowd()
        crowd.cursor = adapter.crowd.cursor
        local = None
        for line in recent:
            local = crowd.observe(stream,profile,{"message":{"text":line.text},"chatter_user_id":line.user},line.at)
        if local:
            adapter.crowd.cursor = crowd.cursor
            from engagement import Plan
            planned = Plan("literal","","",local,"music burst")
    revision = get(b.db,"revision:"+scope)
    def allowed():
        if get(b.db,"revision:"+scope) != revision or any(b.transcript.is_opted_out(line.user) for line in recent):
            return False
        current = room_settings(b.db,scope,adapter.voice_profile())
        return (current == settings and twitch_eligible(adapter,scope,stream,user)
                and time.time()-now < 32 and not adapter.pending_join
                and b.db.execute("SELECT 1 FROM transcript_messages WHERE message_id=? AND deleted_utc IS NULL",
                                 (payload["message_id"],)).fetchone()
                and b.db.execute("SELECT COUNT(*) FROM transcript_messages WHERE stream_id=? AND created_utc>? AND twitch_user_id!='1591621882'",
                                 (stream,datetime.fromtimestamp(now,timezone.utc).isoformat())).fetchone()[0] < 12)

    async def respond():
        try:
            if allowed():
                answer = await interjection(b, scope,profile,planned,stream)
                if answer and allowed():
                    await adapter.post_crowd_reaction(answer, allowed)
                    health(b.db,"engagement:"+scope,"Sent",planned.reason)
        except Exception as exc:
            LOG.warning("room response skipped error=%s",type(exc).__name__)
            health(b.db,"engagement:"+scope,"Skipped",type(exc).__name__)
    return respond()


def allowed_rooms(db, platform):
    return {s.split(":",1)[1] for (s,) in db.execute("SELECT scope FROM rr_rooms WHERE enabled=1 AND scope LIKE ?",(platform+":%",))}


def privacy(db, scope, sender, flag):
    return bool(db.execute("SELECT 1 FROM rr_external_privacy WHERE scope=? AND sender=? AND flag=?",
                           (scope,sender,flag)).fetchone())


def clean_expired(db, now):
    with db:
        for table, field, days in (("rr_external_messages","at",30),("rr_privacy_requests","at",30),("rr_control_log","at",30),
                                   ("rr_operations","updated",30), ("rr_engagement_events","at",30)):
            db.execute(f"DELETE FROM {table} WHERE {field}<?",(now-days*86400,))
        db.execute("DELETE FROM rr_external_privacy WHERE flag='adult' AND scope NOT IN (SELECT scope FROM rr_rooms WHERE adult=1)")


class Conversation:
    """Shared model and modules, separate identities and transcripts from Twitch."""
    def __init__(self, bridge):
        self.b = bridge
        self.db = bridge.db
        self.locks = {}
        self.queue = asyncio.Semaphore(3)

    def _eligible(self, scope, actor, room):
        platform, _ = scope.split(":",1)
        return bool(get(self.db, "enabled:"+platform)=="1" and room["enabled"] and not locked(self.db)
                    and room_settings(self.db,scope)==room and not privacy(self.db,scope,actor,"out"))

    async def receive(self, platform, room_id, sender_id, message_id, text, send, *,
                      direct=False, addressed=False, reply_to_bot=False, adult_room=False, room_name=""):
        scope = platform+":"+room_id
        db = self.db
        room = room_settings(db,scope)
        if (platform not in PLATFORMS or not room["enabled"] or not message_id or not sender_id
                or not text.strip() or get(db,"enabled:"+platform)!="1"):
            return
        # A change of linked WhatsApp account cannot inherit another creator's history.
        identity=get(db,"identity:"+platform)
        actor = fingerprint(scope+"|"+sender_id+"|"+(identity if platform=="whatsapp" else ""))
        mid = fingerprint(scope+"|"+identity+"|"+message_id)
        revision=get(db,"revision:"+scope)
        text = " ".join(text.replace("\ufffc"," ").split())[:1800]
        question = DIRECT.sub("",text).strip()
        control = question.casefold()
        if control in ("privacy","optout","optin","adult on","adult off") and (direct or DIRECT.match(text)):
            with db:
                if not db.execute("INSERT OR IGNORE INTO rr_privacy_requests VALUES(?,?,?)",(scope,mid,time.time())).rowcount:
                    return
            if control=="privacy":
                reply="This room keeps up to 30 days of messages for context. !rr optout erases your chat here. !rr optin resumes."
            elif control=="optout":
                with db:
                    changed(db,scope)
                    db.execute("DELETE FROM rr_external_messages WHERE scope=? AND sender=?",(scope,actor))
                    db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND sender=?",(scope,actor))
                    db.execute("INSERT INTO rr_external_privacy VALUES(?,?,'out')",(scope,actor))
                reply="Your saved messages in this room were erased. Capture is off."
            elif control=="optin":
                with db:
                    db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND sender=? AND flag='out'",(scope,actor))
                reply="New messages here can be saved again."
            elif control=="adult off":
                with db:
                    db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND sender=? AND flag='adult'",(scope,actor))
                reply="Adult voice off."
            elif (platform=="discord" and adult_room and not direct and room["adult"]
                  and get(db,"discord_restricted")=="1" and room["profile"]=="alexis" and not privacy(db,scope,actor,"out")):
                with db:
                    db.execute("INSERT OR IGNORE INTO rr_external_privacy VALUES(?,?,'adult')",(scope,actor))
                reply="Alexis 18+ is on for your requests in this restricted room. !rr adult off stops it."
            else:
                reply="Adult voice is unavailable here."
            if not locked(db):
                await send(reply)
            return
        if not self._eligible(scope,actor,room):
            return
        explicit = bool(DIRECT.match(text) or (addressed and not direct and not reply_to_bot)
                        or (reply_to_bot and feature_enabled(db,"followups")))
        if not explicit and text.startswith(("!", "/")):
            return
        direct_chat = direct and get(db,"direct_mode:"+platform,"all")=="all"
        direct_request = explicit or direct_chat
        if not text:
            return
        # Never store explicit conversations, even transiently while waiting for a turn.
        body = "" if room["profile"]=="alexis" and (room["adult"] or EXPLICIT.search(text)) else text
        now = time.time()
        with db:
            inserted = db.execute("INSERT OR IGNORE INTO rr_external_messages VALUES(?,?,?,?,?,?,?)",
                                 (scope,mid,actor,body,now,"request" if direct_request else "observed","observed"))
        if not inserted.rowcount:
            return
        lock = self.locks.setdefault((scope,actor),asyncio.Lock())
        try:
            async with lock, self.queue:
                def current():
                    return (identity==get(db,"identity:"+platform) and revision==get(db,"revision:"+scope)
                            and self._eligible(scope,actor,room))
                if not current():
                    return
                profile = room["profile"]
                can_adult = bool(platform=="discord" and not direct and profile=="alexis" and adult_room
                                 and get(db,"discord_restricted")=="1" and room["adult"] and privacy(db,scope,actor,"adult"))
                if can_adult and UNDERAGE.search(question):
                    with db:
                        db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND sender=? AND flag='adult'",(scope,actor))
                    can_adult=False
                adult = can_adult and direct_request
                if adult:
                    # Adult exchanges do not become unsolicited material or callbacks.
                    with db:
                        db.execute("UPDATE rr_external_messages SET body='' WHERE scope=? AND mid=?", (scope,mid))
                session_key = scope + ":" + datetime.now(timezone.utc).date().isoformat()
                if direct_request:
                    if not question:
                        return
                    if platform=="discord":
                        used = db.execute("""SELECT count(*) FROM rr_external_messages WHERE scope=? AND sender=?
                            AND kind='request' AND result='answered' AND at>=?""",
                            (scope,actor,now-now%86400)).fetchone()[0]
                        if used >= num(db,"viewer_limit"):
                            await send("Daily requests used up. The counter resets at 00:00 UTC.")
                            return
                    answer = await self.answer(scope, actor, mid, question, room, session_key, adult)
                else:
                    if not feature_enabled(db,"interjections") or (not direct and reply_to_bot):
                        return
                    def lines(start,end,limit):
                        return [Line(*r) for r in reversed(db.execute("""SELECT sender,body,at FROM rr_external_messages
                            WHERE scope=? AND kind='observed' AND body!='' AND at>=? AND at<=? ORDER BY at DESC LIMIT ?""",
                            (scope,start,end,limit)).fetchall())]
                    recent = lines(now-120,now,12)
                    older = lines(now-room["history"]*86400,now-120,200) if room["history"] else []
                    planned = plan(db,scope=scope,profile=profile,message_id=mid,recent=recent,older=older,
                                   settings=room,now=now)
                    if not planned:
                        return
                    answer = await interjection(self.b,scope,profile,planned,session_key)
                if not answer or not current():
                    return
                if not direct_request and (not feature_enabled(db,"interjections") or time.time()-now>32):
                    return
                if adult and (get(db,"discord_restricted")!="1" or not privacy(db,scope,actor,"adult")):
                    return
                if not db.execute("SELECT 1 FROM rr_external_messages WHERE scope=? AND mid=?",(scope,mid)).fetchone():
                    return
                clean = public_answer(answer,adult=adult or (direct_request and profile!="alexis"))
                if not clean:
                    if not direct_request:
                        return
                    clean = "That reply didn’t fit this room’s settings."
                clean = sentence_clip(clean,1400 if platform=="discord" else 1800)
                await send(clean)
                with db:
                    db.execute("UPDATE rr_external_messages SET result='answered' WHERE scope=? AND mid=?", (scope,mid))
                    if not adult and self._eligible(scope,actor,room):
                        db.execute("INSERT OR IGNORE INTO rr_external_messages VALUES(?,?,?,?,?,?,?)",
                            (scope,"reply:"+mid,actor,clean,time.time(),"bot","sent"))
                health(db,"response:"+scope,"Sent","Direct" if direct_request else planned.reason)
        except Exception as exc:
            with db:
                db.execute("UPDATE rr_external_messages SET result='failed' WHERE scope=? AND mid=?",(scope,mid))
            health(db,"response:"+scope,"Failed",type(exc).__name__)
            LOG.warning("Platform reply failed platform=%s error=%s",platform,type(exc).__name__)

    async def answer(self, scope, actor, mid, question, room, session_key, adult):
        b,db = self.b,self.db
        platform=scope.split(":",1)[0]
        profile=room["profile"]
        if PRIVATE.search(question):
            return "Archive access is reserved for the owner dashboard."
        if question.casefold()=="help":
            return "Ask with !rr, try !rr artist Roni Size or !rr market 5. Use !rr privacy for data controls."
        if re.match(r"^(?:move|profile|die|rise|give|grant|global|resume talking|stop talking)\b",question,re.I):
            return "Only the private dashboard manages this connection."
        if re.fullmatch(r"track\s*id[?!]*",question,re.I):
            return "Track ID needs an active Twitch audio stream."
        if re.fullmatch(r"(?:my stats|how many (?:words|characters|messages) (?:have I|did I) (?:said|say|type|typed|written|sent|write|send)\??)",question,re.I):
            now=time.time()
            rows=db.execute("SELECT body FROM rr_external_messages WHERE scope=? AND sender=? AND kind!='bot' AND body!='' AND at>=?",
                            (scope,actor,now-now%86400)).fetchall()
            counts=[content_counts(row[0]) for row in rows]
            return f"Today in this room (UTC): {len(rows)} messages, {sum(c[0] for c in counts)} words, {sum(c[1] for c in counts)} characters."
        if market_question(question):
            return await market_reply(b,question)
        if question.lower().startswith("artist ") or re.fullmatch("[1-4]",question):
            if question.isdigit() and (scope,session_key,actor) not in b.artists.pending:
                return "No current artist choices in this conversation. Try !rr artist followed by the name."
            if not feature_enabled(db,"artist"):
                return "Artist lookup is off."
            key = (scope,session_key,actor)
            pick = b.artists.selection(key,("!rr artist " if question.isdigit() else "!rr ")+question)
            if pick:
                b.artists.pending.pop(key,None)
                return await b.artists.summary(pick)
            if question.isdigit():
                return "That choice expired. Try the artist name again."
            return await b.artists.search(question[7:],key)
        from trends import is_trends_question, parse_request, lookup_trends
        if is_trends_question(question):
            if not feature_enabled(db,"trends"):
                return "Google Trends is off."
            request=parse_request(question,"")
            if not request or not request.term:
                return "Give the search term explicitly here, for example !rr was the name luna searched in Israel?"
            return await lookup_trends(request,b.http,read_secret("serpapi",os.getenv("SERPAPI_API_KEY","")))
        if b.router is None:
            return "The conversation model is offline."
        evidence,source = "",""
        if is_news_query(question):
            if not feature_enabled(db,"news") or not feature_enabled(db,"web"):
                return "News lookup is off."
            reports = await fetch_news(question,b.http)
            if not reports:
                return "I couldn’t verify a current report on that."
            evidence=json.dumps(reports[:2],ensure_ascii=False)
            source=reports[0]
        elif needs_lookup(question):
            if not feature_enabled(db,"web"):
                return "Web search is off."
            leads,_=await lookup(question,b.http,forced=True)
            return (await shorten_sources(leads,b.http,limit=2)) if leads else "No verified current result."
        rows = db.execute("""SELECT kind,body FROM rr_external_messages WHERE scope=? AND sender=?
            AND mid!=? AND kind IN ('request','bot') AND body!='' AND at>=? ORDER BY at DESC LIMIT 10""",
            (scope,actor,mid,time.time()-room["history"]*86400)).fetchall() if room["history"] else []
        context = "\n".join(("Bot" if k=="bot" else "User")+": "+v[:270] for k,v in reversed(rows))
        result=await b.router.complete(question,origin=platform,voice_profile=profile,
            max_tokens=260,conversation_context=context,stream_id=session_key,sources=evidence,adult=adult)
        answer=without_raw_links(result.text)
        if source:
            answer=format_news_reply(source,answer,source["url"],budget=1000)
        return await add_market(b,answer,question,profile,budget=1250)
