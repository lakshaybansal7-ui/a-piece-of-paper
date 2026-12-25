"""Local editor and static website exporter. Keep the editor on localhost."""
import argparse, datetime as dt, html, json, re, secrets, sqlite3, urllib.parse, os
from pathlib import Path
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import newsroom as n
from build import build
ROOT=Path(__file__).resolve().parent
EDB=ROOT/'editor.sqlite3'
TOKEN=secrets.token_urlsafe(24)
DESKS=['China','Innovation','Startups','History','Business','Opportunities']
PORT=8766

def db():
    c=sqlite3.connect(EDB);c.row_factory=sqlite3.Row
    c.executescript('''CREATE TABLE IF NOT EXISTS editions(number INTEGER PRIMARY KEY,date TEXT NOT NULL,label TEXT NOT NULL,theme TEXT NOT NULL,articles TEXT NOT NULL);
    CREATE TABLE IF NOT EXISTS drafts(id INTEGER PRIMARY KEY,lead_id INTEGER,title TEXT NOT NULL,desk TEXT NOT NULL,deck TEXT NOT NULL,body TEXT NOT NULL,sources TEXT NOT NULL,approved INTEGER NOT NULL DEFAULT 0,used INTEGER NOT NULL DEFAULT 0);
    CREATE TABLE IF NOT EXISTS editorial_notes(draft_id INTEGER PRIMARY KEY,notes TEXT NOT NULL);''')
    if not c.execute('SELECT 1 FROM editions').fetchone():
        e=json.loads((ROOT/'edition.json').read_text(encoding='utf-8'))
        c.execute('INSERT INTO editions VALUES(?,?,?,?,?)',(e['number'],e['date'],e['label'],e['theme'],json.dumps(e['articles'],ensure_ascii=False)));c.commit()
    return c

def editions(c):
    return [dict(number=r['number'],date=r['date'],label=r['label'],theme=r['theme'],articles=json.loads(r['articles'])) for r in c.execute('SELECT * FROM editions ORDER BY number DESC')]

def export(c,output=None):return build(editions(c),output)

def sources_parse(s):
    result=[];seen=set()
    for line in s.splitlines():
        if not line.strip():continue
        name,sep,url=line.partition('|');url=url.strip();name=name.strip()
        if not sep or not name:raise ValueError('Use Source name | https://url, one per line.')
        canon=n.canonical(url)
        if canon not in seen:result.append({'name':name,'url':url});seen.add(canon)
    return result

def draft_fields(q):
    title=q.get('title','').strip();desk=q.get('desk','');deck=q.get('deck','').strip();body=q.get('body','').strip();sources=q.get('sources','').strip()
    if not title or desk not in DESKS:raise ValueError('Title and valid desk required')
    if sources:sources_parse(sources)
    return title,desk,deck,body,sources

def approve(c,id):
    r=c.execute('SELECT * FROM drafts WHERE id=? AND used=0',(id,)).fetchone()
    if not r:raise ValueError('Draft not found or already published')
    if len(sources_parse(r['sources']))<2 or not r['deck'].strip() or len(r['body'].split())<100:raise ValueError('Approval requires a deck, at least 100 words, and two distinct linked sources. Human verification is still required.')
    c.execute('UPDATE drafts SET approved=1 WHERE id=?',(id,));c.commit()

def publish(c,ids,date,theme):
    date=dt.date.fromisoformat(date).isoformat();theme=theme.strip()
    if not theme or not ids or len(set(ids))!=len(ids):raise ValueError('Select approved drafts in desired order and provide a theme')
    if date>dt.date.today().isoformat():raise ValueError('Future editions must be published on or after their date')
    if c.execute('SELECT 1 FROM editions WHERE date>?',(date,)).fetchone():raise ValueError('New edition date cannot predate latest edition')
    articles=[]
    for id in ids:
        r=c.execute('SELECT * FROM drafts WHERE id=? AND approved=1 AND used=0',(id,)).fetchone()
        if not r:raise ValueError('All drafts must be approved and unpublished')
        slug=re.sub(r'[^a-z0-9]+','-',r['title'].lower()).strip('-')[:80] or 'story'
        articles.append({'id':f'{slug}-{id}','desk':r['desk'],'title':r['title'],'deck':r['deck'],'body':[p.strip() for p in re.split(r'\n\s*\n',r['body']) if p.strip()],'sources':sources_parse(r['sources']),'art':{'China':'battery','History':'ship','Innovation':'robot'}.get(r['desk'],'capital')})
    number=c.execute('SELECT MAX(number) FROM editions').fetchone()[0]+1
    try:
        c.execute('INSERT INTO editions VALUES(?,?,?,?,?)',(number,date,'Edition',theme,json.dumps(articles,ensure_ascii=False)))
        c.executemany('UPDATE drafts SET used=1 WHERE id=?',[(i,) for i in ids])
        export(c)
        c.commit()
    except Exception:
        c.rollback()
        raise
    return number

