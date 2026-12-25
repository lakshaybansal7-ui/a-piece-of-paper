"""Local editorial discovery MVP. Python 3.10+, standard library only."""
import argparse, datetime as dt, html, json, os, re, secrets, sqlite3, time, urllib.request, urllib.parse, xml.etree.ElementTree as ET
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from html.parser import HTMLParser
ROOT=Path(__file__).resolve().parent
DB=ROOT/'newsroom.sqlite3'
SOURCES=json.loads((ROOT/'sources.json').read_text(encoding='utf-8'))
BY_NAME={s['name']:s for s in SOURCES}
ARTICLE_SOURCES=('Inc42','South China Morning Post','Moneycontrol','Decoding the Dragon','Business Standard','Entrackr','TechCrunch')
def now(): return dt.datetime.now(dt.timezone.utc)
def connect():
    c=sqlite3.connect(DB); c.row_factory=sqlite3.Row
    c.executescript('''CREATE TABLE IF NOT EXISTS stories(id INTEGER PRIMARY KEY,source TEXT NOT NULL,title TEXT NOT NULL,url TEXT NOT NULL,canonical TEXT UNIQUE NOT NULL,published TEXT NOT NULL,added TEXT NOT NULL,status TEXT NOT NULL DEFAULT 'new',demo INTEGER DEFAULT 0); CREATE TABLE IF NOT EXISTS runs(source TEXT PRIMARY KEY,attempted TEXT,success TEXT,message TEXT); CREATE TABLE IF NOT EXISTS evidence(story_id INTEGER,source_url TEXT,note TEXT,UNIQUE(story_id,source_url)); CREATE TABLE IF NOT EXISTS article_text(story_id INTEGER PRIMARY KEY,text TEXT NOT NULL,status TEXT NOT NULL,attempted TEXT NOT NULL);''');return c

def canonical(url):
    p=urllib.parse.urlsplit(url)
    if p.scheme not in ('http','https') or not p.netloc: raise ValueError('HTTP(S) URL required')
    q=urllib.parse.parse_qsl(p.query,keep_blank_values=True)
    q=sorted((k,v) for k,v in q if not k.lower().startswith('utm_') and k.lower() not in ('fbclid','gclid'))
    return urllib.parse.urlunsplit((p.scheme.lower(),p.netloc.lower(),p.path.rstrip('/') or '/',urllib.parse.urlencode(q),''))

def insert(c,source,title,url,published='',demo=0):
    if source not in BY_NAME: raise ValueError('unknown source')
    key=canonical(url); title=' '.join(title.split())[:500]
    if not title: return 0
    old=c.execute('SELECT * FROM stories WHERE canonical=?',(key,)).fetchone()
    if old:
        if old['demo'] and not demo or (old['demo']==demo and rank_source(source)<rank_source(old['source'])):
            c.execute('UPDATE stories SET source=?,title=?,url=?,published=?,demo=? WHERE id=?',(source,title,url,published,demo,old['id']))
        return 0
    c.execute('INSERT INTO stories(source,title,url,canonical,published,added,demo) VALUES(?,?,?,?,?,?,?)',(source,title,url,key,published,now().isoformat(),demo));return 1

def rank_source(name):
    s=BY_NAME[name];return(s['priority'],not s['anchor'])

def request(url,headers=None,allowed_host=None):
    host=(urllib.parse.urlsplit(url).hostname or '').removeprefix('www.')
    if allowed_host and host!=allowed_host and not host.endswith('.'+allowed_host):raise ValueError('Article URL is outside its source site')
    req=urllib.request.Request(url,headers={'User-Agent':'IndependentNewsroom/0.2 (local editorial research)',**(headers or {})})
    class SiteRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,request,fp,code,msg,headers,newurl):
            host=(urllib.parse.urlsplit(newurl).hostname or '').removeprefix('www.')
            if allowed_host and host!=allowed_host and not host.endswith('.'+allowed_host):raise ValueError('Article redirect left its source site')
            return super().redirect_request(request,fp,code,msg,headers,newurl)
    opener=urllib.request.build_opener(SiteRedirect())
    with opener.open(req,timeout=12) as r:
        data=r.read(4_000_001)
        if len(data)>4_000_000: raise ValueError('response exceeds limit')
        return data

