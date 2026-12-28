"""Canonical model, review decisions, duplicates, scheduling helpers."""
from __future__ import annotations
import datetime as dt
import hashlib
import json
import os
import re
import sqlite3
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Shanghai')
HARD_BLOCK = {'outside_shanghai', 'outside_shanghai_destination', 'outside_scope', 'online', 'missing_title'}

SCHEMA = '''
CREATE TABLE IF NOT EXISTS records(id TEXT PRIMARY KEY,source TEXT,payload TEXT,hash TEXT,first_seen TEXT,last_seen TEXT);
CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,event_id TEXT,observed_at TEXT,payload TEXT);
CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,at TEXT,source TEXT,url TEXT,status TEXT,count INTEGER,error TEXT);
CREATE TABLE IF NOT EXISTS venues(id TEXT PRIMARY KEY,name TEXT,district TEXT,address TEXT,payload TEXT);
CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY,title TEXT,category TEXT,status TEXT,payload TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS occurrences(id TEXT PRIMARY KEY,event_id TEXT,start TEXT,end TEXT,precision TEXT,status TEXT,payload TEXT);
CREATE TABLE IF NOT EXISTS offers(id TEXT PRIMARY KEY,occurrence_id TEXT,platform TEXT,url TEXT,price TEXT,payload TEXT);
CREATE TABLE IF NOT EXISTS review_decisions(id TEXT PRIMARY KEY,action TEXT,payload TEXT,at TEXT,byline TEXT);
CREATE TABLE IF NOT EXISTS duplicate_candidates(id TEXT PRIMARY KEY,left_id TEXT,right_id TEXT,score REAL,decision TEXT,payload TEXT);
CREATE TABLE IF NOT EXISTS schedule_locks(slot TEXT PRIMARY KEY,holder TEXT,expires TEXT);
CREATE TABLE IF NOT EXISTS request_budget(day TEXT PRIMARY KEY,count INTEGER);
CREATE TABLE IF NOT EXISTS http_cache(url TEXT PRIMARY KEY,etag TEXT,last_modified TEXT,body_hash TEXT,updated_at TEXT);
CREATE TABLE IF NOT EXISTS field_evidence(id TEXT PRIMARY KEY,event_id TEXT,field TEXT,quote TEXT,observed_at TEXT,payload TEXT);
'''
CATEGORY_MAP = {
  'social': '兴趣聚会', 'culture': '文化展览', 'entertainment': '演出娱乐',
  'unclassified': '兴趣聚会', 'parent': '亲子体验', 'sports': '球类运动',
  'reading': '读书手作', 'language': '语言交换', 'boardgame': '桌游棋类',
  'anime': '二次元', 'acg': '二次元', 'cosplay': '二次元',
}

def sha(v, n=20):
  return hashlib.sha256(v.encode()).hexdigest()[:n]

def norm(v):
  return re.sub(r'\W+', '', unicodedata.normalize('NFKC', v).lower())

def init_db(path):
  path = Path(path)
  path.parent.mkdir(parents=True, exist_ok=True)
  db = sqlite3.connect(path)
  db.executescript(SCHEMA)
  try:
    from lifecycle import ensure_schema
    ensure_schema(db)
  except Exception:
    # lifecycle may be unavailable when ops is imported in isolation; collect wires it later.
    pass
  return db

def load_decisions(path: Path):
  if not path.exists():
    return {}
  data = json.loads(path.read_text())
  out = {}
  for row in data.get('decisions', []):
    if row.get('type') == 'merge':
      key = 'merge:' + '|'.join(sorted(row.get('ids') or []))
      out[key] = row
    elif row.get('id'):
      out[row['id']] = row
  return out

def save_decisions(path: Path, decisions: dict):
  path.parent.mkdir(parents=True, exist_ok=True)
  rows = list(decisions.values())
  tmp = path.with_suffix('.tmp')
  tmp.write_text(json.dumps({'updatedAt': dt.datetime.now(TZ).isoformat(timespec='seconds'), 'decisions': rows}, ensure_ascii=False, indent=2))
  os.replace(tmp, path)

def sync_decisions_to_db(db, decisions: dict):
  for row in decisions.values():
    key = row.get('id') or ('merge:' + '|'.join(sorted(row.get('ids') or [])))
    db.execute(
      'INSERT INTO review_decisions(id,action,payload,at,byline) VALUES(?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET action=excluded.action,payload=excluded.payload,at=excluded.at,byline=excluded.byline',
      (key, row.get('action', ''), json.dumps(row, ensure_ascii=False), row.get('at') or '', row.get('by') or row.get('byline') or '')
    )

