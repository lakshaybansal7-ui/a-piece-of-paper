"""Authorized YouTube archive import and offline citation discovery for saved HTML."""
import argparse,json,os,urllib.parse,collections
from pathlib import Path
from html.parser import HTMLParser
import newsroom as n
ROOT=Path(__file__).resolve().parent
CHANNELS={s['name']:urllib.parse.parse_qs(urllib.parse.urlsplit(s['feeds'][0]).query).get('channel_id',[''])[0] for s in n.SOURCES if s['name'] in ('Asianometry','Kings and Generals','OverSimplified') and s['feeds']}
class Links(HTMLParser):
    def __init__(self):super().__init__();self.links=[]
    def handle_starttag(self,tag,attrs):
        if tag=='a':
            url=dict(attrs).get('href','')
            if url.startswith(('http://','https://')):self.links.append(url)
def audit(paths):
    out=collections.defaultdict(set)
    for path in paths:
        p=Links();p.feed(Path(path).read_text(encoding='utf-8'))
        for url in p.links:
            try:
                canon=n.canonical(url);host=urllib.parse.urlsplit(canon).netloc.lower().removeprefix('www.')
                if host not in ('holydamn.in','www.holydamn.in'):out[host].add(canon)
            except ValueError:continue
    return [{'domain':k,'links':sorted(v),'count':len(v),'status':'candidate; verify editorial citation and access'} for k,v in sorted(out.items(),key=lambda x:(-len(x[1]),x[0]))]
def youtube(source,max_pages):
    key=os.environ.get('YOUTUBE_API_KEY')
    if not key:raise SystemExit('Set YOUTUBE_API_KEY for authorized YouTube Data API access.')
    def api(resource,**params):
        url='https://www.googleapis.com/youtube/v3/'+resource+'?'+urllib.parse.urlencode(dict(params,key=key))
        try:return json.loads(n.request(url))
        except Exception as ex:raise RuntimeError('YouTube request failed; check credentials, quota and access.') from None
    channels=api('channels',part='contentDetails',id=CHANNELS[source]);items=channels.get('items',[])
    if not items:raise RuntimeError('Channel not found; verify channel ID.')
    playlist=items[0]['contentDetails']['relatedPlaylists']['uploads'];token='';total=0;c=n.connect()
    try:
        for i in range(max_pages):
            params={'part':'snippet,contentDetails','playlistId':playlist,'maxResults':50}
            if token:params['pageToken']=token
            data=api('playlistItems',**params)
            for item in data.get('items',[]):
                video=item.get('contentDetails',{}).get('videoId');snippet=item.get('snippet',{});title=snippet.get('title','')
                if video and title not in ('Private video','Deleted video'):total+=n.insert(c,source,title,'https://www.youtube.com/watch?v='+video,item['contentDetails'].get('videoPublishedAt',''))
            c.commit();token=data.get('nextPageToken','')
            if not token:break
    finally:c.close()
    print(f'{total} new archive leads; more pages available: {bool(token)}. Increase --pages to scan more.')
def main():
    p=argparse.ArgumentParser();s=p.add_subparsers(dest='cmd',required=True);y=s.add_parser('youtube');y.add_argument('source',choices=list(CHANNELS));y.add_argument('--pages',type=int,default=10);a=s.add_parser('audit');a.add_argument('html',nargs='+');a.add_argument('--output',default='citation_candidates.json');args=p.parse_args()
    if args.cmd=='youtube':youtube(args.source,max(1,args.pages))
    else:Path(args.output).write_text(json.dumps(audit(args.html),indent=2),encoding='utf-8');print('Candidate links saved. Review before adding to registry.')
if __name__=='__main__':main()
