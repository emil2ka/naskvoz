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
            spec = importlib.util.spec_from_file_location('naskvoz_copilot', os.path.join(ENGINE, 'copilot.py'))
            mod = importlib.util.module_from_spec(spec)
            sys.modules['naskvoz_copilot'] = mod
            spec.loader.exec_module(mod)
            _copilot = mod.Copilot(ws, log=lambda *a: print(*a, flush=True))
        return _copilot
