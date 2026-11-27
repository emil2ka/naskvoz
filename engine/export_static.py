#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Запасные файлы для экранов без сервера: python3 engine/export_static.py

Пишет в web/data/api/ ровно то, что отвечают запросы чтения сервера run.py:
stock.json, cutting.json, clients.json, managers.json, sale.json, vitrina.json.
Данные берутся из work/ (если папки нет — из открытых данных организаторов).
Раскрой берётся сохранённый (work/cutting.json) или из готового solution.csv; если нет
ни того ни другого, он посчитается (до 25 с).

Только стандартная библиотека Python 3.
"""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import api

NAMES = ('stock', 'cutting', 'clients', 'managers', 'sale', 'vitrina')


def main():
    t_all = time.time()
    ws = api.Workspace(log=print)
    out = os.path.join(api.ROOT, 'web', 'data', 'api')
    os.makedirs(out, exist_ok=True)
    calls = {'stock': ws.stock_view, 'cutting': ws.cutting, 'clients': ws.clients,
             'managers': ws.managers, 'sale': ws.sale, 'vitrina': ws.vitrina}
    for name in NAMES:
        t0 = time.time()
        data = calls[name]()
        path = os.path.join(out, name + '.json')
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, separators=(',', ':'))
        os.replace(tmp, path)
        print('%-14s %7.1f КБ за %.1f с' % (name + '.json', os.path.getsize(path) / 1024.0, time.time() - t0))
    print('записано в %s за %.0f с' % (os.path.relpath(out, api.ROOT), time.time() - t_all))


if __name__ == '__main__':
    main()
