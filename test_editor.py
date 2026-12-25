import tempfile, unittest, json, datetime as dt, threading, urllib.parse, urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path
from unittest.mock import ANY, patch
import editor as e
from build import build
class EditorTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.p=patch.object(e,'EDB',self.root/'editor.sqlite3');self.p.start();self.c=e.db()
    def tearDown(self):self.c.close();self.p.stop();self.tmp.cleanup()
    def test_pilot(self):
        a=e.editions(self.c)[0];self.assertEqual(len(a['articles']),4);self.assertTrue(all(len(x['sources'])>=2 for x in a['articles']))
    def test_sources_validation(self):
        self.assertEqual(len(e.sources_parse('One | https://example.com/x?utm_source=test\nTwo | https://example.com/x')),1)
        with self.assertRaises(ValueError):e.sources_parse('Bad | javascript:alert(1)')
    def test_approve_publish_and_archive(self):
        id=self.c.execute('INSERT INTO drafts(title,desk,deck,body,sources) VALUES(?,?,?,?,?)',('Test story','China','Test deck','A word '*130,'One | https://example.com/1\nTwo | https://example.org/2')).lastrowid;self.c.commit()
        with self.assertRaises(ValueError):e.publish(self.c,[id],'2026-12-10','Testing')
        e.approve(self.c,id)
        with patch.object(e,'export',lambda c:build(e.editions(c),self.root/'index.html')):
            self.assertEqual(e.publish(self.c,[id],'2026-12-10','Testing'),2)
            self.assertEqual(len(e.editions(self.c)),2);self.assertIn('Test story',(self.root/'index.html').read_text(encoding='utf-8'));self.assertIn('battery-swapping',(self.root/'index.html').read_text(encoding='utf-8'))
            with self.assertRaises(ValueError):e.publish(self.c,[id],'2026-12-10','Again')
    def test_approval_rejects_thin_evidence(self):
        id=self.c.execute('INSERT INTO drafts(title,desk,deck,body,sources) VALUES(?,?,?,?,?)',('Test','History','Deck','Tiny','One | https://example.org')).lastrowid;self.c.commit()
        with self.assertRaises(ValueError):e.approve(self.c,id)
    def test_failed_export_keeps_draft_publishable(self):
        id=self.c.execute('INSERT INTO drafts(title,desk,deck,body,sources,approved) VALUES(?,?,?,?,?,1)',('Test','History','Deck','A word '*130,'One | https://example.com/1\nTwo | https://example.org/2')).lastrowid;self.c.commit()
        with patch.object(e,'export',side_effect=OSError('disk full')):
            with self.assertRaises(OSError):e.publish(self.c,[id],dt.date.today().isoformat(),'Testing')
        self.assertEqual(len(e.editions(self.c)),1)
        self.assertEqual(self.c.execute('SELECT approved,used FROM drafts WHERE id=?',(id,)).fetchone()[:],(1,0))
    def test_private_preview_escapes_article(self):
        id=self.c.execute('INSERT INTO drafts(title,desk,deck,body,sources) VALUES(?,?,?,?,?)',('<script>','History','Deck','## Heading\n\nParagraph','One | https://example.org')).lastrowid;self.c.commit()
        with patch.object(e.n,'DB',self.root/'newsroom.sqlite3'):
            server=ThreadingHTTPServer(('127.0.0.1',0),e.Handler)
            worker=threading.Thread(target=server.serve_forever);worker.start()
            try:
                page=urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/preview?id={id}').read().decode('utf-8')
                self.assertIn('Private preview',page)
                self.assertIn('&lt;script&gt;',page)
                self.assertIn('<h3>Heading</h3>',page)
            finally:server.shutdown();worker.join();server.server_close()
    def test_collect_from_newsroom(self):
        with patch.object(e.n,'DB',self.root/'newsroom.sqlite3'), patch.object(e.n,'collect',return_value=[('Example','OK: 2 new')]) as collect:
            server=ThreadingHTTPServer(('127.0.0.1',0),e.Handler)
            worker=threading.Thread(target=server.serve_forever);worker.start()
            try:
                data=urllib.parse.urlencode({'csrf':e.TOKEN}).encode()
                page=urllib.request.urlopen(f'http://127.0.0.1:{server.server_port}/collect',data=data).read().decode('utf-8')
                self.assertIn('OK: 2 new',page)
                collect.assert_called_once_with(ANY,tier=0)
            finally:server.shutdown();worker.join();server.server_close()
    def test_safe_json_embedding(self):
        a=e.editions(self.c);a[0]['articles'][0]['title']='</script><script>alert(1)</script>';p=build(a,self.root/'index.html');self.assertNotIn('</script><script>alert(1)</script>',p.read_text(encoding='utf-8'))
if __name__=='__main__':unittest.main()
