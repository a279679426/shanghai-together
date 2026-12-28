"""Shanghai public-fact index. Only visible HTML/embedded JSON, no login/private APIs."""
from __future__ import annotations
import argparse,datetime as dt,hashlib,json,re,sqlite3,time,unicodedata,urllib.request,urllib.error,urllib.parse,urllib.robotparser,os,sys,fcntl
from pathlib import Path
from zoneinfo import ZoneInfo
from bs4 import BeautifulSoup
sys.path.insert(0, str(Path(__file__).resolve().parent))
from ops import (  # noqa: E402
  init_db as ops_init_db, load_decisions, save_decisions, sync_decisions_to_db, duplicate_candidates,
  build_canonical, persist_canonical, apply_review, filter_registry, acquire_lock, release_lock,
  budget_take, submission_to_event, ai_candidates_to_events, HARD_BLOCK
)
from lifecycle import (  # noqa: E402
  ensure_schema, mark_presence, missing_two_rounds, detect_reschedules, detect_explicit_cancel,
  near_term_stale, source_health_alerts, persist_changes, write_change_feed, cleanup_cache,
  archive_expired, acceptance_report
)
import browser as browser_mod  # noqa: E402
TZ=ZoneInfo('Asia/Shanghai'); VERSION='0.4.0'; TODAY=dt.datetime.now(TZ).date(); NOW=dt.datetime.now(TZ).isoformat(timespec='seconds')
ROOT=Path(__file__).resolve().parents[1]
UA='ShanghaiEventsPublicIndex/0.4 (public event facts; no login)'

def txt(node):return node.get_text(' ',strip=True) if node else ''
def sha(v):return hashlib.sha256(v.encode()).hexdigest()[:20]
def norm(v):return re.sub(r'\W+','',unicodedata.normalize('NFKC',v).lower())
def fingerprint(e):return norm(e['name'])+'|'+e['start']+'|'+norm(e['location'])
def urlclean(u):
 p=urllib.parse.urlsplit(u)
 if p.scheme!='https' or p.username or not p.hostname:raise ValueError('unsafe URL')
 return urllib.parse.urlunsplit((p.scheme,p.netloc.lower(),p.path,urllib.parse.urlencode([(k,v) for k,v in urllib.parse.parse_qsl(p.query) if not k.startswith('utm_') and k not in ['eventOrigin','recId','recSource','searchId','spm']]),''))
def iso(v):
 x=dt.datetime.fromisoformat(v);return (x.replace(tzinfo=TZ) if x.tzinfo is None else x.astimezone(TZ)).isoformat(timespec='seconds')
def classify(title):
 t=title.lower()
 for cat,pat in [
  ('桌游棋类',r'桌游|围棋|象棋|麻将|board.?game|mahjong|\bchess\b|\bgo meeting\b|dungeons|dnd|clocktower'),
  ('二次元',r'二次元|动漫|漫展|同人展|同人志|cosplay|コスプレ|\bacg\b|痛车|手办|谷子|吧唧|虚拟偶像|声优|宅舞|vocaloid|初音|东方project|\bfate\b|明日方舟|原神|崩坏|绝区零|鸣潮|偶像活动|动漫展|comic\s*con|cice|cp\d+|萤火虫|哔哩哔哩|\bbilibili\b|\banime\b|\botaku\b|\bmanga\b|\bdoujin\b|jk制服|汉服漫展|only展|bj联欢|番剧|轻小说'),
  ('球类运动',r'羽毛球|网球|乒乓|篮球|badminton|tennis|basketball|football'),
  ('跑步户外',r'徒步|骑行|跑步|夜跑|hiking|running|bike tour|scooter|walking|skateboard|horse riding|citywalk'),
  ('语言交换',r'语言|英语角|汉语角|talkspace|language|world folks|world mates|english.*exchange'),
  ('游戏同好',r'街霸|格斗|street fighter|gaming|video game|主机游戏|电玩'),
  ('读书手作',r'读书|手作|手工|绘画|螺钿|饰界|拼趣|苔痕|锦韵|浮雕|book club|reading group|writing|inkwell|板栗'),
  ('文化展览',r'展览|文物|展|讲座|文化|阅读|科普'),
  ('演出娱乐',r'音乐会|演唱会|舞剧|话剧|音乐剧|舞台剧|京剧|昆剧|锡剧|独奏|歌剧|芭蕾|concert|theatre|theater|comedy|snh48'),
 ]:
  if re.search(pat,t):return cat
 return '兴趣聚会'
DISTRICTS={'黄浦':['黄浦','huangpu','汉口路','nanjing east'],'徐汇':['徐汇','xuhui','xu hui','龙华','longhua','longwu','长乐路','chang le','襄阳','xiangyang'],'长宁':['长宁','changning','chang ning','新华路','淮海西路','zhongshan park'],'静安':['静安','jingan','jing an','nanyang','新闸','xinzha'],'浦东':['浦东','pudong','pu dong','合欢路','世纪大道','hongfeng'],'杨浦':['杨浦','yangpu','yang pu','四平','siping'],'虹口':['虹口','hongkou','大连路','凉城路','周家嘴路','大连西路','恒业路'],'普陀':['普陀','putuo','pu tuo','bai lian zhong huan'],'嘉定':['嘉定','jiading','jia ding','嘉行公路']}
def district(location):
 t=location.lower()
 return next((k for k,words in DISTRICTS.items() if any(w in t for w in words)),'上海（区待确认）')
def date_range(raw,year=2026):
 raw=raw.strip().replace('～','~').replace('至','~')
 m=re.search(r'(\d{4})[.\-/年](\d{1,2})[.\-/月](\d{1,2})日?',raw)
 if not m:return None,None,'unknown'
 y,mo,d=map(int,m.groups());start=dt.date(y,mo,d).isoformat();tail=raw[m.end():]
 mt=re.search(r'(\d{1,2}:\d{2})\s*[-~]\s*(\d{1,2}:\d{2})',tail)
 if mt:return iso(start+'T'+mt[1]),iso(start+'T'+mt[2]),'minute'
 r=re.search(r'[-~]\s*(?:(\d{4})[.\-/年])?(?:(\d{1,2})[.\-/月])?(\d{1,2})日?',tail)
 if r:
  ey=int(r[1] or y);em=int(r[2] or mo);ed=int(r[3]);end=dt.date(ey,em,ed).isoformat()
  if end<start:return start,None,'conflict'
  return start,end,'date_range' if end!=start else 'date'
 return start,None,'date'
