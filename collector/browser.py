"""Optional Playwright renderer for SPA venue shells. Challenge => stop. Offline fixture path for tests."""
from __future__ import annotations
from pathlib import Path

CHALLENGE_MARKERS = ('验证码', 'Access Denied', 'Just a moment', '访问验证', 'cf-challenge')

def looks_like_challenge(html: str) -> bool:
  low = html.lower()
  return any(m.lower() in low for m in CHALLENGE_MARKERS)

def render_url(url: str, timeout_ms=20000) -> str:
  """Fetch rendered HTML via Playwright. Raises on challenge or missing dependency."""
  try:
    from playwright.sync_api import sync_playwright
  except ImportError as exc:
    raise RuntimeError('playwright_not_installed: pip install playwright && playwright install chromium') from exc
  with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    try:
      page = browser.new_page()
      page.goto(url, wait_until='domcontentloaded', timeout=timeout_ms)
      page.wait_for_timeout(800)
      html = page.content()
    finally:
      browser.close()
  if looks_like_challenge(html):
    raise RuntimeError('challenge detected in rendered page')
  if len(html.encode('utf-8', errors='ignore')) < 1500:
    # Many venue shells are tiny until hydrated; still return for adapter to judge EMPTY_RESULT.
    pass
  return html

def load_or_render(src: dict, cache_path: Path, fetch: bool, allow_browser: bool) -> str:
  """
  Priority: existing cache when not fetching; optional playwright when src.render=='playwright';
  otherwise caller should use HTTP fetch.
  """
  if not fetch and cache_path.exists():
    return cache_path.read_text()
  if src.get('render') == 'playwright':
    if not allow_browser and not src.get('force_browser'):
      raise RuntimeError('browser_render_disabled: pass --browser or set force_browser on source')
    html = render_url(src['url'])
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_text(html)
    return html
  raise RuntimeError('not_a_browser_source')

def parse_venue_shell(soup, url, venue_key='venue_shell'):
  """
  Generic JSON-LD / obvious card extractor for rendered venue pages.
  Returns events-like dicts without calling collect.event (caller wraps).
  """
  out = []
  for script in soup.select('script[type="application/ld+json"]'):
    import json
    try:
      data = json.loads(script.string or '')
    except Exception:
      continue
    items = data if isinstance(data, list) else [data]
    for it in items:
      if not isinstance(it, dict):
        continue
      typ = it.get('@type')
      if typ not in ('Event', ['Event']) and typ != 'Event':
        if isinstance(typ, list) and 'Event' not in typ:
          continue
        if typ != 'Event':
          continue
      name = it.get('name')
      start = it.get('startDate')
      end = it.get('endDate')
      loc = it.get('location')
      if isinstance(loc, dict):
        loc = loc.get('name') or loc.get('address') or ''
        if isinstance(loc, dict):
          loc = loc.get('streetAddress') or loc.get('name') or ''
      link = it.get('url') or url
      if name and start:
        out.append({'name': name, 'start': start, 'end': end, 'location': loc or '上海（场馆待核验）', 'url': link})
  for a in soup.select('a[href*="show"], a[href*="event"], a.activity-alink, .performance-item a'):
    title = (a.get_text(' ', strip=True) or '').strip()
    if len(title) < 4:
      continue
    href = a.get('href')
    if not href:
      continue
    out.append({'name': title, 'start': None, 'end': None, 'location': '上海（场馆待核验）', 'url': href, 'needs_date': True})
  return out
