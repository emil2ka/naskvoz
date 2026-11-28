# -*- coding: utf-8 -*-
"""Vercel: GET /api/health — сайт без сервера (static), но с QR и заявками (qr) и с помощником, если задан ключ Claude."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '_lib'))
import naskvoz_site as site  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        out = json.dumps({'ok': True, 'static': True, 'qr': True, 'copilot': site.status()}, ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)