def event(source,title,start,end,location,url,group_name,group_url=None,precision='minute',raw='',event_id=None,category=None,audience='未说明',price='费用未说明',note=''):
 return {'id':source+'-'+str(event_id or sha(url+'|'+title+'|'+str(start))),'name':re.sub(r'\s+',' ',re.sub(r'(?:微信[：:]|wechat[：:]).*','',title,flags=re.I)).strip(), 'start':start,'end':end,'location':location.strip(),'district':district(location),'url':urlclean(url),'source':source,'sourceLabel':LABELS.get(source,source),'sourceUrl':urlclean(url),'groupName':group_name,'groupUrl':urlclean(group_url or url),'category':category or classify(title),'precision':precision,'rawDate':raw,'audience':audience,'price':price,'note':note,'checkedAt':NOW,'parserVersion':VERSION,'issues':[]}
LABELS={'huodongxing':'活动行公开页面','meetup':'Meetup 公开页面','library':'上海图书馆','douban':'豆瓣上海同城','museum':'上海博物馆','gov':'上海市政府活动预告','artsbird':'中国上海国际艺术节','arena':'梅赛德斯-奔驰文化中心','huangpu':'黄浦区文化馆','huangpu_detail':'黄浦区文化馆详情','venue_browser':'场馆公开页面（渲染）','organizer_submission':'主办方自愿投稿','ai_extract':'AI 抽取候选'}

def walk_json(x):
 if isinstance(x,dict):
  yield x
  for v in x.values():yield from walk_json(v)
 elif isinstance(x,list):
  for v in x:yield from walk_json(v)

def parse_meetup(s,url):
 script=s.select_one('script#__NEXT_DATA__');out=[]
 if not script:return out
 for x in walk_json(json.loads(script.text)):
  if not x.get('dateTime') or not x.get('title') or not x.get('eventUrl'):continue
  venue=x.get('venue') or {};group=x.get('group') or {};loc=' '.join(str(venue.get(k) or '') for k in ['name','address','city','state']).strip()
  slug=group.get('urlname') or urllib.parse.urlsplit(x['eventUrl']).path.strip('/').split('/')[0]
  groupurl='https://www.meetup.com/'+str(slug).lower()+'/'
  e=event('meetup',x['title'],iso(x['dateTime']),iso(x['endTime']) if x.get('endTime') else None,loc,x['eventUrl'],group.get('name') or ('发布组：'+slug),groupurl,event_id=x.get('id'),note='原站日程可能变更；收费、参加条件和余位请到活动原文确认。')
  # Re-score with group name so anime/ACG clubs are not stuck as 兴趣聚会/游戏同好.
  if group.get('name'):
   refined=classify(x['title']+' '+str(group.get('name') or '')+' '+str(group.get('urlname') or ''))
   if refined!='兴趣聚会' or e['category']=='兴趣聚会':e['category']=refined
  if x.get('isOnline'):e['issues'].append('online')
  if not loc:e['issues'].append('missing_location')
  if venue.get('country') not in [None,'cn']:e['issues'].append('outside_shanghai')
  if not re.search(r'shanghai|上海|xu hui|chang ning|pu tuo|jing an|yang pu|黄浦|长宁|徐汇|静安|浦东|杨浦|嘉定',loc,re.I):e['issues'].append('city_unconfirmed')
  if re.search(r'苏州|suzhou|hangzhou|松花湖|lake songhua|无锡|wuzhen|9.day|ski package',x['title'],re.I):e['issues'].append('outside_scope')
  if re.search(r'课程认证|certification|self.paced|\bipo\b|business|创业|区块链|tarot|bazi|fortune',x['title'],re.I):e['issues'].append('outside_scope')
  if e['end'] and (dt.datetime.fromisoformat(e['end'])-dt.datetime.fromisoformat(e['start'])).total_seconds()>18*3600:
   e['issues'].append('session_duration_conflict')
  e['beginner']=str(x.get('id')) in {'317142704','317129308'}
  out.append(e)
 return out

def parse_library(s,url):
 out=[]
 for c in s.select('.activity-list-item'):
  title=txt(c.select_one('.activity-list-item-title'));loc=txt(c.select_one('.activity-list-item-address'));raw=txt(c.select_one('.activity-list-item-date'))
  start,end,precision=date_range(raw)
  if not start:
   pass
  out.append(event('library',title,start,end,loc,url,'上海图书馆','https://www.library.sh.cn/activity',precision,raw,category=classify(title),note='来源为上图公开列表；具体预约入口和名额请在原站确认。'))
 return out

def parse_douban(s,url):
 out=[]
 for c in s.select('li.list-entry[itemtype]'):
  a=c.select_one('[itemprop="url"]');st=c.select_one('[itemprop="startDate"]');en=c.select_one('[itemprop="endDate"]');loc=c.select_one('[itemprop="location"]')
  if not a or not st:continue
  out.append(event('douban',txt(c.select_one('[itemprop="summary"]')),iso(st['datetime']),iso(en['datetime']) if en else None,loc.get('content','') if loc else '',a['href'],'豆瓣上海同城',url,'series_range',txt(c.select_one('.event-time')),event_id=re.search(r'/event/(\d+)',a['href'])[1],note='原站可能用一个日期范围表示多场活动，不能理解为整段时间连续举办；请核对具体场次。'))
 return out

def parse_museum(s,url):
 out=[]
 for title in s.select('p.title'):
  block=title.parent;ps=block.find_all('p',recursive=False)
  if len(ps)<3:continue
  raw=txt(ps[1]);start,end,precision=date_range(raw)
  if not start:continue
  outer=block.parent;a=next((a for a in outer.select('a[href]') if 'article/id/' in a['href']),None)
  if not a:continue
  link=urllib.parse.urljoin('https://www.shanghaimuseum.cn/mu/',a['href'])
  out.append(event('museum',txt(title),start,end,txt(ps[2]),link,'上海博物馆','https://www.shanghaimuseum.cn/',precision,raw,category='文化展览',note='展期不等于每天开放。闭馆日、入场时段及收费请查原站。'))
 return out

