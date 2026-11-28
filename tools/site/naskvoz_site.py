# -*- coding: utf-8 -*-
"""Общее для функций сайта на Vercel (api/copilot.py, api/health.py).

Рядом лежат копии engine/, data/PACK_for_teams/, buyers_top50.csv и готовый раскрой (cache/) —
их кладёт tools/build_site.py. Рабочая папка — /tmp: на Vercel писать можно только туда.
Ключ Claude — переменная окружения ANTHROPIC_API_KEY в настройках проекта Vercel, в файлы не попадает.
"""
import importlib.util
import os
import shutil
import sys
import threading
import time

LIB = os.path.dirname(os.path.abspath(__file__))
ENGINE = os.path.join(LIB, 'engine')
WORK = '/tmp/naskvoz-work'
MODEL = 'claude-haiku-5-5'

# ключ платный, а сайт открыт всем: не больше 12 вопросов за 10 минут с одного адреса
# и 300 вопросов в сутки на один запущенный экземпляр функции
PER_IP, WINDOW, PER_DAY = 12, 600, 300

_lock = threading.Lock()
_hits, _day = {}, [0, 0]
_copilot = None


def status():
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return {'model': MODEL, 'ready': False, 'error': 'На сайте не установлен пакет anthropic'}
    if not os.environ.get('ANTHROPIC_API_KEY', '').strip():
        return {'model': MODEL, 'ready': False,
                'error': 'На сайте не задан ключ Claude. Полная версия помощника — в программе на компьютере (python3 run.py)'}
    return {'model': MODEL, 'ready': True, 'error': None}


def limit(headers):
    """None — можно спрашивать, иначе текст для экрана."""
    ip = (headers.get('x-real-ip') or headers.get('x-forwarded-for') or '?').split(',')[0].strip()
    now = time.time()
    with _lock:
        day = int(now // 86400)
        if _day[0] != day:
            _day[:] = [day, 0]
        if _day[1] >= PER_DAY:
            return 'На сайте на сегодня закончились вопросы помощнику. Полная версия — в программе на компьютере (python3 run.py).'
        recent = [t for t in _hits.get(ip, []) if now - t < WINDOW]
        if len(recent) >= PER_IP:
            return 'Слишком много вопросов подряд. Подождите несколько минут и спросите снова.'
        recent.append(now)
        _hits[ip] = recent
        _day[1] += 1
        if len(_hits) > 5000:
            _hits.clear()
    return None


def copilot():
    """Тот же AI-менеджер, что в программе (engine/copilot.py), на чистых открытых данных."""
    global _copilot
    with _lock:
        if _copilot is None:
            # папка функций на Vercel называется api/ — это не наш engine/api.py
            m = sys.modules.get('api')
            if m is not None and not hasattr(m, 'Workspace'):
                del sys.modules['api']
            if ENGINE not in sys.path:
                sys.path.insert(0, ENGINE)
            import api
            os.makedirs(WORK, exist_ok=True)
            cache = os.path.join(WORK, 'cache')
            if not os.path.isdir(cache):
                shutil.copytree(os.path.join(LIB, 'cache'), cache)
            ws = api.Workspace(work=WORK)
            _copilot = _engine('copilot').Copilot(ws, log=lambda *a: print(*a, flush=True))
        return _copilot


def _engine(name):
    """Модуль из engine/ под своим именем: на Vercel имена api, public и copilot заняты функциями."""
    key = 'naskvoz_' + name
    if key not in sys.modules:
        if ENGINE not in sys.path:
            sys.path.insert(0, ENGINE)
        spec = importlib.util.spec_from_file_location(key, os.path.join(ENGINE, name + '.py'))
        mod = importlib.util.module_from_spec(spec)
        sys.modules[key] = mod
        spec.loader.exec_module(mod)
    return sys.modules[key]


# ---------- QR для жюри: на сайте он ведёт на адрес клиента, туннель не нужен

CLIENT_URL = os.environ.get('NASKVOZ_CLIENT_URL', 'https://naskvoz-vitrina.vercel.app')
_qr = {}


def public():
    if 'svg' not in _qr:
        _qr['svg'] = _engine('qr').svg(CLIENT_URL)
    return {'state': 'on', 'url': CLIENT_URL, 'reachable': True, 'error': None, 'qr': _qr['svg']}


# ---------- заявки с витрины: в памяти функции, по номеру «что после N» (как engine/public.py)

FIELDS = ('id', 'product', 'mat', 'w', 'h', 'offer', 'price', 'total', 'remnant', 'shape', 'edge', 'extras', 'count', 'sum')
ITEM_FIELDS = ('product', 'mat', 'w', 'h', 'offer', 'price', 'remnant', 'shape', 'edge', 'extras', 'line')
POST_PER_IP = 30
_reqs, _post_hits = [], {}


def _clean(v, n=80):
    """Заявку присылает любой телефон из интернета: только короткие строки и числа, без разметки."""
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        return v if abs(v) < 1e9 else None
    if isinstance(v, str):
        return v.replace('<', '').replace('>', '').strip()[:n]
    if isinstance(v, list):
        return [_clean(x, n) for x in v[:12] if isinstance(x, (str, int, float)) and not isinstance(x, bool)]
    return None


def _remnant(v):
    return v if isinstance(v, str) and len(v) <= 8 and v[:1].isalpha() and v[1:].isdigit() else None


def add_request(body, headers):
    if not isinstance(body, dict):
        raise ValueError('Заявка должна быть объектом JSON.')
    item = {k: _clean(body.get(k)) for k in FIELDS}
    item['remnant'] = _remnant(body.get('remnant'))
    if isinstance(body.get('items'), list):
        item['items'] = [dict({k: _clean(x.get(k)) for k in ITEM_FIELDS}, remnant=_remnant(x.get('remnant')))
                         for x in body['items'][:20] if isinstance(x, dict)]
    if not isinstance(item['product'], str) or not item['product']:
        item['product'] = 'Изделие'
    if not isinstance(item['mat'], str) or not all(isinstance(item[k], (int, float)) and 0 < item[k] < 10000 for k in ('w', 'h')):
        raise ValueError('В заявке нужны материал и размер.')
    ip = (headers.get('x-real-ip') or headers.get('x-forwarded-for') or '?').split(',')[0].strip()
    now = time.time()
    with _lock:
        recent = [t for t in _post_hits.get(ip, []) if now - t < WINDOW]
        if len(recent) >= POST_PER_IP:
            raise ValueError('Слишком много заявок подряд. Подождите несколько минут.')
        _post_hits[ip] = recent + [now]
        # номер — время в мс: функция может перезапуститься, а экран менеджера спрашивает «что после N»
        seq = max(int(now * 1000), (_reqs[-1]['seq'] + 1) if _reqs else 0)
        item.update(seq=seq, at=now, phone=True)
        _reqs.append(item)
        del _reqs[:-100]
    return {'ok': True, 'seq': seq}


def requests_after(after):
    with _lock:
        return {'items': [i for i in _reqs if i['seq'] > after], 'last': _reqs[-1]['seq'] if _reqs else 0}
