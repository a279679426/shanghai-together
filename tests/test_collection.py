import importlib.util,json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
from bs4 import BeautifulSoup
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('pipeline',ROOT/'collector/collect.py');m=importlib.util.module_from_spec(spec);spec.loader.exec_module(m)
class CollectionTests(unittest.TestCase):
 def base(self):return m.event('meetup','Shanghai reading group','2026-11-06T19:00:00+08:00','2026-11-06T21:00:00+08:00','Shanghai 325 Chang Le Lu','https://www.meetup.com/test/events/123/','Test group',event_id='123')
 def test_date_only_keeps_precision(self):
  a,b,p=m.date_range('2026.11.6-8');self.assertEqual((a,b,p),('2026-11-06','2026-11-08','date_range'))
 def test_library_cross_month(self):
  self.assertEqual(m.date_range('2026年08月03日 - 11月30日23:59')[:2],('2026-08-03','2026-11-30'))
 def test_minute_range(self):
  a,b,p=m.date_range('2026年11月06日19:00 - 21:00');self.assertEqual(p,'minute');self.assertTrue(a.endswith('+08:00'))
 def test_unknown_not_free(self):self.assertEqual(self.base()['price'],'费用未说明')
 def test_tracking_removed(self):self.assertEqual(m.urlclean('https://www.meetup.com/x/events/1/?eventOrigin=x'),'https://www.meetup.com/x/events/1/')
 def test_title_contacts_removed(self):self.assertNotIn('secret',m.event('meetup','读书 微信：secret','2026-11-06',None,'上海','https://example.org','g')['name'])
 def test_weekday_conflict_quarantined(self):
  e=self.base();e['name']='Tuesday social badminton';self.assertIn('title_weekday_conflict',m.validate(e))
 def test_outside_city_destination(self):
  e=self.base();e['source']='douban';e['name']='相约黄山宏村';self.assertIn('outside_shanghai_destination',m.validate(e))
 def test_museum_hero_excluded(self):
  e=self.base();e['source']='museum';e['rawDate']='展期：2026-07-09~2027-11-14，欢迎参观';self.assertIn('promotional_duplicate',m.validate(e))
 def test_missing_location_quarantined(self):
  e=self.base();e['location']='';self.assertIn('missing_location',m.validate(e))
 def test_parent_child_kept_separate(self):
  s=BeautifulSoup('<div id="ivs_content">活动名称：亲子手作\n活动地址：上海虹口测试馆\n活动时间：11月7日（周六）14:00-15:00\n（适合：6周岁以上亲子）</div>','html.parser');e=m.parse_gov(s,'https://www.shanghai.gov.cn/test')[0];self.assertEqual(e['category'],'亲子体验')
 def test_invalid_weekday_in_government(self):
  s=BeautifulSoup('<div id="ivs_content">活动名称：手工\n活动地址：上海测试馆\n活动时间：11月7日（周日）14:00-15:00</div>','html.parser');self.assertIn('weekday_conflict',m.parse_gov(s,'https://www.shanghai.gov.cn/test')[0]['issues'])
 def test_online_meetup_excluded(self):
  x={'props':{'title':'Online reading','dateTime':'2026-11-06T19:00:00+08:00','eventUrl':'https://www.meetup.com/test/events/1/','isOnline':True,'venue':None}}
  s=BeautifulSoup('<script id="__NEXT_DATA__" type="application/json">'+json.dumps(x)+'</script>','html.parser');self.assertIn('online',m.parse_meetup(s,'https://www.meetup.com/find/')[0]['issues'])
 def test_catalog_integrity(self):
  d=json.loads((ROOT/'public/catalog.json').read_text());ids=[e['id']for e in d['events']];self.assertEqual(len(ids),len(set(ids)));self.assertGreater(len(ids),50)
  groups={g['id']for g in d['groups']}
  for e in d['events']:
   self.assertIn(e['group'],groups);self.assertEqual(e['issues'],[]);self.assertTrue(e['url'].startswith('https://'));self.assertTrue(e['location']);self.assertTrue(e['start'])
 def test_price_dates_not_invented(self):
  d=json.loads((ROOT/'public/catalog.json').read_text())
  for e in d['events']:
   if e['precision']in ['date','date_range']:self.assertNotIn('T',e['start'])
 def test_same_day_different_sessions_kept(self):
  a=self.base();b=dict(a,start='2026-11-06T14:00:00+08:00');self.assertNotEqual(m.fingerprint(a),m.fingerprint(b))
 def test_known_source_count(self):
  d=json.loads((ROOT/'public/catalog.json').read_text());self.assertGreaterEqual(len(d['stats']['bySource']),6);self.assertEqual(sum(d['stats']['bySource'].values()),len(d['events']))
if __name__=='__main__':unittest.main()
