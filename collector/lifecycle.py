"""Change detection, source health alerts, archive, retention, acceptance helpers."""
from __future__ import annotations
import datetime as dt
import json
import os
import statistics
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo('Asia/Shanghai')

EXTRA_SCHEMA = '''
CREATE TABLE IF NOT EXISTS presence(event_id TEXT, day TEXT, PRIMARY KEY(event_id, day));
CREATE TABLE IF NOT EXISTS change_events(id TEXT PRIMARY KEY, kind TEXT, event_id TEXT, payload TEXT, at TEXT);
CREATE TABLE IF NOT EXISTS source_alerts(id TEXT PRIMARY KEY, source TEXT, kind TEXT, payload TEXT, at TEXT, resolved TEXT);
CREATE TABLE IF NOT EXISTS task_leases(id TEXT PRIMARY KEY, source TEXT, url TEXT, slot TEXT, holder TEXT, expires TEXT);
'''

def ensure_schema(db):
  db.executescript(EXTRA_SCHEMA)
  db.commit()

def mark_presence(db, event_ids, day=None):
  day = day or dt.datetime.now(TZ).date().isoformat()
  for eid in event_ids:
    db.execute('INSERT OR IGNORE INTO presence(event_id, day) VALUES(?,?)', (eid, day))
  db.commit()

def missing_two_rounds(db, previously_published_ids, current_ids, day=None):
  """List IDs present in prior catalog but absent this run for 2 consecutive local days."""
  day = day or dt.datetime.now(TZ).date()
  yesterday = (day - dt.timedelta(days=1)).isoformat()
  today = day.isoformat()
  missing = []
  for eid in previously_published_ids:
    if eid in current_ids:
      continue
    y = db.execute('SELECT 1 FROM presence WHERE event_id=? AND day=?', (eid, yesterday)).fetchone()
    t = db.execute('SELECT 1 FROM presence WHERE event_id=? AND day=?', (eid, today)).fetchone()
    # Absent today; if also absent yesterday (no presence row for yesterday while it was published),
    # or we recorded a miss yesterday via change_events — treat as second miss when no presence today
    # and no presence yesterday.
    if not t and not y:
      missing.append(eid)
  return missing

def detect_reschedules(previous_by_id, current_rows):
  out = []
  for e in current_rows:
    old = previous_by_id.get(e['id'])
    if not old:
      continue
    if (old.get('start') or '') != (e.get('start') or '') or (old.get('end') or '') != (e.get('end') or ''):
      out.append({
        'id': 'chg-' + e['id'],
        'kind': 'rescheduled',
        'eventId': e['id'],
        'name': e.get('name'),
        'previousStart': old.get('start'),
        'previousEnd': old.get('end'),
        'start': e.get('start'),
        'end': e.get('end'),
        'url': e.get('url'),
        'note': '时间变更，已保留旧时间备查；请以原站为准。',
      })
  return out

def detect_explicit_cancel(rows):
  out = []
  for e in rows:
    blob = ' '.join([e.get('name') or '', e.get('note') or '', e.get('rawDate') or ''])
    if re_search_cancel(blob):
      out.append({
        'id': 'cancel-' + e['id'],
        'kind': 'cancelled',
        'eventId': e['id'],
        'name': e.get('name'),
        'url': e.get('url'),
        'note': '来源文本出现取消措辞；已移出可参加状态。',
      })
  return out

def re_search_cancel(text):
  import re
  return bool(re.search(r'取消|已取消|活动取消|因故取消|延期取消', text))

