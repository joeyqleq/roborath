"""The private RoboRath control room. State lives in the same SQLite store as chat."""
from __future__ import annotations

from contextlib import closing
from datetime import datetime, timezone
from html import escape
import os
from pathlib import Path
import sqlite3
import time
from urllib.parse import urlencode

import tase_import
from dashboard_actions import (OWNER, TRIGGER_TYPES, configured_voice, effective_voice, first,
                               setup, update)
from dashboard_archive import render_archive
from dashboard_http import serve
from dj_profiles import PROFILES, RATH
from mario import Mario
from market import INSTRUMENTS
from notifications import Notifications
from operator_settings import (BUILTINS, BUILTIN_FEATURES, LIMITS, MODES, PINNED, QWEN,
                               ROOM_LIMITS, ROUTES, feature_enabled, get, profiles, read_secret,
                               room_settings, route, voice_notes)
from theme import StreamTheme

TABS = {
    "overview":"Overview", "rooms":"Rooms", "profiles":"Profiles", "triggers":"Triggers",
    "access":"Access", "connections":"Connections", "modules":"Modules", "studio":"Stream tools",
    "archive":"Archive", "markets":"Markets", "usage":"Usage & logs",
}
TITLES={**TABS,"overview":"Control room", "rooms":"Room settings","access":"Viewer access",
        "triggers":"Trigger words","markets":"Market watch","archive":"Chat archive"}
DESCRIPTIONS={
    "rath":"Political satire, pro-worker and pro-Palestinian. Punches up and checks claims.",
    "neutral":"A dry, curious guest who follows the room’s lead.",
    "rollers":"Drum and bass, jungle, sound-system slang and crowd reactions.",
    "afterhours":"House and techno, long blends, record talk and dry humor.",
    "alexis":"Adult-film storyteller. Frank, playful and quick with a comeback.",
    "rusty":"Dive-bar stories and PG-13 double entendres.",
    "steve":"Anti-establishment satire and fictional prison yarns.",
}
SCOPES={"twitch":"Twitch","discord":"Discord","whatsapp":"WhatsApp"}
LABELS={"viewer_limit":"Viewer requests per stream", "track_limit":"Track IDs per 24 hours",
        "user_wait":"Viewer cooldown (seconds)", "room_wait":"Twitch send interval (seconds)",
        "promotion_interval":"Follow reminder (minutes)", "daily_cents":"Daily limit (US cents)",
        "stream_cents":"Session limit (US cents)", "monthly_luce_cents":"Monthly Luce limit (US cents)",
        "cooldown":"Seconds between interjections", "hourly":"Maximum per hour",
        "min_users":"Speakers in two minutes", "history":"History window (days)"}
# Simple original, single-color pixel icons. The silhouette and labels both indicate the current page.
ICONS={
    "overview":"M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM9 9h6v6H9z",
    "rooms":"M1 2h14v10H8v2H6v2H4v-4H1zM3 4v6h10V4zM5 6h6v2H5z",
    "profiles":"M5 1h6v2h1v5h-2v2H6V8H4V3h1zM3 11h10v1h2v3H1v-3h2z",
    "triggers":"M8 0h6L9 6h5L5 16l2-7H2z",
    "access":"M1 4h2V2h5v2h2v2h5v5h-2V9h-2v2H9V9H8v2H3V9H1zM3 5v3h3V5z",
    "connections":"M3 0h2v4h6V0h2v4h2v4h-2v2h-2v2H9v4H7v-4H5v-2H3V8H1V4h2z",
    "modules":"M1 1h6v6H1zM9 1h6v6H9zM1 9h6v6H1zM11 9h2v2h2v2h-2v2h-2v-2H9v-2h2z",
    "studio":"M3 4h10v2h2v7h-3v-2H4v2H1V6h2zM4 6v1H3v1h1v1h1V8h1V7H5V6zM9 8v1h2V8zM11 6v1h2V6z",
    "archive":"M1 2h14v4H1zM2 7h12v7H2zM6 8v2h4V8z",
    "markets":"M1 2h2v11h12v2H1zM4 9h2V7h2V5h2v2h2V4h-2V2h5v5h-2v2H9V8H7v2H4z",
    "usage":"M1 9h3v6H1zM6 5h3v10H6zM11 1h4v14h-4z",
}


def e(value):
    return escape(str(value),quote=True)


def icon(name):
    return f'<svg aria-hidden="true" viewBox="0 0 16 16"><path fill="currentColor" fill-rule="evenodd" d="{ICONS[name]}"/></svg>'


def mascot():
    return '''<svg class="bot" aria-hidden="true" viewBox="0 0 40 42" shape-rendering="crispEdges">
<path fill="#101527" d="M17 0h6v6h-1v3h10v3h3v6h4v12h-5v3h-4v3h4v5H23v-5h-6v5H6v-5h4v-3H6v-3H1V18h4v-6h3V9h10V6h-1z"/>
<path fill="#ff776d" d="M18 1h4v4h-4zM3 20h3v8H3zM34 20h3v8h-3z"/>
<path fill="#f5aa39" d="M10 11h20v3h3v15h-3v2H10v-2H7V14h3zM11 32h18v2H11zM8 37h7v2H8zM25 37h7v2h-7z"/>
<path fill="#ffe074" d="M10 11h20v3H10zM7 14h26v3H7zM8 17h3v11H8zM12 30h17v2H12z"/>
<path fill="#fff5cf" d="M12 12h7v2h-7zM9 14h3v2H9zM19 1h2v2h-2z"/>
<path fill="#212844" d="M10 17h20v2h1v7h-2v2H11v-2H9v-7h1z"/>
<path fill="#89f5ca" d="M13 19h4v5h-4zM23 19h4v5h-4zM17 25h6v1h-6z"/>
<path fill="#fff5cf" d="M14 19h2v2h-2zM24 19h2v2h-2z"/></svg>'''


