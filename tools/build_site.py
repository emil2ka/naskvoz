#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Сайт без сервера (Vercel): два адреса из одной папки web/.

    python3 tools/build_site.py ПАПКА

ПАПКА/naskvoz          — адрес проекта: рабочее место менеджера, презентация /pitch/ и AI-менеджер
ПАПКА/naskvoz-vitrina  — адрес для клиента: только витрина, открывается с корня адреса

AI-менеджер, QR для жюри и заявки с витрины на сайте — функции Vercel api/copilot.py, health.py, public.py,
requests.py (исходники в tools/site/), внутри тот же engine/copilot.py. QR ведёт на адрес клиента, заявка оттуда
приходит на экран менеджера на сайте. Ключ Claude задаётся в проекте Vercel переменной ANTHROPIC_API_KEY (в файлы не попадает);
без ключа помощник на сайте пишет, что не подключён.

Имя папки — имя проекта на Vercel, а значит и адрес: naskvoz.vercel.app, naskvoz-vitrina.vercel.app.
Выложить: из каждой папки `vercel deploy --prod --yes`.

Данные — чистые открытые данные во временной папке, а не work/ проекта: что бы ни делали на
репетиции, на сайте склад и раскрой как в README. Готовый раскрой берётся из work/cache, если он там есть.
Без сервера экраны читают data/api/*.json (см. web/api.js); health.json со static: true прячет QR,
а AI-менеджер пишет, что работает только в программе на компьютере.
"""
import json
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WEB = os.path.join(ROOT, 'web')
sys.path.insert(0, os.path.join(ROOT, 'engine'))

import api  # noqa: E402

CLIENT_FILES = ['vitrina.html', 'vitrina.js', 'vitrina.css', 'styles.css', 'stage.js', 'liquid.js', 'api.js',
                'layout.js', 'icons.js', 'favicon.svg']
FUNCTIONS = {'api/*.py': {'maxDuration': 60, 'includeFiles': 'api/_lib/**'}}
# витрина шлёт заявку на /api/request, экран менеджера забирает их с /api/requests — это одна функция (общая память);
# QR открывается кнопкой: POST /api/public/start, как в программе
MANAGER_REWRITES = [{'source': '/api/request', 'destination': '/api/requests'},
                    {'source': '/api/public/:path*', 'destination': '/api/public'}]
# адрес клиента без своих функций: заявку с телефона передаём на сайт менеджера
CLIENT_REWRITES = [{'source': '/api/request', 'destination': 'https://naskvoz.vercel.app/api/requests'}]
CACHE = {'headers': [{'source': '/(assets|vendor)/(.*)', 'headers': [{'key': 'Cache-Control', 'value': 'public, max-age=86400'}]}]}
HEALTH = {'ok': True, 'static': True, 'copilot': {'model': 'claude-haiku-5-5', 'ready': False,
          'error': 'На сайте помощник не подключён: он работает в программе на компьютере (python3 run.py)'}}


def export_data():
    with tempfile.TemporaryDirectory() as tmp:
        cache = os.path.join(ROOT, 'work', 'cache')
        if os.path.isdir(cache):
            shutil.copytree(cache, os.path.join(tmp, 'cache'))
        ws = api.Workspace(work=tmp)
        data = {'stock': ws.stock_view(), 'cutting': ws.cutting(), 'clients': ws.clients(),
                'managers': ws.managers(), 'sale': ws.sale(), 'vitrina': ws.vitrina(), 'health': HEALTH}
    c = data['cutting']
    print('Открытые данные: раскрой %.2f %%, %s ₸, %d из %d деталей, склад %s ₸' % (
        c['coverage'] * 100, '{:,}'.format(c['money']).replace(',', ' '), c['parts_from_stock'], c['parts_total'],
        '{:,}'.format(data['stock']['total_value']).replace(',', ' ')))
    return data


def put_data(site, data, names):
    d = os.path.join(site, 'data', 'api')
    if os.path.isdir(d):
        shutil.rmtree(d)
    os.makedirs(d)
    for n in names:
        with open(os.path.join(d, n + '.json'), 'w', encoding='utf-8') as f:
            json.dump(data[n], f, ensure_ascii=False)


def fresh(site):
    """Пустая папка сайта; привязка к проекту Vercel (.vercel) сохраняется."""
    os.makedirs(site, exist_ok=True)
    for name in os.listdir(site):
        if name == '.vercel':
            continue
        p = os.path.join(site, name)
        shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.remove(p)
    with open(os.path.join(site, 'vercel.json'), 'w', encoding='utf-8') as f:
        json.dump(CACHE, f, ensure_ascii=False, indent=2)


def add_copilot(site):
    """Функции Vercel для AI-менеджера и всё, что нужно engine/copilot.py: движок, открытые данные, готовый раскрой."""
    fn, lib = os.path.join(site, 'api'), os.path.join(site, 'api', '_lib')
    os.makedirs(os.path.join(lib, 'cache'))
    for name in ('copilot.py', 'health.py', 'public.py', 'requests.py'):
        shutil.copy2(os.path.join(ROOT, 'tools', 'site', name), os.path.join(fn, name))
    shutil.copy2(os.path.join(ROOT, 'tools', 'site', 'naskvoz_site.py'), lib)
    shutil.copytree(os.path.join(ROOT, 'engine'), os.path.join(lib, 'engine'), ignore=shutil.ignore_patterns('__pycache__', '*.md'))
    shutil.copytree(api.PACK, os.path.join(lib, 'data', 'PACK_for_teams'), ignore=shutil.ignore_patterns('__pycache__'))
    shutil.copy2(os.path.join(ROOT, 'buyers_top50.csv'), lib)
    cache = os.path.join(ROOT, 'work', 'cache')
    for name in os.listdir(cache) if os.path.isdir(cache) else []:
        if name.startswith('cutting-') and name.endswith('.json'):
            shutil.copy2(os.path.join(cache, name), os.path.join(lib, 'cache', name))
    shutil.copy2(os.path.join(ROOT, 'requirements.txt'), site)
    with open(os.path.join(site, 'vercel.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(CACHE, functions=FUNCTIONS, rewrites=MANAGER_REWRITES), f, ensure_ascii=False, indent=2)


def main():
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = os.path.abspath(sys.argv[1])
    if out == ROOT or out.startswith(WEB + os.sep) or out == WEB:
        sys.exit('Папку сайта нужно указать вне проекта и вне web/.')
    data = export_data()

    # адрес проекта: всё рабочее место менеджера
    site = os.path.join(out, 'naskvoz')
    fresh(site)
    for name in os.listdir(WEB):
        if name.startswith('.'):
            continue
        src, dst = os.path.join(WEB, name), os.path.join(site, name)
        shutil.copytree(src, dst) if os.path.isdir(src) else shutil.copy2(src, dst)
    put_data(site, data, ['stock', 'cutting', 'clients', 'managers', 'sale', 'vitrina', 'health'])
    add_copilot(site)

    # адрес для клиента: витрина с корня, без экрана менеджера
    site = os.path.join(out, 'naskvoz-vitrina')
    fresh(site)
    for name in CLIENT_FILES:
        shutil.copy2(os.path.join(WEB, name), os.path.join(site, name))
    shutil.copy2(os.path.join(WEB, 'vitrina.html'), os.path.join(site, 'index.html'))
    shutil.copytree(os.path.join(WEB, 'vendor'), os.path.join(site, 'vendor'))
    os.makedirs(os.path.join(site, 'assets'))
    for name in os.listdir(os.path.join(WEB, 'assets')):
        if name.startswith('room_'):
            shutil.copy2(os.path.join(WEB, 'assets', name), os.path.join(site, 'assets', name))
    put_data(site, data, ['vitrina', 'health'])
    with open(os.path.join(site, 'vercel.json'), 'w', encoding='utf-8') as f:
        json.dump(dict(CACHE, rewrites=CLIENT_REWRITES), f, ensure_ascii=False, indent=2)

    for name in ('naskvoz', 'naskvoz-vitrina'):
        size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(os.path.join(out, name)) for f in fs)
        print('%-16s %5.1f МБ  %s' % (name, size / 1e6, os.path.join(out, name)))


if __name__ == '__main__':
    main()