def esc(x):return html.escape(str(x if x is not None else ''),quote=True)
def field(name,val='',kind='text',required=False):return f'<input name="{esc(name)}" type="{kind}" value="{esc(val)}" {"required" if required else ""}>'
def form(action,body):return f'<form action="{action}" method="post"><input type="hidden" name="csrf" value="{TOKEN}">{body}</form>'
def btn(t):return f'<button>{esc(t)}</button>'
def opts(values,current=''):return ''.join(f'<option {"selected" if v==current else ""}>{esc(v)}</option>' for v in values)
CSS='''*{box-sizing:border-box}body{background:#f6f3e9;color:#232b24;font:15px system-ui;margin:0}main{max-width:1100px;margin:auto;padding:28px}h1,h2,h3{font-family:Georgia,serif}h1{font-size:46px;margin:0}h2{font-size:28px;margin-top:26px}header{border-block:3px double;padding:18px 0}nav{display:flex;flex-wrap:wrap;gap:18px;padding:15px 0;border-bottom:1px solid #b8b5a6}a{color:inherit}small{color:#777567}article{border-bottom:1px solid #ccc5b0;padding:15px 0}input,select,textarea,button{font:inherit;padding:9px;border:1px solid #aaa795;background:#fffdf5;color:inherit}textarea{width:100%;min-height:100px}input:not([type=checkbox]){max-width:100%;width:100%}input[type=hidden]{display:none}button{cursor:pointer;background:#283b30;color:#fff}form{margin:12px 0}label{display:block;font-weight:600;margin:10px 0 5px}.tag{color:#963c2d;font-size:12px;font-weight:bold}.stats{display:flex;gap:32px;flex-wrap:wrap;padding:15px 0;border-bottom:1px solid}.stats b{font-size:35px;display:block;font-family:Georgia}table{width:100%;border-collapse:collapse}td,th{padding:9px;border-bottom:1px solid #ccc5b0;text-align:left;overflow-wrap:anywhere}.scroll{overflow:auto}.note{padding:14px;border:1px solid #c4bc9f;background:#eee9d9}.inline form{display:inline-block;margin:5px}.inline input{width:auto}p{line-height:1.6}'''
class Handler(BaseHTTPRequestHandler):
    def page(self,body,status=200):
        data=f'<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Private newsroom</title><style>{CSS}</style></head><body><main><header><small>PRIVATE EDITORIAL WORKSPACE · LOCAL ONLY</small><h1>The Newsroom</h1></header><nav><a href="/">Story queue</a><a href="/sources">Source registry</a><a href="/drafts">Drafts</a><a href="/publish">Publish</a><a href="/paper" target="_blank">Read the paper ↗</a></nav>{body}</main></body></html>'.encode();self.send_response(status);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(data)
    def do_GET(self):
        p=urllib.parse.urlsplit(self.path);q=urllib.parse.parse_qs(p.query);c=db();nc=n.connect();out=[]
        try:
            if p.path=='/paper':
                if not (ROOT/'site'/'index.html').exists():export(c)
                data=(ROOT/'site'/'index.html').read_bytes();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.end_headers();self.wfile.write(data);return
            if p.path=='/preview':
                id=int(q.get('id',['0'])[0]);r=c.execute('SELECT * FROM drafts WHERE id=?',(id,)).fetchone()
                if not r:raise ValueError('Draft not found')
                out.append(f'<p class="tag">Private preview · {"Published" if r["used"] else "Approved" if r["approved"] else "Draft"}</p><h2>{esc(r["title"])}</h2><p class="deck">{esc(r["deck"])}</p>')
                for part in re.split(r'\n\s*\n',r['body']):
                    part=part.strip()
                    if part:out.append(f'<h3>{esc(part[3:])}</h3>' if part.startswith('## ') else f'<p>{esc(part)}</p>')
                out.append('<h3>Sources</h3>'+''.join(f'<p><a href="{esc(s["url"])}" target="_blank" rel="noopener noreferrer">{esc(s["name"])}</a></p>' for s in sources_parse(r['sources'])))
                out.append(f'<p><a href="/drafts?id={id}">Back to draft</a></p>')
            elif p.path=='/text':
                id=int(q.get('id',['0'])[0]);r=nc.execute('SELECT s.title,s.source,s.url,t.text,t.status FROM stories s JOIN article_text t ON t.story_id=s.id WHERE s.id=? AND s.demo=0',(id,)).fetchone()
                if not r:raise ValueError('Collected text not found')
                out.append(f'<p class="tag">Private research copy · {esc(r["source"])} · {esc(r["status"])}</p><h2>{esc(r["title"])}</h2><p><a href="{esc(r["url"])}" target="_blank" rel="noopener noreferrer">Open original source ↗</a></p>')
                out.append(f'<div style="white-space:pre-wrap;line-height:1.7;max-width:760px">{esc(r["text"])}</div>' if r['status'] in ('public','manual') else '<p>Full text is unavailable for this lead.</p>')
                out.append('<p><a href="/">Back to story queue</a></p>')
            elif p.path=='/sources':
                runs={r['source']:r['message'] for r in nc.execute('SELECT * FROM runs')};out.append('<h2>Source registry</h2><p>User anchors are first, then other P0, P1, P2. Collection status is shown separately from source priority.</p><div class="scroll"><table><tr><th>Source</th><th>Desk</th><th>Priority</th><th>Method</th><th>Status</th></tr>')
                for s in sorted(n.SOURCES,key=lambda s:n.rank_source(s['name'])):
                    name=esc(s['name']);url=s.get('url') or '';name=f'<a href="{esc(url)}" target="_blank" rel="noopener">{name}</a>' if url.startswith(('https://','http://')) else name
                    out.append(f'<tr><td>{name}</td><td>{esc(s["desk"])}</td><td class="tag">P{s["priority"]}{" · anchor" if s["anchor"] else ""}</td><td>{esc(s["method"])}</td><td>{esc(runs.get(s["name"],"Not configured" if s["method"]=="manual" else "Not collected"))}</td></tr>')
                out.append('</table></div>')
            elif p.path=='/drafts':
                id=int(q.get('id',['0'])[0]);r=c.execute('SELECT * FROM drafts WHERE id=?',(id,)).fetchone() if id else None;lead=nc.execute('SELECT * FROM stories WHERE id=? AND demo=0',(int(q.get('lead',['0'])[0]),)).fetchone();r=dict(r) if r else {};lead=dict(lead) if lead else {};source=n.BY_NAME.get(lead.get('source'),{});defaultdesk=next((d for d in DESKS if d in source.get('desk','')),'Startups')
                notes=c.execute('SELECT notes FROM editorial_notes WHERE draft_id=?',(id,)).fetchone();out.append('<h2>Draft and research workspace</h2><p>Research leads are not verified. Record claim-level evidence, disagreements, calculations and unresolved questions before approval.</p>')
                if r.get('used'):out.append('<p class="note">This draft has been published. Create a new draft for a new version.</p>')
                else:
                    fields=f'<input type="hidden" name="id" value="{id}"><input type="hidden" name="lead" value="{r.get("lead_id") or lead.get("id",0)}"><label>Title</label>{field("title",r.get("title",lead.get("title","")),required=True)}<label>Desk</label><select name="desk">{opts(DESKS,r.get("desk",defaultdesk))}</select><label>Subheading</label>{field("deck",r.get("deck",""))}<label>Research notes (private)</label><textarea name="notes">{esc(notes[0] if notes else "Claim / source / date / verification / alternative interpretation:\n")}</textarea><label>Article body (blank line between paragraphs; ## for headings)</label><textarea name="body" style="min-height:240px">{esc(r.get("body",""))}</textarea><label>Source name | URL (one per line)</label><textarea name="sources">{esc(r.get("sources",(lead.get("source","")+" | "+lead.get("url","")) if lead else ""))}</textarea>{btn("Save draft")}'
                    out.append(form('/save',fields))
                    if r:
                        out.append(f'<p><a href="/preview?id={id}" target="_blank">Preview article ↗</a></p>')
                        out.append(form('/approve',f'<input type="hidden" name="id" value="{id}"><label><input type="checkbox" name="verified" value="yes" required> I have verified claims, dates, sources, rights and original wording.</label>{btn("Approve saved draft")}'))
                out.append('<h2>All drafts</h2>')
                for r in c.execute('SELECT * FROM drafts ORDER BY id DESC'):out.append(f'<article><span class="tag">{esc(r["desk"])} · {"Published" if r["used"] else "Approved" if r["approved"] else "Draft"}</span><h3><a href="/drafts?id={r["id"]}">{esc(r["title"])}</a></h3></article>')
            elif p.path=='/publish':
                out.append('<h2>Publish an edition</h2><p>Enter approved draft IDs in cover-story-first order. Publishing regenerates the public static site and preserves previous editions. The planned Monday / Wednesday / Friday cadence is editorial, not automatic.</p>')
                for r in c.execute('SELECT * FROM drafts WHERE approved=1 AND used=0 ORDER BY id'):out.append(f'<article>#{r["id"]} · {esc(r["title"])}</article>')
                out.append(form('/publish',f'<label>Draft IDs (comma-separated)</label>{field("ids",required=True)}<label>Edition date</label>{field("date",dt.date.today().isoformat(),"date",True)}<label>Edition theme</label>{field("theme",required=True)}{btn("Publish approved edition")}'))
                out.append('<h2>Edition history</h2>'+''.join(f'<article>No. {e["number"]} · {esc(e["date"])} · {esc(e["theme"])} · {len(e["articles"])} stories</article>' for e in editions(c)))
            elif p.path=='/':
                texts={r['story_id']:r['status'] for r in nc.execute('SELECT story_id,status FROM article_text')}
                desk=q.get('desk',[''])[0];status=q.get('status',['new'])[0];status=status if status in ('','new','shortlisted','researching','dismissed') else 'new';rows=n.story_rows(nc,desk,status);out.append(f'<div class="stats"><div><b>{len(n.SOURCES)}</b>Sources</div><div><b>{sum(s["priority"]==0 for s in n.SOURCES)}</b>P0</div><div><b>{len(rows)}</b>Visible leads</div><div><b>{len(editions(c))}</b>Editions</div></div><h2>Story queue</h2><div class="note">Collect due P0 leads from configured feeds. This may take a minute; X needs API access. No example leads are mixed into this queue.{form("/collect",btn("Collect P0 leads"))}</div><form method="get"><label>Desk</label><select name="desk"><option value="">All desks</option>{opts(DESKS,desk)}</select><label>Status</label><select name="status"><option value="">All statuses</option>{opts(["new","shortlisted","researching","dismissed"],status)}</select>{btn("Filter leads")}</form>')
                if not rows:out.append('<p>No leads collected yet. Add a manual link below or run the collector.</p>')
                for r in rows:
                    s=n.BY_NAME[r['source']];out.append(f'<article><span class="tag">P{s["priority"]}{" · ANCHOR" if s["anchor"] else ""} · {esc(r["source"])}</span><h3><a href="{esc(r["url"])}" target="_blank" rel="noopener">{esc(r["title"])}</a></h3><small>{esc(r["published"] or "Date not captured")} · {esc(r["status"])}</small><div class="inline">')
                    for status in ['shortlisted','researching','dismissed','new']:out.append(form('/status',f'<input type="hidden" name="id" value="{r["id"]}"><input type="hidden" name="status" value="{status}">{btn(status)}'))
                    if texts.get(r['id']) in ('public','manual'):out.append(f'<a href="/text?id={r["id"]}">Read collected text ↗</a> · ')
                    elif texts.get(r['id'])=='restricted':out.append('Restricted text · ')
                    out.append(f'<a href="/drafts?lead={r["id"]}">Create draft ↗</a></div></article>')
                out.append('<h2>Manual lead</h2>'+form('/add',f'<label>Source</label><select name="source">{opts([s["name"] for s in sorted(n.SOURCES,key=lambda s:n.rank_source(s["name"]))])}</select><label>Title</label>{field("title",required=True)}<label>URL</label>{field("url",kind="url",required=True)}{btn("Add lead")}'))
            else:self.send_error(404);return
            self.page(''.join(out))
        except (ValueError,KeyError) as e:self.page('<p>'+esc(e)+'</p>',400)
        finally:c.close();nc.close()
    def do_POST(self):
        if self.headers.get('Origin') not in (None,f'http://127.0.0.1:{PORT}',f'http://localhost:{PORT}'):self.send_error(403);return
        c=db();nc=n.connect();dest='/'
        try:
            size=int(self.headers.get('Content-Length','0'))
            if not 0<size<500000:raise ValueError('Invalid form size')
            q={k:v[0] for k,v in urllib.parse.parse_qs(self.rfile.read(size).decode(),keep_blank_values=True).items()}
            if not secrets.compare_digest(q.get('csrf',''),TOKEN):self.send_error(403);return
            if self.path=='/collect':
                results=n.collect(nc,tier=0)
                self.page('<h2>Collection finished</h2>'+( ''.join(f'<p><strong>{esc(name)}</strong>: {esc(message)}</p>' for name,message in results) if results else '<p>No P0 sources were due. Recent successful runs wait six hours; failures retry after one hour.</p>')+'<p><a href="/">Return to story queue</a> · <a href="/sources">Source status</a></p>');return
            elif self.path=='/add':n.insert(nc,q['source'],q['title'],q['url']);nc.commit()
            elif self.path=='/status' and q['status'] in ('shortlisted','researching','dismissed','new'):nc.execute('UPDATE stories SET status=? WHERE id=? AND demo=0',(q['status'],int(q['id'])));nc.commit()
            elif self.path=='/save':
                fields=draft_fields(q);id=int(q['id'])
                if id:
                    result=c.execute('UPDATE drafts SET title=?,desk=?,deck=?,body=?,sources=?,approved=0 WHERE id=? AND used=0',(*fields,id))
                    if not result.rowcount:raise ValueError('Draft cannot be edited')
                else:id=c.execute('INSERT INTO drafts(lead_id,title,desk,deck,body,sources) VALUES(?,?,?,?,?,?)',(int(q.get('lead','0')) or None,*fields)).lastrowid
                c.execute('INSERT OR REPLACE INTO editorial_notes VALUES(?,?)',(id,q.get('notes','')));c.commit();dest=f'/drafts?id={id}'
            elif self.path=='/approve':
                if q.get('verified')!='yes':raise ValueError('Human verification required')
                id=int(q['id']);approve(c,id);dest=f'/drafts?id={id}'
            elif self.path=='/publish':publish(c,[int(x.strip()) for x in q['ids'].split(',')],q['date'],q['theme']);dest='/publish'
            else:raise ValueError('Invalid action')
            self.send_response(303);self.send_header('Location',dest);self.end_headers()
        except (ValueError,KeyError,sqlite3.Error,OSError) as e:self.page('<h2>Could not complete action</h2><p>'+esc(e)+'</p><p><a href="/drafts">Back to drafts</a></p>',400)
        finally:c.close();nc.close()

def main():
    global PORT
    p=argparse.ArgumentParser();p.add_argument('cmd',choices=['serve','export']);p.add_argument('--port',type=int,default=8766);a=p.parse_args();PORT=a.port
    c=db();print('Exported:',export(c));c.close()
    if a.cmd=='serve':print(f'Private newsroom: http://127.0.0.1:{PORT}');ThreadingHTTPServer(('127.0.0.1',PORT),Handler).serve_forever()
if __name__=='__main__':main()
