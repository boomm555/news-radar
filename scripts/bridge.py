"""Native Horizon components for news-radar. Only scan uses the network."""
import argparse
import asyncio
from collections import defaultdict, Counter
from datetime import datetime, timedelta, timezone, date
import json
from pathlib import Path
import re
import ssl
import sys
from urllib.parse import urlsplit
import radar

HOME = Path.home() / ".news-radar"
HZ = Path(__file__).resolve().parents[1] / "engine" / "horizon"
REVISION = "2d6241af18d6ee4a6e1064cf9f636c4035e6dea7"
sys.path.insert(0, str(HZ))
from src.models import (RSSSourceConfig, GoogleNewsConfig, GDELTConfig, ContentItem, DigestConfig,
                        ProcessingResult, ClassificationResult, ContentAnalysis, HackerNewsConfig)
from src.processing import deduplication as dd
from src.processing.filtering import apply_balanced_digest
from src.processing.profiles import ProfileRegistry
from src.processing.history import HistoryEntry, _tokenize, _read_entries, _rank
from src.scrapers.rss import RSSScraper
from src.scrapers.google_news import GoogleNewsScraper
from src.scrapers.gdelt import GDELTScraper
from src.scrapers.hackernews import HackerNewsScraper
from src.ai.prompting.analysis import analysis_system_prompt
from src.ai.prompting.deduplication import TOPIC_DEDUP_SYSTEM
import httpx

PROFILES = ProfileRegistry.load(HZ / 'profiles', 'tech-news')
EXTRA = {'public':'政策、民生与公共服务。优先看受影响对象、执行阶段、范围和生效日期。',
         'world':'国际与地区。优先找当地报道、事件实质变化和直接后果。',
         'science':'科学与实验。关注研究阶段、效应、复现、利益披露与撤回。',
         'dispute':'争议与更正。优先处理高影响、可能误导或需要改判的断言。'}
ALL_PROFILES = sorted(PROFILES.ids | set(EXTRA))
UTC = timezone.utc

def read(p):
    return json.loads(Path(p).read_text(encoding='utf-8-sig'))

def write(p, data):
    with Path(p).open('x',encoding='utf-8') as stream:
        if isinstance(data,str): stream.write(data)
        else: json.dump(data,stream,ensure_ascii=False,indent=2)

def require(ok, msg):
    if not ok: raise ValueError(msg)

class DatedRSS(RSSScraper):
    """Keep strict timestamps and expose the edge of each returned window."""
    def __init__(self, sources, client):
        super().__init__(sources,client)
        self.dates=[]
        self.unknown=0
        self.kinds=Counter()
    def _parse_date(self,entry):
        for key in ('published','updated','created'):
            raw=entry.get(key)
            if not isinstance(raw,str) or not raw.strip(): continue
            dt=radar.stamp(raw.strip())
            if dt:
                self.dates.append(dt)
                self.kinds[key]+=1
                return dt
        self.unknown+=1
        return None

ALLOWED={urlsplit(url).hostname for g,n,url in radar.FEEDS} | {'news.google.com','api.gdeltproject.org','hacker-news.firebaseio.com'}
class PublicClient(httpx.AsyncClient):
    async def get(self,url,**kw):
        dest=httpx.URL(url)
        require(dest.scheme=='https' and dest.host in ALLOWED and not dest.userinfo and dest.port in (None,443),'unexpected host')
        kw['follow_redirects']=False
        for attempt in range(4):
            resp=await self._bounded(dest,kw)
            if not resp.is_redirect: return resp
            require(dest.host=='news.google.com' and attempt<3,'redirect: recheck feed URL')
            dest=resp.url.join(resp.headers['location'])
            require(dest.host=='news.google.com' and dest.scheme=='https' and dest.path=='/rss/search'
                    and dest.port in (None,443) and not dest.userinfo,'unexpected Google News redirect')
            kw.pop('params',None)

    async def _bounded(self,dest,kw):
        async with self.stream('GET',dest,**kw) as response:
            buf=bytearray()
            async for chunk in response.aiter_bytes(65536):
                buf.extend(chunk)
                require(len(buf)<=radar.LIMIT,'large feed')
            headers={k:v for k,v in response.headers.items() if k not in ('content-encoding','content-length','transfer-encoding','set-cookie')}
            return httpx.Response(response.status_code,headers=headers,content=bytes(buf),request=response.request)

