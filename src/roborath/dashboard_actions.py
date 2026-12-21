"""Validated owner-only actions. No generic commands, URLs or user-supplied code."""
from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import re
import sqlite3
import time
from uuid import uuid4

import httpx

import discord_transport
import tase_import
from access_control import TestAccess
from dj_profiles import ALIASES, RATH, automatic_profile
from engagement import Line, plan
from mario import Mario
from market import MarketContext
from notifications import Notifications
from operator_settings import (
    BUILTIN_FEATURES, BUILTINS, LIMITS, OPS, PINNED, PLATFORMS, PROVIDERS, ROOM_LIMITS,
    ROUTES, SCOPE_RE, changed, default_room, ensure_profiles, feature_enabled, get, profiles,
    put, read_secret, room_settings, save_room, secret_path, store_secret,
)
from policy import OWNER_TWITCH_ID as OWNER
from room_runtime import public_answer
from theme import StreamTheme

TRIGGER_TYPES = {"word":"Whole phrase", "contains":"Contains text", "exact":"Exact message", "prompt":"Generate in character"}
PROFILE_RE = re.compile(r"[a-z][a-z0-9_-]{2,29}\Z")
TWITCH_RE = re.compile(r"[a-z0-9_]{3,25}\Z")
DISCORD_RE = re.compile(r"[1-9][0-9]{14,19}\Z")
FLOWS = ("all", "invoked")
def setup(db):
    ensure_profiles(db)
    tase_import.initialize(db)
    return TestAccess(db, owner_id=OWNER)


def first(data, key, default=""):
    values=data.get(key, [])
    return str(values[0]).strip() if values else default


def number(raw, low, high):
    if not re.fullmatch(r"[0-9]{1,18}",raw) or not low <= int(raw) <= high:
        raise ValueError(f"Enter a whole number from {low} to {high}.")
    return int(raw)


def checked(data,key):
    return int(first(data,key)=="1")


def safe_text(value, low, high):
    if not low <= len(value)<=high or any(ord(ch)<32 and ch not in "\n\r\t" for ch in value):
        raise ValueError(f"Enter between {low} and {high} characters.")
    return value


def checked_scope(db,scope):
    if not SCOPE_RE.fullmatch(scope):
        raise ValueError("Choose a valid channel or private conversation.")
    if not (db.execute("SELECT 1 FROM rr_rooms WHERE scope=?",(scope,)).fetchone()
            or (scope.startswith("twitch:") and db.execute("SELECT 1 FROM rr_channel_settings WHERE channel=?",(scope[7:],)).fetchone())):
        raise ValueError("Save this room first.")
    return scope


def configured_voice(db, scope):
    if scope.startswith("twitch:"):
        row=db.execute("SELECT profile FROM rr_channel_settings WHERE channel=?",(scope[7:],)).fetchone()
        if row:
            return row[0]
    row=db.execute("SELECT profile FROM rr_rooms WHERE scope=?",(scope,)).fetchone()
    return row[0] if row else "neutral"


def effective_voice(db, scope):
    voice = configured_voice(db,scope)
    if voice=="auto":
        name=scope.split(":",1)[1]
        if get(db,"runtime:channel")==name and get(db,"runtime:profile"):
            return get(db,"runtime:profile")
        return automatic_profile(name,get(db,"runtime:home","rath_bone"),{})
    return voice