def near_term_stale(rows, now=None, horizon_hours=48, stale_hours=24):
  now = now or dt.datetime.now(TZ)
  flagged = []
  for e in rows:
    start = e.get('start')
    if not start:
      continue
    try:
      st = dt.datetime.fromisoformat(start)
      if st.tzinfo is None:
        st = st.replace(tzinfo=TZ)
    except ValueError:
      continue
    hours = (st - now).total_seconds() / 3600
    if not (0 <= hours <= horizon_hours):
      continue
    checked = e.get('checkedAt') or e.get('lastVerifiedAt')
    if not checked:
      flagged.append(dict(e, issues=sorted(set((e.get('issues') or []) + ['verify_with_source']))))
      continue
    try:
      ck = dt.datetime.fromisoformat(checked)
      if ck.tzinfo is None:
        ck = ck.replace(tzinfo=TZ)
    except ValueError:
      flagged.append(dict(e, issues=sorted(set((e.get('issues') or []) + ['verify_with_source']))))
      continue
    if (now - ck).total_seconds() > stale_hours * 3600:
      flagged.append(dict(e, issues=sorted(set((e.get('issues') or []) + ['verify_with_source']))))
  return flagged

def source_health_alerts(db, health_rows, lookback_days=7):
  """Consecutive failures / sharp count drops vs 7-day median."""
  alerts = []
  now = dt.datetime.now(TZ).isoformat(timespec='seconds')
  since = (dt.datetime.now(TZ) - dt.timedelta(days=lookback_days)).isoformat(timespec='seconds')
  for h in health_rows:
    src = h['id']
    recent = db.execute(
      'SELECT status,count FROM runs WHERE source=? AND at>=? ORDER BY at DESC LIMIT 20',
      (src, since)
    ).fetchall()
    fails = 0
    for status, _ in recent:
      if status != 'ok':
        fails += 1
      else:
        break
    if fails >= 3:
      alerts.append({
        'id': f'alert-fail-{src}',
        'source': src,
        'kind': 'consecutive_failures',
        'count': fails,
        'at': now,
        'note': '连续失败≥3，进入人工排查；不得当作全站活动取消。',
      })
    ok_counts = [c for status, c in recent if status == 'ok']
    if len(ok_counts) >= 3 and h.get('status') == 'ok':
      med = statistics.median(ok_counts[1:] if len(ok_counts) > 1 else ok_counts)
      cur = h.get('parsed') or 0
      if med > 0 and cur < med * 0.5:
        alerts.append({
          'id': f'alert-drop-{src}',
          'source': src,
          'kind': 'count_drop',
          'median': med,
          'current': cur,
          'at': now,
          'note': '返回条数较近7天中位数下降>50%，需人工核对选择器/版面。',
        })
    if h.get('status') == 'ok' and (h.get('parsed') or 0) > 0:
      # Core field missing rate among this run is computed upstream if provided.
      miss = h.get('coreMissingRate')
      if miss is not None and miss > 0.10:
        alerts.append({
          'id': f'alert-missing-{src}',
          'source': src,
          'kind': 'core_field_missing',
          'rate': miss,
          'at': now,
          'note': '核心字段缺失率>10%。',
        })
  for a in alerts:
    db.execute(
      'INSERT INTO source_alerts(id,source,kind,payload,at,resolved) VALUES(?,?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,at=excluded.at,resolved=NULL',
      (a['id'], a['source'], a['kind'], json.dumps(a, ensure_ascii=False), a['at'], None)
    )
  db.commit()
  return alerts

def persist_changes(db, changes, at):
  for c in changes:
    db.execute(
      'INSERT INTO change_events(id,kind,event_id,payload,at) VALUES(?,?,?,?,?) '
      'ON CONFLICT(id) DO UPDATE SET payload=excluded.payload,at=excluded.at',
      (c['id'], c['kind'], c.get('eventId') or '', json.dumps(c, ensure_ascii=False), at)
    )
  db.commit()

def write_change_feed(path: Path, changes, alerts, at):
  path.parent.mkdir(parents=True, exist_ok=True)
  payload = {
    'updatedAt': at,
    'changes': changes,
    'alerts': alerts,
    'note': '变更流仅供编辑；疑似下架不会自动从公开目录删除。取消须有来源明确措辞。',
  }
  tmp = path.with_suffix('.tmp')
  tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2))
  os.replace(tmp, path)
  return payload