def parse_feed(data):
    root=ET.fromstring(data)
    def local(x):return x.tag.rsplit('}',1)[-1]
    def val(el,keys):
        for key in keys:
            for ch in el:
                if local(ch)==key and ch.text:return ch.text.strip()
        return ''
    for item in root.iter():
        if local(item) not in ('item','entry'):continue
        title=val(item,['title']); link=val(item,['link']); date=val(item,['pubDate','published','updated','date'])
        if not link:
            link=next((x.get('href') for x in item if local(x)=='link' and x.get('rel','alternate')=='alternate' and x.get('href')),'')
        if title and link:yield title,link,date

def moneycontrol_items(data):
    class Links(HTMLParser):
        def __init__(self):super().__init__();self.items=[]
        def handle_starttag(self,tag,attrs):
            if tag!='a':return
            a=dict(attrs);url=a.get('href','');title=a.get('title','').strip()
            p=urllib.parse.urlsplit(url)
            if title and p.netloc in ('www.moneycontrol.com','moneycontrol.com') and re.search(r'/news/.+-\d+\.html$',p.path):self.items.append((title,url,''))
    p=Links();p.feed(data.decode('utf-8','replace'));return p.items

def extract_article(data,allow_restricted=False):
    class Page(HTMLParser):
        def __init__(self):super().__init__();self.scripts=[];self.script=None;self.zone='';self.divs=0;self.paragraph=None;self.parts=[];self.paragraphs=[]
        def handle_starttag(self,tag,attrs):
            a=dict(attrs)
            if tag=='script' and a.get('type')=='application/ld+json':self.script=[]
            if not self.zone and (tag=='article' or a.get('id')=='contentdata' or tag=='div' and 'wp-block-post-content' in a.get('class','').split()):self.zone=tag;self.divs=1
            elif self.zone=='div' and tag=='div':self.divs+=1
            if self.zone and tag=='p':self.paragraph=[]
        def handle_data(self,text):
            if self.script is not None:self.script.append(text)
            elif self.paragraph is not None:self.paragraph.append(text)
        def handle_endtag(self,tag):
            if tag=='script' and self.script is not None:self.scripts.append(''.join(self.script));self.script=None
            if tag=='p' and self.paragraph is not None:
                value=' '.join(''.join(self.paragraph).split())
                if value:self.paragraphs.append(value)
                self.paragraph=None
            if self.zone=='article' and tag=='article':self.zone=''
            elif self.zone=='div' and tag=='div':
                self.divs-=1
                if not self.divs:self.zone=''
    p=Page();p.feed(data.decode('utf-8','replace'));bodies=[];restricted=False
    def walk(value):
        nonlocal restricted
        if isinstance(value,dict):
            if str(value.get('isAccessibleForFree','')).lower()=='false':restricted=True
            if isinstance(value.get('articleBody'),str):bodies.append(value['articleBody'])
            for child in value.values():walk(child)
        elif isinstance(value,list):
            for child in value:walk(child)
    for script in p.scripts:
        try:walk(json.loads(script))
        except ValueError:continue
    if restricted and not allow_restricted:return 'restricted',''
    body=max(bodies,key=len,default='') or '\n\n'.join(p.paragraphs)
    body='\n\n'.join(' '.join(html.unescape(re.sub(r'<[^>]+>',' ',part)).split()) for part in body.split('\n\n'))
    return ('public',body) if len(body)>=300 else ('unavailable','')

def enrich(c,tier=2,limit=10):
    names=[name for name in ARTICLE_SOURCES if BY_NAME[name]['priority']<=tier]
    cutoff=(now()-dt.timedelta(days=1)).isoformat()
    marks=','.join('?' for _ in names)
    rows=c.execute(f'''SELECT s.id,s.source,s.url FROM stories s LEFT JOIN article_text t ON t.story_id=s.id
        WHERE s.demo=0 AND s.source IN ({marks}) AND (t.story_id IS NULL OR (t.status='error' AND t.attempted<?))
        ORDER BY s.id DESC LIMIT ?''',(*names,cutoff,limit)).fetchall()
    counts={}
    for row in rows:
        host=(urllib.parse.urlsplit(BY_NAME[row['source']]['url']).hostname or '').removeprefix('www.')
        try:status,body=extract_article(request(row['url'],allowed_host=host))
        except Exception as error:status,body='error',str(error)[:200]
        c.execute('INSERT OR REPLACE INTO article_text VALUES(?,?,?,?)',(row['id'],body,status,now().isoformat()));c.commit()
        counts[status]=counts.get(status,0)+1
    return counts