async def collect(hours, groups, topic=None, hn=False):
    end=datetime.now(UTC)
    start=end-timedelta(hours=hours)
    sem=asyncio.Semaphore(7)
    async def task(name, group, engine):
        stats={'feed':name,'group':group,'type':type(engine).__name__}
        with_errors=False
        try:
            async with sem:
                result=await asyncio.wait_for(engine.fetch(start),timeout=32)
            stats['status']=result.status
            if result.failures:
                stats['failures']=[radar.clean(msg)[:120] for msg in list(result.failures.values())[:3]]
                with_errors=True
            if isinstance(engine,DatedRSS):
                valid=[t for t in engine.dates if t<=end]
                stats.update(seen=len(engine.dates)+engine.unknown,unknown_time=engine.unknown,
                             kinds=dict(engine.kinds),possibly_truncated=bool(valid and min(valid)>start))
                if not valid and engine.unknown and not with_errors: stats['status']='unknown_time'
            rows=[]
            for item in result.items:
                if not start<=item.published_at<=end or not radar.canonical(str(item.url)) or item.metadata.get('url_is_fallback'):
                    continue
                item.title=radar.clean(item.title)
                if not item.title: continue
                item.content=radar.clean(item.content or '')[:300]
                item.metadata.update(category=group,channel=name)
                rows.append(item)
            stats.update(kept=len(rows),excluded=len(result.items)-len(rows))
            return stats, rows
        except Exception as e:
            stats.update(status='failure',kept=0,failures=[type(e).__name__+' '+radar.clean(str(e))[:100]])
            return stats,[]
    async with PublicClient(timeout=httpx.Timeout(13),verify=ssl.create_default_context(),
                            limits=httpx.Limits(max_connections=10)) as client:
        jobs=[task(n,g,DatedRSS([RSSSourceConfig(name=n,url=url,category=g)],client)) for g,n,url in radar.FEEDS if g in groups]
        if hn:
            jobs.append(task('HN API','forum',HackerNewsScraper(HackerNewsConfig(fetch_top_stories=8,min_score=20),client)))
        if topic:
            jobs.extend([task('Google News','topic',GoogleNewsScraper(GoogleNewsConfig(enabled=True,query=topic,max_results=40),client)),
                         task('GDELT','topic',GDELTScraper(GDELTConfig(enabled=True,query=topic,max_records=40),client))])
        require(jobs,'select sources or provide a public topic')
        reports, packets=zip(*await asyncio.gather(*jobs))
    return snapshot([x for items in packets for x in items],reports,start,end)

def provenance(item):
    row=dict(channel=item.metadata.get('channel',''),source=item.metadata.get('source_name') or item.author,
             title=item.title,url=str(item.url),time=item.published_at.isoformat(),kind=item.source_type.value)
    if item.metadata.get('discussion_url'): row['discussion']=item.metadata['discussion_url']
    return row

def snapshot(items,reports,start,end):
    byurl=defaultdict(list)
    for item in items: byurl[dd._deduplication_url_key(str(item.url))].append(provenance(item))
    unique=dd.merge_cross_source_duplicates(items)
    leads=[]
    for i,item in enumerate(sorted(unique,key=lambda x:x.published_at,reverse=True),1):
        group=item.metadata['category']
        src=byurl[dd._deduplication_url_key(str(item.url))]
        leads.append(dict(id=i,group=group,title=item.title,url=str(item.url),channel=item.metadata['channel'],
                          kind=item.source_type.value,
                          time=item.published_at.isoformat(),blurb=(item.content or '')[:400],
                          comments=[radar.clean(c.text)[:180] for c in item.comments[:3]],sources=src))
    counts=dict(attempted=len(reports),returned=sum(t['status'] in ('success','empty') for t in reports),
                partial=sum(t['status']=='partial_failure' for t in reports),hits=len(items),unique=len(leads),
                clipped=sum(bool(t.get('possibly_truncated')) for t in reports))
    return dict(version=REVISION,start=start.isoformat(),end=end.isoformat(),counts=counts,feeds=reports,leads=leads)

def load_scan(path):
    s=read(path)
    require(s.get('version')==REVISION and s.get('end') and isinstance(s.get('leads'),list),'expected Horizon snapshot')
    return s

def show(a):
    s=load_scan(a.scan)
    print(s['start'],s['end'],s['counts'])
    for r in s['feeds']:
        if r['status'] not in ('success','empty') or r.get('possibly_truncated') or r.get('unknown_time'):
            print('coverage',r['feed'],r['status'],r.get('failures',''),'truncated?' if r.get('possibly_truncated') else '',r.get('unknown_time',0))
    byfeed=Counter()
    terms=[k.casefold() for k in a.match]
    for x in s['leads']:
        if a.ids and x['id'] not in a.ids: continue
        if terms and not any(k in (x['title']+' '+x['blurb']).casefold() for k in terms): continue
        if a.limit and not a.ids and byfeed[x['channel']]>=a.limit: continue
        byfeed[x['channel']]+=1
        if a.ids: print(json.dumps(x,ensure_ascii=False))
        else: print(x['id'],x['channel'],x['title'])

