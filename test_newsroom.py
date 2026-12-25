import unittest, sqlite3, tempfile, threading, io, json
from pathlib import Path
from unittest.mock import patch
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import newsroom as n
class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.original=n.DB;n.DB=Path(self.temp.name)/'test.db';self.c=n.connect()
    def tearDown(self):self.c.close();n.DB=self.original;self.temp.cleanup()
    def test_priority_and_dedupe(self):
        n.insert(self.c,'TechCrunch','Lower','https://example.com/one?utm_source=a')
        n.insert(self.c,'Inc42','Higher','https://example.com/one#top')
        n.insert(self.c,'Moneycontrol','Other P0','https://example.com/two')
        n.insert(self.c,'TechCrunch','New','https://example.com/three')
        self.assertEqual([r['source'] for r in n.story_rows(self.c)],['Inc42','Moneycontrol','TechCrunch'])
    def test_rss_and_atom(self):
        self.assertEqual(list(n.parse_feed(b'<rss><channel><item><title>A</title><link>https://example.com</link><pubDate>today</pubDate></item></channel></rss>')),[('A','https://example.com','today')])
        self.assertEqual(list(n.parse_feed(b'<feed xmlns="http://www.w3.org/2005/Atom"><entry><title>B</title><link href="https://example.com/b"/><published>yesterday</published></entry></feed>')),[('B','https://example.com/b','yesterday')])
    def test_demo_isolation(self):
        n.demo_seed(self.c);self.assertEqual(len(n.story_rows(self.c)),0);self.assertEqual(len(n.story_rows(self.c,demo=True)),4)
    def test_status_filter(self):
        n.insert(self.c,'Inc42','Review me','https://example.com/review')
        n.insert(self.c,'Inc42','Keep new','https://example.com/new')
        self.c.execute("UPDATE stories SET status='shortlisted' WHERE title='Review me'")
        self.assertEqual([r['title'] for r in n.story_rows(self.c,status='shortlisted')],['Review me'])
        self.assertEqual([r['title'] for r in n.story_rows(self.c,status='new')],['Keep new'])
    def test_moneycontrol_public_headlines(self):
        page=b'<a href="https://www.moneycontrol.com/news/business/story-123.html" title="A public headline">Story</a><a href="https://other.example/news/story-1.html" title="Unrelated">Other</a><a href="https://www.moneycontrol.com/news/" title="Category">Category</a>'
        self.assertEqual(n.moneycontrol_items(page),[('A public headline','https://www.moneycontrol.com/news/business/story-123.html','')])
    def test_extract_public_and_restricted_text(self):
        body=b'A public paragraph. '*30
        page=b'<script type="application/ld+json">{"articleBody":"'+body+b'"}</script>'
        self.assertEqual(n.extract_article(page),('public',body.decode().strip()))
        self.assertEqual(n.extract_article(page.replace(b'"articleBody"',b'"isAccessibleForFree":false,"articleBody"'))[0],'restricted')
        self.assertEqual(n.extract_article(b'<article><p>'+body+b'</p></article>')[0],'public')
        self.assertEqual(n.extract_article(b'<div class="entry-content wp-block-post-content"><p>'+body+b'</p></div>')[0],'public')
    def test_enrich_saves_public_text(self):
        n.insert(self.c,'Inc42','Article','https://inc42.com/story')
        page=b'<script type="application/ld+json">{"articleBody":"'+b'Public text. '*40+b'"}</script>'
        with patch.object(n,'request',return_value=page):self.assertEqual(n.enrich(self.c,limit=1),{'public':1})
        self.assertEqual(self.c.execute('SELECT status FROM article_text').fetchone()[0],'public')
        with self.assertRaises(ValueError):n.request('https://evilinc42.com/story',allowed_host='inc42.com')
    def test_article_redirect_stays_on_source(self):
        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302 if self.path=='/start' else 200)
                if self.path=='/start':self.send_header('Location','/final')
                self.end_headers()
                if self.path!='/start':self.wfile.write(b'ok')
            def log_message(self,*args):pass
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler);worker=threading.Thread(target=server.serve_forever);worker.start()
        try:self.assertEqual(n.request(f'http://127.0.0.1:{server.server_port}/start',allowed_host='127.0.0.1'),b'ok')
        finally:server.shutdown();worker.join();server.server_close()
    def test_manual_fetch_stays_private(self):
        url='https://www.scmp.com/article/1';n.insert(self.c,'South China Morning Post','Example',url)
        story_id=self.c.execute('SELECT id FROM stories').fetchone()[0]
        body='Article text. '*40
        markup='<script type="application/ld+json">'+json.dumps({'isAccessibleForFree':False,'articleBody':body})+'</script>'
        response=io.BytesIO(json.dumps({'url':url,'html':markup}).encode())
        with patch.object(n.urllib.request,'urlopen',return_value=response):self.assertGreater(n.manual_fetch(self.c,story_id),300)
        self.assertEqual(self.c.execute('SELECT status FROM article_text').fetchone()[0],'manual')
    def test_anchor_count(self):self.assertEqual(sum(s['anchor'] for s in n.SOURCES),8)
    def test_collection_order(self):self.assertEqual(n.SOURCES,sorted(n.SOURCES,key=lambda s:(s['priority'],not s['anchor'],s['name'])))
if __name__=='__main__':unittest.main()
