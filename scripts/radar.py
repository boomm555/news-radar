"""Collect public RSS/Atom headlines as leads only. Python 3.10+, standard library."""
import argparse
import concurrent.futures
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
import html
import json
from pathlib import Path
import re
import sys
import unicodedata
from urllib import request, parse
import xml.etree.ElementTree as ET

# Explicit endpoints only. No network requests derived from headlines, links or OPML input.
SOURCES = """china|中新网·国内|https://www.chinanews.com.cn/rss/china.xml
china|中新网·财经|https://www.chinanews.com.cn/rss/finance.xml
china|中新网·滚动|https://www.chinanews.com.cn/rss/scroll-news.xml
china|BBC 中文|https://feeds.bbci.co.uk/zhongwen/trad/rss.xml
china|德国之声中文|https://rss.dw.com/rdf/rss-chi-all
world|BBC World|https://feeds.bbci.co.uk/news/world/rss.xml
world|Al Jazeera|https://www.aljazeera.com/xml/rss/all.xml
world|France 24|https://www.france24.com/en/rss
world|CNA|https://www.channelnewsasia.com/api/v1/rss-outbound-feed?_format=xml&category=6511
world|The Hindu International|https://www.thehindu.com/news/international/feeder/default.rss
world|Africanews|https://www.africanews.com/feed/rss
world|Agência Brasil|https://agenciabrasil.ebc.com.br/rss/ultimasnoticias/feed.xml
world|NPR World|https://feeds.npr.org/1004/rss.xml
world|The Guardian World|https://www.theguardian.com/world/rss
official|香港政府新闻公报|https://www.info.gov.hk/gia/rss/general_zh.xml
official|联合国新闻·中文|https://news.un.org/feed/subscribe/zh/news/all/rss.xml
official|美联储|https://www.federalreserve.gov/feeds/press_all.xml
official|欧洲央行|https://www.ecb.europa.eu/rss/press.html
official|美国证监会|https://www.sec.gov/news/pressreleases.rss
official|NASA News Releases|https://www.nasa.gov/news-release/feed/
tech|Science News|https://www.sciencenews.org/feed
tech|Ars Technica Science|https://feeds.arstechnica.com/arstechnica/science
tech|ScienceDaily|https://www.sciencedaily.com/rss/top/science.xml
tech|IT之家|https://www.ithome.com/rss/
tech|少数派|https://sspai.com/feed
tech|GitHub Blog|https://blog.github.com/feed/
tech|量子位|https://www.qbitai.com/feed
tech|InfoQ 中文|https://www.infoq.cn/feed
tech|Solidot|https://www.solidot.org/index.rss
tech|开源中国|https://www.oschina.net/news/rss
forum|Hacker News|https://news.ycombinator.com/rss
forum|V2EX|https://www.v2ex.com/index.xml
check|Snopes|https://www.snopes.com/feed/
check|Full Fact|https://fullfact.org/feed/"""
FEEDS = [tuple(x.split('|')) for x in SOURCES.splitlines()]
GROUPS = dict(china="中文新闻",world="全球与地区",official="机构发布与报道",tech="科学与技术",forum="社区线索",check="核查与纠错")
UTC = timezone.utc
LIMIT = 3 * 1024 * 1024

def clean(value):
    value = html.unescape(re.sub('<[^>]{0,500}>', ' ', value))
    return ' '.join(''.join(c for c in value if unicodedata.category(c) not in ('Cc','Cf') or c.isspace()).split())[:400]

def canonical(url):
    try:
        u = parse.urlsplit(url.strip())
        if u.scheme not in ('http','https') or not u.hostname or u.username is not None or u.password is not None:
            return ''
        if len(url)>3000 or re.search(r'[\x00-\x20\\]', url): return ''
        port = u.port
        host = u.hostname.lower()
        if ':' in host: host = f'[{host}]'
        if port and port != (443 if u.scheme == 'https' else 80): host = f'{host}:{port}'
        parts = [part for part in u.query.split('&') if part and not re.match(r'^(?:utm_\w+|fbclid|gclid|mc_cid|mc_eid)=',part,re.I)]
        # Fragment only locates a position inside the same document; dropping it
        # lets the same article shared with different anchors deduplicate.
        return parse.urlunsplit((u.scheme,host,u.path or '/','&'.join(sorted(parts)),''))
    except ValueError:
        return ''