def parse_gov(s,url):
 block=s.select_one('#ivs_content');out=[]
 if not block:return out
 raw=block.get_text('\n',strip=True);parts=re.split(r'活动名称[：:]',raw)[1:]
 for part in parts:
  lines=[x.strip() for x in part.splitlines() if x.strip()];title=lines[0]
  lm=re.search(r'活动地址[：:]\s*([^\n]+)',part);tm=re.search(r'活动时间[：:]\s*([^\n]+)',part)
  if not lm or not tm:continue
  date=tm[1];m=re.search(r'(\d{1,2})月(\d{1,2})日',date)
  if not m:continue
  prefix=f'2026-{int(m[1]):02}-{int(m[2]):02}';hours=re.findall(r'\b\d{1,2}:\d{2}\b',date)
  start=iso(prefix+'T'+hours[0].zfill(5)) if hours else prefix;end=iso(prefix+'T'+hours[1].zfill(5)) if len(hours)>1 else None
  am=re.search(r'适合[：:]\s*([^）\n]+)',part);audience=am[1] if am else '未说明';category=classify(title)
  if re.search(r'亲子|少儿|儿童|家庭|[6-9]岁',audience):category='亲子体验'
  if category=='兴趣聚会':category='文化展览'
  if re.search(r'亲子|少儿|小小|儿童',title):category='亲子体验'
  e=event('gov',title,start,end,lm[1],url,'虹口区家+书屋活动预告',url,'minute' if hours else 'date',date,category=category,audience=audience,note='同一篇政府预告拆出的独立活动。报名方式请查看原文；未复制个人联系方式。')
  wd=re.search(r'周([一二三四五六日天])',date)
  if wd and '一二三四五六日'.index(wd[1].replace('天','日'))!=dt.date.fromisoformat(prefix).weekday():e['issues'].append('weekday_conflict')
  if '动说明' in date:e['issues'].append('malformed_date')
  out.append(e)
 return out

def parse_arena(s,url):
 out=[]
 for a in s.select('a.activity-alink'):
  title=txt(a.select_one('h3'));raw=txt(a.select_one('.mbbxp3date'));start,end,precision=date_range(raw)
  if not start:continue
  out.append(event('arena',title,start,end,'上海浦东新区世博大道1200号，梅赛德斯-奔驰文化中心',url,'梅赛德斯-奔驰文化中心',url,precision,raw,category='演出娱乐',event_id=sha(title),note='场馆公开演出日期范围；具体场次和票价请从场馆原站进入官方票务。'))
 return out

def parse_arts_detail(s,url):
 nd=s.select_one('script#__NUXT_DATA__');out=[]
 if not nd:return out
 pool=json.loads(nd.text)
 def deref(v,depth=0):
  if depth>16 or not isinstance(v,int) or v<0:return None
  x=pool[v]
  if isinstance(x,dict):return {k:deref(z,depth+1) for k,z in x.items()}
  if isinstance(x,list):return [deref(z,depth+1) for z in x]
  return x
 for raw in pool:
  if not isinstance(raw,dict) or not all(k in raw for k in ['name','sessions','start_at']):continue
  x={k:deref(v) for k,v in raw.items()};name=x.get('name');loc=' '.join(str(x.get(k) or '') for k in ['venue','address'])
  if not name:continue
  for session in x.get('sessions') or []:
   if not isinstance(session,dict) or not session.get('datetime'):continue
   start=iso(session['datetime'])
   out.append(event('artsbird',name,start,None,loc,url,x.get('venue') or '中国上海国际艺术节','https://artsbird.com/', 'minute',session['datetime'],event_id=session.get('id'),category='演出娱乐',price=(session.get('tip_for_price') if session.get('tip_for_price') not in [None,'TBC','tbc'] else '票价待确认'),note='具体场次来自艺术节官网公开页面；没有提供结束时间。购票状态和最新安排以官网为准。'))
 return out

def parse_huangpu(s,url):
 """Homepage clues; follow_details fetches detail pages for structured fields."""
 out=[]
 for item in s.select('.news-list li, .list-item, li'):
  a=item.select_one('a[href]');raw=txt(item.select_one('.date,time,.time')) or txt(item)
  if not a:continue
  title=txt(a)
  if not re.search(r'预告|报名|活动|讲座|演出|体验|读书',title):continue
  if re.search(r'回顾|总结|新闻发布',title):continue
  start,end,precision=date_range(raw)
  if not start:
   m=re.search(r'(\d{4}-\d{2}-\d{2})',raw)
   if m:start,end,precision=m[1],None,'date'
  link=urllib.parse.urljoin(url,a['href'])
  e=event('huangpu',title,start,end,'上海市黄浦区（详情待拆分）',link,'黄浦区文化馆',url,precision or 'unknown',raw,category=classify(title),note='文化馆线索：首页日期可能是发文日；开启 follow_details 后会抓详情拆活动。')
  e['issues']+=['detail_split_required','human_verification_pending']
  if not start:e['issues'].append('missing_date')
  e['detailUrl']=link
  out.append(e)
 return out

def parse_huangpu_detail(s,url,clue=None):
 """Split one preview article into a concrete activity when fields are explicit."""
 node=s.select_one('.content,article,.detail,body') or s
 # Prefer line-preserving text so field regexes stop at boundaries.
 text=node.get_text('\n',strip=True) if hasattr(node,'get_text') else txt(node)
 field=r'([\s\S]*?)(?=\n?\s*活动(?:名称|时间|地点|地址)|报名|费用|$)'
 title_m=re.search(r'活动名称[：:]\s*'+field,text)
 time_m=re.search(r'活动时间[：:]\s*'+field,text)
 loc_m=re.search(r'活动地点[：:]\s*'+field,text) or re.search(r'活动地址[：:]\s*'+field,text)
 fee_m=re.search(r'费用[：:]\s*'+field,text)
 title=(title_m[1].strip() if title_m else (clue or {}).get('name') or txt(s.select_one('h1,h2')))
 raw=time_m[1].strip() if time_m else ((clue or {}).get('rawDate') or '')
 start,end,precision=date_range(raw)
 if not start and raw:
  m=re.search(r'(\d{4})[年.\-/](\d{1,2})[月.\-/](\d{1,2})',raw)
  if m:
   day=f'{int(m[1]):04}-{int(m[2]):02}-{int(m[3]):02}'
   hours=re.findall(r'\b\d{1,2}:\d{2}\b',raw)
   if len(hours)>=2:
    start,end,precision=iso(day+'T'+hours[0].zfill(5)),iso(day+'T'+hours[1].zfill(5)),'minute'
   else:
    start,end,precision=day,None,'date'
 loc=(loc_m[1].strip() if loc_m else '上海市黄浦区（地点待核验）')
 price=(fee_m[1].strip() if fee_m else '费用未说明')
 if not title:return []
 e=event('huangpu_detail',title,start,end,loc,url,'黄浦区文化馆',url,precision or 'unknown',raw,category=classify(title),price=price,note='由文化馆预告详情拆出；发文日≠活动日已尽量按正文“活动时间”解析。')
 e['issues']=[i for i in validate(e) if i!='detail_split_required']
 if not start:e['issues']=sorted(set(e['issues']+['missing_date','human_verification_pending']))
 else:e['issues']=sorted(set([i for i in e['issues'] if i not in ('detail_split_required',)]+['human_verification_pending']))
 # Detail success replaces clue-only quarantine when fields exist.
 if start and loc_m:e['issues']=[i for i in e['issues'] if i not in ('detail_split_required','missing_location')]
 return [e]