def choose(scan,picks,limit,cap):
    require(scan['end']==picks['scan_end'],'picks made for a different snapshot')
    rows={x['id']:x for x in scan['leads']}
    data=[]; clusters=[]; labels={}; used=set()
    for event in picks['events']:
        ids=event['ids']
        profile=event['profile']
        require(profile in ALL_PROFILES and ids and isinstance(ids,list),'invalid profile or ids')
        require(all(type(i)==int and i in rows and i not in used for i in ids) and len(set(ids))==len(ids),'unknown or duplicate news ID')
        used.update(ids)
        require(type(event['priority']) in (int,float) and 0<=event['priority']<=10,'priority must reflect reading value, 0..10')
        for k in ('event','why'): require(isinstance(event.get(k),str) and event[k].strip(),'missing '+k)
        clusters.append(list(range(len(data),len(data)+len(ids))))
        for n in ids:
            x=rows[n]
            data.append(ContentItem(id=str(n),source_type=x.get('kind',x['sources'][0]['kind']),title=x['title'],url=x['url'],published_at=x['time'],
                       content=x['blurb'],metadata={'category':profile},
                       processing=ProcessingResult(classification=ClassificationResult(profile=profile,method='ai_match'),
                       analysis=ContentAnalysis(score=event['priority'],reason=event['why'],summary=event['event']))))
        labels[str(ids[0])]={**event,'origins':[p for n in ids for p in rows[n]['sources']]}
    merged=dd.merge_topic_groups(data,clusters)
    require(set(labels)=={x.id for x in merged},'topic grouping mismatch')
    digest=DigestConfig(max_items=limit,group_by='profile',category_groups={p:dict(limit=cap,categories=[p]) for p in ALL_PROFILES})
    selected=apply_balanced_digest(merged,digest)
    chosen={x.id for x in selected.items}
    return dict(scan_end=scan['end'],counts=scan['counts'],reviewed_candidates=len(used),proposed=len(labels),
                selected=[labels[item.id] for item in selected.items],deferred=[v for k,v in labels.items() if k not in chosen])

STATES={'原件可核','独立互证','单方说法','待核','有争议','误导','已否证'}
ROLES={'直接','转述','反证','背景'}

def line(s):
    require(isinstance(s,str) and s.strip() and len(s)<=1200 and not any(ord(c)<32 for c in s),'expected a short, single-line string')
    return s.strip()

def md(s):
    return re.sub(r'([\\\[\]<>*_|\x60])',r'\\\1',line(s))

def safe_url(url):
    line(url)
    require(radar.canonical(url) and not re.search(r'[<>"\x60]',url),'invalid public reference')
    return url.replace('(','%28').replace(')','%29')

def root_name(x):
    return ' '.join(line(x).casefold().split())

def validate(c):
    require(re.fullmatch(r'[a-z0-9][a-z0-9-]{1,79}',c['key']),'key must be stable lowercase words')
    for k in ('title','finding','limit','next'): line(c[k])
    if c.get('due'): date.fromisoformat(c['due'])
    require(c['status'] in STATES,'unrecognized evidence state')
    require(isinstance(c['refs'],list) and (c['refs'] or c['status']=='待核'),'missing evidence')
    direct=set()
    urls=set()
    roles=set()
    for ref in c['refs']:
        for k in ('publisher','root','note','url','role'): line(ref[k])
        role=ref['role']
        require(role in ROLES,'unexpected role')
        roles.add(role)
        url=dd._deduplication_url_key(safe_url(ref['url']))
        require(url not in urls,'same URL repeated within a single claim')
        urls.add(url)
        if role=='直接':
            root=root_name(ref['root'])
            if root not in ('未知','不明','?','unknown','独立性不明'): direct.add(root)
    if c['status']=='独立互证':
        require(len(direct)>=2 and c.get('independence'),'explain two distinct direct roots')
        line(c['independence'])
        require('反证' not in roles or c.get('resolution'),'unresolved contrary evidence')
    if c['status']=='原件可核':
        require(direct,'need the actual primary record')
        require('反证' not in roles or c.get('resolution'),'explain contradictory evidence')
    if c['status'] in ('误导','已否证','有争议'): require('反证' in roles,'need counterevidence and its scope')
    if c['status']=='有争议': require(len(c['refs'])>1,'show both sides')
    if c.get('resolution'): line(c['resolution'])
    if c.get('change'): line(c['change'])
    return len(direct)

