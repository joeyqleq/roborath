import unittest
import sqlite3
from datetime import datetime,timezone,timedelta
from email.utils import format_datetime
import httpx
import news


def feed(title='Gaza update',url='https://example.org/report',when=None):
    stamp=format_datetime(when or datetime.now(timezone.utc))
    return f'<rss><channel><item><title>{title}</title><description>Publisher summary.</description><link>{url}</link><pubDate>{stamp}</pubDate></item></channel></rss>'.encode()


class NewsTests(unittest.IsolatedAsyncioTestCase):
    def test_dates_and_unsafe_urls(self):
        now=datetime.now(timezone.utc)
        self.assertEqual(news.parse_feed(feed(when=now-timedelta(days=3)),'BBC'),[])
        self.assertEqual(news.parse_feed(feed(when=now+timedelta(hours=1)),'BBC'),[])
        self.assertEqual(news.parse_feed(feed(url='https://127.0.0.1/secret'),'BBC'),[])
        with self.assertRaises(ValueError):news.parse_feed(b'<!DOCTYPE x><rss/>','BBC')
        self.assertFalse(news.is_news_query('how would you improve communism for 2026'))
        self.assertTrue(news.is_news_query('latest Gaza news'))

    async def test_al_jazeera_first_and_bbc_fallback(self):
        news._cache.clear();calls=[]
        def handler(request):
            calls.append(str(request.url))
            if 'aljazeera.com' in request.url.host:
                return httpx.Response(200,content=feed('Israel cabinet update'))
            return httpx.Response(200,content=feed('Israel election update'))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
            rows=await news.fetch_news('latest Israel news',h)
            self.assertEqual(len(rows),1)
            self.assertEqual(rows[0]['source'],'Al Jazeera')
            self.assertEqual(len(calls),1)
            # A different topic that AJ does not cover falls back to BBC.
            rows=await news.fetch_news('latest Shapiro news',h)
            self.assertEqual(rows,[])
            self.assertEqual(len(calls),2)
        news._cache.clear()

    async def test_bbc_used_when_al_jazeera_has_no_match(self):
        news._cache.clear();calls=[]
        def handler(request):
            calls.append(request.url.host)
            title='Gaza update' if 'aljazeera.com' in request.url.host else 'Mars mission update'
            return httpx.Response(200,content=feed(title))
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as h:
            rows=await news.fetch_news('latest Mars mission news',h)
            self.assertEqual(rows[0]['source'],'BBC')
            self.assertEqual(calls,['www.aljazeera.com','feeds.bbci.co.uk'])
        news._cache.clear()

    def test_topical_current_event_questions_are_news(self):
        self.assertTrue(news.is_news_query('what happened with Eisenkot?'))
        self.assertTrue(news.is_news_query('Did Eisenkot win the vote?'))
        self.assertFalse(news.is_news_query('tell me a joke about Eisenkot'))

    def test_headline_archive_is_stream_scoped_and_dated(self):
        db=sqlite3.connect(':memory:')
        archive=news.NewsArchive(db)
        article={
            'source':'Al Jazeera','title':'Gaza ceasefire talks resume',
            'summary':'Negotiators met today.','url':'https://example.org/gaza',
            'published':datetime.now(timezone.utc).isoformat()}
        self.assertEqual(archive.store('stream-1',[article]),1)
        self.assertEqual(len(archive.search('stream-1','Gaza talks')),1)
        self.assertEqual(archive.search('stream-2','Gaza talks'),[])
        self.assertEqual(len(archive.search(None,'Gaza talks')),1)
        self.assertTrue(archive.has_snapshot('stream-1'))

    def test_news_reply_fits_one_message_without_ellipsis(self):
        article={'source':'Al Jazeera','published':datetime.now(timezone.utc).isoformat(),
                 'title':'Gaza talks resume','captured':datetime.now(timezone.utc).isoformat()}
        reply=news.format_news_reply(article,'Talks resumed today.','https://is.gd/abc')
        self.assertLessEqual(len(reply.encode('utf-8')),365)
        self.assertNotIn('...',reply)
        self.assertTrue(reply.startswith('AJ '))
        wire='@saeedmsr '+'هلا والله بشيخنا. طال عمرك يا غالي! '+news.format_news_reply(
            article,'Talks resumed today.','https://is.gd/abc',budget=340)
        self.assertLessEqual(len(wire.encode('utf-8')),420)

    async def test_failure_returns_no_invented_news(self):
        news._cache.clear()
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda r:httpx.Response(503))) as h:
            self.assertEqual(await news.fetch_news('latest Gaza news',h),[])
        news._cache.clear()