def title_similarity(a, b):
  return SequenceMatcher(None, norm(a), norm(b)).ratio()

def same_day(a, b):
  sa = (a.get('start') or '')[:10]
  sb = (b.get('start') or '')[:10]
  if not sa or not sb:
    return False
  ea = (a.get('end') or a.get('start') or '')[:10]
  eb = (b.get('end') or b.get('start') or '')[:10]
  return not (ea < sb or eb < sa)

def duplicate_candidates(rows, threshold=0.88):
  """Cross-source candidates only; never auto-merge."""
  pairs = []
  items = [e for e in rows if e.get('start') and e.get('location') and e.get('name')]
  for i, a in enumerate(items):
    for b in items[i + 1:]:
      if a['source'] == b['source']:
        continue
      if not same_day(a, b):
        continue
      if norm(a['location']) != norm(b['location']):
        continue
      score = title_similarity(a['name'], b['name'])
      if score >= threshold:
        pairs.append({
          'id': sha(a['id'] + '|' + b['id']),
          'a': a['id'],
          'b': b['id'],
          'names': [a['name'], b['name']],
          'sources': [a.get('sourceLabel') or a['source'], b.get('sourceLabel') or b['source']],
          'start': (a.get('start') or '')[:10],
          'location': a['location'],
          'title_similarity': round(score, 3),
          'decision': 'manual_review',
        })
  return pairs

def acquire_lock(db, slot, holder, ttl_seconds=3600):
  now = dt.datetime.now(TZ)
  expires = (now + dt.timedelta(seconds=ttl_seconds)).isoformat(timespec='seconds')
  row = db.execute('SELECT holder,expires FROM schedule_locks WHERE slot=?', (slot,)).fetchone()
  if row and row[1] > now.isoformat(timespec='seconds') and row[0] != holder:
    return False
  db.execute(
    'INSERT INTO schedule_locks(slot,holder,expires) VALUES(?,?,?) '
    'ON CONFLICT(slot) DO UPDATE SET holder=excluded.holder,expires=excluded.expires',
    (slot, holder, expires)
  )
  db.commit()
  return True

def release_lock(db, slot, holder):
  db.execute('DELETE FROM schedule_locks WHERE slot=? AND holder=?', (slot, holder))
  db.commit()

def budget_take(db, amount, daily_limit=200):
  day = dt.datetime.now(TZ).date().isoformat()
  row = db.execute('SELECT count FROM request_budget WHERE day=?', (day,)).fetchone()
  used = row[0] if row else 0
  # amount=0 is a preflight probe: refuse when already at/over the daily cap.
  if used >= daily_limit or used + amount > daily_limit:
    return False, used
  if amount <= 0:
    return True, used
  db.execute(
    'INSERT INTO request_budget(day,count) VALUES(?,?) ON CONFLICT(day) DO UPDATE SET count=count+?',
    (day, used + amount, amount)
  )
  db.commit()
  return True, used + amount

def venue_id(location, district):
  return 'venue-' + sha(norm(location) + '|' + district)

def build_canonical(published, now_iso):
  """Map published source records into event / occurrence / offer / venue."""
  venues = {}
  events = {}
  occurrences = []
  offers = []
  for e in published:
    vid = venue_id(e['location'], e.get('district') or '')
    venues[vid] = {
      'id': vid,
      'name': e['location'],
      'district': e.get('district'),
      'address': e['location'],
      'coordinate_system': None,
      'confidence': 'raw_source',
    }
    # Group same title + venue into one canonical event; sessions stay separate occurrences.
    eid = 'event-' + sha(norm(e['name']) + '|' + vid)
    if eid not in events:
      events[eid] = {
        'id': eid,
        'title': e['name'],
        'category': e['category'],
        'city': '上海',
        'venueId': vid,
        'status': 'verified_auto',
        'sourceIds': [],
        'updatedAt': now_iso,
      }
    if e['id'] not in events[eid]['sourceIds']:
      events[eid]['sourceIds'].append(e['id'])
    oid = 'occ-' + e['id']
    occurrences.append({
      'id': oid,
      'eventId': eid,
      'sourceRecordId': e['id'],
      'start': e.get('start'),
      'end': e.get('end'),
      'timePrecision': e.get('precision'),
      'timezone': 'Asia/Shanghai',
      'status': 'scheduled_unknown',
      'lastVerifiedAt': e.get('checkedAt'),
      'venueId': vid,
    })
    offers.append({
      'id': 'offer-' + e['id'],
      'occurrenceId': oid,
      'platform': e.get('sourceLabel') or e['source'],
      'url': e.get('url'),
      'currency': 'CNY',
      'priceText': e.get('price'),
      'free': True if e.get('price') in ('免费', '0元', '0 元') else None,
      'availability': 'unknown',
      'observedAt': e.get('checkedAt'),
    })
  return {
    'venues': list(venues.values()),
    'canonicalEvents': list(events.values()),
    'occurrences': occurrences,
    'offers': offers,
  }

