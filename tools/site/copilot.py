# -*- coding: utf-8 -*-
"""Vercel: AI-менеджер на сайте, POST /api/copilot — тот же договор, что в программе (docs/COPILOT.md):
поток NDJSON, по событию на строку. Сам помощник — engine/copilot.py (через _lib/naskvoz_site.py)."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '_lib'))
import naskvoz_site as site  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        body, bad = None, None
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n > 64000:
                raise ValueError
            body = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
            if not isinstance(body, dict):
                raise ValueError
        except (ValueError, UnicodeDecodeError):
            body, bad = None, 'Тело запроса должно быть объектом JSON в UTF-8.'
        if not bad:
            st = site.status()
            bad = st['error'] if not st['ready'] else site.limit(self.headers)
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Accel-Buffering', 'no')
        self.end_headers()
        events = iter([{'type': 'error', 'message': bad}]) if bad else site.copilot().run(body)
        try:
            for ev in events:
                self.wfile.write((json.dumps(ev, ensure_ascii=False) + '\n').encode('utf-8'))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            close = getattr(events, 'close', None)
            if close:
                close()