def parse_venue_browser(s,url):
 out=[]
 for raw in browser_mod.parse_venue_shell(s,url):
  start=raw.get('start');end=raw.get('end')
  if start and 'T' in str(start):
   try:start=iso(start);end=iso(end) if end else None;precision='minute'
   except Exception:precision='unknown'
  elif start:
   precision='date'
  else:
   precision='unknown'
  link=urllib.parse.urljoin(url,raw.get('url') or url)
  e=event('venue_browser',raw['name'],start,end,raw.get('location') or '上海（场馆待核验）',link,'场馆公开页面',url,precision,str(start or ''),category='演出娱乐',note='来自渲染后的公开 DOM/JSON-LD；挑战页会停源。')
  if raw.get('needs_date') or not start:e['issues'].append('missing_date')
  e['issues'].append('human_verification_pending')
  out.append(e)
 return out

def parse_huodongxing(s,url,category_hint=None):
 out=[];seen=set()
 cards=list(s.select('.search-tab-content-item'))+list(s.select('article.event-card'))+list(s.select('.event-item'))
 for c in cards:
  a=c.select_one('a.item-title') or c.select_one('a.title') or c.select_one('a[href*="/event/"]')
  raw=txt(c.select_one('.item-data') or c.select_one('.time') or c.select_one('.date'))
  loc=txt(c.select_one('.item-dress') or c.select_one('.address') or c.select_one('.location'))
  if not a or not a.get('href'):continue
  start,end,precision=date_range(raw);link=urllib.parse.urljoin(url,a['href'])
  if link in seen:continue
  seen.add(link)
  mid=re.search(r'/event/(\d+)',link)
  e=event('huodongxing',txt(a),start,end,loc or '上海（地点待核验）',link,'活动行公开发布',url,precision,raw,event_id=mid[1] if mid else None)
  if re.search(r'招商|峰会|大会|论坛|创业|投融资',e['name']):e['issues'].append('outside_scope')
  # Tag-filtered lists (动漫/cosplay) inherit hint; never override commercial/out-of-scope rows.
  if 'outside_scope' not in e['issues']:
   if category_hint=='二次元':
    e['category']='二次元'
   elif category_hint and e['category'] in ('兴趣聚会','游戏同好'):
    e['category']=category_hint
  if not loc:e['issues'].append('missing_location')
  if e['category']=='兴趣聚会':e['issues'].append('category_unconfirmed')
  out.append(e)
 return out

ADAPTERS={'huodongxing':parse_huodongxing,'meetup':parse_meetup,'library':parse_library,'douban':parse_douban,'museum':parse_museum,'gov':parse_gov,'arena':parse_arena,'artsbird_detail':parse_arts_detail,'huangpu':parse_huangpu,'huangpu_detail':parse_huangpu_detail,'venue_browser':parse_venue_browser}

def validate(e):
 issues=list(e.get('issues',[]))
 if not e.get('start'):issues.append('missing_date')
 if not e.get('location'):issues.append('missing_location')
 if not e.get('name'):issues.append('missing_title')
 if e.get('start') and e.get('end') and e['end']<e['start']:issues.append('date_order')
 if e.get('precision')=='conflict':issues.append('date_conflict')
 if e['source'] in ['meetup','douban'] and re.search(r'黄山|宏村|松花湖|lake songhua|九华山|婺源',e['name'],re.I):issues.append('outside_shanghai_destination')
 if e['source']=='museum' and not re.fullmatch(r'\d{4}-\d{2}-\d{2}~\d{4}-\d{2}-\d{2}',e.get('rawDate','')):issues.append('promotional_duplicate')
 if e['source']=='meetup' and e.get('start'):
  weekday=dt.date.fromisoformat(e['start'][:10]).weekday()
  names=['monday','tuesday','wednesday','thursday','friday','saturday','sunday']
  mentioned=[i for i,w in enumerate(names) if re.search(r'\b'+w+r'\b',e['name'],re.I)]
  if mentioned and weekday not in mentioned:issues.append('title_weekday_conflict')
  named_date=re.search(r'(\d{1,2})月(\d{1,2})',e['name'])
  if named_date and (int(named_date[1]),int(named_date[2]))!=(int(e['start'][5:7]),int(e['start'][8:10])):issues.append('title_date_conflict')
 if e['source'] in ['douban'] and not re.search('上海',e.get('location','')):issues.append('city_unconfirmed')
 if re.search(r'线上|在线活动|online',e.get('location',''),re.I):issues.append('online')
 if e.get('start') and e['start'][:10]>(TODAY+dt.timedelta(days=365)).isoformat():issues.append('too_far_future')
 return sorted(set(issues))

def init_db(path):
 return ops_init_db(path)

def upsert_records(db, rows):
 unique={}
 for e in rows:
  old=unique.get(e['id'])
  if not old or (len(e['issues']),-len(e.get('location',''))) < (len(old['issues']),-len(old.get('location',''))):unique[e['id']]=e
  if old and old.get('start') and e.get('start') and old['start']!=e['start']:
   unique[e['id']]['issues']=sorted(set(unique[e['id']]['issues']+['time_observation_conflict']))
 for e in unique.values():
  payload=json.dumps(e,ensure_ascii=False,sort_keys=True);stable={k:v for k,v in e.items() if k!='checkedAt'};h=sha(json.dumps(stable,ensure_ascii=False,sort_keys=True));old=db.execute('SELECT hash FROM records WHERE id=?',(e['id'],)).fetchone()
  if not old or old[0]!=h:db.execute('INSERT INTO revisions(event_id,observed_at,payload) VALUES(?,?,?)',(e['id'],NOW,payload))
  first=old[0] if old else None
  # Preserve first_seen on update.
  existing=db.execute('SELECT first_seen FROM records WHERE id=?',(e['id'],)).fetchone()
  first_seen=existing[0] if existing else NOW
  db.execute('INSERT INTO records VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,hash=excluded.hash,last_seen=excluded.last_seen',(e['id'],e['source'],payload,h,first_seen,e['checkedAt']))
 db.commit();return unique

