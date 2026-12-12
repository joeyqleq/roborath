"""On-demand, bounded publisher RSS retrieval; reports are attributed, not verdicts."""
import asyncio
from datetime import datetime,timezone,timedelta
from email.utils import parsedate_to_datetime
import html
import re
import sqlite3
import time
from xml.etree import ElementTree as ET

from web_lookup import (_safe_search_result, MUTABLE_ENTITY, MUTABLE_QUESTION,
                        NONFACTUAL_STYLE)

FEEDS=(('Al Jazeera','https://www.aljazeera.com/xml/rss/all.xml'),
       ('BBC','https://feeds.bbci.co.uk/news/world/rss.xml'))
_cache={}
_lock=asyncio.Lock()


def is_news_query(query):
    if re.search(r'\b(?:news|breaking|headlines|world events|latest news|latest headlines|what happened|what is happening|what\'s happening)\b',query,re.I):
        return True
    # Current office-holder and conflict questions commonly omit the word news.
    return bool(MUTABLE_ENTITY.search(query) and MUTABLE_QUESTION.search(query)
                and not NONFACTUAL_STYLE.search(query))


def parse_feed(body,source,now=None):
    if len(body)>512_000 or b'<!DOCTYPE' in body.upper() or b'<!ENTITY' in body.upper():
        raise ValueError('invalid feed size or declarations')
    now=now or datetime.now(timezone.utc)
    root=ET.fromstring(body)
    rows=[]
    def plain(value):return re.sub(r'\s+',' ',re.sub('<[^>]+>',' ',html.unescape(value or ''))).strip()
    for item in root.findall('.//item')[:100]:
        try:
            published=parsedate_to_datetime(item.findtext('pubDate') or '')
            if published.tzinfo is None:continue
            published=published.astimezone(timezone.utc)
            if not now-timedelta(hours=48)<=published<=now+timedelta(minutes=5):continue
            url=(item.findtext('link') or '').strip()
            title=plain(item.findtext('title'))[:220]
            if not title or not _safe_search_result(url):continue
            rows.append(dict(source=source,title=title,summary=plain(item.findtext('description'))[:500],
                url=url,published=published.isoformat()))
        except (ValueError,TypeError,OverflowError):continue
    return rows


def format_news_reply(article,body,link,budget=365,*,archived=False):
    """Build one dated reply, preserving the source link and avoiding ellipses."""
    source='AJ' if article['source']=='Al Jazeera' else article['source']
    published=datetime.fromisoformat(article['published']).astimezone(timezone.utc)
    captured=datetime.fromisoformat(article['captured']).astimezone(timezone.utc) if archived else published
    label=(f"{source} {published:%Y-%m-%d}" if not archived else
           f"{source} {published:%Y-%m-%d} (stream start {captured:%Y-%m-%d})")
    prefix=label+': '
    suffix=(' '+link.strip()) if link and link.strip() else ''
    available=budget-len((prefix+suffix).encode('utf-8'))
    if available<24:
        raise ValueError('source link leaves too little room for a summary')
    clean=re.sub(r'\s+',' ',str(body)).strip()
    if len(clean.encode('utf-8'))>available:
        sentences=re.split(r'(?<=[.!?])\s+',clean)
        complete=[]
        for sentence in sentences:
            candidate=' '.join(complete+[sentence])
            if len(candidate.encode('utf-8'))>available:break
            complete.append(sentence)
        if complete:
            clean=' '.join(complete)
        else:
            clean=article['title']
            words=[]
            for word in clean.split():
                candidate=' '.join(words+[word])
                if len(candidate.encode('utf-8'))>available:break
                words.append(word)
            clean=' '.join(words)
    if not clean:
        raise ValueError('news summary is empty')
    return prefix+clean+suffix