def manual_fetch(c,story_id):
    row=c.execute('SELECT source,url FROM stories WHERE id=? AND demo=0',(story_id,)).fetchone()
    if not row:raise ValueError('Story not found')
    source=BY_NAME[row['source']];host=(urllib.parse.urlsplit(source['url']).hostname or '').removeprefix('www.')
    article_host=(urllib.parse.urlsplit(row['url']).hostname or '').removeprefix('www.')
    if not host or article_host!=host and not article_host.endswith('.'+host):raise ValueError('Story URL is outside its source site')
    body=json.dumps({'url':row['url'],'mode':'standard'}).encode()
    request=urllib.request.Request('https://pressreleased.alwaysdata.net/api/proxy',data=body,headers={'Content-Type':'application/json','X-PR-Queue-Id':f'{int(time.time()):x}-{secrets.token_hex(4)}'},method='POST')
    with urllib.request.urlopen(request,timeout=30) as response:
        data=response.read(4_000_001)
    if len(data)>4_000_000:raise ValueError('Reader response exceeds limit')
    result=json.loads(data)
    if result.get('error'):raise ValueError(str(result.get('message') or result['error'])[:200])
    if result.get('url') and canonical(result['url'])!=canonical(row['url']):raise ValueError('Reader returned a different article')
    status,text=extract_article(result.get('html','').encode(),allow_restricted=True)
    if status!='public':raise ValueError('Reader returned no extractable article text')
    c.execute('INSERT OR REPLACE INTO article_text VALUES(?,?,?,?)',(story_id,text,'manual',now().isoformat()));c.commit()
    return len(text)

def x_items():
    token=os.getenv('X_BEARER_TOKEN'); query=os.getenv('X_QUERY')
    if not token or not query:raise ValueError('Set X_BEARER_TOKEN and X_QUERY for your curated innovation accounts')
    endpoint='https://api.x.com/2/tweets/search/recent?'+urllib.parse.urlencode({'query':query,'max_results':25,'tweet.fields':'created_at,author_id'})
    data=json.loads(request(endpoint,{'Authorization':'Bearer '+token}))
    if data.get('errors') and not data.get('data'):raise ValueError('X returned errors; check access and query')
    for t in data.get('data',[]):yield t['text'][:250],f"https://x.com/i/web/status/{t['id']}",t.get('created_at','')

def collect(c,tier=2,force=False):
    results=[]
    for s in SOURCES:
        if s['priority']>tier or s['method'] not in ('rss','x_api','html'):continue
        prior=c.execute('SELECT * FROM runs WHERE source=?',(s['name'],)).fetchone()
        if not force and prior and now()-dt.datetime.fromisoformat(prior['attempted'])<dt.timedelta(hours=s['interval_hours'] if prior['message'].startswith('OK') else 1):continue
        count=0;errors=[];succeeded=0
        if s['method']=='rss':loaders=[lambda feed=f:list(parse_feed(request(feed))) for f in s['feeds']]
        elif s['method']=='html':loaders=[lambda:moneycontrol_items(request(s['feeds'][0]))]
        else:loaders=[lambda:list(x_items())]
        for load in loaders:
            try:
                items=load(); succeeded+=1
                for title,url,date in items:
                    try:count+=insert(c,s['name'],title,url,date)
                    except ValueError:continue
            except Exception as e:errors.append(str(e)[:160])
        message=('OK' if not errors else 'PARTIAL' if succeeded else 'ERROR')+f': {count} new; '+('; '.join(errors) if errors else 'collected metadata')
        success=now().isoformat() if not errors else (prior['success'] if prior else None)
        c.execute('INSERT OR REPLACE INTO runs VALUES(?,?,?,?)',(s['name'],now().isoformat(),success,message));c.commit();print(s['name'],message);results.append((s['name'],message))
    counts=enrich(c,tier)
    if counts:results.append(('Article text',', '.join(f'{count} {status}' for status,count in counts.items())))
    return results