def archive_rows(folder):
    rows=[]
    for p in sorted(folder.glob('horizon-*.json')):
        block=read(p)
        for item in block['claims']:
            rows.append(dict(item,as_of=block['as_of'],file=p.name))
    return sorted(rows,key=lambda x: datetime.fromisoformat(x['as_of']))

def render(data,prior):
    stamp=datetime.fromisoformat(data['as_of'])
    require(stamp.tzinfo and stamp<=datetime.now(UTC)+timedelta(minutes=3),'need a non-future cutoff with timezone')
    require(isinstance(data['claims'],list) and data['claims'],'no claim')
    index={row['key']:row for row in prior}
    keys=set()
    lines=['# '+md(data.get('title','每日新闻核验')),'','截至 '+stamp.isoformat(sep=' ',timespec='minutes'),'']
    for item in data['claims']:
        roots=validate(item)
        k=item['key']
        require(k not in keys,'duplicate event key')
        keys.add(k)
        old=index.get(k)
        if old:
            require(datetime.fromisoformat(old['as_of']) < stamp,'stale or repeated cutoff for '+k)
            require(item.get('change'),'state what changed for '+k)
        refs=item['refs']
        title=md(item['title'])
        lines+=['## '+('['+title+']('+safe_url(refs[0]['url'])+')' if refs else title),'',
                item['status']+' · '+md(item['finding']),'']
        if old:
            lines+=['**与前版相比**　'+old['as_of']+'，'+old['status']+' → '+item['status']+'。'+md(item['change']),'']
        count_note='其中 '+str(roots)+' 个直接来源' if roots else '未取得可直接核对的原始记录'
        lines+=['**证据**　'+str(len(refs))+' 份材料，'+count_note+'。','']
        for n,r in enumerate(refs,1):
            lines.append('- ['+md(r['publisher'])+']('+safe_url(r['url'])+') · '+r['role']+' · '+md(r['root'])+'。'+md(r['note']))
        if item.get('independence'): lines+=['','独立性依据　'+md(item['independence'])]
        if item.get('resolution'): lines+=['','冲突处理　'+md(item['resolution'])]
        citations={dd._deduplication_url_key(r['url']) for r in refs}
        extra=['['+md(s['channel'])+']('+safe_url(s['url'])+')' for s in item.get('origins',[])
               if dd._deduplication_url_key(s['url']) not in citations]
        if extra: lines+=['','发现线索，未计为额外证据　'+' · '.join(extra)]
        lines+=['','**判断边界**　'+md(item['limit']),'',
                '**后续**　'+(item['due']+'　' if item.get('due') else '')+md(item['next']),'',
                '**跟踪编号**　'+md(k),'','---','']
    if data.get('coverage'): lines+=['**覆盖说明**　'+md(data['coverage']),'']
    lines+=['来源标签来自逐项核查。程序检查格式、网址和来源标注，不能自动证明事实或独立性。','']
    return '\n'.join(lines)

def record(a):
    data=read(a.input)
    if a.selection:
        plan=read(a.selection)
        require(datetime.fromisoformat(plan['scan_end'])<=datetime.fromisoformat(data['as_of']),'cutoff precedes scan')
        idx={event['ids'][0]:event for event in plan['selected']}
        for claim in data['claims']:
            event=idx[claim['lead']]
            claim.update(origins=event['origins'],priority=event['priority'],profile=event['profile'])
        data.update(scan_end=plan['scan_end'],counts=plan['counts'])
    folder=a.library
    text=render(data,archive_rows(folder))
    stamp=datetime.fromisoformat(data['as_of'])
    ident='horizon-'+stamp.strftime('%Y-%m-%d-%H%M%S-%z')
    if a.preview:
        print(text)
        return
    folder.mkdir(exist_ok=True,parents=True)
    j=folder/(ident+'.json')
    m=folder/(ident+'.md')
    require(not j.exists() and not m.exists(),'snapshot exists, preserve it')
    write(j,data)
    write(m,text)
    print(m)