def stamp(s):
    for parser in (datetime.fromisoformat,parsedate_to_datetime):
        try:
            dt = parser(s.replace('Z','+00:00') if parser == datetime.fromisoformat else s)
            if dt.tzinfo: return dt.astimezone(UTC)
        except (ValueError,TypeError,OverflowError,IndexError):
            pass
    return None

def localname(e):
    return e.tag.rsplit('}',1)[-1]

class SafeTree(ET.TreeBuilder):
    def doctype(self, name, pubid, system):
        raise ValueError('DTD not accepted')

def entries(data, base):
    if len(data)>LIMIT or b'\x00' in data:
        raise ValueError('oversize or unsupported XML')
    root=ET.fromstring(data, parser=ET.XMLParser(target=SafeTree()))
    if localname(root) not in ('rss','RDF','feed'): raise ValueError('not RSS or Atom')
    for e in root.iter():
        if localname(e) not in ('item','entry'): continue
        fields={}
        for field in e:
            key=localname(field)
            if key=='link' and field.get('rel','alternate') not in ('','alternate'): continue
            content=(field.get('href') if key=='link' else '') or ''.join(field.itertext()).strip()
            if content: fields.setdefault(key,content)
        time_field=next((k for k in ('pubDate','published','date','updated') if fields.get(k)),'')
        raw=fields.get(time_field,'')[:90]
        url=fields.get('link','')
        if not url and fields.get('guid','').startswith(('https://','http://')): url=fields['guid']
        href=canonical(parse.urljoin(base,url)) if url else ''
        yield {'title':clean(fields.get('title','')), 'url':href,'time_kind':time_field,'raw_time':raw},stamp(raw)

class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None

def download(url):
    req=request.Request(url,headers={'User-Agent':'NewsRadar/1.0 (personal RSS reader)','Accept':'application/rss+xml, application/atom+xml, application/xml, text/xml, */*'})
    with request.build_opener(NoRedirect).open(req,timeout=12) as res:
        return res.read(LIMIT+1)

def inspect_feed(feed, start, end, getter=download):
    group,name,url=feed
    report=dict(feed=name,group=group,endpoint=url,seen=0,usable=0,old=0,future=0,unknown=0,invalid=0,status='ok')
    records=[]
    try:
        dates=[]
        for item,t in entries(getter(url),url):
            report['seen']+=1
            if not item['url'] or not item['title']:
                report['invalid']+=1
                continue
            if not t:
                report['unknown']+=1
                continue
            if t>end:
                report['future']+=1
                continue
            dates.append(t)
            if t<start:
                report['old']+=1
                continue
            report['usable']+=1
            item.update(feed=name,group=group,time_utc=t.isoformat())
            records.append(item)
        if dates:
            report.update(newest=max(dates).isoformat(),oldest=min(dates).isoformat(),possibly_truncated=min(dates)>start)
        if report['seen']==0: report['status']='empty'
        elif report['invalid']==report['seen']: report['status']='invalid'
        elif not dates: report['status']='no_usable_time'
    except Exception as err:
        report.update(status='error',error=clean(str(err))[:150],usable=0)
        records=[]
    return report,records

def merge(rows):
    groups={}
    titles={}
    for row in sorted(rows,key=lambda x:x['time_utc'],reverse=True):
        url=row['url']
        if url in groups:
            groups[url]['also_listed'].append({k:row[k] for k in ('feed','time_utc','title')})
            continue
        lead={**row,'also_listed':[]}
        key=unicodedata.normalize('NFKC',row['title']).casefold()
        if key in titles: lead['same_title_as']=titles[key]
        else: titles[key]=url
        groups[url]=lead
    return list(groups.values())