def publish_catalog(db, out_path, health, requests_count, decisions_path, unique_count=0, duplicate_obs=0, observed_ids=None):
 ensure_schema(db)
 prior=[json.loads(r[0]) for r in db.execute('SELECT payload FROM records')]
 previous_pub=[]
 if out_path.exists():
  try:previous_pub=json.loads(out_path.read_text()).get('events') or []
  except Exception:previous_pub=[]
 previous_by_id={e['id']:e for e in previous_pub}
 published=[];queue=[];fingerprints=set();duplicates=[]
 for e in sorted(prior,key=lambda x:(0 if x['source']in ['museum','arena','artsbird','gov','library','huangpu_detail'] else 1,x['id'])):
  e['issues']=validate(e)
  if detect_explicit_cancel([e]):
   e['issues']=sorted(set(e['issues']+['cancelled_by_source']));queue.append(e);continue
  if e['issues']:queue.append(e);continue
  end=(e.get('end') or e['start'] or '')[:10]
  if not end or end<TODAY.isoformat():continue
  if e.get('end') and 'T' in e['end'] and e.get('precision')=='minute' and dt.datetime.fromisoformat(e['end'])<dt.datetime.now(TZ):continue
  if (dt.datetime.now(TZ)-dt.datetime.fromisoformat(e['checkedAt'])).total_seconds()>72*3600:queue.append(dict(e,issues=['stale_source']));continue
  fp=fingerprint(e)
  if fp in fingerprints:duplicates.append(e['id']);continue
  fingerprints.add(fp);published.append(e)
 decisions=load_decisions(decisions_path)
 sync_decisions_to_db(db,decisions)
 published,queue=apply_review(published,queue,decisions)
 for i,e in enumerate(published):
  if near_term_stale([e]):
   note=(e.get('note') or '')
   if '请以原站为准' not in note:
    note+=' 临近开场且超过24小时未核验，请以原站为准。'
   published[i]=dict(e,note=note,verifyWithSource=True)
 published,archived=archive_expired(published)
 published.sort(key=lambda e:e['start']);groups={}
 for e in published:
  gid=e['source']+'-'+sha(e['groupUrl']+'|'+e['groupName']);e['group']=gid
  if gid not in groups:groups[gid]={'id':gid,'name':e['groupName'],'zh':'公开活动来源，具体参与要求见原站','category':e['category'],'district':e['district'],'languages':'未说明','frequency':'按原站发布的具体场次','price':'按具体活动说明','beginner':False,'status':'有公开场次','color':{'文化展览':'mint','演出娱乐':'lavender','亲子体验':'peach','二次元':'lavender'}.get(e['category'],'sky'),'art':{'语言交换':'talk','跑步户外':'run','游戏同好':'game','桌游棋类':'go','二次元':'anime'}.get(e['category'],'chess'),'description':'已从公开页面提取活动事实，保留原站链接供核对。','url':e['groupUrl'],'source':e['sourceLabel'],'evidence':'列表与场次按采集时间核验；不承诺实际举办或剩余名额。','tags':[e['category']],'checkedAt':NOW[:10],'kind':'community' if e['source']=='meetup' else 'institution','categories':[]}
  groups[gid]['categories']=sorted(set(groups[gid]['categories']+[e['category']]))
  groups[gid]['beginner']=groups[gid]['beginner'] or bool(e.get('beginner'))
 model=build_canonical(published,NOW);persist_canonical(db,model,NOW,source_rows=published)
 dups=duplicate_candidates(prior)
 for d in dups:
  db.execute('INSERT INTO duplicate_candidates(id,left_id,right_id,score,decision,payload) VALUES(?,?,?,?,?,?) ON CONFLICT(id) DO UPDATE SET score=excluded.score,payload=excluded.payload',(d['id'],d['a'],d['b'],d['title_similarity'],d['decision'],json.dumps(d,ensure_ascii=False)))
 observed=set(observed_ids or [e['id'] for e in published])
 mark_presence(db,sorted(observed))
 miss=missing_two_rounds(db,[e['id'] for e in previous_pub],{e['id'] for e in published})
 changes=detect_reschedules(previous_by_id,published)+detect_explicit_cancel(prior)
 for eid in miss:
  old=previous_by_id.get(eid) or {'id':eid}
  changes.append({'id':'miss-'+eid,'kind':'suspected_delisted','eventId':eid,'name':old.get('name'),'url':old.get('url'),'note':'连续两轮列表未见；不自动取消，需查详情或联系投稿者。'})
  queue.append(dict(old,issues=sorted(set((old.get('issues') or [])+['suspected_delisted']))))
 alerts=source_health_alerts(db,health or [])
 persist_changes(db,changes,NOW)
 write_change_feed(out_path.parent/'change-feed.json',changes,alerts,NOW)
 db.commit()
 stats={'published':len(published),'archived':len(archived),'groups':len(groups),'reviewQueue':len(queue),'duplicatesRemoved':len(duplicates),'parsedUnique':unique_count or len(prior),'duplicateObservations':duplicate_obs,'duplicateCandidates':len(dups),'canonicalEvents':len(model['canonicalEvents']),'occurrences':len(model['occurrences']),'changes':len(changes),'alerts':len(alerts),'bySource':{},'byCategory':{},'requests':requests_count}
 for e in published:
  stats['bySource'][e['sourceLabel']]=stats['bySource'].get(e['sourceLabel'],0)+1;stats['byCategory'][e['category']]=stats['byCategory'].get(e['category'],0)+1
 data={'checkedAt':max((h['checkedAt']for h in health if h.get('status')=='ok'),default=NOW),'processedAt':NOW,'groups':list(groups.values()),'events':published,'sources':health,'stats':stats,'schemaVersion':4,'canonicalEvents':model['canonicalEvents'],'occurrences':model['occurrences'],'offers':model['offers'],'venues':model['venues'],'duplicateCandidates':dups,'changeFeed':changes,'alerts':alerts,'acceptance':acceptance_report({'events':published,'processedAt':NOW})}
 if out_path.exists():
  previous=json.loads(out_path.read_text())
  if len(previous.get('events',[]))>=20 and len(published)<len(previous['events'])*0.5:raise RuntimeError('Large catalog reduction blocked; previous catalog preserved for review')
 out_path.parent.mkdir(parents=True,exist_ok=True);tmp=out_path.with_suffix('.tmp');tmp.write_text(json.dumps(data,ensure_ascii=False,indent=2));os.replace(tmp,out_path)
 report={'at':NOW,'stats':stats,'sources':health,'reviewQueue':[{'id':e['id'],'name':e['name'],'issues':e['issues'],'source':e.get('sourceLabel'),'url':e.get('url'),'start':e.get('start'),'location':e.get('location'),'reviewStatus':e.get('reviewStatus')} for e in queue],'duplicatesRemoved':duplicates,'duplicateCandidates':dups,'changes':changes,'alerts':alerts,'hardBlockCodes':sorted(HARD_BLOCK),'archivedCount':len(archived)}
 (out_path.parent/'collection-report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
 return stats,report

def fetch_body(src, cache_dir, fetch, max_requests, state, db):
 cache=cache_dir/(src['key']+'.html')
 if not fetch:
  if not cache.exists():raise ValueError('no cached page')
  return cache.read_text()
 if state['requests']>=max_requests:raise ValueError('request budget exhausted')
 origin=urllib.parse.urlsplit(src['url']);base=origin.scheme+'://'+origin.netloc
 if base in state['blocked']:raise ValueError('domain paused: '+state['blocked'][base])
 def download(url, extra_headers=None, attempt=0):
  delay=max(0,3+(__import__('random').random())-(time.monotonic()-state['last'].get(base,0)));time.sleep(delay);state['requests']+=1
  headers={
   'User-Agent':UA,
   # Browser-like Accept: some hosts (e.g. 活动行) return HTTP 406 for narrow Accept.
   'Accept':'text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8',
   'Accept-Language':'zh-CN,zh;q=0.9,en;q=0.8',
  }
  if extra_headers:headers.update(extra_headers)
  try:
   with urllib.request.urlopen(urllib.request.Request(url,headers=headers),timeout=20) as response:
    if urllib.parse.urlsplit(response.url).hostname!=origin.hostname:raise ValueError('cross-domain redirect stopped')
    body=response.read(4_000_001)
    if len(body)>4_000_000:raise ValueError('response exceeds limit')
    meta={'etag':response.headers.get('ETag'),'last_modified':response.headers.get('Last-Modified'),'status':response.status}
    return body.decode('utf-8-sig'), meta
  except urllib.error.HTTPError as e:
   if e.code==304:
    return cache.read_text() if cache.exists() else '', {'status':304}
   if e.code in (500,502,503,504) and attempt<2:
    time.sleep(30 if attempt==0 else 120);return download(url,extra_headers,attempt+1)
   if e.code==429:
    retry=e.headers.get('Retry-After');raise ValueError('HTTP Error 429 Retry-After='+(retry or 'none'))
   raise
  finally:state['last'][base]=time.monotonic()
 if base not in state['robots']:
  try:
   body,_=download(base+'/robots.txt')
   if '<html' in body.lower() or not re.search(r'user-agent\s*:',body,re.I):raise ValueError('invalid robots response')
   rob=urllib.robotparser.RobotFileParser();rob.parse(body.splitlines());state['robots'][base]=rob
  except urllib.error.HTTPError as e:
   if e.code==404 and src.get('robots_missing_reviewed'):state['robots'][base]=None
   else:raise
 rob=state['robots'][base]
 if rob and not rob.can_fetch(UA,src['url']):raise ValueError('robots disallows path')
 cached=db.execute('SELECT etag,last_modified FROM http_cache WHERE url=?',(src['url'],)).fetchone() if db else None
 extra={}
 if cached and cached[0]:extra['If-None-Match']=cached[0]
 if cached and cached[1]:extra['If-Modified-Since']=cached[1]
 body,meta=download(src['url'],extra)
 if meta.get('status')==304 and cache.exists():
  return cache.read_text()
 if re.search(r'<title[^>]*>[^<]*(验证码|Access Denied|Just a moment|访问验证)',body,re.I):raise ValueError('challenge detected')
 cache.write_text(body)
 if db:
  db.execute('INSERT INTO http_cache(url,etag,last_modified,body_hash,updated_at) VALUES(?,?,?,?,?) ON CONFLICT(url) DO UPDATE SET etag=excluded.etag,last_modified=excluded.last_modified,body_hash=excluded.body_hash,updated_at=excluded.updated_at',(src['url'],meta.get('etag'),meta.get('last_modified'),sha(body),NOW))
  db.commit()
 return body

def fetch_detail(url, cache_dir, key, fetch, max_requests, state, db, src_meta):
 """Fetch a same-host detail page into a dedicated cache file."""
 cache=cache_dir/(key+'.html')
 if not fetch:
  if cache.exists():return cache.read_text()
  # Offline fixture fallback for huangpu details in tests/dev.
  fix=ROOT/'collector/fixtures/huangpu-detail.html'
  if 'huangpu' in key and fix.exists():return fix.read_text()
  raise ValueError('no cached detail page')
 detail_src=dict(src_meta,key=key,url=url)
 return fetch_body(detail_src,cache_dir,True,max_requests,state,db)

def run_adapter(src, body):
 soup=BeautifulSoup(body,'html.parser')
 adapter=src['adapter']
 if adapter=='huodongxing':
  return parse_huodongxing(soup,src['url'],category_hint=src.get('category_hint'))
 if adapter=='huangpu_detail':
  return parse_huangpu_detail(soup,src['url'])
 return ADAPTERS[adapter](soup,src['url'])

def run_collect(args):
 args.cache.mkdir(parents=True,exist_ok=True)
 registry=json.loads((args.config or (ROOT/'collector/sources.json')).read_text())
 registry=filter_registry(registry, honor_slots=getattr(args,'honor_slots',False))
 db=init_db(args.db);ensure_schema(db);allrows=[];health=[];state={'requests':0,'last':{},'robots':{},'blocked':{},'browser':0}
 allow_browser=bool(getattr(args,'browser',False))
 if args.fetch:
  ok,used=budget_take(db,0,getattr(args,'daily_budget',200))
  if not ok:raise SystemExit(json.dumps({'error':'daily_budget_exhausted','used':used},ensure_ascii=False))
 for src in registry:
  try:
   cache_path=args.cache/(src['key']+'.html')
   if src.get('render')=='playwright':
    body=browser_mod.load_or_render(src,cache_path,args.fetch,allow_browser)
    state['browser']+=1
    state['requests']+=1
   else:
    body=fetch_body(src,args.cache,args.fetch,args.max_requests,state,db if args.fetch else None)
   rows=run_adapter(src,body)
   # Follow detail pages for clue sources (budget-limited).
   if src.get('follow_details') and rows:
    detail_budget=int(src.get('max_requests_per_run') or 5)
    followed=[];seen=set()
    for clue in rows:
     if detail_budget<=0:followed.append(clue);continue
     detail_url=clue.get('detailUrl') or clue.get('url')
     if not detail_url or detail_url in seen:followed.append(clue);continue
     seen.add(detail_url)
     dkey=src['key']+'-detail-'+sha(detail_url)
     try:
      dbody=fetch_detail(detail_url,args.cache,dkey,args.fetch,args.max_requests,state,db if args.fetch else None,src)
      detail_rows=parse_huangpu_detail(BeautifulSoup(dbody,'html.parser'),detail_url,clue=clue)
      detail_budget-=1
      if detail_rows:followed.extend(detail_rows)
      else:followed.append(clue)
     except Exception:
      followed.append(clue)
    rows=followed
   if not rows:raise ValueError('EMPTY_RESULT: no supported event fields')
   observation=dt.datetime.fromtimestamp(cache_path.stat().st_mtime,TZ).isoformat(timespec='seconds') if cache_path.exists() else NOW
   missing_core=0
   for e in rows:
    e['fetchedFrom']=src['url'];e['checkedAt']=observation;e['issues']=validate(e);allrows.append(e)
    if not e.get('start') or not e.get('location') or not e.get('name'):missing_core+=1
   health.append({'id':src['key'],'name':src.get('name') or LABELS.get(src['adapter'],src['adapter']),'url':src['url'],'status':'ok','parsed':len(rows),'checkedAt':observation,'coreMissingRate':round(missing_core/max(len(rows),1),3)})
  except Exception as exc:
   if args.fetch and ('HTTP Error 403' in str(exc) or 'HTTP Error 429' in str(exc) or 'robots' in str(exc) or 'Remote end closed' in str(exc) or 'challenge' in str(exc)):
    parsed=urllib.parse.urlsplit(src['url']);state['blocked'][parsed.scheme+'://'+parsed.netloc]=str(exc)
   health.append({'id':src['key'],'name':src.get('name',src['adapter']),'url':src['url'],'status':'failed','parsed':0,'error':str(exc),'checkedAt':NOW})
 for h in health:db.execute('INSERT INTO runs(at,source,url,status,count,error) VALUES(?,?,?,?,?,?)',(NOW,h['id'],h['url'],h['status'],h['parsed'],h.get('error')))
 if args.fetch and state['requests']:
  budget_take(db,state['requests'],getattr(args,'daily_budget',200))
 try:
  unique=upsert_records(db,allrows)
  decisions_path=args.decisions or (ROOT/'public/review-decisions.json')
  stats,_=publish_catalog(db,args.out,health,state['requests'],decisions_path,unique_count=len(unique),duplicate_obs=len(allrows)-len(unique),observed_ids=[e['id'] for e in allrows])
  print(json.dumps(stats,ensure_ascii=False));return stats
 finally:
  db.close()

def cmd_import_json(args):
 db=init_db(args.db)
 try:
  rows=json.loads(Path(args.path).read_text())
  if not isinstance(rows,list):raise SystemExit('JSON must be an array')
  converted=[submission_to_event(r,event,validate,NOW,VERSION) for r in rows]
  unique=upsert_records(db,converted)
  for e in converted:db.execute('INSERT INTO runs(at,source,url,status,count,error) VALUES(?,?,?,?,?,?)',(NOW,'organizer_submission',e['url'],'imported',1,None))
  db.commit()
  if args.publish:
   stats,_=publish_catalog(db,args.out,[],0,args.decisions or (ROOT/'public/review-decisions.json'),unique_count=len(unique))
   print(json.dumps({'imported':len(converted),'stats':stats},ensure_ascii=False))
  else:
   print(json.dumps({'imported':len(converted),'queued_for_review':len(converted),'note':'run collect without --fetch or pass --publish to refresh catalog'},ensure_ascii=False))
 finally:
  db.close()

def cmd_import_ai(args):
 db=init_db(args.db)
 try:
  payload=json.loads(Path(args.path).read_text())
  converted=ai_candidates_to_events(payload,event,validate,NOW,VERSION)
  unique=upsert_records(db,converted)
  for e in converted:db.execute('INSERT INTO runs(at,source,url,status,count,error) VALUES(?,?,?,?,?,?)',(NOW,'ai_extract',e['url'],'imported',1,'review_only'))
  db.commit()
  print(json.dumps({'imported':len(converted),'unique':len(unique),'note':'AI candidates remain in review queue until approved'},ensure_ascii=False))
 finally:
  db.close()

def cmd_decide(args):
  path=args.decisions or (ROOT/'public/review-decisions.json')
  decisions=load_decisions(path)
  row={'id':args.id,'action':args.action,'at':NOW,'by':args.by,'note':args.note or ''}
  if args.action=='merge':
    ids=[x.strip() for x in args.id.split(',') if x.strip()]
    if len(ids)<2:raise SystemExit('merge requires comma-separated ids')
    row={'type':'merge','ids':ids,'canonicalId':args.canonical or ids[0],'action':'merge','at':NOW,'by':args.by,'note':args.note or ''}
    decisions['merge:'+'|'.join(sorted(ids))]=row
  elif args.action=='unmerge':
    ids=[x.strip() for x in args.id.split(',') if x.strip()]
    key='merge:'+'|'.join(sorted(ids));row={'type':'merge','ids':ids,'action':'unmerge','at':NOW,'by':args.by};decisions[key]=row
  else:
    decisions[args.id]=row
  save_decisions(path,decisions)
  if args.db and args.out:
    db=init_db(args.db)
    try:
      stats,_=publish_catalog(db,args.out,[],0,path)
      print(json.dumps({'decision':row,'stats':stats},ensure_ascii=False))
    finally:
      db.close()
  else:
    print(json.dumps({'decision':row,'saved':str(path)},ensure_ascii=False))

def cmd_export_board(args):
  report_path=args.report or (ROOT/'public/collection-report.json')
  decisions_path=args.decisions or (ROOT/'public/review-decisions.json')
  out=args.board or (ROOT/'public/review-board.json')
  report=json.loads(report_path.read_text()) if report_path.exists() else {'reviewQueue':[],'duplicateCandidates':[],'stats':{}}
  board={
    'exportedAt':NOW,
    'stats':report.get('stats',{}),
    'reviewQueue':report.get('reviewQueue',[]),
    'duplicateCandidates':report.get('duplicateCandidates',[]),
    'decisions':list(load_decisions(decisions_path).values()),
    'instructions':'在 review.html 中审核后下载 decisions，覆盖 public/review-decisions.json，再执行 collect.py run 重发布。',
  }
  out.parent.mkdir(parents=True,exist_ok=True)
  out.write_text(json.dumps(board,ensure_ascii=False,indent=2))
  print(json.dumps({'board':str(out),'queue':len(board['reviewQueue']),'duplicates':len(board['duplicateCandidates']),'decisions':len(board['decisions'])},ensure_ascii=False))

def cmd_schedule(args):
 lock_path=args.lock or (ROOT/'.local/collect.lock');lock_path.parent.mkdir(parents=True,exist_ok=True)
 fh=open(lock_path,'w')
 try:
  fcntl.flock(fh,fcntl.LOCK_EX|fcntl.LOCK_NB)
 except BlockingIOError:
  raise SystemExit(json.dumps({'error':'another_collect_running','lock':str(lock_path)}))
 holder='pid-'+str(os.getpid());db=init_db(args.db);slot=args.slot or dt.datetime.now(TZ).strftime('%Y-%m-%dT%H:%M')
 if not acquire_lock(db,slot,holder):
  raise SystemExit(json.dumps({'error':'schedule_slot_busy','slot':slot}))
 try:
  args.honor_slots=True;args.fetch=True
  return run_collect(args)
 finally:
  try:
   release_lock(db,slot,holder)
  finally:
   db.close();fcntl.flock(fh,fcntl.LOCK_UN);fh.close()

def cmd_cleanup(args):
  print(json.dumps(cleanup_cache(args.cache, keep_days=args.days), ensure_ascii=False))

def cmd_acceptance(args):
  catalog=json.loads(Path(args.out).read_text()) if Path(args.out).exists() else {'events':[]}
  report=acceptance_report(catalog)
  out=args.report or (ROOT/'public/acceptance-report.json')
  out.parent.mkdir(parents=True,exist_ok=True)
  out.write_text(json.dumps(report,ensure_ascii=False,indent=2))
  print(json.dumps(report,ensure_ascii=False))

def cmd_verify_upcoming(args):
  catalog=json.loads(Path(args.out).read_text()) if Path(args.out).exists() else {'events':[]}
  flagged=near_term_stale(catalog.get('events') or [])
  out=args.report or (ROOT/'public/upcoming-verify.json')
  payload={'at':NOW,'count':len(flagged),'events':[{'id':e['id'],'name':e.get('name'),'start':e.get('start'),'url':e.get('url'),'checkedAt':e.get('checkedAt')} for e in flagged]}
  out.write_text(json.dumps(payload,ensure_ascii=False,indent=2))
  print(json.dumps({'upcomingVerify':len(flagged),'report':str(out)},ensure_ascii=False))

def cmd_serve_review(args):
  from review_server import serve
  serve(host=args.host, port=args.port, root=ROOT, db=args.db, out=args.out, decisions=args.decisions)

def build_parser():
 p=argparse.ArgumentParser(prog='collect.py')
 sub=p.add_subparsers(dest='cmd')
 def add_common(sp):
  sp.add_argument('--cache',type=Path,default=ROOT/'.local/cache')
  sp.add_argument('--out',type=Path,default=ROOT/'public/catalog.json')
  sp.add_argument('--db',type=Path,default=ROOT/'.local/events.sqlite')
  sp.add_argument('--decisions',type=Path,default=ROOT/'public/review-decisions.json')
  sp.add_argument('--config',type=Path,default=ROOT/'collector/sources.json')
  sp.add_argument('--max-requests',type=int,default=60)
  sp.add_argument('--daily-budget',type=int,default=200)
 run_p=sub.add_parser('run',help='Collect sources and publish catalog');add_common(run_p);run_p.add_argument('--fetch',action='store_true');run_p.add_argument('--honor-slots',action='store_true');run_p.add_argument('--browser',action='store_true',help='Allow Playwright render sources')
 sch=sub.add_parser('schedule',help='Locked scheduled collect with slot filter');add_common(sch);sch.add_argument('--slot');sch.add_argument('--lock',type=Path);sch.add_argument('--browser',action='store_true')
 imp=sub.add_parser('import-json',help='Import organizer submissions');add_common(imp);imp.add_argument('path',type=Path);imp.add_argument('--publish',action='store_true')
 ai=sub.add_parser('import-ai',help='Import AI extract candidates into review');add_common(ai);ai.add_argument('path',type=Path)
 dec=sub.add_parser('decide',help='Record approve/reject/hold/merge decision');add_common(dec);dec.add_argument('--id',required=True);dec.add_argument('--action',required=True,choices=['approve','reject','hold','merge','unmerge']);dec.add_argument('--by',default='editor');dec.add_argument('--note',default='');dec.add_argument('--canonical',default='')
 board=sub.add_parser('export-board',help='Export review board JSON for review.html');add_common(board);board.add_argument('--report',type=Path);board.add_argument('--board',type=Path)
 clean=sub.add_parser('cleanup-cache',help='Delete HTML cache older than N days');add_common(clean);clean.add_argument('--days',type=int,default=7)
 acc=sub.add_parser('acceptance',help='Write structural acceptance report vs plan B targets');add_common(acc);acc.add_argument('--report',type=Path)
 up=sub.add_parser('verify-upcoming',help='List near-48h events needing source recheck');add_common(up);up.add_argument('--report',type=Path)
 srv=sub.add_parser('serve-review',help='Localhost review API for editors (127.0.0.1 only)');add_common(srv);srv.add_argument('--host',default='127.0.0.1');srv.add_argument('--port',type=int,default=8787)
 return p

def main(argv=None):
 argv=list(sys.argv[1:] if argv is None else argv)
 # Backward compatible: collect.py --cache x --db y [--fetch]
 if argv and argv[0].startswith('-'):
  argv=['run']+argv
 p=build_parser();args=p.parse_args(argv)
 if not args.cmd:p.print_help();return
 if args.cmd=='run':return run_collect(args)
 if args.cmd=='schedule':return cmd_schedule(args)
 if args.cmd=='import-json':return cmd_import_json(args)
 if args.cmd=='import-ai':return cmd_import_ai(args)
 if args.cmd=='decide':return cmd_decide(args)
 if args.cmd=='export-board':return cmd_export_board(args)
 if args.cmd=='cleanup-cache':return cmd_cleanup(args)
 if args.cmd=='acceptance':return cmd_acceptance(args)
 if args.cmd=='verify-upcoming':return cmd_verify_upcoming(args)
 if args.cmd=='serve-review':return cmd_serve_review(args)

if __name__=='__main__':main()