def handle_room(db,action,data,result):
    scope=first(data,"scope")
    if action=="room_add":
        platform=first(data,"platform")
        key=first(data,"room_id")
        if platform=="whatsapp":
            key="personal"
        elif platform=="dm":
            platform="discord"
            key="dm:"+key
        elif platform=="twitch":
            key=key.casefold().lstrip("#@")
        elif platform!="discord":
            raise ValueError("Select a platform.")
        scope=platform+":"+key
        if not SCOPE_RE.fullmatch(scope):
            raise ValueError("Check the Twitch login or paste the numeric Discord channel or user ID.")
        if not db.execute("SELECT 1 FROM rr_rooms WHERE scope=?",(scope,)).fetchone():
            profile = "auto" if platform=="twitch" else "neutral"
            if platform=="twitch":
                db.execute("INSERT OR IGNORE INTO rr_channel_settings VALUES(?, '', 'auto', 0)",(key,))
                profile=configured_voice(db,scope)
            config=default_room(scope,profile)
            label=first(data,"label") or ("WhatsApp" if platform=="whatsapp" else key)
            config["label"]=safe_text(label,1,100)
            save_room(db,config)
        result.update(tab="rooms",scope=scope,notice="Room ready. Review its voice and activity settings.")
        return scope
    checked_scope(db,scope)
    if action=="room_delete":
        if scope.startswith("twitch:") and db.execute("SELECT 1 FROM rr_channel_settings WHERE channel=? AND active=1",(scope[7:],)).fetchone():
            raise ValueError("Move to another channel before removing the active one.")
        changed(db,scope)
        for table in ("rr_rooms","rr_triggers","rr_engagement_events","rr_external_messages","rr_privacy_requests"):
            db.execute("DELETE FROM "+table+" WHERE scope=?",(scope,))
        db.execute("DELETE FROM rr_external_privacy WHERE scope=? AND flag='adult'",(scope,))
        if scope.startswith("twitch:"):
            db.execute("DELETE FROM rr_channel_settings WHERE channel=?",(scope[7:],))
        result.update(scope="",notice="Room removed. Its rules have been deleted.")
        return scope
    profile=first(data,"voice")
    if action=="defaults" or checked(data,"preset"):
        if profile=="auto":
            profile=effective_voice(db,scope)
        room=default_room(scope,profile)
        room.update(label=first(data,"label",room["label"])[:100],enabled=checked(data,"enabled"),
                    profile=first(data,"voice"))
    else:
        room=dict(scope=scope,profile=profile,label=safe_text(first(data,"label"),1,100),
                  enabled=checked(data,"enabled"),mode=first(data,"mode"),adult=checked(data,"adult"))
        for key,limits in ROOM_LIMITS.items():
            room[key]=number(first(data,key),*limits)
        if room["adult"] and (profile!="alexis" or get(db,"discord_restricted")!="1"):
            raise ValueError("Choose Alexis and confirm the age-restricted app in Connections first.")
    save_room(db,room)
    result.update(scope=scope,notice="Room settings saved.")
    return scope


def save_profile(db,action,data,result):
    name=first(data,"name").casefold()
    if not PROFILE_RE.fullmatch(name) or name in ("auto","status","new",*ALIASES):
        raise ValueError("Use 3–30 letters, digits, hyphens or underscores. Begin with a letter.")
    builtin=name in BUILTINS
    if action=="delete_voice":
        if builtin or name not in profiles(db):
            raise ValueError("Choose a saved custom voice.")
        if db.execute("SELECT 1 FROM rr_rooms WHERE profile=? UNION SELECT 1 FROM rr_channel_settings WHERE profile=?",(name,name)).fetchone():
            raise ValueError("Switch rooms using this voice to another profile first.")
        db.execute("DELETE FROM rr_custom_profiles WHERE name=?",(name,))
        db.execute("DELETE FROM rr_settings WHERE key IN (?,?)",("notes:"+name,"route:"+name))
        result.update(profile=RATH, notice="Custom profile deleted.")
        return name
    if action=="reset_voice":
        if not builtin:
            raise ValueError("Only built-in profiles have factory settings.")
        db.execute("DELETE FROM rr_settings WHERE key IN (?,?)",("notes:"+name,"route:"+name))
        result.update(profile=name,notice="Original voice restored.")
        return name
    if first(data,"new")=="1" and (builtin or name in profiles(db)):
        raise ValueError("That name is already in use. Choose a different one.")
    notes=safe_text(first(data,"value"),0 if builtin else 1,4000)
    if not builtin:
        db.execute("INSERT OR REPLACE INTO rr_custom_profiles VALUES(?,?)",(name,notes))
    else:
        put(db,"notes:"+name,notes)
    route=first(data,"route","qwen")
    if route not in ROUTES or (name in PINNED and route!="qwen"):
        raise ValueError("This profile uses the Qwen route.")
    put(db,"route:"+name,route)
    result.update(tab="profiles",profile=name,notice="Voice saved. Rooms using it pick up the changes automatically.")
    return name


