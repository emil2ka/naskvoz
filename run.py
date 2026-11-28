#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Насквозь: экраны и расчёты одной командой.

    python3 run.py                  открыть в браузере http://127.0.0.1:8765/
    python3 run.py --port 8770      другой порт
    python3 run.py --no-browser     не открывать браузер

Сервер отдаёт папку web/ и отвечает на запросы /api/… (договор в docs/API.md).
Рабочие данные лежат в work/; при первом запуске туда копируются открытые
данные из data/PACK_for_teams. Остановить: Ctrl+C.

Всё, кроме AI-менеджера, — стандартная библиотека Python 3. AI-менеджеру
(POST /api/copilot, договор в docs/COPILOT.md) нужны пакет anthropic
(pip3 install -r requirements.txt) и ключ: файл ~/.config/naskvoz/anthropic.env
со строкой ANTHROPIC_API_KEY=sk-ant-… (он важнее переменной) или переменная ANTHROPIC_API_KEY.
"""
import argparse
import errno
import json
import os
import signal
import sys
import threading
import time
import traceback
import webbrowser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, 'web')
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import api  # noqa: E402
import copilot  # noqa: E402
import public  # noqa: E402

MAX_BODY = 50 * 1024 * 1024
WS = None
COPILOT = None
TUNNEL = None                                   # публичная ссылка на витрину (engine/public.py)
REQUESTS = public.Requests()                    # заявки с витрины, в том числе с чужих телефонов


def say(*a):
    print(time.strftime('%H:%M:%S'), *a, flush=True)


GET = {
    '/api/health': lambda: dict(WS.health(), copilot=COPILOT.status()),
    '/api/stock': lambda: WS.stock_view(),
    '/api/cutting': lambda: WS.cutting(),
    '/api/clients': lambda: WS.clients(),
    '/api/managers': lambda: WS.managers(),
    '/api/sale': lambda: WS.sale(),
    '/api/vitrina': lambda: WS.vitrina(),
    '/api/public': lambda: TUNNEL.status(),
}

POST = {
    '/api/find': lambda b: WS.find(b.get('text', '')),
    '/api/assistant': lambda b: WS.ask(b.get('question', '')),
    '/api/stock/add': lambda b: WS.stock_add(b),
    '/api/stock/remove': lambda b: WS.stock_remove(b),
    '/api/upload': lambda b: WS.upload(b),
    '/api/cutting/run': lambda b: WS.run_cutting(b.get('seconds')),
    '/api/closed-run': lambda b: WS.closed_run(b),
    '/api/reset': lambda b: WS.reset(),
    '/api/copilot': None,                     # поток NDJSON, обрабатывает Handler._copilot
    '/api/public/start': lambda b: TUNNEL.start(),
    '/api/public/stop': lambda b: (TUNNEL.stop(), TUNNEL.status())[1],
}


class Handler(SimpleHTTPRequestHandler):
    server_version = 'Naskvoz/1.0'
    extensions_map = dict(SimpleHTTPRequestHandler.extensions_map, **{
        '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json',
        '.css': 'text/css', '.svg': 'image/svg+xml', '.wasm': 'application/wasm',
        '.glb': 'model/gltf-binary', '.hdr': 'application/octet-stream', '.ktx2': 'image/ktx2',
    })

    def __init__(self, *a, **kw):
        super().__init__(*a, directory=WEB, **kw)

    def end_headers(self):
        if not self.path.startswith('/api/'):
            self.send_header('Cache-Control', 'no-cache')
        super().end_headers()

    def log_message(self, fmt, *args):
        pass                                    # статику не печатаем, запросы к API — в _api

    def log_error(self, fmt, *args):
        say('ошибка:', fmt % args)

    def _outside_blocked(self, method):
        """Через публичную ссылку (туннель) открываются только витрина и отправка заявки."""
        route = unquote(urlparse(self.path).path).rstrip('/') or '/'
        if public.from_outside(self.headers) and not public.allowed_from_outside(method, route):
            self._send(403, {'ok': False, 'error': 'Через публичную ссылку доступна только витрина.'})
            return True
        return False

    def do_GET(self):
        if self._outside_blocked('GET'):
            return
        if self.path.startswith('/api/'):
            return self._api('GET')
        return super().do_GET()

    def do_HEAD(self):
        if self.path.startswith('/api/'):
            return self._send(405, {'ok': False, 'error': 'Для /api/ нужен GET или POST.'})
        return super().do_HEAD()

    def do_POST(self):
        if self._outside_blocked('POST'):
            return
        if unquote(urlparse(self.path).path).rstrip('/') == '/api/copilot':
            return self._copilot()
        if self.path.startswith('/api/'):
            return self._api('POST')
        return self._send(405, {'ok': False, 'error': 'POST принимают только адреса /api/…'})

    def _send(self, code, data):
        raw = json.dumps(data, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(raw)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(raw)

    def _read_body(self):
        n = int(self.headers.get('Content-Length') or 0)
        if n > MAX_BODY:
            raise api.ApiError('Слишком большой запрос: больше %d МБ.' % (MAX_BODY // 1024 // 1024))
        raw = self.rfile.read(n) if n else b''
        if not raw.strip():
            return {}
        try:
            body = json.loads(raw.decode('utf-8-sig'))
        except (ValueError, UnicodeDecodeError):
            raise api.ApiError('Тело запроса должно быть JSON в UTF-8.')
        if not isinstance(body, dict):
            raise api.ApiError('Тело запроса должно быть объектом JSON: {…}.')
        return body

    def _copilot(self):
        """AI-менеджер: поток NDJSON, по событию на строку, буфер сбрасывается после каждой."""
        t0 = time.time()
        try:
            body = self._read_body()
        except api.ApiError as e:
            body, bad = None, str(e)
        self.send_response(200)
        self.send_header('Content-Type', 'application/x-ndjson; charset=utf-8')
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Accel-Buffering', 'no')
        self.send_header('Connection', 'close')
        self.end_headers()
        self.close_connection = True
        events = iter([{'type': 'error', 'message': bad}]) if body is None else COPILOT.run(body)
        last = None
        try:
            for ev in events:
                last = ev.get('type')
                self.wfile.write((json.dumps(ev, ensure_ascii=False) + '\n').encode('utf-8'))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            last = 'обрыв'
        finally:
            close = getattr(events, 'close', None)
            if close:
                close()
        say('POST /api/copilot %s за %.0f мс' % (last, 1000 * (time.time() - t0)))

    def _api(self, method):
        t0 = time.time()
        route = unquote(urlparse(self.path).path).rstrip('/')
        code = 200
        try:
            if route == '/api/requests' and method == 'GET':
                after = parse_qs(urlparse(self.path).query).get('after', ['0'])[0]
                data = REQUESTS.after(int(after) if after.isdigit() else 0)
            elif route == '/api/request' and method == 'POST':
                try:
                    data = REQUESTS.add(self._read_body(), public.from_outside(self.headers))
                except ValueError as e:
                    raise api.ApiError(str(e))
            elif method == 'GET' and route in GET:
                data = GET[route]()
            elif method == 'POST' and route in POST:
                data = POST[route](self._read_body())
            elif route in GET or route in POST or route in ('/api/requests', '/api/request'):
                code, data = 405, {'ok': False, 'error': 'Запрос %s отправляют методом %s.' % (
                    route, 'GET' if route in GET else 'POST')}
            else:
                code, data = 404, {'ok': False, 'error': 'Нет такого запроса: %s. Список — в docs/API.md.' % route}
        except api.ApiError as e:
            code = 400
            data = dict(e.extra, ok=False, error=str(e))
        except Exception as e:
            traceback.print_exc()
            code = 500
            data = {'ok': False, 'error': 'Внутренняя ошибка сервера: %s. Подробности в окне сервера.' % e}
        try:
            self._send(code, data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        say('%s %s %d за %.0f мс' % (method, route, code, 1000 * (time.time() - t0)))


def warm_up():
    """Раскрой нужен витрине и карточкам продажи: если его ещё нет, считаем сразу в фоне."""
    try:
        if not WS.has_cutting():
            say('раскроя на текущих данных нет ни сохранённого, ни готового solution.csv: считаю в фоне (до 25 с)')
            WS.cutting()
    except Exception:
        traceback.print_exc()


def serve(port, tries=10):
    for p in range(port, port + tries):
        try:
            return ThreadingHTTPServer(('127.0.0.1', p), Handler), p
        except OSError as e:
            if e.errno not in (errno.EADDRINUSE, getattr(errno, 'WSAEADDRINUSE', -1)):
                raise
            say('порт %d занят, пробую %d' % (p, p + 1))
    raise SystemExit('Свободного порта с %d по %d нет. Запустите с другим: python3 run.py --port 9000' % (
        port, port + tries - 1))


def main():
    global WS, COPILOT, TUNNEL
    ap = argparse.ArgumentParser(description='Насквозь: экраны и расчёты одной командой')
    ap.add_argument('--port', type=int, default=8765)
    ap.add_argument('--no-browser', action='store_true', help='не открывать браузер')
    ap.add_argument('--work', default=api.WORK, help='папка рабочих данных (по умолчанию work/)')
    a = ap.parse_args()
    if not os.path.isdir(WEB):
        raise SystemExit('Нет папки web/ рядом с run.py')
    key_from, key_note = copilot.load_key_file()     # ~/.config/naskvoz/anthropic.env поверх переменной окружения
    WS = api.Workspace(work=os.path.abspath(a.work), log=say)
    COPILOT = copilot.Copilot(WS, log=say)
    httpd, port = serve(a.port)
    TUNNEL = public.Tunnel(port)
    # остановка сигналом (как в окне превью или kill) идёт тем же путём, что Ctrl+C: туннель закрывается вместе с сервером
    signal.signal(signal.SIGTERM, lambda *_: (_ for _ in ()).throw(KeyboardInterrupt()))
    url = 'http://127.0.0.1:%d/' % port
    say('Насквозь работает: %s  (остановить: Ctrl+C)' % url)
    say('рабочие данные: %s' % os.path.relpath(WS.work, ROOT))
    cs = COPILOT.status()
    say('AI-менеджер: %s' % ('%s, ключ: %s' % (cs['model'], key_from) if cs['ready'] else cs['error']))
    if key_note:
        say('AI-менеджер: ' + key_note)
    threading.Thread(target=warm_up, daemon=True).start()
    if not a.no_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        say('остановлен')
    finally:
        TUNNEL.stop()
        httpd.server_close()


if __name__ == '__main__':
    main()