def persist_canonical(db, model, now_iso, source_rows=None):
  for v in model['venues']:
    db.execute(
      'INSERT INTO venues(id,name,district,address,payload) VALUES(?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET name=excluded.name,district=excluded.district,address=excluded.address,payload=excluded.payload',
      (v['id'], v['name'], v.get('district'), v.get('address'), json.dumps(v, ensure_ascii=False))
    )
  for e in model['canonicalEvents']:
    db.execute(
      'INSERT INTO events(id,title,category,status,payload,updated_at) VALUES(?,?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET title=excluded.title,category=excluded.category,status=excluded.status,payload=excluded.payload,updated_at=excluded.updated_at',
      (e['id'], e['title'], e['category'], e['status'], json.dumps(e, ensure_ascii=False), now_iso)
    )
  for o in model['occurrences']:
    db.execute(
      'INSERT INTO occurrences(id,event_id,start,end,precision,status,payload) VALUES(?,?,?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET event_id=excluded.event_id,start=excluded.start,end=excluded.end,precision=excluded.precision,status=excluded.status,payload=excluded.payload',
      (o['id'], o['eventId'], o.get('start'), o.get('end'), o.get('timePrecision'), o.get('status'), json.dumps(o, ensure_ascii=False))
    )
  for offer in model['offers']:
    db.execute(
      'INSERT INTO offers(id,occurrence_id,platform,url,price,payload) VALUES(?,?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET occurrence_id=excluded.occurrence_id,platform=excluded.platform,url=excluded.url,price=excluded.price,payload=excluded.payload',
      (offer['id'], offer['occurrenceId'], offer.get('platform'), offer.get('url'), offer.get('priceText'), json.dumps(offer, ensure_ascii=False))
    )
  for e in source_rows or []:
    for field, quote in (('rawDate', e.get('rawDate')), ('location', e.get('location')), ('name', e.get('name'))):
      if not quote:
        continue
      eid = 'evd-' + sha(e['id'] + '|' + field)
      payload = {'sourceRecordId': e['id'], 'field': field, 'quote': str(quote)[:500], 'observedAt': e.get('checkedAt') or now_iso}
      db.execute(
        'INSERT INTO field_evidence(id,event_id,field,quote,observed_at,payload) VALUES(?,?,?,?,?,?) '
        'ON CONFLICT(id) DO UPDATE SET quote=excluded.quote,observed_at=excluded.observed_at,payload=excluded.payload',
        (eid, e['id'], field, str(quote)[:500], payload['observedAt'], json.dumps(payload, ensure_ascii=False))
      )

def apply_review(published, queue, decisions):
  """Apply approve/reject/hold. Approve can clear soft issues; hard blocks stay rejected."""
  rejected = {d['id'] for d in decisions.values() if d.get('action') == 'reject' and d.get('id')}
  approved = {d['id']: d for d in decisions.values() if d.get('action') == 'approve' and d.get('id')}
  held = {d['id'] for d in decisions.values() if d.get('action') == 'hold' and d.get('id')}
  pub_ids = {e['id'] for e in published}
  out_pub = [e for e in published if e['id'] not in rejected and e['id'] not in held]
  out_queue = []
  for e in queue:
    if e['id'] in rejected:
      continue
    if e['id'] in held:
      out_queue.append(dict(e, reviewStatus='hold'))
      continue
    if e['id'] in approved:
      hard = set(e.get('issues') or []) & HARD_BLOCK
      if hard:
        out_queue.append(dict(e, reviewStatus='approve_blocked', issues=sorted(set(e.get('issues') or []) | {'approve_blocked_hard_issue'})))
        continue
      if e['id'] not in pub_ids and e['id'] not in {x['id'] for x in out_pub}:
        clean = dict(e)
        clean['issues'] = []
        clean['reviewStatus'] = 'approved'
        clean['note'] = (clean.get('note') or '') + ' 人工审核通过。'
        out_pub.append(clean)
      continue
    out_queue.append(e)
  # Merges: hide secondary ids from public list when merge accepted.
  for d in decisions.values():
    if d.get('type') == 'merge' and d.get('action') == 'merge':
      ids = d.get('ids') or []
      keep = d.get('canonicalId') or (ids[0] if ids else None)
      drop = set(ids) - {keep}
      out_pub = [e for e in out_pub if e['id'] not in drop]
  out_pub.sort(key=lambda e: e.get('start') or '')
  return out_pub, out_queue