def add_job(db,action,data,result):
    kind="move" if action=="move" else first(data,"kind")
    if kind not in OPS or (action!="move" and kind=="move"):
        raise ValueError("Unknown Twitch operation.")
    target=first(data,"target").casefold().strip()
    amount=0
    if kind=="move":
        target=target.lstrip("#@")
        if not TWITCH_RE.fullmatch(target):
            raise ValueError("Use the Twitch login. Spaces and channel URLs are invalid.")
    else:
        if target in ("everyone","*"):
            if kind=="revoke":
                raise ValueError("Use Close viewer access to block all viewers.")
            target="*"
        else:
            logins=list(dict.fromkeys(x.lstrip("@") for x in re.split(r"[,\s]+",target) if x))
            if not 1<=len(logins)<=12 or any(not TWITCH_RE.fullmatch(x) or x=="joeyleq" for x in logins):
                raise ValueError("Use one to twelve viewer logins, separated by commas. The owner is always exempt.")
            target=",".join(logins)
        if kind in {"set","subtract","grant"}:
            amount=number(first(data,"amount"),0 if kind=="set" else 1,10000)
    now=time.time()
    if db.execute("SELECT 1 FROM rr_operations WHERE kind=? AND target=? AND amount=? AND status IN ('running','queued') AND updated>?",
                  (kind,target,amount,now-90)).fetchone():
        raise ValueError("That request is already waiting for Twitch.")
    db.execute("INSERT INTO rr_operations(kind,target,amount,status,created,updated,detail) VALUES(?,?,?,'queued',?,?,'Waiting for Twitch')",
               (kind,target,amount,now,now))
    result.update(notice="Move requested. Waiting for Twitch to confirm." if kind=="move" else "Access change queued for Twitch identity verification.")
    return target


def trigger_action(db,action,data,result):
    scope=checked_scope(db,first(data,"scope"))
    result.update(scope=scope,tab="triggers")
    if action=="preview":
        sample=safe_text(first(data,"sample"),1,500)
        now=time.time()
        profile=effective_voice(db,scope)
        config=room_settings(db,scope,profile)
        preview=plan(db,scope=scope,profile=profile,message_id="preview",recent=[Line("preview",sample,now)],older=[],settings=config,now=now,preview=True)
        if not feature_enabled(db,"interjections") or not config["enabled"]:
            note="Room or interjections disabled."
        elif preview:
            note="Would send a fixed reply." if preview.kind=="literal" else "Would request a reply in this room’s voice."
        else:
            note="No reply. Check the phrase, safety filters, cooldown and hourly cap."
        result.update(notice=note+" Nothing was sent or charged.")
        return scope
    ident=number(first(data,"id","0"),0,10**15)
    if ident and not db.execute("SELECT 1 FROM rr_triggers WHERE scope=? AND id=?",(scope,ident)).fetchone():
        raise ValueError("Rule no longer exists in this room.")
    if action=="delete_trigger":
        db.execute("DELETE FROM rr_triggers WHERE scope=? AND id=?",(scope,ident))
        result["notice"]="Rule removed."
    elif action=="toggle_trigger":
        db.execute("UPDATE rr_triggers SET enabled=1-enabled WHERE scope=? AND id=?",(scope,ident))
    else:
        kind=first(data,"kind")
        phrase=safe_text(first(data,"phrase"),1,80)
        response=safe_text(first(data,"response"),1,500 if kind=="prompt" else 300)
        if kind not in TRIGGER_TYPES or phrase.startswith(("!","/",".")):
            raise ValueError("Choose a rule type and ordinary chat phrase.")
        if kind!="prompt" and (not public_answer(response) or len(response.encode())>300 or re.search(r"https?://|@\w",response,re.I)):
            raise ValueError("Use up to 300 UTF-8 bytes of public text without commands, links or mentions.")
        cooldown=number(first(data,"cooldown"),0,86400)
        enabled=checked(data,"enabled")
        if db.execute("SELECT 1 FROM rr_triggers WHERE scope=? AND lower(phrase)=lower(?) AND id<>?",(scope,phrase,ident)).fetchone():
            raise ValueError("That phrase already exists in this room.")
        if ident:
            db.execute("UPDATE rr_triggers SET phrase=?,kind=?,response=?,cooldown=?,enabled=? WHERE scope=? AND id=?",
                       (phrase,kind,response,cooldown,enabled,scope,ident))
        else:
            db.execute("INSERT INTO rr_triggers(scope,phrase,kind,response,cooldown,enabled) VALUES(?,?,?,?,?,?)",
                       (scope,phrase,kind,response,cooldown,enabled))
        result.update(notice="Rule saved for this room.")
    changed(db,scope)
    return scope


