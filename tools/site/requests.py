# -*- coding: utf-8 -*-
"""Vercel: заявки с витрины на сайте.
POST /api/request (rewrite) — витрина с телефона отправляет заявку, в том числе с адреса клиента;
GET /api/requests?after=N — экран менеджера забирает новые раз в 2 секунды.
Заявки живут в памяти функции, номер — время в мс (см. _lib/naskvoz_site.py)."""
import json
import os
import sys
from http.server import BaseHTTPRequestHandler
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '_lib'))
import naskvoz_site as site  # noqa: E402


class handler(BaseHTTPRequestHandler):
    def _json(self, code, data):
        out = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('Content-Length', str(len(out)))
        self.end_headers()
        self.wfile.write(out)

    def do_GET(self):
        try:
            after = int(parse_qs(urlparse(self.path).query).get('after', ['0'])[0])
        except ValueError:
            after = 0
        self._json(200, site.requests_after(after))

    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n > 32000:
                raise ValueError('Заявка слишком длинная.')
            body = json.loads(self.rfile.read(n).decode('utf-8') or '{}')
            self._json(200, site.add_request(body, self.headers))
        except (ValueError, UnicodeDecodeError) as e:
            msg = str(e) if isinstance(e, ValueError) and not isinstance(e, json.JSONDecodeError) else 'Заявка должна быть JSON.'
            self._json(400, {'ok': False, 'error': msg})