def story_rows(c,desk='',status='',demo=False):
    rows=[dict(r) for r in c.execute('SELECT * FROM stories ORDER BY id DESC') if (demo or not r['demo']) and (not status or r['status']==status) and (not desk or desk in BY_NAME[r['source']]['desk'])]
    return sorted(rows,key=lambda r:rank_source(r['source']))

def demo_seed(c):
    for src,title,slug in [('South China Morning Post','Illustrative: what drives Chinese battery supply chains?','battery'),('Asianometry','Illustrative: the forgotten economics of industrial steel','steel'),('Inc42','Illustrative: how a startup distributes its product','startup'),('TechCrunch','Illustrative: an emerging computing company','compute')]:insert(c,src,title,'https://example.com/demo/'+slug,demo=1)
    c.commit()

def esc(x):return html.escape(str(x or ''),quote=True)
CSS='''*{box-sizing:border-box}body{margin:0;background:#f5f1e8;color:#272520;font:16px Georgia,serif}main{max-width:1100px;margin:auto;padding:26px}header{border-block:2px solid;padding:14px 0;margin-bottom:20px;display:flex;justify-content:space-between;align-items:end}h1{font-size:46px;margin:0;letter-spacing:-2px}h2{margin-top:32px}small,.muted,nav,button,select,input{font:13px system-ui;color:#646057}a{color:inherit}nav a{margin-right:18px}article{border-top:1px solid #c9c2b2;padding:18px 0}h3{font-size:23px;margin:8px 0}form{display:inline-block;margin:5px 8px 0 0}button,select,input{background:#fffdf8;border:1px solid #b7ad99;padding:8px;color:#302d27}button{cursor:pointer}table{width:100%;border-collapse:collapse;font-size:14px}td,th{text-align:left;padding:8px;border-bottom:1px solid #d3cdbf}.tier{color:#873a2f;font:bold 13px system-ui}.stats{display:flex;gap:30px;flex-wrap:wrap;padding:14px 0;border-bottom:1px solid}.stats b{font-size:29px;display:block}.wide{width:min(450px,95vw)}'''
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        p=urllib.parse.urlsplit(self.path);q=urllib.parse.parse_qs(p.query);c=connect()
        demo=q.get('demo',['0'])[0]=='1'; desk=q.get('desk',[''])[0];status=q.get('status',[''])[0]
        rows=story_rows(c,desk,status,demo);out=[]
        out.append('<header><div><small>PRIVATE EDITORIAL DESK / MON · WED · FRI</small><h1>The Newsroom</h1></div><small>LOCAL MVP</small></header><nav><a href="/">Story queue</a><a href="/sources">Source registry</a><a href="/?demo=1">Show demo items</a></nav>')
        if p.path=='/sources':
            out.append('<h2>Source registry</h2><p>Manual candidates are not active integrations. P0 anchors are listed first.</p><table><tr><th>Source</th><th>Desk</th><th>Tier</th><th>Method</th><th>Collection status</th></tr>')
            runs={r['source']:r['message'] for r in c.execute('SELECT * FROM runs')}
            for s in SOURCES:out.append(f"<tr><td>{esc(s['name'])}</td><td>{esc(s['desk'])}</td><td>P{s['priority']}{' anchor' if s['anchor'] else ''}</td><td>{esc(s['method'])}</td><td>{esc(runs.get(s['name'],'Not run' if s['method'] in ('rss','x_api') else 'Needs manual access / configuration'))}</td></tr>")
            out.append('</table>')
        else:
            out.append(f'<div class="stats"><div><b>{len(SOURCES)}</b>Registry entries</div><div><b>{sum(s["priority"]==0 for s in SOURCES)}</b>P0 sources</div><div><b>{len(rows)}</b>Visible story leads</div></div><h2>Story queue</h2><p>Source priority first. Leads are not verified articles.</p>')
            opts=''.join(f'<option value="{esc(x)}" {"selected" if desk==x else ""}>{esc(x or "All desks")}</option>' for x in ['', 'China','Innovation','History','Startups','Business'])
            out.append(f'<form method="get"><select name="desk">{opts}</select><input type="hidden" name="demo" value="{int(demo)}"><button>Filter</button></form>')
            if not rows:out.append('<p>No leads yet. Run collection or add a source link manually.</p>')
            for r in rows:
                s=BY_NAME[r['source']];out.append(f'<article><small class="tier">P{s["priority"]}{" ANCHOR" if s["anchor"] else ""} · {esc(s["desk"])}{" · DEMO" if r["demo"] else ""}</small><h3><a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">{esc(r["title"])}</a></h3><small>{esc(r["source"])} · {esc(r["published"] or "Date not captured")} · {esc(r["status"])}</small><br>')
                for state in ['shortlisted','researching','dismissed','new']:
                    out.append(f'<form method="post" action="/status"><input type="hidden" name="id" value="{r["id"]}"><input type="hidden" name="status" value="{state}"><input type="hidden" name="demo" value="{int(demo)}"><button>{state.title()}</button></form>')
                out.append('</article>')
            out.append('<h2>Add a manual story lead</h2><form method="post" action="/add"><select name="source">'+''.join(f'<option>{esc(s["name"])}</option>' for s in SOURCES)+'</select><p><input class="wide" name="title" placeholder="Story title" required></p><p><input class="wide" name="url" type="url" placeholder="Original source link" required></p><button>Add lead</button></form>')
        content=('<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>The Newsroom</title><style>'+CSS+'</style><main>'+''.join(out)+'</main></html>').encode();c.close();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write(content)
    def do_POST(self):
        if self.headers.get('Origin') not in (None,'http://127.0.0.1:8765','http://localhost:8765'):self.send_error(403);return
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<16000:raise ValueError('invalid form')
            q={k:v[0] for k,v in urllib.parse.parse_qs(self.rfile.read(size).decode()).items()};c=connect()
            if self.path=='/status' and q['status'] in ('shortlisted','researching','dismissed','new'):c.execute('UPDATE stories SET status=? WHERE id=?',(q['status'],int(q['id'])))
            elif self.path=='/add':insert(c,q['source'],q['title'],q['url'])
            else:raise ValueError('invalid action')
            c.commit();c.close();self.send_response(303);self.send_header('Location','/?demo=1' if q.get('demo')=='1' else '/');self.end_headers()
        except (ValueError,KeyError) as e:self.send_error(400,str(e))