def cleanup_cache(cache_dir: Path, keep_days=7):
  if not cache_dir.exists():
    return {'removed': 0}
  cutoff = dt.datetime.now(TZ).timestamp() - keep_days * 86400
  removed = 0
  for p in cache_dir.glob('*.html'):
    if p.stat().st_mtime < cutoff:
      p.unlink(missing_ok=True)
      removed += 1
  return {'removed': removed, 'keepDays': keep_days}

def archive_expired(published_rows, now=None):
  """Split still-valid vs expired; date-only ends at local date boundary."""
  now = now or dt.datetime.now(TZ)
  today = now.date().isoformat()
  live, archived = [], []
  for e in published_rows:
    end = (e.get('end') or e.get('start') or '')[:10]
    if not end or end < today:
      archived.append(dict(e, status='archived'))
      continue
    if e.get('end') and 'T' in str(e['end']) and e.get('precision') == 'minute':
      try:
        if dt.datetime.fromisoformat(e['end']) < now:
          archived.append(dict(e, status='archived'))
          continue
      except ValueError:
        pass
    live.append(e)
  return live, archived

def acceptance_report(catalog: dict):
  """Operational checklist against plan section 11-B (does not claim pass)."""
  events = catalog.get('events') or []
  by_cat = {}
  organizers = set()
  for e in events:
    by_cat[e.get('category') or '未知'] = by_cat.get(e.get('category') or '未知', 0) + 1
    if e.get('groupName'):
      organizers.add(e['groupName'])
  social = sum(v for k, v in by_cat.items() if k in ('兴趣聚会', '桌游棋类', '语言交换', '球类运动', '跑步户外', '游戏同好', '读书手作', '二次元'))
  culture = by_cat.get('文化展览', 0) + by_cat.get('亲子体验', 0)
  entertainment = by_cat.get('演出娱乐', 0)
  traceable = all(e.get('url') and e.get('sourceLabel') and e.get('checkedAt') for e in events) if events else False
  complete = all(e.get('name') and e.get('location') and e.get('start') for e in events) if events else False
  return {
    'checkedAt': catalog.get('processedAt') or catalog.get('checkedAt'),
    'published': len(events),
    'targets': {
      'social_ge_20': social >= 20,
      'culture_ge_20': culture >= 20,
      'entertainment_ge_20': entertainment >= 20,
      'social_organizers_ge_5': len([o for o in organizers if True]) >= 5 and social > 0,
      'traceable_100pct': traceable,
      'complete_required_fields': complete,
    },
    'counts': {'social': social, 'culture_family': culture, 'entertainment': entertainment, 'organizers': len(organizers)},
    'note': '这是结构验收看板，不等于人工抽检≥95%或连续7天运行已达成。',
  }

def acquire_task_lease(db, source, url, slot, holder, ttl_seconds=3600):
  ensure_schema(db)
  now = dt.datetime.now(TZ)
  expires = (now + dt.timedelta(seconds=ttl_seconds)).isoformat(timespec='seconds')
  key = f'{source}|{url}|{slot}'
  row = db.execute('SELECT holder,expires FROM task_leases WHERE id=?', (key,)).fetchone()
  if row and row[1] > now.isoformat(timespec='seconds') and row[0] != holder:
    return False
  db.execute(
    'INSERT INTO task_leases(id,source,url,slot,holder,expires) VALUES(?,?,?,?,?,?) '
    'ON CONFLICT(id) DO UPDATE SET holder=excluded.holder,expires=excluded.expires',
    (key, source, url, slot, holder, expires)
  )
  db.commit()
  return True

def release_task_lease(db, source, url, slot, holder):
  key = f'{source}|{url}|{slot}'
  db.execute('DELETE FROM task_leases WHERE id=? AND holder=?', (key, holder))
  db.commit()