def slot_matches(now: dt.datetime, slots):
  if not slots:
    return True
  hm = now.strftime('%H:%M')
  for slot in slots:
    if hm == slot:
      return True
    # Allow +/- 20 minutes window for cron jitter.
    try:
      h, m = map(int, slot.split(':'))
      target = now.replace(hour=h, minute=m, second=0, microsecond=0)
      if abs((now - target).total_seconds()) <= 20 * 60:
        return True
    except ValueError:
      continue
  return False

def filter_registry(registry, now=None, honor_slots=False):
  now = now or dt.datetime.now(TZ)
  out = []
  for src in registry:
    if src.get('enabled') is False:
      continue
    if honor_slots and src.get('slots') and not slot_matches(now, src['slots']):
      continue
    out.append(src)
  return out

def submission_to_event(row, event_fn, validate_fn, now_iso, version):
  """Convert organizer JSON (MVP-compatible or site schema) into a source record."""
  source = row.get('source') or 'organizer_submission'
  if source != 'organizer_submission':
    raise ValueError('import-json only accepts source=organizer_submission')
  title = row.get('title') or row.get('name')
  location = row.get('location_raw') or row.get('location') or ''
  start = row.get('start_at') or row.get('start')
  end = row.get('end_at') or row.get('end')
  url = row.get('source_url') or row.get('url')
  rid = row.get('source_record_id') or row.get('id')
  if not title or not url or not start:
    raise ValueError('submission missing title/url/start')
  category = row.get('category')
  if category in CATEGORY_MAP:
    category = CATEGORY_MAP[category]
  price = row.get('price')
  if price is None and row.get('price_min') is None:
    price = '费用未说明'
  elif price is None and row.get('price_min') is not None:
    price = f"{row['price_min']}元"
  e = event_fn(
    source, title, start, end, location, url,
    row.get('groupName') or row.get('organizer') or '主办方自愿投稿',
    row.get('groupUrl') or url,
    row.get('time_precision') or row.get('precision') or ('date' if len(str(start)) == 10 else 'minute'),
    row.get('raw_date') or row.get('rawDate') or str(start),
    event_id=rid,
    category=category,
    audience=row.get('audience') or '未说明',
    price=price,
    note=row.get('note') or '主办方自愿投稿，已进入人工复核；展示前需核验身份与事实。',
  )
  e['checkedAt'] = now_iso
  e['parserVersion'] = version
  e['issues'] = sorted(set(validate_fn(e) + ['human_verification_pending', 'submission_unverified']))
  return e

def ai_candidates_to_events(payload, event_fn, validate_fn, now_iso, version):
  """Turn offline AI extract output into review-only source records."""
  out = []
  for i, c in enumerate(payload.get('candidates') or []):
    fields = c.get('fields') or {}
    def val(key):
      f = fields.get(key)
      return f.get('value') if isinstance(f, dict) else None
    name = val('name')
    if not name:
      continue
    url = c.get('sourceUrl') or payload.get('sourceUrl')
    if not url:
      continue
    start = val('start') or None
    loc = val('location') or '上海（地点待核验）'
    e = event_fn(
      'ai_extract', name, start, val('end'), loc, url,
      'AI 抽取候选', url,
      'unknown' if not start else ('date' if len(str(start)) == 10 else 'minute'),
      val('start') or '',
      event_id=sha(url + '|' + name + '|' + str(i)),
      category=val('category'),
      price=val('price') or '费用未说明',
      note='AI 离线抽取候选，仅供人工复核，未自动公开。',
    )
    e['checkedAt'] = now_iso
    e['parserVersion'] = version
    e['issues'] = sorted(set(validate_fn(e) + ['ai_extract_review', 'human_verification_pending']))
    if not start:
      e['issues'] = sorted(set(e['issues'] + ['missing_date']))
    out.append(e)
  return out