def view_history(a):
    rows=archive_rows(a.library)
    latest={row['key']:row for row in rows}
    if a.command=='history':
        print('Historical digests only. Do not count them as independent evidence.')
        entries=_read_entries(a.library)
        keys=defaultdict(list)
        for row in rows:
            filename=Path(row['file']).with_suffix('.md').name
            keys[(filename,row['title'])].append(row['key'])
            if not row['refs']:
                # Horizon's Markdown parser intentionally indexes linked headlines only.
                summary=row['status']+' · '+row['finding']
                entries.append(HistoryEntry(row['title'],'',summary,datetime.fromisoformat(row['as_of']).date(),
                               filename,Counter(_tokenize(' '.join([row['title'],row['title'],summary])))))
        entries.sort(key=lambda e:e.filename,reverse=True)
        matches=_rank(entries,a.query)
        for hit in matches[:a.limit]:
            print(hit.filename,','.join(keys[(hit.filename,hit.title)]),hit.title,hit.summary,hit.url)
        for row in [r for r in rows if r['key']==a.query][-a.limit:]:
            print(json.dumps(row,ensure_ascii=False))
        print('matched',len(matches),'indexed',len(entries))
    elif a.command=='watch':
        today=date.today().isoformat()
        for k,row in latest.items():
            if not row.get('due') or row['due']<=today or a.all:
                print(row.get('due','未定期'),k,row['status'],row['next'])
    else:
        counts=defaultdict(Counter)
        for row in latest.values():
            for r in row['refs']: counts[r['publisher']][r['role']]+=1
        print('材料用途计数，仅每个断言最新版。不能解读为媒体准确率。')
        for label,counter in sorted(counts.items()): print(label,dict(counter))

def run():
    if hasattr(sys.stdout,'reconfigure'): sys.stdout.reconfigure(encoding='utf-8')
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--library',type=Path,default=HOME/'library')
    commands=ap.add_subparsers(dest='command',required=True)
    commands.add_parser('doctor')
    p=commands.add_parser('scan')
    p.add_argument('out',type=Path)
    p.add_argument('--hours',type=int,default=24)
    p.add_argument('--groups',nargs='+',choices=list(radar.GROUPS),default=list(radar.GROUPS))
    p.add_argument('--hn',action='store_true')
    p.add_argument('--topic')
    p.add_argument('--topic-only',action='store_true')
    p=commands.add_parser('show')
    p.add_argument('scan')
    p.add_argument('--limit',type=int,default=0)
    p.add_argument('--match',nargs='+',default=[])
    p.add_argument('--ids',type=int,nargs='+')
    p=commands.add_parser('rules')
    p.add_argument('profile',choices=ALL_PROFILES)
    p=commands.add_parser('select')
    p.add_argument('scan')
    p.add_argument('picks')
    p.add_argument('out')
    p.add_argument('--limit',type=int,default=6)
    p.add_argument('--cap',type=int,default=2)
    p=commands.add_parser('record')
    p.add_argument('input')
    p.add_argument('--selection')
    p.add_argument('--preview',action='store_true')
    p=commands.add_parser('history')
    p.add_argument('query')
    p.add_argument('--limit',type=int,default=8)
    p=commands.add_parser('watch')
    p.add_argument('--all',action='store_true')
    commands.add_parser('sources')
    a=ap.parse_args()
    if a.command=='doctor':
        print('Horizon',REVISION,'profiles',ALL_PROFILES,'RSS',len(radar.FEEDS),'library',a.library,'records',len(archive_rows(a.library)))
    elif a.command=='scan':
        require(not a.out.exists(),'do not overwrite an existing scan')
        require(1<=a.hours<=720,'allowed hours: 1..720')
        require(not a.topic_only or a.topic,'public topic required')
        if a.topic: require(len(line(a.topic))<=120,'use a short public search term')
        data=asyncio.run(collect(a.hours,[] if a.topic_only else a.groups,a.topic,a.hn))
        write(a.out,data)
        print(data['end'],data['counts'])
        for r in data['feeds']:
            if r['status'] not in ('success','empty'): print(r)
        if not data['counts']['returned'] and not data['counts']['partial']: return 2
    elif a.command=='show': show(a)
    elif a.command=='rules':
        print(TOPIC_DEDUP_SYSTEM)
        if a.profile in PROFILES.ids:
            current=PROFILES.get(a.profile)
            print(analysis_system_prompt(current),current.enrichment_prompt)
        else: print(EXTRA[a.profile])
    elif a.command=='select':
        plan=choose(load_scan(a.scan),read(a.picks),a.limit,a.cap)
        write(a.out,plan)
        for k in ('selected','deferred'):
            print(k,len(plan[k]))
            for x in plan[k]: print(x['ids'],x['event'],len(x['origins']))
    elif a.command=='record': record(a)
    else: view_history(a)

if __name__=='__main__':
    try: sys.exit(run())
    except (OSError, ValueError, KeyError, TypeError) as e: sys.exit('NewsRadar: '+str(e))
