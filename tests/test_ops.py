import importlib.util,json,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def load(name, path):
  spec=importlib.util.spec_from_file_location(name,path);mod=importlib.util.module_from_spec(spec);spec.loader.exec_module(mod);return mod
ops=load('ops',ROOT/'collector/ops.py')
collect=load('pipeline',ROOT/'collector/collect.py')

class OpsTests(unittest.TestCase):
  def sample(self, **kw):
    base=collect.event('meetup','Shanghai board game night','2026-11-08T19:00:00+08:00','2026-11-08T21:00:00+08:00','上海市徐汇区测试路1号','https://www.meetup.com/test/events/1/','Board group',event_id='1',category='桌游棋类')
    base.update(kw);base['issues']=collect.validate(base);return base

  def test_duplicate_candidate_same_day_location(self):
    a=self.sample();b=self.sample(id='douban-2',source='douban',sourceLabel='豆瓣',name='Shanghai board game night!!',url='https://shanghai.douban.com/event/2/')
    pairs=ops.duplicate_candidates([a,b]);self.assertEqual(len(pairs),1);self.assertGreaterEqual(pairs[0]['title_similarity'],0.88)

  def test_duplicate_skips_different_day(self):
    a=self.sample();b=self.sample(id='douban-2',source='douban',start='2026-11-09T19:00:00+08:00',end='2026-11-09T21:00:00+08:00')
    self.assertEqual(ops.duplicate_candidates([a,b]),[])

  def test_apply_review_approve_and_reject(self):
    good=self.sample(issues=[]);bad=self.sample(id='x2',issues=['missing_location']);blocked=self.sample(id='x3',issues=['online'])
    decisions={'x2':{'id':'x2','action':'approve'},'x3':{'id':'x3','action':'approve'},good['id']:{'id':good['id'],'action':'reject'}}
    pub,queue=ops.apply_review([good],[bad,blocked],decisions)
    ids={e['id'] for e in pub}
    self.assertNotIn(good['id'],ids);self.assertIn('x2',ids);self.assertTrue(any(e['id']=='x3' and 'approve_blocked_hard_issue' in e['issues'] for e in queue))

  def test_canonical_model(self):
    e=self.sample(issues=[]);model=ops.build_canonical([e],'2026-11-05T12:00:00+08:00')
    self.assertEqual(len(model['canonicalEvents']),1);self.assertEqual(len(model['occurrences']),1);self.assertEqual(len(model['offers']),1);self.assertEqual(len(model['venues']),1)

  def test_submission_category_map(self):
    row={'source':'organizer_submission','source_record_id':'s1','title':'测试读书会','location_raw':'上海市黄浦区测试','start_at':'2026-11-08T14:00:00+08:00','source_url':'https://example.org/a','category':'social'}
    e=ops.submission_to_event(row,collect.event,collect.validate,'2026-11-05T12:00:00+08:00','0.3.0')
    self.assertEqual(e['category'],'兴趣聚会');self.assertIn('submission_unverified',e['issues'])

  def test_huangpu_and_huodongxing_fixtures(self):
    from bs4 import BeautifulSoup
    hdx=collect.parse_huodongxing(BeautifulSoup((ROOT/'collector/fixtures/huodongxing.html').read_text(),'html.parser'),'https://www.huodongxing.com/eventlist')
    self.assertGreaterEqual(len(hdx),2)
    self.assertTrue(any('outside_scope' in e['issues'] for e in hdx))
    hp=collect.parse_huangpu(BeautifulSoup((ROOT/'collector/fixtures/huangpu.html').read_text(),'html.parser'),'https://www.hpqwhg.cn/')
    self.assertGreaterEqual(len(hp),2)
    self.assertTrue(all('detail_split_required' in e['issues'] for e in hp))

  def test_decide_and_export_board(self):
    with tempfile.TemporaryDirectory() as tmp:
      tmp=Path(tmp);db=tmp/'t.sqlite';out=tmp/'catalog.json';dec=tmp/'decisions.json';report=tmp/'collection-report.json'
      # seed via import + publish
      collect.main(['import-json',str(ROOT/'collector/fixtures/submission.json'),'--db',str(db),'--out',str(out),'--decisions',str(dec),'--publish'])
      # approve the imported submission
      payload=json.loads(out.read_text());qid=None
      # submission stays in review unless approved; decide then republish
      rows=json.loads((ROOT/'collector/fixtures/submission.json').read_text())
      rid='organizer_submission-'+rows[0]['source_record_id']
      # actual id uses source+sha or source_record_id via event_id
      import sqlite3
      con=sqlite3.connect(db)
      try:
        ids=[r[0] for r in con.execute('SELECT id FROM records')]
      finally:
        con.close()
      self.assertTrue(ids);target=ids[0]
      collect.main(['decide','--id',target,'--action','approve','--db',str(db),'--out',str(out),'--decisions',str(dec)])
      catalog=json.loads(out.read_text())
      self.assertTrue(any(e['id']==target for e in catalog['events']))
      report.write_text(json.dumps({'stats':catalog['stats'],'reviewQueue':[],'duplicateCandidates':catalog.get('duplicateCandidates',[])}))
      collect.main(['export-board','--db',str(db),'--out',str(out),'--decisions',str(dec),'--report',str(report),'--board',str(tmp/'board.json')])
      board=json.loads((tmp/'board.json').read_text());self.assertIn('decisions',board)

  def test_slot_filter(self):
    import datetime as dt
    from zoneinfo import ZoneInfo
    now=dt.datetime(2026,11,5,7,35,tzinfo=ZoneInfo('Asia/Shanghai'))
    reg=[{'key':'library','adapter':'library','slots':['07:30','19:30']},{'key':'arena','adapter':'arena','slots':['09:00','21:00'],'enabled':True}]
    keys=[s['key'] for s in ops.filter_registry(reg,now=now,honor_slots=True)]
    self.assertEqual(keys,['library'])

  def test_budget_preflight_at_cap(self):
    with tempfile.TemporaryDirectory() as tmp:
      db=ops.init_db(Path(tmp)/'b.sqlite')
      ok,_=ops.budget_take(db,200,daily_limit=200);self.assertTrue(ok)
      ok,used=ops.budget_take(db,0,daily_limit=200);self.assertFalse(ok);self.assertEqual(used,200)
      db.close()

  def test_schedule_parser_rejects_fetch_flag(self):
    with self.assertRaises(SystemExit):
      collect.build_parser().parse_args(['schedule','--fetch'])

  def test_huangpu_detail_split(self):
    from bs4 import BeautifulSoup
    detail=collect.parse_huangpu_detail(BeautifulSoup((ROOT/'collector/fixtures/huangpu-detail.html').read_text(),'html.parser'),'https://www.hpqwhg.cn/info/1001.html')
    self.assertEqual(len(detail),1)
    self.assertIn('螺钿',detail[0]['name'])
    self.assertTrue(detail[0]['start'])
    self.assertNotIn('detail_split_required',detail[0]['issues'])

  def test_venue_browser_jsonld(self):
    from bs4 import BeautifulSoup
    rows=collect.parse_venue_browser(BeautifulSoup((ROOT/'collector/fixtures/venue-ldjson.html').read_text(),'html.parser'),'https://www.shoac.com.cn/')
    self.assertTrue(any('室内乐' in e['name'] for e in rows))
    self.assertTrue(any(e.get('start') for e in rows))

  def test_lifecycle_reschedule_and_cancel(self):
    life=load('lifecycle',ROOT/'collector/lifecycle.py')
    prev={'a':{'id':'a','start':'2026-11-08T19:00:00+08:00','end':'2026-11-08T21:00:00+08:00','name':'x'}}
    cur=[{'id':'a','start':'2026-11-09T19:00:00+08:00','end':'2026-11-09T21:00:00+08:00','name':'x'}]
    ch=life.detect_reschedules(prev,cur)
    self.assertEqual(ch[0]['kind'],'rescheduled')
    cancelled=life.detect_explicit_cancel([{'id':'b','name':'本场活动取消通知','note':'','rawDate':''}])
    self.assertEqual(cancelled[0]['kind'],'cancelled')

  def test_acceptance_report_shape(self):
    life=load('lifecycle',ROOT/'collector/lifecycle.py')
    rep=life.acceptance_report({'events':[self.sample(issues=[])],'processedAt':'2026-11-05'})
    self.assertIn('targets',rep)
    self.assertIn('social_ge_20',rep['targets'])

  def test_huodongxing_category_hint(self):
    from bs4 import BeautifulSoup
    rows=collect.parse_huodongxing(BeautifulSoup((ROOT/'collector/fixtures/huodongxing.html').read_text(),'html.parser'),'https://www.huodongxing.com/eventlist',category_hint='读书手作')
    self.assertTrue(any(e['category']=='读书手作' for e in rows if '桌游' in e['name'] or '读书' in e['name'] or e['category']=='读书手作'))

  def test_anime_classify(self):
    self.assertEqual(collect.classify('上海周末二次元同好漫展交流会'),'二次元')
    self.assertEqual(collect.classify('Cosplay 拍摄约拍局'),'二次元')
    self.assertEqual(collect.classify('Anime Meetup Shanghai'),'二次元')
    self.assertEqual(collect.classify('原神线下同人展 Only'),'二次元')
    self.assertNotEqual(collect.classify('羽毛球周末局'),'二次元')

  def test_huodongxing_anime_fixture(self):
    from bs4 import BeautifulSoup
    rows=collect.parse_huodongxing(BeautifulSoup((ROOT/'collector/fixtures/huodongxing.html').read_text(),'html.parser'),'https://www.huodongxing.com/eventlist')
    anime=[e for e in rows if e['category']=='二次元']
    self.assertGreaterEqual(len(anime),1)
    self.assertTrue(any('漫展' in e['name'] or 'Cosplay' in e['name'] or '二次元' in e['name'] for e in anime))

if __name__=='__main__':unittest.main()