async def fetch_news(query,http,limit=1):
    async def feed(source,url):
        try:
            async with http.stream('GET',url,timeout=6,follow_redirects=False) as r:
                r.raise_for_status();body=bytearray()
                async for chunk in r.aiter_bytes():
                    body.extend(chunk)
                    if len(body)>512_000:raise ValueError('feed too large')
            return parse_feed(bytes(body),source)
        except Exception:return []
    ignored={'what','latest','news','today','breaking','about','tell','world','events','happening','with','right','now','the','give','update'}
    terms=set(re.findall(r'[a-z]{3,}',query.lower()))-ignored

    def relevant(rows):
        ranked=[]
        now=datetime.now(timezone.utc)
        for row in rows:
            if now-datetime.fromisoformat(row['published'])>timedelta(hours=48):continue
            words=set(re.findall(r'[a-z]{3,}',(row['title']+' '+row['summary']).lower()))
            score=len(terms&words)
            if terms and not score:continue
            ranked.append((score,row['published'],row))
        ranked.sort(key=lambda r:(r[0],r[1]),reverse=True)
        return [row[2] for row in ranked[:max(1,min(int(limit),10))]]

    async with _lock:
        if time.monotonic()>_cache.get('expires',0):
            _cache.clear()
            _cache.update(sources={},expires=time.monotonic()+300)
        sources=_cache['sources']
        for source,url in FEEDS:
            if source not in sources:
                sources[source]=await feed(source,url)
            chosen=relevant(sources[source])
            if chosen:
                return chosen
        return []


class NewsArchive:
    """Keep dated public RSS headlines for short-lived stream context."""

    def __init__(self, db: sqlite3.Connection, retention_days: int = 30):
        self.db=db
        self.retention_days=max(1,min(int(retention_days),30))
        self.db.execute("""CREATE TABLE IF NOT EXISTS public_headlines (
            stream_id TEXT NOT NULL, source TEXT NOT NULL, url TEXT NOT NULL,
            published_utc TEXT NOT NULL, captured_utc TEXT NOT NULL,
            title TEXT NOT NULL, summary TEXT NOT NULL,
            PRIMARY KEY(stream_id,source,url))""")
        self.db.execute("""CREATE TABLE IF NOT EXISTS public_headline_snapshots (
            stream_id TEXT PRIMARY KEY, captured_utc TEXT NOT NULL)""")
        self.db.execute("CREATE INDEX IF NOT EXISTS public_headlines_captured ON public_headlines(captured_utc)")
        self.prune()

    def prune(self):
        cutoff=(datetime.now(timezone.utc)-timedelta(days=self.retention_days)).isoformat()
        self.db.execute("DELETE FROM public_headlines WHERE captured_utc<?",(cutoff,))
        self.db.execute("DELETE FROM public_headline_snapshots WHERE captured_utc<?",(cutoff,))
        self.db.commit()

    def has_snapshot(self,stream_id):
        return bool(self.db.execute("SELECT 1 FROM public_headline_snapshots WHERE stream_id=?",
                                    (stream_id,)).fetchone())

    def store(self,stream_id,articles,captured_utc=None):
        if not stream_id:return 0
        captured_utc=captured_utc or datetime.now(timezone.utc).isoformat()
        count=0
        for row in articles:
            if not _safe_search_result(row.get('url','')):continue
            self.db.execute("""INSERT OR REPLACE INTO public_headlines
                (stream_id,source,url,published_utc,captured_utc,title,summary)
                VALUES(?,?,?,?,?,?,?)""",(stream_id,row['source'],row['url'],row['published'],
                    captured_utc,row['title'][:220],row.get('summary','')[:500]))
            count+=1
        self.db.execute("INSERT OR IGNORE INTO public_headline_snapshots VALUES (?,?)",
                        (stream_id,captured_utc))
        self.db.commit()
        return count

    def search(self,stream_id,query,limit=3):
        terms=set(re.findall(r'[a-z]{3,}',query.casefold()))-{
            'what','latest','news','today','breaking','about','tell','world','events',
            'happening','with','right','now','the','give','update','headlines','stream','start'}
        rows=self.db.execute("""SELECT source,title,summary,url,published_utc,captured_utc
            FROM public_headlines WHERE (? IS NULL OR stream_id=?) ORDER BY published_utc DESC""",
            (stream_id,stream_id)).fetchall()
        ranked=[]
        for source,title,summary,url,published,captured in rows:
            words=set(re.findall(r'[a-z]{3,}',(title+' '+summary).casefold()))
            score=len(terms&words)
            if terms and not score:continue
            ranked.append((score,published,{
                'source':source,'title':title,'summary':summary,'url':url,
                'published':published,'captured':captured}))
        ranked.sort(key=lambda item:(item[0],item[1]),reverse=True)
        return [item[2] for item in ranked[:max(1,min(int(limit),10))]]
