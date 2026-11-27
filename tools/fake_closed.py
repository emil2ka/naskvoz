#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Учебный «закрытый набор» для репетиции воскресного прогона.

    python3 tools/fake_closed.py            пишет rehearsal/closed.zip

Берёт открытые файлы, называет их как в воскресенье (stock_closed_A.csv и т.д.), убирает метку
«вернулся_за_60_дней» из заявок, перемешивает строки и кладёт всё в zip — как скачают с сайта.
"""
import csv, io, os, random, zipfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
PACK = os.path.join(ROOT, 'data', 'PACK_for_teams')
SRC = {
    'stock_closed_A.csv': '1_ostatki/stock_open.csv',
    'orders_closed_A.csv': '1_ostatki/orders_open.csv',
    'questions_closed.csv': '2_assistant_crm/questions_open.csv',
    'applications_closed.csv': '2_assistant_crm/applications_open.csv',
    'dialogs_closed.csv': '2_assistant_crm/dialogs_open.csv',
}
rnd = random.Random(29)
os.makedirs(os.path.join(ROOT, 'rehearsal'), exist_ok=True)
out = os.path.join(ROOT, 'rehearsal', 'closed.zip')
with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED) as z:
    for name, rel in SRC.items():
        with open(os.path.join(PACK, rel), encoding='utf-8') as f:
            rows = list(csv.DictReader(f))
        cols = [c for c in rows[0] if c != 'вернулся_за_60_дней']
        if name.startswith(('stock', 'orders', 'applications')):
            rnd.shuffle(rows)
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=cols, extrasaction='ignore', lineterminator='\n')
        w.writeheader(); w.writerows(rows)
        z.writestr('closed_set/' + name, buf.getvalue())
print('готово:', os.path.relpath(out, ROOT))