def landscape():
    return '''<div class="land" aria-hidden="true"><svg viewBox="0 0 300 122" class="terrain" shape-rendering="crispEdges">
<path fill="#4059a0" d="M0 112H26V94h14V76h14V64h17V51h32v12h13v16h16v19h32V74h11V63h12V48h13V30h13V18h28v12h13v15h11v14h13V76h22v46H0z"/>
<path fill="#7588cd" d="M0 122v-7h46v-8h15V88h9V74h14V60h14v16h13v13h15v17h42V91h18V72h21V51h13V31h15v13h11v17h14v22h24v13h16v26z"/>
<path fill="#263f71" d="M20 122v-10h9v-8h18v6h15v12zm110 0v-13h8v-7h23v6h6v14zm104 0V99h11v-9h23v8h10v16h22v8z"/>
<path fill="#cfdeff" d="M2 28h9v-6h13v-7h17v7h10v6h10v6H2zm116-16h9V7h16v5h13v5h-38zm144 28h7v-5h12v-5h11v5h8v10h-38z"/>
<path fill="#ffdf6d" d="M79 14h4v5h5v4h-5v5h-4v-5h-5v-4h5zm91 26h2v3h4v2h-4v3h-2v-3h-4v-2h4zM41 66h3v3h-3zm232 5h4v4h-4z"/>
<path fill="#16223e" d="M83 100h130v16h-9v6H92v-6h-9z"/>
<path fill="#ac6654" d="M87 109h122v6h-9v7H96v-7h-9z"/>
<path fill="#73dcad" d="M86 101h124v7h-7v4h-16v-4h-23v4h-9v-4h-31v4h-16v-4H86z"/>
<path fill="#c4f393" d="M86 101h124v3H86z"/></svg>''' + mascot() + "</div>"


def link(tab, text, **query):
    return f'<a href="/?{e(urlencode(dict(tab=tab,**query)))}">{e(text)}</a>'


def hidden(name,value):
    return f'<input type="hidden" name="{e(name)}" value="{e(value)}">'


def btn(text,primary=False,**kw):
    attrs="".join(f' {e(k.replace("_","-"))}="{e(v)}"' for k,v in kw.items())
    return f'<button type="submit" class="{"primary" if primary else "secondary"}"{attrs}>{e(text)}</button>'


def field(label,name,value="",kind="text",extra=""):
    return f'<label>{e(label)}<input name="{e(name)}" type="{kind}" value="{e(value)}" {extra}></label>'


def check(label,name,enabled):
    return f'<label class="tick"><input type="checkbox" name="{e(name)}" value="1"{" checked" if enabled else ""}>{e(label)}</label>'


def area(label,name,value="",limit=4000,rows=4):
    return f'<label class="wide">{e(label)}<textarea rows="{rows}" name="{name}" maxlength="{limit}">{e(value)}</textarea></label>'


def select(label,name,options,selected):
    if not isinstance(options,dict):
        options={x:x.title() for x in options}
    body="".join(f'<option value="{e(key)}"{" selected" if key==selected else ""}>{e(text)}</option>' for key,text in options.items())
    return f'<label>{e(label)}<select name="{e(name)}">{body}</select></label>'


def panel(title,body,css=""):
    return f'<section class="{css}"><h2>{e(title)}</h2>{body}</section>'


def note(text):
    return '<p>'+e(text)+'</p>'


def table(labels,rows,empty="No activity yet."):
    head="".join(f'<th scope="col">{e(x)}</th>' for x in labels)
    body="".join("<tr>"+"".join(f"<td>{e(x)}</td>" for x in row)+"</tr>" for row in rows)
    return f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>' if body else note(empty)


def stamp(at):
    return datetime.fromtimestamp(at,timezone.utc).strftime("%d %b %H:%M") if at else "—"


def state(db,key):
    row=db.execute("SELECT state,detail,at FROM rr_health WHERE name=?",(key,)).fetchone()
    if not row:
        return "Not connected","",0
    if key in ("channels","twitch") and time.time()-row[2]>60:
        return "No heartbeat","Last update "+stamp(row[2])+" UTC",row[2]
    return row


def rows_if(db,table_name,statement,args=()):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table_name,)).fetchone():
        return []
    return db.execute(statement,args).fetchall()


def active(db):
    return db.execute("SELECT channel,profile,broadcaster_id FROM rr_channel_settings WHERE active=1").fetchone() or ("","auto","")


def stream_for(db,bid):
    if not bid:
        return ""
    stream=get(db,"runtime:stream_id")
    if stream and not stream.startswith(("offline-","uncertain-")) and get(db,"runtime:live")=="1":
        return stream
    rows=rows_if(db,"transcript_sessions","""SELECT stream_id FROM transcript_sessions
        WHERE broadcaster_id=? ORDER BY (stream_started_utc IS NOT NULL) DESC,last_observed_utc DESC LIMIT 1""",(bid,))
    return rows[0][0] if rows else ""


def room_options(db):
    rows=db.execute("SELECT channel FROM rr_channel_settings ORDER BY active DESC,channel").fetchall()
    entries={"twitch:"+row[0]:"#"+row[0] for row in rows}
    for scope,label in db.execute("SELECT scope,label FROM rr_rooms ORDER BY label"):
        if scope.startswith("twitch:"):
            entries[scope]="#"+scope[7:]
        else:
            entries[scope]=scope.split(":",1)[0].title()+" · "+label
    return entries