def opml_for(feeds):
    root=ET.Element('opml',version='2.0')
    ET.SubElement(ET.SubElement(root,'head'),'title').text='每日新闻 · 线索订阅'
    body=ET.SubElement(root,'body')
    for key,label in GROUPS.items():
        selected=[f for f in feeds if f[0]==key]
        if not selected: continue
        folder=ET.SubElement(body,'outline',text=label,title=label)
        for _,name,url in selected:
            ET.SubElement(folder,'outline',type='rss',text=name,title=name,xmlUrl=url)
    ET.indent(root)
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)

def skim(path, groups, limit, keywords):
    batch=json.loads(path.read_text(encoding='utf-8'))
    words=[w.casefold() for w in keywords]
    print(batch['start_utc'],'to',batch['end_utc'],batch['counts'])
    print('Unverified feed headlines. IDs refer to leads[id-1] in the local snapshot.')
    for r in batch['feeds']:
        if r['group'] not in groups: continue
        print(r['feed'],r['status'],'window hits',r['usable'],'timestamp unknown',r['unknown'],
              'possibly truncated' if r.get('possibly_truncated') else '')
        n=0
        for i,lead in enumerate(batch['leads'],1):
            if lead['feed']!=r['feed']: continue
            if words and not any(w in lead['title'].casefold() for w in words): continue
            print(i,lead['time_utc'][:16],clean(lead['title']))
            n+=1
            if limit and n>=limit: break

def main():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--groups',nargs='+',choices=list(GROUPS),default=list(GROUPS))
    ap.add_argument('--hours',type=int,default=24)
    mode=ap.add_mutually_exclusive_group(required=True)
    mode.add_argument('--opml',type=Path,help='export feed list, offline')
    mode.add_argument('--fetch',type=Path,help='write lead metadata to a new JSON file')
    mode.add_argument('--skim',type=Path,help='read a local snapshot offline, indexed by URL record')
    ap.add_argument('--per-source',type=int,default=0,help='when skimming, limit each feed (0 = all)')
    ap.add_argument('--keywords',nargs='+',default=[],help='when skimming, match any literal title fragment')
    mode.add_argument('--list',action='store_true')
    args=ap.parse_args()
    if not 1<=args.hours<=8760: ap.error('expected 1..8760 hours')
    if args.per_source<0: ap.error('expected nonnegative limit')
    if args.skim:
        return skim(args.skim,args.groups,args.per_source,args.keywords)
    if args.per_source or args.keywords: ap.error('--per-source and --keywords require --skim')
    feeds=[f for f in FEEDS if f[0] in args.groups]
    if args.list:
        for g,n,u in feeds: print(g,n,u)
        return
    if args.opml:
        with args.opml.open('xb') as f: f.write(opml_for(feeds))
        return
    if args.fetch.exists(): ap.error('choose an unused output path')
    end=datetime.now(UTC)
    start=end-timedelta(hours=args.hours)
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        reports,groups=zip(*pool.map(lambda f:inspect_feed(f,start,end),feeds))
    rows=[r for group in groups for r in group]
    leads=merge(rows)
    counts=dict(requested=len(feeds),ok=sum(r['status']=='ok' for r in reports),
                dated_hits=len(rows),unique_urls=len(leads),duplicate_urls=len(rows)-len(leads),
                same_title_hints=sum('same_title_as' in l for l in leads))
    result=dict(start_utc=start.isoformat(),end_utc=end.isoformat(),counts=counts,
                warning='Unverified metadata only. Times are feed dates. No guarantee of full coverage, independent evidence or event time.',
                feeds=reports,leads=leads)
    with args.fetch.open('x',encoding='utf-8') as f: json.dump(result,f,ensure_ascii=False,indent=2)
    print(json.dumps(counts))
    for rep in reports:
        if rep['status']!='ok': print(rep['feed'],rep['status'],rep.get('error',''))
    return 0 if counts['ok'] else 2

if __name__=='__main__':
    sys.exit(main())