def connection(db, data, result):
    platform=first(data,"platform")
    if platform not in PLATFORMS:
        raise ValueError("Choose Discord or WhatsApp.")
    token=first(data,"token")
    enabled=checked(data,"enabled")
    mode=first(data,"direct","all")
    if mode not in FLOWS:
        raise ValueError("Choose how to handle direct messages.")
    existing=read_secret(platform)
    if enabled and not (token or existing):
        raise ValueError("Add the bot credential before enabling this connection.")
    if platform=="discord":
        app_id=first(data,"app_id")
        if app_id and not DISCORD_RE.fullmatch(app_id):
            raise ValueError("Enter the numeric Discord application ID.")
        put(db,"discord_app",app_id)
        for key in ("discord_content","discord_slash","discord_restricted"):
            put(db,key,checked(data,key))
        if not checked(data,"discord_restricted"):
            db.execute("UPDATE rr_rooms SET adult=0 WHERE scope LIKE 'discord:%'")
            db.execute("DELETE FROM rr_external_privacy WHERE scope LIKE 'discord:%' AND flag='adult'")
    if token and token!=existing:
        store_secret(platform,token)
        put(db,"identity:"+platform,uuid4().hex)
        if existing:
            # A new identity starts with empty conversation context. DMs and
            # adult opt-ins must never silently move to a different account.
            db.execute("DELETE FROM rr_external_messages WHERE scope LIKE ?",(platform+":%",))
            db.execute("DELETE FROM rr_external_privacy WHERE scope LIKE ? AND flag='adult'",(platform+":%",))
            db.execute("DELETE FROM rr_discovered WHERE scope LIKE ?",(platform+":%",))
            if platform=="whatsapp":
                db.execute("DELETE FROM rr_cursors")
            db.execute("UPDATE rr_rooms SET adult=0,enabled=0 WHERE scope LIKE ?",(platform+":%",))
            result.update(notice="New identity saved. Re-enable approved rooms in Rooms.")
    put(db,"enabled:"+platform,enabled)
    put(db,"direct_mode:"+platform,mode)
    if platform=="whatsapp" and not db.execute("SELECT 1 FROM rr_rooms WHERE scope='whatsapp:personal'").fetchone():
        room=default_room("whatsapp:personal","neutral")
        room["label"]="Private agent"
        save_room(db,room)
    return platform


def discord_action(db,action,result):
    token=read_secret("discord")
    if not token:
        raise ValueError("Save the Discord bot token first.")
    app_id=get(db,"discord_app")
    try:
        if action=="discover":
            rooms=asyncio.run(asyncio.wait_for(discord_transport.discover(token),timeout=25))
            with db:
                db.execute("DELETE FROM rr_discovered")
                db.executemany("INSERT OR REPLACE INTO rr_discovered VALUES(?,?)",
                    [("discord:"+key,label[:100]) for key,label in rooms if DISCORD_RE.fullmatch(key)])
            result.update(notice=f"Found {len(rooms)} Discord channels and threads. Select a room below.")
        else:
            if not DISCORD_RE.fullmatch(app_id):
                raise ValueError("Save the Discord application ID first.")
            asyncio.run(asyncio.wait_for(discord_transport.register_rr(token,app_id),timeout=22))
            put(db,"discord_slash",1)
            result.update(notice="Discord accepted /rr. Global command updates can take time.")
    except (RuntimeError,TimeoutError,KeyError,TypeError,httpx.HTTPError):
        raise ValueError("Discord did not confirm. Check the token, app ID, installation contexts and permissions.") from None
    return "discord"