class Page:
    def __init__(self,db,csrf,query):
        self.db=db
        self.csrf=csrf
        self.access=setup(db)
        self.q=query
        self.tab=first(query,"tab","overview")
        if self.tab not in TABS:
            self.tab="overview"
        self.channel,self.profile,self.bid=active(db)
        self.stream=stream_for(db,self.bid)
        self.live=get(db,"runtime:live")=="1" and state(db,"twitch")[0]=="Connected"
        self.power=not self.access.powered_off()
        self.muted=self.access.muted()
        self.gate=bool(db.execute("SELECT enabled FROM rr_invoke_global WHERE singleton=1").fetchone()[0])
        self.voices=(*BUILTINS,*profiles(db))
        self.rooms=room_options(db)
        scope=first(query,"scope")
        self.scope=scope if scope in self.rooms else next(iter(self.rooms),"")
        self.current=effective_voice(db,"twitch:"+self.channel) if self.channel else "neutral"
        self.runtime=get(db,"runtime:stream_id")
        self.title=TITLES[self.tab]

    def form(self,action,body,css="",**fields):
        controls={"csrf":self.csrf,"tab":self.tab,"action":action,**fields}
        return ('<form action="/" method="post" class="'+e(css)+'">'
                + "".join(hidden(k,v) for k,v in controls.items())+body+"</form>")

    def toggle(self,name,enabled,on,off,**fields):
        return self.form(name,btn(off if enabled else on,name="value",value=int(not enabled)),**fields)

    def shell(self):
        nav=""
        for tab,label in TABS.items():
            if tab in ("overview","modules","archive"):
                nav+='<p class="eyebrow">'+{"overview":"Control","modules":"Workspace","archive":"Reports"}[tab]+'</p>'
            current=' aria-current="page"' if tab==self.tab else ""
            nav+=f'<a href="/?tab={tab}"{current}>{icon(tab)}{e(label)}</a>'
        notices=""
        for key in ("notice","error"):
            message=first(self.q,key)
            if message:
                notices+=f'<div class="banner {key}" role="status">{e(message[:350])}</div>'
        status="Off" if not self.power else "Paused" if self.muted else "On"
        logout=self.form("logout",btn("Sign out"))
        content=getattr(self,"page_"+self.tab)()
        return f'''<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="description" content="Private controls, room settings and analytics for RoboRath.">
<title>{e(self.title)} · RoboRath</title><link rel="stylesheet" href="/style.css">
<script defer src="/app.js"></script></head><body>
<a class="skip" href="#content">Skip to controls</a>
<aside><a class="brand" href="/">{mascot()}<span>RoboRath</span></a>
<nav aria-label="Dashboard">{nav}</nav>
<footer><span>joeyleq</span>{logout}</footer></aside>
<main id="content"><div class="heading"><h1>{e(self.title)}</h1>
<div class="head-controls"><span class="signal {status.lower()}">Power {status.lower()}</span>
<span data-clock>{datetime.now(timezone.utc):%H:%M} UTC</span></div></div>
{notices}<div id="screen">{content}</div>
</main></body></html>'''

    def power_controls(self):
        status="Off" if not self.power else "Paused" if self.muted else "On"
        power=self.toggle("power",self.power,"Power on","Power off")
        mute=self.toggle("mute",self.muted,"Pause replies","Resume replies") if self.power else ""
        return '<div class="actions">'+mute+power+'</div>'+note({
            "Off":"Only the owner can wake RoboRath. The setting survives restarts.",
            "Paused":"Responses are paused across platforms. Twitch capture continues.",
            "On":"Power and pause apply to all three platforms."}[status])

    def move(self):
        return self.form("move",field("Twitch channel","target",extra='placeholder="Twitch login" maxlength="26" required autocomplete="off"')
                         +btn("Move bot",True),"row")

    def jobs(self):
        tasks=self.db.execute("SELECT kind,target,status,detail,updated,amount FROM rr_operations ORDER BY id DESC LIMIT 6").fetchall()
        if not tasks:
            return ""
        body=""
        for kind,target,status,detail,updated,amount in tasks:
            value=f" +{amount}" if kind=="grant" else f" {amount}" if kind in ("set","subtract") else ""
            body+=f'<li><div><b>{e(kind.title()+value)} · {e(target)}</b><small>{e(detail)}</small></div><span>{e(status)}</span></li>'
        return panel("Recent actions",'<ul class="rows">'+body+'</ul>',"jobs")

    def overview_stats(self):
        data=rows_if(self.db,"transcript_messages","""SELECT COUNT(*),COUNT(DISTINCT twitch_user_id),
              COALESCE(SUM(CASE WHEN reply_login!='' THEN 1 ELSE 0 END),0)
              FROM transcript_messages WHERE stream_id=? AND deleted_utc IS NULL
              AND twitch_user_id!='1591621882'""",(self.stream,))
        totals=list(data[0]) if data else [0,0,0]
        bot=rows_if(self.db,"transcript_messages","SELECT count(*) FROM transcript_messages WHERE stream_id=? AND twitch_user_id='1591621882' AND deleted_utc IS NULL",(self.stream,))
        totals.append(bot[0][0] if bot else 0)
        return '<dl class="metrics">'+"".join(f'<div><dt>{x}</dt><dd>{y:,}</dd></div>' for x,y in
            zip(("Messages","Chatters","Chat replies","Bot replies"),totals))+"</dl>"

    def chart(self):
        rows=rows_if(self.db,"transcript_messages","""SELECT CAST(strftime('%s',created_utc) AS INTEGER)/300 t,COUNT(*)
            FROM transcript_messages WHERE stream_id=? AND twitch_user_id!='1591621882' AND deleted_utc IS NULL
            GROUP BY t ORDER BY t DESC LIMIT 48""",(self.stream,))
        data={k:v for k,v in rows if k is not None}
        if not data:
            return note("The chart starts when this room receives messages.")
        first_bin=max(min(data),max(data)-47)
        n=max(1,max(data)-first_bin+1)
        peak=max(data.values())
        bars=""
        for i in range(n):
            count=data.get(i+first_bin,0)
            h=int(94*count/peak)
            w=552/n
            x=4+i*w
            tooltip=f"{datetime.fromtimestamp((i+first_bin)*300,timezone.utc):%H:%M} · {count} messages"
            bars+=f'<rect x="{x:.1f}" y="{100-h}" width="{min(w*.76,24):.1f}" height="{max(h,1)}"><title>{tooltip}</title></rect>'
        return f'''<div class="chart"><div class="split"><span>Messages per 5 min</span><span>Peak {peak:,}</span></div>
<svg aria-label="Peak of {peak} messages per five minutes" role="img" viewBox="0 0 560 105">
<path d="M0 4H560M0 52H560M0 100H560"/>{bars}</svg><div class="split"><span>{datetime.fromtimestamp(first_bin*300,timezone.utc):%H:%M} UTC</span>
<span>{datetime.fromtimestamp((first_bin+n)*300,timezone.utc):%H:%M} UTC</span></div></div>'''

    def platforms(self):
        body=""
        for platform,name in SCOPES.items():
            value,detail,_=state(self.db,platform)
            if platform!="twitch" and get(self.db,"enabled:"+platform)!="1":
                value="Disabled" if read_secret(platform) else "Set up"
            if platform!="twitch" and get(self.db,"enabled:"+platform)=="1" and state(self.db,"channels")[0]!="Running":
                value="Worker offline"
            good="connected" in value.lower() and "disconnected" not in value.lower()
            body+=f'<li><span class="signal {"on" if good else "idle"}">{e(name)}</span>{link("connections",value)}</li>'
        return '<ul class="rows">'+body+'</ul>'

    def page_overview(self):
        channel="#"+self.channel if self.channel else "No channel"
        model=route(self.db,self.current)
        modelname={"qwen":"Qwen4 35B","hermes":"Hermes 405B","auto":"Auto"}[model]
        status="Live" if self.live else "Stream offline" if self.runtime.startswith("offline-") else "Checking stream"
        summary="Current stream" if self.live else "Last captured session"
        streaminfo=rows_if(self.db,"transcript_sessions","SELECT first_observed_utc FROM transcript_sessions WHERE stream_id=?",(self.stream,))
        when=" · "+streaminfo[0][0][:10] if streaminfo else ""
        stage=f'''<section class="stage"><div class="sky"><div><h2>{e(channel)}</h2><div class="eyebrow">Twitch · {e(status)}</div><p>{e(self.current.title())} voice <span> / </span> {e(modelname)}</p>
{link("rooms","Edit this room",scope="twitch:"+self.channel)}</div>{landscape()}</div>
<div class="score"><div class="eyebrow">{e(summary+when)}</div>{self.overview_stats()}</div></section>'''
        operations=self.jobs()
        sent=state(self.db,"engagement:twitch:"+self.channel)
        mode=room_settings(self.db,"twitch:"+self.channel,self.current)
        level=mode["mode"].title() if feature_enabled(self.db,"interjections") and get(self.db,"runtime:ambient")=="1" and mode["enabled"] else "Off"
        limits=f'{mode["hourly"]} per hour · {mode["cooldown"]}s cooldown'
        interjections=f'<div class="split"><b>{e(level)}</b>{link("triggers","Manage rules",scope="twitch:"+self.channel)}</div>'+note(limits)
        if sent[2]:
            interjections+=note(f"{sent[0]} · {stamp(sent[2])} UTC · {sent[1]}")
        return (stage+'<div class="columns"><div>'+panel("Chat activity",self.chart()+link("archive","Explore the transcript",scope="twitch:"+self.channel))
            +panel("Twitch channel",self.move()+self.restrictions())+operations+'</div><div>'
            +panel("Connections",self.platforms())+panel("Bot controls",self.power_controls())+panel("Interjections",interjections)+'</div></div>')

    def restrictions(self):
        db=self.db
        notice=state(db,"notice:"+self.channel)
        info=get(db,"runtime:restrictions")
        text=note(info) if info else note("Twitch must confirm a move before RoboRath leaves this room.")
        if notice[2]:
            text+=note("Last Twitch notice · "+notice[0]+" · "+stamp(notice[2])+" UTC")
        return text

    def room_picker(self):
        if not self.rooms:
            return note("Add a room to begin.")
        links=[]
        for key,label in self.rooms.items():
            url=e(urlencode(dict(tab=self.tab,scope=key)))
            selected=' aria-current="true"' if key==self.scope else ""
            links.append(f'<a href="/?{url}"{selected}>{e(label)}</a>')
        return '<div class="choices">'+"".join(links)+'</div>'

    def page_rooms(self):
        db=self.db
        add=self.form("room_add",select("Platform","platform",{"twitch":"Twitch","discord":"Discord channel or thread","dm":"Discord DM","whatsapp":"WhatsApp personal"},"twitch")+
            field("Login or ID","room_id",extra='placeholder="Twitch login or Discord ID" maxlength="25"')+
            field("Label (optional)","label",extra='maxlength="100"')+btn("Add room",True),"room-add")
        content=panel("Add a room",add+note("Discord DMs use the user ID. For WhatsApp, leave the ID blank. Adding a Twitch room saves its settings until you move there."))
        if not self.scope:
            return content
        scope=self.scope
        twitch=scope.startswith("twitch:")
        voice=configured_voice(db,scope)
        current=effective_voice(db,scope)
        config=room_settings(db,scope,current)
        active_room=twitch and scope[7:]==self.channel
        selectors=("auto",*self.voices) if twitch else self.voices
        header=self.room_picker()
        if twitch:
            if active_room:
                header+=note("Joined on Twitch. Current voice · "+current.title())
            else:
                header+=self.form("move",btn("Move here"),target=scope[7:])
        if not twitch and get(db,"enabled:"+scope.split(":")[0])!="1":
            header+='<p>Enable the platform in '+link("connections","Connections")+' to receive messages.</p>'
        if twitch and get(db,"twitch_access")=="owner":
            header+='<p>Viewer replies are off in '+link("access","Access")+'.</p>'
        editor=field("Room label","label",config["label"],extra='maxlength="100" required')+select("Voice","voice",selectors,voice)
        editor+=check("Enable viewer chat" if twitch else "Enable this room","enabled",config["enabled"])
        editor+='<div class="wide"><h3>When to join in</h3>'+note("Quiet waits for a sustained topic. Balanced also notices questions. Lively reacts to faster exchanges and emotes. Off leaves only your saved phrase rules.")+'</div>'
        levels={x:("Off · rules only" if x=="off" else x.title()) for x in MODES}
        editor+=select("Activity","mode",levels,config["mode"])
        for key,(low,high) in ROOM_LIMITS.items():
            editor+=field(LABELS[key],key,config[key],"number",f'min="{low}" max="{high}" required')
        editor+='<p class="wide">Zero per hour stops all interjections, including phrase rules. Zero history days disables older topic cues. Use one speaker in a direct chat.</p>'
        if scope.startswith("discord:") and not scope.startswith("discord:dm:"):
            editor+=check("Allow opt-in 18+ Alexis in an age-restricted channel","adult",config["adult"])
        editor+='<div class="actions wide">'+btn("Save room",True)+btn("Use voice defaults",name="preset",value="1")+'</div>'
        body=panel("Room settings",header+self.form("room",editor,"fields",scope=scope))
        last=state(db,"response:"+scope) if not twitch else state(db,"engagement:"+scope)
        if last[2]:
            body+=note("Last response · "+last[0]+" · "+last[1]+" · "+stamp(last[2])+" UTC")
        if not active_room:
            body+='<details><summary>Remove this room</summary>'+note("This deletes rules and stored social messages for this room. Twitch chat stays on its normal retention schedule.")+self.form("room_delete",btn("Remove room",data_confirm="Remove this room and its rules?"),scope=scope)+'</details>'
        return body+content+self.jobs()

    def page_profiles(self):
        db=self.db
        selected=first(self.q,"profile",self.current)
        if selected not in (*self.voices,"new"):
            selected=RATH
        new=selected=="new"
        builtin=selected in BUILTINS
        nav='<div class="choices">'
        for name in (*self.voices,"new"):
            label="+ New profile" if name=="new" else name.title()
            nav+=f'<a href="/?tab=profiles&amp;profile={e(name)}"'+(' aria-current="true"' if selected==name else "")+f'>{e(label)}</a>'
        nav+="</div>"
        fields=(field("Profile name","name",extra='required maxlength="30" pattern="[a-z][a-z0-9_\\-]{2,29}" placeholder="nightshift"')+hidden("new","1")) if new else hidden("name",selected)
        if selected in PINNED:
            fields+=hidden("route","qwen")+f'<p>Model locked to <code>{e(QWEN)}</code></p>'
        else:
            fields+=select("Model for this voice","route",ROUTES,route(db,selected))
        fields+=area("Additional voice notes" if builtin else "Personality and examples","value",voice_notes(db,selected),4000,7)
        fields+=btn("Create profile" if new else "Save voice",True)
        description=DESCRIPTIONS.get(selected,"Write the character’s name, attitude, vocabulary and a sample reply. Select it in Rooms after saving.")
        body=note(description)+self.form("style",fields,"stack",profile=selected)
        if selected=="alexis":
            body+=note("18+ requires a restricted Discord app, an age-restricted server channel, room approval and the speaker’s !rr adult on. Public and unsolicited replies stay non-graphic.")
        if not new:
            if builtin:
                from prompts import CONVERSATION
                body+='<details><summary>Built-in instructions</summary><pre>'+e(PROFILES.get(selected,CONVERSATION))+'</pre></details>'
            body+=self.form("reset_voice" if builtin else "delete_voice",
                            btn("Reset voice" if builtin else "Delete profile",data_confirm="Reset or remove this voice?"),name=selected,profile=selected)
        return nav+panel("New profile" if new else selected.title(),body)+note("Voice notes affect speaking style. All profiles share the same permission and spending controls.")

    def page_triggers(self):
        if not self.scope:
            return panel("Pick a room",link("rooms","Add a room first"))
        scope=self.scope
        body=self.room_picker()
        room=room_settings(self.db,scope,effective_voice(self.db,scope))
        body+=note(f'Room limits · {room["hourly"]} per hour, at least {room["cooldown"]} seconds apart.')
        def editor(ident=0,phrase="",kind="word",response="",cooldown=600,enabled=1):
            fields=field("Phrase","phrase",phrase,extra='maxlength="80" required placeholder="wheel it up"')
            fields+=select("When it matches","kind",TRIGGER_TYPES,kind)
            fields+=area("Reply text or generation instructions","response",response,500,3)
            fields+=field("Rule cooldown (seconds)","cooldown",cooldown,"number",'min="0" max="86400" required')
            fields+=check("Rule active","enabled",enabled)
            fields+=btn("Save changes" if ident else "Create rule",True)
            return self.form("trigger",fields,"fields",scope=scope,id=ident)
        rules=self.db.execute("SELECT id,phrase,kind,response,cooldown,enabled FROM rr_triggers WHERE scope=? ORDER BY id",(scope,)).fetchall()
        for row in rules:
            ident,phrase,kind,response,cooldown,enabled=row
            control=self.form("toggle_trigger",btn("Pause" if enabled else "Enable"),scope=scope,id=ident)
            control+=self.form("delete_trigger",btn("Delete",data_confirm="Delete this rule?"),scope=scope,id=ident)
            body+='<details><summary>'+e(phrase)+" · "+("Active" if enabled else "Paused")+'</summary>'+editor(*row)+'<div class="actions">'+control+'</div></details>'
        if not rules:
            body+=note("No rules in this room yet.")
        body+=self.form("preview",field("Test a line of chat","sample",extra='maxlength="500" required')+btn("Preview"),"row",scope=scope)
        body+=note("Preview checks one message against the saved rules and cooldowns. It uses no tokens and sends nothing.")
        description=note("Whole phrase, contains and exact matches send your text. Generate in character gives the model an instruction for that phrase. Commands and sensitive messages are skipped.")
        return panel("Saved rules",body)+panel("New rule",description+editor())

    def limits(self,keys):
        fields=""
        for key in keys:
            low,high,default=LIMITS[key]
            val=get(self.db,key,get(self.db,"runtime:"+key,default))
            fields+=field(LABELS[key],key,val,"number",f'min="{low}" max="{high}" required')
        return self.form("limits",fields+btn("Save limits",True),"fields")

    def page_access(self):
        db=self.db
        mode=get(db,"twitch_access")
        control=self.form("access",select("Who can use Twitch","value",{"":"Use existing channel policy","owner":"Owner only","public":"Viewers and owner"},mode)+btn("Save access",True),"row")
        control+=self.toggle("gate",self.gate,"Reopen viewer access","Close viewer access")
        control+=note("Closing viewer access keeps joeyleq available. Power off silences every platform, including the owner.")
        control+=note("Viewer gate "+("open" if self.gate else "closed")+" · Active default "+get(db,"runtime:default","5")+" invokes. Owner unlimited.")
        controls=select("Action","kind",{"grant":"Add invokes","set":"Set total","subtract":"Take away","unlimited":"Unlimited this stream","revoke":"Block viewer"},"grant")
        controls+=field("Viewer logins","target",extra='required maxlength="350" placeholder="alice, sam or everyone"')+field("Amount","amount","5","number",'min="0" max="10000"')+btn("Apply to Twitch",True)
        policy=self.form("grant",controls,"fields")+note("Enter up to 12 usernames or everyone. Extra invokes expire with the stream. Individual blocks persist until changed.")
        rows=rows_if(db,"rr_identity_names","""SELECT CASE WHEN r.user_id='*' THEN 'Everyone' ELSE COALESCE(n.login,r.user_id) END,
            CASE WHEN r.allowed=0 THEN 'Blocked' WHEN l.limit_count=-1 OR (l.limit_count IS NULL AND r.limit_count<0)
            THEN 'Unlimited' ELSE COALESCE(l.limit_count,'Default') END,COALESCE(u.total,0) FROM rr_invoke_rules r
            LEFT JOIN rr_identity_names n ON n.user_id=r.user_id
            LEFT JOIN rr_invoke_limits l ON l.user_id=r.user_id AND l.stream_id=?
            LEFT JOIN (SELECT user_id,SUM(used) total FROM rr_invoke_usage WHERE stream_id=? GROUP BY user_id) u
            ON u.user_id=r.user_id ORDER BY 1 LIMIT 100""",(self.runtime,self.runtime))
        return (panel("Twitch access",control)+panel("Viewer allowances",policy+table(("Viewer","Cap or rule","Used"),rows,"No individual or group overrides."))
                +self.jobs()+panel("Quotas and timing",self.limits(("viewer_limit","track_limit","user_wait","room_wait","promotion_interval"))
                   +note("The viewer limit also applies to Discord per room per UTC day. Track ID is separate. Follow reminders run in public mode on the home stream.")))

    def page_connections(self):
        db=self.db
        twitch=self.move()+self.restrictions()
        twitch+=self.toggle("setting",get(db,"threaded",get(db,"runtime:threaded","0"))=="1",
                             "Use threaded replies","Use plain replies",key="threaded")
        twitch+=note("Moves use the existing Twitch session. A channel can limit who can speak. Moving doesn’t follow a streamer or follow a raid.")
        output=panel("Twitch",twitch)+self.jobs()
        for platform in ("discord","whatsapp"):
            discord=platform=="discord"
            friendly=SCOPES[platform]
            connected=bool(read_secret(platform))
            enabled=get(db,"enabled:"+platform)=="1"
            status,detail,_=state(db,platform)
            top=note(status+(" · "+detail if detail else "")) if enabled else note("Key saved · connection off" if connected else "Waiting for setup")
            if discord:
                top+='''<p>Create a bot in the <a href="https://discord.com/developers/applications" target="_blank" rel="noreferrer">Discord Developer Portal</a>. Save the application ID and bot token, then install the app. For normal server chat enable Message Content Intent in both places.</p>'''
            else:
                top+=note("In WhatsApp open Settings → Agents → Add an agent. Open the agent chat, choose Chat info → API key, then save it here. This connection reaches only your private agent chat. Availability depends on your account.")
            fields=field("Bot token" if discord else "Agent API key","token","","password",
                         'autocomplete="new-password" placeholder="'+("Saved · leave blank to keep" if connected else "Paste the key once")+'"')
            if discord:
                app=get(db,"discord_app")
                fields+=field("Application ID","app_id",app,extra='inputmode="numeric" maxlength="20"')
                fields+=check("Message Content Intent","discord_content",get(db,"discord_content")=="1")
                fields+=check("Handle /rr commands","discord_slash",get(db,"discord_slash","1")=="1")
                fields+=check("I marked this app as age-restricted in Discord","discord_restricted",get(db,"discord_restricted")=="1")
            fields+=select("Direct messages","direct",{"all":"Reply to each message","invoked":"Only direct requests and interjections"},get(db,"direct_mode:"+platform,"all"))
            fields+=check("Enable "+friendly,"enabled",enabled)
            fields+=btn("Save "+friendly,True)
            top+=self.form("connection",fields,"fields",platform=platform)
            if connected:
                if discord:
                    if app:
                        url="https://discord.com/oauth2/authorize?"+urlencode({"client_id":app,"scope":"bot applications.commands","permissions":"274877975552","integration_type":"0"})
                        user_url="https://discord.com/oauth2/authorize?"+urlencode({"client_id":app,"scope":"applications.commands","integration_type":"1"})
                        top+=f'<div class="actions"><a href="{e(url)}" target="_blank" rel="noreferrer">Invite to a server</a><a href="{e(user_url)}" target="_blank" rel="noreferrer">Install for myself</a></div>'
                    top+=note("A server invite needs installation permission. Personal installs can use /rr where allowed. They cannot read the room. To register /rr for both, first enable both install types in Discord.")
                    top+='<div class="actions">'+self.form("discover",btn("Find rooms"))+self.form("register",btn("Register /rr",data_confirm="Update the global /rr command on this Discord app?"))+'</div>'
                    rooms=dict(db.execute("SELECT substr(scope,9),label FROM rr_discovered ORDER BY label"))
                    if rooms:
                        top+=self.form("room_add",select("Server / room","room_id",rooms,"")+btn("Add room"),"row",platform="discord")
                top+='<p>Choose the conversations RoboRath can join in '+link("rooms","Rooms",scope="whatsapp:personal" if not discord else "")+'.</p>'
                top+='<details><summary>Disconnect '+friendly+'</summary>'+self.form("disconnect",check("Remove this key and saved conversation context","confirm",False)+btn("Disconnect"),platform=platform)+'</details>'
            output+=panel(friendly,top)
        controls=""
        for p,title in (("LUCE","LuceRouter"),("NEBIUS","Nebius"),("MERGE","Merge"),("NVIDIA","NVIDIA"),("FREEMODEL","FreeModel"),("SERPAPI","SerpApi")):
            available=bool(read_secret(p.lower())) or get(db,"runtime:has:"+p)=="1"
            enabled=get(db,"provider:"+p,get(db,"runtime:provider:"+p,"false"))=="true" if p!="SERPAPI" else feature_enabled(db,"trends")
            state_text=("Enabled" if enabled else "Off") if available else "No key"
            contents=field("New API key","token","","password",'placeholder="Leave blank to keep" autocomplete="new-password"')
            if p!="SERPAPI":
                contents+=check("Provider enabled","enabled",enabled)
            controls+=f'<details><summary>{e(title)} · {e(state_text)}</summary>'+self.form("provider",
                       contents+btn("Save connection"),"row",provider=p)+'</details>'
        return output+panel("Model and search providers",note("Saved credentials stay hidden. Changes reach the workers within ten seconds. Qwen profiles use only LuceRouter.")+controls)

    def page_modules(self):
        body=""
        for key,name in BUILTIN_FEATURES.items():
            enabled=feature_enabled(self.db,key)
            verb="Disable" if enabled else "Enable"
            contents=btn(verb,aria_label=verb+" "+name,name="value",value=int(not enabled))
            body+='<li><span class="signal '+("on" if enabled else "idle")+'">'+e(name)+'</span>'+self.form("feature",contents,feature=key)+'</li>'
        return panel("Feature switches",'<ul class="rows">'+body+'</ul>')+panel("Add behavior",
            '<p>'+link("triggers","Add a phrase rule")+' for a fixed response or an in-character prompt. '+link("profiles","Create a voice")+' and assign it to any saved room. External services need a supported connector.</p>')

    def page_studio(self):
        db=self.db
        stream=self.runtime
        if not stream or stream.startswith("uncertain-"):
            return panel("Twitch session",note("Waiting for Twitch to confirm a stream or offline session."))
        labels=note(("#"+self.channel+" · "+stream)+(" · Offline session. One-time replies expire before the next stream." if not self.live else ""))
        once=self.form("once",field("Cue name","name",extra='required maxlength="40"')+field("Phrase","phrase",extra='required maxlength="80"')+
                       area("Your one-message reply","value","",350,2)+btn("Arm once",True),"fields",stream=stream)
        n=Notifications(db,OWNER)
        for name,expires in db.execute("SELECT name,expires_utc FROM rr_once_replies WHERE stream_id=? AND fired_message_id IS NULL AND expires_utc>?",(stream,datetime.now(timezone.utc).isoformat())):
            once+=self.form("cancel_once",note(name+" · until "+expires[:16]+" UTC")+btn("Disarm"),"row",name=name,stream=stream)
        out=labels+panel("One-time reply",note("Only a message from joeyleq can fire this cue. It lasts one hour in this Twitch session.")+once)
        welcome=db.execute("SELECT response,enabled FROM rr_welcome_config WHERE owner_id=?",(OWNER,)).fetchone() or ("",0)
        messages=self.form("welcome",field("Welcome text","value",welcome[0],extra='maxlength="180"')+check("First chat welcome","enabled",welcome[1])+btn("Save welcome"),"row",stream=stream)
        messages+=self.form("remind",field("Remind me in","delay","20m",extra='required')+field("Message","value",extra='required maxlength="180"')+btn("Set reminder"),"row",stream=stream)
        for ident,uid,text,due in n.list_reminders(OWNER,owner=True):
            messages+=self.form("cancel_reminder",note(text+" · "+due[:16]+" UTC")+btn("Cancel reminder"),"row",stream=stream)
        out+=panel("Welcomes and reminders",note("Reminders run only on a live home stream in public mode. Configure the interval and viewer access in Access.")+messages)
        if self.channel==get(db,"runtime:home","rath_bone"):
            game=Mario(db)
            status,rnd,count=game.status(stream)
            buttons='<div class="actions">'
            for task,label in (("start","Start"),("stop","Stop"),("next","Next round")):
                buttons+=self.form("game",btn(label),task=task,stream=stream)
            body=note(f"Mode {status} · Round {rnd} · {count} players")+buttons+'</div>'
            body+=self.form("game",field("Roster, separated by commas","value",", ".join(game.players(stream)))+btn("Save players"),"row",task="roster",stream=stream)
            if count:
                body+=self.form("game",select("Winner","value",game.players(stream),"")+btn("Confirm winner"),"row",task="winner",stream=stream)
                body+=table(("Player","Wins"),game.scores(stream),"No confirmed wins for this stream.")
            body+='<details><summary>Reset round and scores</summary>'+self.form("game",check("Clear scores and roster for this stream","confirm",False)+btn("Reset"),task="reset",stream=stream)+'</details>'
            out+=panel("Mario Kart",body)
            theme=StreamTheme(db)
            out+=panel("Editorial theme",note(theme.status())+self.form("theme_stop",btn("End theme")))
        notes=self.form("note",field("Topic","topic",extra='maxlength="30" required')+area("Background or style note","value","",350,2)
                        +btn("Save note",True),"stack",stream=stream)
        prefix="" if self.channel==get(db,"runtime:home") and self.current==RATH else self.channel+":"
        for key,text in rows_if(db,"rr_owner_notes","SELECT topic,note FROM rr_owner_notes ORDER BY topic"):
            if key.startswith(prefix) and ":" not in key[len(prefix):]:
                notes+=self.form("note",note(key[len(prefix):]+" · "+text)+btn("Delete"),"row",stream=stream,topic=key[len(prefix):],remove="1")
        return out+panel("Owner notes",note("Saved for 30 days. Use channel context only. Notes are unverified and can influence public replies.")+notes)

    def page_archive(self):
        data=dict(self.q)
        if not first(data,"scope"):
            data["scope"]=["twitch:"+self.channel]
        return render_archive(self.db,self.csrf,data)

    def page_markets(self):
        db=self.db
        def pct(n):
            return f"{n:+.2f}%" if n is not None else "—"
        symbols={r[0]:r[1:] for r in db.execute("SELECT symbol,price,stamp,daily,weekly,monthly,checked FROM rr_market_cache")}
        quotes=[]
        for sym,name,_unit in INSTRUMENTS:
            if sym not in symbols:
                quotes.append((name,"—","—","—","—","Unavailable"))
                continue
            price,at,d,w,m,_=symbols[sym]
            quotes.append((name,f"{price:,.4f}" if sym=="ILS=X" else f"{price:,.2f}",pct(d),pct(w),pct(m),stamp(at)))
        quote_table=table(("Index or pair","Last","1 day","5 days","20 days","As of UTC"),quotes)
        intro=note("Delayed Yahoo Finance quotes against prior trading sessions. A rising USD/ILS means a weaker shekel. Sessions and closing times differ.")
        buttons=self.form("refresh_market",btn("Refresh quotes",True))+self.toggle("setting",get(db,"market_context","1")=="1","Add context to Rath","Stop adding context to Rath",key="market_context")
        out=panel("Tel Aviv and benchmarks",intro+quote_table+'<div class="actions">'+buttons+'</div>'+note("Rath can add a dated observation to regional answers. Prices alone cannot establish motive or forecast war."))
        day=get(db,"study_date")
        study=self.form("study",field("Event date","day",day,"date",'min="2000-01-01" required max="'+datetime.now(timezone.utc).date().isoformat()+'"')+
                  select("Source","source",{"public":"Yahoo Finance · last two years","private":"My TASE files"},"private" if get(db,"study_source")=="Private TASE files" else "public")+btn("Compare sessions",True),"row")
        if day:
            study+=note(day+" · "+get(db,"study_source"))
            rows=db.execute("SELECT label,session,before5,day_change,after5 FROM rr_market_study WHERE event_day=?",(day,)).fetchall()
            study+=table(("Market","First session","Prior 5","Session","Next 5"),[(name,d,pct(b),pct(c),pct(a)) for name,d,b,c,a in rows],"No data for this date.")
            byname={r[0]:r[3] for r in rows}
            if byname.get("TA-35") is not None and byname.get("S&P 500") is not None:
                study+=note(f'TA-35 minus S&P 500 on the first session · {byname["TA-35"]-byname["S&P 500"]:+.2f} percentage points. The sessions may fall on different dates.')
        out+=panel("Compare an event",note("Choose an election, announcement or other date. The table compares five sessions before and after each market’s first session on or after that date. A dash means insufficient data.")+study)
        links=" · ".join(f'<a href="https://market.tase.co.il/en/market_data/index/{ident}/historical_data" rel="noreferrer" target="_blank">{label}</a>' for ident,label in ((142,"TA-35"),(143,"TA-90"),(164,"TA Banks-5")))
        files='<p>Download a private historical export from '+links+'. Select the matching index below. These files stay out of chat.</p>'
        files+=self.form("import",select("Index","symbol",tase_import.LABELS,"TA35.TA")+
            '<label>English CSV or TSV · up to 56 KiB<input type="file" data-series accept=".csv,.tsv,.txt"></label>'+
            area("Or paste the Date and Closing Index Price columns","series","",57344,4)+btn("Replace this series",True),"fields")
        for sym,label,count,start,end in tase_import.inventory(db):
            files+=self.form("clear_series",note(f"{label} · {count} closes · {start} to {end}")+btn("Remove",data_confirm="Delete this private series?"),"row",symbol=sym)
        return out+panel("Private TASE data",files)

    def page_usage(self):
        db=self.db
        out=panel("Model budgets",self.limits(("stream_cents","daily_cents","monthly_luce_cents"))+
                  note("One session is a Twitch stream or a social room’s UTC day. Estimates use conservative provider rates. Check the provider for actual billing."))
        path=Path(os.getenv("ROBORATH_ROUTER_LEDGER","/var/lib/roborath/spend.sqlite3"))
        summary=recent=[]
        try:
            with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True,timeout=2)) as ledger:
                day=datetime.now(timezone.utc).date().isoformat()
                summary=ledger.execute("""SELECT provider,model,count(*),sum(input_tokens),sum(output_tokens),
                    avg(latency_ms),SUM(CASE WHEN status='complete' THEN actual_usd
                    WHEN status='reserved' THEN reserved_usd ELSE 0 END) FROM spend
                    WHERE created_utc>=? GROUP BY provider,model ORDER BY count(*) DESC""",(day,)).fetchall()
                recent=ledger.execute("SELECT created_utc,provider,model,outcome,latency_ms,trace_id FROM spend ORDER BY created_utc DESC LIMIT 20").fetchall()
        except (sqlite3.Error,OSError):
            out+=note("Spend ledger unavailable.")
        out+=panel("Today’s model usage",table(("Provider","Model","Calls","Input","Output","Avg time","Estimated"),
            [(p,m or "—",n,inp or 0,output or 0,f"{(ms or 0)/1000:.1f}s","$"+f"{(cost or 0):.4f}") for p,m,n,inp,output,ms,cost in summary]))
        out+=panel("Recent requests",table(("UTC","Provider","Model","Outcome","Time","Trace"),
            [(t[:19].replace("T"," "),p,m or "—",o or "Pending",f"{ms/1000:.1f}s" if ms else "—",trace or "—") for t,p,m,o,ms,trace in recent]))
        ops=db.execute("SELECT at,action,target FROM rr_control_log ORDER BY id DESC LIMIT 24").fetchall()
        health=db.execute("SELECT name,state,detail,at FROM rr_health ORDER BY at DESC LIMIT 30").fetchall()
        out+=panel("Worker status",table(("Service or room","Status","Details","Last update UTC"),[(a,b,c,stamp(d)) for a,b,c,d in health]))
        social=db.execute("""SELECT scope,COUNT(CASE WHEN kind!='bot' THEN 1 END), COUNT(DISTINCT CASE WHEN kind!='bot' THEN sender END),
            COUNT(CASE WHEN result='answered' THEN 1 END),COUNT(CASE WHEN result='failed' THEN 1 END)
            FROM rr_external_messages WHERE at>=? GROUP BY scope""",(time.time()-86400,)).fetchall()
        out+=panel("Social rooms · last 24 hours",table(("Room","Messages","Speakers","Replies","Failed"),social))
        return out+panel("Operator changes",table(("UTC","Control","Target"),[(stamp(t),a,v or "—") for t,a,v in ops]))

def render(db,csrf,query=None):
    return Page(db,csrf,query or {}).shell()


def main():
    serve(os.getenv("GT_TWITCH_DB","/var/lib/roborath/chat.sqlite3"),os.getenv("ROBORATH_DASHBOARD_TOKEN",""),
          render,update,port=int(os.getenv("ROBORATH_DASHBOARD_PORT","8730")))


if __name__=="__main__":
    main()
