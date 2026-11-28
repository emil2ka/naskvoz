# -*- coding: utf-8 -*-
"""Vercel: QR для жюри на сайте — GET /api/public и POST /api/public/start (rewrite в vercel.json).
Туннель не нужен: QR сразу ведёт на адрес клиента (naskvoz-vitrina.vercel.app)."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '_lib'))
import naskvoz_site as site  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def _send(self):
        out = json.dumps(site.public(), ensure_ascii=False).encode('utf-8')
        self.send_response(200)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        self._send()

    def do_POST(self):
        self._send()