def market_action(db,action,data,result):
    symbol=first(data,"symbol")
    if action=="import":
        count=tase_import.import_series(db,symbol,first(data,"series"))
        if get(db,"study_source")=="Private TASE files":
            db.execute("DELETE FROM rr_market_study")
            put(db,"study_date","")
        result.update(notice=f"Saved {count} private historical closes.")
        return symbol
    if action=="clear_series":
        tase_import.clear(db,symbol)
        if get(db,"study_source")=="Private TASE files":
            db.execute("DELETE FROM rr_market_study")
            put(db,"study_date","")
        return symbol
    async def request(day=None):
        async with httpx.AsyncClient(timeout=6,follow_redirects=False) as http:
            market=MarketContext(http)
            if day:
                return await market.study(day)
            await market.persist(db)
    if action=="refresh_market":
        if not feature_enabled(db,"market"):
            raise ValueError("Turn on market data in Modules first.")
        asyncio.run(request())
        count=db.execute("SELECT COUNT(*) FROM rr_market_cache").fetchone()[0]
        result.update(notice=f"Received {count} of 5 recent quotes." if count else "The feed returned no usable quotes. Try again later.")
        return "public"
    try:
        day=date.fromisoformat(first(data,"day"))
    except ValueError:
        raise ValueError("Enter an event date.") from None
    if not date(2000,1,1)<=day<=datetime.now(timezone.utc).date():
        raise ValueError("Select a date between 2000 and today.")
    private=first(data,"source")=="private"
    if not private and not feature_enabled(db,"market"):
        raise ValueError("Turn on market data in Modules first.")
    rows=tase_import.study(db,day) if private else asyncio.run(request(day))
    db.execute("DELETE FROM rr_market_study")
    db.executemany("INSERT INTO rr_market_study VALUES(?,?,?,?,?,?)",
                   [(str(day),label,str(session),before,change,after)
                    for label,session,before,change,after in rows])
    put(db,"study_date",str(day))
    put(db,"study_source","Private TASE files" if private else "Yahoo Finance")
    result.update(notice="Comparison updated." if rows else "No sessions cover that date. Check the data range or try another date.")
    return str(day)


def stream_action(db,action,data,result):
    stream=get(db,"runtime:stream_id")
    if not stream or stream!=first(data,"stream") or stream.startswith("uncertain-"):
        raise ValueError("The active Twitch session changed. Refresh this page.")
    text=first(data,"value")
    if action=="game":
        game=Mario(db)
        task=first(data,"task")
        if task in ("start","stop"):
            game.enable(stream,task=="start")
        elif task=="roster":
            game.roster(stream,re.split(r"[\s,]+",text))
        elif task=="winner":
            result.update(notice=game.vote(stream,OWNER,text,operator=True))
        elif task=="next":
            result.update(notice=game.next_round(stream))
        elif task=="reset" and checked(data,"confirm"):
            game.reset(stream)
        else:
            raise ValueError("Choose a game action and confirm any reset.")
    elif action=="note":
        topic=first(data,"topic").casefold()
        if not re.fullmatch(r"[a-z0-9_-]{2,30}",topic):
            raise ValueError("Choose a short topic using letters, digits, underscores or hyphens.")
        channel=get(db,"runtime:channel")
        if not TWITCH_RE.fullmatch(channel):
            raise ValueError("No active Twitch room.")
        if channel!=get(db,"runtime:home") or get(db,"runtime:profile")!=RATH:
            topic=channel+":"+topic
        if checked(data,"remove"):
            db.execute("DELETE FROM rr_owner_notes WHERE topic=?",(topic,))
        else:
            db.execute("INSERT OR REPLACE INTO rr_owner_notes VALUES(?,?,?)",
                        (topic,safe_text(text,1,350),datetime.now(timezone.utc).isoformat()))
    else:
        notes=Notifications(db,owner_id=OWNER)
        if action=="once":
            if not public_answer(text) or re.search(r"@\w|https?://",text,re.I):
                raise ValueError("Enter a one-message reply without links or mentions.")
            notes.arm_once(OWNER,stream,first(data,"name").lower(),first(data,"phrase").split("|"),text)
        elif action=="cancel_once":
            db.execute("DELETE FROM rr_once_replies WHERE name=? AND stream_id=? AND owner_id=?",
                       (first(data,"name"),stream,OWNER))
        elif action=="remind":
            notes.add_reminder(OWNER,stream,first(data,"delay"),safe_text(text,1,180))
        elif action=="cancel_reminder":
            notes.cancel_reminder(number(first(data,"id"),1,10**15),OWNER,owner=True)
        elif action=="welcome":
            if checked(data,"enabled") and not public_answer(text):
                raise ValueError("Enter a public welcome message.")
            notes.set_welcome(OWNER,text,enabled=bool(checked(data,"enabled")))
    return stream


