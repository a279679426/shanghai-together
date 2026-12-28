"""Localhost-only review API. Not for public exposure."""
from __future__ import annotations
import json
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

def serve(host='127.0.0.1', port=8787, root=None, db=None, out=None, decisions=None):
  root = Path(root)
  db = Path(db)
  out = Path(out)
  decisions = Path(decisions)
  collect_py = root / 'collector' / 'collect.py'
  py = sys.executable

  class Handler(BaseHTTPRequestHandler):
    def _cors(self):
      self.send_header('Access-Control-Allow-Origin', 'null')
      self.send_header('Access-Control-Allow-Methods', 'GET,POST,OPTIONS')
      self.send_header('Access-Control-Allow-Headers', 'Content-Type')

    def _json(self, code, obj):
      body = json.dumps(obj, ensure_ascii=False).encode()
      self.send_response(code)
      self.send_header('Content-Type', 'application/json; charset=utf-8')
      self._cors()
      self.send_header('Content-Length', str(len(body)))
      self.end_headers()
      self.wfile.write(body)

    def do_OPTIONS(self):
      self.send_response(204)
      self._cors()
      self.end_headers()

    def do_GET(self):
      path = urlparse(self.path).path
      if path in ('/health', '/'):
        return self._json(200, {'ok': True, 'host': host, 'port': port, 'note': 'localhost review API'})
      if path == '/board':
        board = root / 'public' / 'review-board.json'
        report = root / 'public' / 'collection-report.json'
        if board.exists():
          return self._json(200, json.loads(board.read_text()))
        if report.exists():
          data = json.loads(report.read_text())
          dec = json.loads(decisions.read_text()) if decisions.exists() else {'decisions': []}
          return self._json(200, {
            'exportedAt': data.get('at'),
            'stats': data.get('stats', {}),
            'reviewQueue': data.get('reviewQueue', []),
            'duplicateCandidates': data.get('duplicateCandidates', []),
            'changes': data.get('changes', []),
            'alerts': data.get('alerts', []),
            'decisions': dec.get('decisions', []),
          })
        return self._json(404, {'error': 'no_board'})
      if path == '/changes':
        feed = root / 'public' / 'change-feed.json'
        if not feed.exists():
          return self._json(404, {'error': 'no_change_feed'})
        return self._json(200, json.loads(feed.read_text()))
      return self._json(404, {'error': 'not_found'})

    def do_POST(self):
      path = urlparse(self.path).path
      length = int(self.headers.get('Content-Length') or 0)
      raw = self.rfile.read(length) if length else b'{}'
      try:
        payload = json.loads(raw.decode() or '{}')
      except json.JSONDecodeError:
        return self._json(400, {'error': 'invalid_json'})
      if path == '/decide':
        eid = payload.get('id') or ''
        action = payload.get('action') or ''
        if not eid or action not in ('approve', 'reject', 'hold', 'merge', 'unmerge'):
          return self._json(400, {'error': 'id_and_action_required'})
        cmd = [py, str(collect_py), 'decide', '--id', eid, '--action', action,
               '--by', payload.get('by') or 'review-api', '--note', payload.get('note') or '',
               '--db', str(db), '--out', str(out), '--decisions', str(decisions)]
        if payload.get('canonical'):
          cmd += ['--canonical', payload['canonical']]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
          return self._json(500, {'error': proc.stderr or proc.stdout or 'decide_failed'})
        try:
          return self._json(200, json.loads(proc.stdout.strip().splitlines()[-1]))
        except Exception:
          return self._json(200, {'ok': True, 'raw': proc.stdout})
      if path == '/export-board':
        proc = subprocess.run([py, str(collect_py), 'export-board', '--db', str(db), '--out', str(out), '--decisions', str(decisions)], capture_output=True, text=True)
        if proc.returncode != 0:
          return self._json(500, {'error': proc.stderr or proc.stdout})
        return self._json(200, json.loads(proc.stdout.strip().splitlines()[-1]))
      if path == '/decisions':
        # Bulk replace decisions file then republish.
        rows = payload.get('decisions')
        if not isinstance(rows, list):
          return self._json(400, {'error': 'decisions_array_required'})
        from ops import save_decisions
        mapped = {}
        for row in rows:
          if row.get('type') == 'merge':
            key = 'merge:' + '|'.join(sorted(row.get('ids') or []))
          else:
            key = row.get('id')
          if key:
            mapped[key] = row
        save_decisions(decisions, mapped)
        proc = subprocess.run([py, str(collect_py), 'run', '--cache', str(root / '.local' / 'cache'), '--db', str(db), '--out', str(out), '--decisions', str(decisions)], capture_output=True, text=True)
        return self._json(200 if proc.returncode == 0 else 500, {'saved': len(mapped), 'publish': proc.stdout[-500:], 'ok': proc.returncode == 0})
      return self._json(404, {'error': 'not_found'})

    def log_message(self, fmt, *args):
      sys.stderr.write('[review-api] ' + (fmt % args) + '\n')

  if host not in ('127.0.0.1', 'localhost', '::1'):
    raise SystemExit('refuse_non_localhost_bind')
  httpd = ThreadingHTTPServer((host, port), Handler)
  print(json.dumps({'serving': f'http://{host}:{port}', 'note': 'localhost only'}, ensure_ascii=False), flush=True)
  httpd.serve_forever()
