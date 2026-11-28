#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Витрина для чужих телефонов: публичная ссылка на этот компьютер и заявки, которые с неё приходят.

Ссылку даёт cloudflared («быстрый туннель» Cloudflare, без аккаунта): процесс запускается по кнопке
на экране менеджера и закрывается вместе с сервером. Через ссылку открываются только витрина и
отправка заявки — всё остальное (склад, AI-менеджер, сброс) отвечает 403, см. allowed_from_outside.
Заявки живут в памяти сервера: экран менеджера забирает новые раз в пару секунд.
Только стандартная библиотека Python 3.
"""
import json
import os
import re
import shutil
import socket
import ssl
import subprocess
import threading
import time
import urllib.request

import qr

URL_RE = re.compile(r'https://[a-z0-9-]+\.trycloudflare\.com')
OUTSIDE_GET = ('/api/vitrina', '/api/health')
OUTSIDE_POST = ('/api/request',)
FIELDS = ('id', 'product', 'mat', 'w', 'h', 'offer', 'price', 'total', 'remnant', 'shape', 'edge', 'extras', 'count', 'sum')
# несколько изделий в одной заявке: каждое — те же поля, что у заявки; в памяти храним не больше 20
ITEM_FIELDS = ('product', 'mat', 'w', 'h', 'offer', 'price', 'remnant', 'shape', 'edge', 'extras', 'line')


def from_outside(headers):
    """Запрос пришёл через туннель (Cloudflare добавляет свои заголовки), а не с этого компьютера."""
    return any(headers.get(h) for h in ('Cf-Ray', 'Cf-Connecting-Ip', 'X-Forwarded-For'))


def allowed_from_outside(method, route):
    if not route.startswith('/api/'):
        return method == 'GET'                                # страницы и картинки витрины
    return route in (OUTSIDE_GET if method == 'GET' else OUTSIDE_POST)


class Requests:
    """Заявки с витрины по порядку; экран менеджера спрашивает «что после номера N»."""

    def __init__(self):
        self.items, self.lock = [], threading.Lock()

    def add(self, body, outside):
        item = {k: body.get(k) for k in FIELDS}
        items = body.get('items')
        if isinstance(items, list):
            item['items'] = [{k: x.get(k) for k in ITEM_FIELDS} for x in items[:20] if isinstance(x, dict)]
        if not isinstance(item['mat'], str) or not all(isinstance(item[k], (int, float)) for k in ('w', 'h')):
            raise ValueError('В заявке нужны материал и размер.')
        with self.lock:
            item.update(seq=len(self.items) + 1, at=time.time(), phone=bool(outside))
            self.items.append(item)
            self.items = self.items[-200:]
        return {'ok': True, 'seq': item['seq']}

    def after(self, seq):
        with self.lock:
            return {'items': [i for i in self.items if i['seq'] > seq], 'last': self.items[-1]['seq'] if self.items else 0}


class Tunnel:
    def __init__(self, port):
        self.port, self.proc, self.url, self.error, self.state = port, None, None, None, 'off'
        self.reachable, self.lock, self._svg = None, threading.Lock(), None

    def start(self):
        with self.lock:
            if self.state in ('starting', 'on'):
                return self.status()
            exe = shutil.which('cloudflared') or next((p for p in ('/opt/homebrew/bin/cloudflared', '/usr/local/bin/cloudflared') if os.path.exists(p)), None)
            if not exe:
                self.state, self.error = 'error', 'Нет программы cloudflared. Поставьте её командой: brew install cloudflared'
                return self.status()
            self.state, self.url, self.error, self.reachable, self._svg = 'starting', None, None, None, None
            self.proc = subprocess.Popen([exe, 'tunnel', '--no-autoupdate', '--url', 'http://127.0.0.1:%d' % self.port],
                                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
            threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()
            threading.Thread(target=self._timeout, args=(self.proc,), daemon=True).start()
        return self.status()

    def _read(self, proc):
        for line in proc.stdout:
            m = URL_RE.search(line)
            if m and not self.url:
                self.url = m.group(0)
                self.state = 'on'
                self._svg = qr.svg(self.vitrina())
                threading.Thread(target=self._check, daemon=True).start()
        if self.proc is proc and self.state != 'off':
            self.state = 'error'
            self.error = self.error or 'Туннель закрылся. Проверьте интернет и нажмите ещё раз.'

    def _timeout(self, proc):
        time.sleep(40)
        if self.proc is proc and self.state == 'starting':
            self.error = 'Cloudflare не дал ссылку за 40 секунд. Проверьте интернет и нажмите ещё раз.'
            self.stop(keep_error=True)

    def _check(self):
        """Ссылка открывается через интернет? Быстрый туннель становится доступен через 5–20 секунд.
        Адрес узнаём у DNS Cloudflare напрямую (DNS-over-HTTPS), а не у системы: если спросить систему
        раньше, чем адрес появился, она запомнит «адреса нет» и на этом компьютере ссылка не откроется."""
        url = self.url
        host = url.split('//', 1)[1]
        time.sleep(8)
        for _ in range(12):
            if self.url != url:
                return
            try:
                ip = self._resolve(host)
                if ip and self._ping(host, ip):
                    self.reachable = True
                    return
            except Exception:
                pass
            time.sleep(3)
        if self.url == url:
            self.reachable = False

    @staticmethod
    def _resolve(host):
        req = urllib.request.Request('https://cloudflare-dns.com/dns-query?name=%s&type=A' % host, headers={'Accept': 'application/dns-json'})
        with urllib.request.urlopen(req, timeout=6) as r:
            data = json.loads(r.read().decode('utf-8'))
        return next((a['data'] for a in data.get('Answer', []) if a.get('type') == 1), None)

    @staticmethod
    def _ping(host, ip):
        ctx = ssl.create_default_context()
        with socket.create_connection((ip, 443), timeout=8) as raw, ctx.wrap_socket(raw, server_hostname=host) as tls:
            tls.sendall(('GET /api/health HTTP/1.1\r\nHost: %s\r\nConnection: close\r\n\r\n' % host).encode())
            return tls.recv(64).startswith(b'HTTP/1.1 200')

    def vitrina(self):
        return self.url + '/vitrina.html' if self.url else None

    def stop(self, keep_error=False):
        p, self.proc = self.proc, None
        if p and p.poll() is None:
            p.terminate()
            try:
                p.wait(5)
            except Exception:
                p.kill()
        self.state, self.url = ('error' if keep_error else 'off'), None
        if not keep_error:
            self.error = None

    def status(self):
        return {'state': self.state, 'url': self.vitrina(), 'reachable': self.reachable,
                'error': self.error, 'qr': self._svg if self.url else None}