def update(db,data):
    """Only allow known, bounded actions. Tokens never appear in the result or audit."""
    action=first(data,"action")
    value=first(data,"value")
    access=setup(db)
    result={"notice":"Changes saved."}
    mid="dashboard-"+uuid4().hex
    target=""
    try:
        with db:
            if action=="mute" and value in {"0","1"}:
                access.set_mute(OWNER,mid,value=="1")
            elif action=="power" and value in {"0","1"}:
                access.set_power(OWNER,mid,value=="0")
                if value=="1" and access.muted():
                    access.set_mute(OWNER,mid+"-wake",False)
                result.update(notice="Power on. Replies resumed." if value=="1" else "Power off across all platforms.")
            elif action=="gate" and value in {"0","1"}:
                if value=="1":
                    access.invokes.reopen(OWNER,mid)
                else:
                    access.invokes.apply(OWNER,mid,(),"global_off")
            elif action=="access" and value in ("","owner","public"):
                put(db,"twitch_access",value)
            elif action=="feature" and value in ("0","1") and first(data,"feature") in BUILTIN_FEATURES:
                target=first(data,"feature")
                db.execute("INSERT OR REPLACE INTO rr_runtime_flags VALUES(?,?,?)",
                           ("feature:"+target,value,datetime.now(timezone.utc).isoformat()))
            elif action=="profile" and value in ("auto",*BUILTINS,*profiles(db)):
                row=db.execute("SELECT channel FROM rr_channel_settings WHERE active=1").fetchone()
                if not row:
                    raise ValueError("Join a Twitch channel first.")
                target="twitch:"+row[0]
                db.execute("UPDATE rr_channel_settings SET profile=? WHERE active=1",(value,))
                db.execute("UPDATE rr_rooms SET profile=? WHERE scope=?",(value,target))
                changed(db,target)
            elif action=="limits":
                for key,(low,high,_) in LIMITS.items():
                    if key in data:
                        put(db,key,number(first(data,key),low,high))
            elif action=="setting" and first(data,"key") in ("threaded","market_context") and value in ("0","1"):
                target=first(data,"key")
                put(db,target,value)
            elif action in ("move","grant"):
                target=add_job(db,action,data,result)
            elif action in ("room","room_add","room_delete","defaults"):
                target=handle_room(db,action,data,result)
            elif action in ("style","reset_voice","delete_voice"):
                target=save_profile(db,action,data,result)
            elif action in ("trigger","preview","toggle_trigger","delete_trigger"):
                target=trigger_action(db,action,data,result)
            elif action=="connection":
                target=connection(db,data,result)
            elif action in ("register","discover"):
                target=discord_action(db,action,result)
            elif action=="provider":
                target=first(data,"provider")
                if target not in PROVIDERS|{"SERPAPI"}:
                    raise ValueError("Choose a supported provider.")
                token=first(data,"token")
                if token:
                    store_secret(target.lower(),token)
                if target!="SERPAPI":
                    put(db,"provider:"+target,"true" if checked(data,"enabled") else "false")
            elif action=="disconnect":
                target=first(data,"platform")
                if target not in PLATFORMS or not checked(data,"confirm"):
                    raise ValueError("Confirm disconnect to remove the saved key.")
                put(db,"enabled:"+target,0)
                put(db,"identity:"+target,uuid4().hex)
                db.execute("UPDATE rr_rooms SET enabled=0,adult=0 WHERE scope LIKE ?",(target+":%",))
                db.execute("DELETE FROM rr_external_messages WHERE scope LIKE ?",(target+":%",))
                db.execute("DELETE FROM rr_external_privacy WHERE scope LIKE ? AND flag='adult'",(target+":%",))
                db.execute("DELETE FROM rr_discovered WHERE scope LIKE ?",(target+":%",))
                if target=="whatsapp":
                    db.execute("DELETE FROM rr_cursors")
                secret_path(target).unlink(missing_ok=True)
            elif action in ("import","clear_series","refresh_market","study"):
                target=market_action(db,action,data,result)
            elif action in ("game","once","remind","cancel_once","cancel_reminder","welcome","note"):
                target=stream_action(db,action,data,result)
            elif action=="theme_stop":
                StreamTheme(db).stop()
            else:
                raise ValueError("Unknown control.")
            if action!="preview":
                db.execute("INSERT INTO rr_control_log(action,target,at) VALUES(?,?,?)",(action,target[:180],time.time()))
        return result
    except (OSError,PermissionError):
        raise ValueError("Couldn’t save this connection. Check the service status and retry.") from None