def main():
    p=argparse.ArgumentParser();sub=p.add_subparsers(dest='cmd',required=True)
    q=sub.add_parser('collect');q.add_argument('--tier',type=int,choices=[0,1,2],default=2);q.add_argument('--force',action='store_true')
    sub.add_parser('serve');sub.add_parser('demo');sub.add_parser('queue')
    q=sub.add_parser('add');q.add_argument('source');q.add_argument('title');q.add_argument('url')
    q=sub.add_parser('brief');q.add_argument('id',type=int)
    q=sub.add_parser('manual-fetch');q.add_argument('id',type=int)
    a=p.parse_args();c=connect()
    if a.cmd=='collect':collect(c,a.tier,a.force)
    elif a.cmd=='demo':demo_seed(c)
    elif a.cmd=='serve':print('http://127.0.0.1:8765');HTTPServer(('127.0.0.1',8765),Handler).serve_forever()
    elif a.cmd=='queue':
        for r in story_rows(c):print(r['id'],f'P{BY_NAME[r["source"]]["priority"]}',r['source'],r['title'])
    elif a.cmd=='add':insert(c,a.source,a.title,a.url);c.commit()
    elif a.cmd=='manual-fetch':print(f'Saved {manual_fetch(c,a.id)} characters for private review; verify completeness against the source.')
    elif a.cmd=='brief':
        r=c.execute('SELECT * FROM stories WHERE id=?',(a.id,)).fetchone()
        if not r:raise SystemExit('No story with that ID')
        print(f'# Research brief (unverified)\n\nLead: {r["title"]}\nSource: {r["source"]}\nURL: {r["url"]}\n\nResearch tasks:\n- Establish what happened, when, and why it matters.\n- Find primary evidence and independent corroboration.\n- Check dates, numbers, denominators, translations and competing explanations.\n- Record claim-level links and distinguish facts from inference.\n- Identify original editorial angle and unresolved questions.\n- Obtain human approval before publication.')
    c.close()
if __name__=='__main__':main()
