#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Контроль качества: проверка цен в ответах менеджеров по базе знаний.

Запуск отдельно:
    python3 engine/dialogs.py --kb ksm_knowledge_base.json --dialogs dialogs.csv --out verdicts.csv

Для каждого диалога «клиент → менеджер»: находим товар в базе (самое точное
совпадение названия, см. kb.py), достаём цену из ответа менеджера и сравниваем
с базой. Совпало — OK, не совпало — ERROR и верная цена из базы.

Только стандартная библиотека Python 3.
"""
import argparse
import csv
import os
import re

try:
    from kb import KnowledgeBase, norm
except ImportError:
    from .kb import KnowledgeBase, norm

# число перед «тг / ₸ / тенге»: 4 500, 10 050, 15500, 150
_RE_MONEY = re.compile(r'(?<![\d.,])(\d{1,3}(?: \d{3})+|\d+)(?:[.,](\d{1,2}))?\s*(?:тг|₸|тенге|тнг|kzt)')
_RE_NUM = re.compile(r'(?<![\d.,])(\d{1,3}(?: \d{3})+|\d+)(?:[.,](\d{1,2}))?')
_RE_SHEET = re.compile(r'лист')
_RE_BULK = re.compile(r'от\s*100|опт')


def _num(m):
    v = float(m.group(1).replace(' ', ''))
    if m.group(2):
        v += float('0.' + m.group(2))
    return v


def said_prices(text, product=None):
    """Цены, которые назвал менеджер. Название товара из текста убираем, чтобы
    цифры из названия (DS-100-12, 20 × 20, ZUNXIN 997) не склеились с ценой."""
    t = norm(text)
    if product is not None:
        name = re.escape(norm(product.name)).replace(r'\ ', r'\s+')
        t = re.sub(name, ' ', t)
    found = [_num(m) for m in _RE_MONEY.finditer(t)]
    if not found:
        found = [_num(m) for m in _RE_NUM.finditer(t)][-1:]
    return found


def check(client, manager, kb):
    """Один диалог. Возвращает verdict (OK/ERROR), correct (цена из базы или ''),
    product (название), said (что назвал менеджер), why (пояснение)."""
    m = kb.find(client)
    if not m or m.kind != 'exact':
        m2 = kb.find(manager)
        if m2 and (m2.kind == 'exact' or not m):
            m = m2
    if not m or not m.products:
        said = said_prices(manager)
        return {'verdict': 'ERROR', 'correct': '', 'product': '', 'said': said[0] if said else '',
                'why': 'товара нет в базе знаний: цену мог назвать только менеджер после уточнения'}
    ctx = norm(client) + ' ' + norm(manager)
    best = None
    for pr in m.products:
        if pr.kind == 'hardware':
            exp = pr.price_bulk if (_RE_BULK.search(norm(client)) and pr.price_bulk is not None) else pr.price_retail
            what = 'от 100 штук' if exp is not None and exp == pr.price_bulk and _RE_BULK.search(norm(client)) else 'в розницу'
        else:
            name_has_sheet = bool(pr.sheet)
            ask_sheet = bool(re.search(r'цел\w*\s+лист|за\s+лист|цен\w*\s+листа|стоит\s+лист|поч[её]м\s+лист', ctx)) or (
                not name_has_sheet and bool(_RE_SHEET.search(norm(client))))
            exp = pr.price_sheet if ask_sheet else pr.price_m2
            what = 'за лист' if ask_sheet else 'за м²'
        said = said_prices(manager, pr)
        valid = [x for x in (pr.price_m2, pr.price_sheet, pr.price_retail, pr.price_bulk) if x is not None]
        if not said:
            res = {'verdict': 'ERROR', 'correct': exp if exp is not None else '', 'product': pr.name, 'said': '',
                   'why': 'менеджер не назвал цену'}
        elif exp is None:
            res = {'verdict': 'ERROR', 'correct': '', 'product': pr.name, 'said': said[0],
                   'why': 'цены %s в базе нет, называть её было нельзя' % what}
        elif abs(said[0] - exp) <= 0.5 and all(any(abs(s - v) <= 0.5 for v in valid) for s in said):
            res = {'verdict': 'OK', 'correct': exp, 'product': pr.name, 'said': said[0],
                   'why': 'цена %s совпала с базой' % what}
        else:
            res = {'verdict': 'ERROR', 'correct': exp, 'product': pr.name, 'said': said[0],
                   'why': 'в базе %s %s ₸, менеджер назвал %s ₸' % (what, _fmt(exp), _fmt(said[0]))}
        if res['verdict'] == 'OK':
            return res
        if best is None:
            best = res
    return best


def _fmt(v):
    return format(int(round(v)), ',').replace(',', ' ') if float(v).is_integer() else str(v)


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def check_file(kb, path):
    rows = []
    for r in read_csv(path):
        res = check(r.get('client', ''), r.get('manager', ''), kb)
        res['id'] = r.get('id', '')
        c = res['correct']
        res['correct'] = '' if c == '' else (str(int(c)) if float(c).is_integer() else str(c))
        rows.append(res)
    return rows


def write_verdicts(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['id', 'verdict', 'correct'])
        for r in rows:
            w.writerow([r['id'], r['verdict'], r['correct']])


def write_explained(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['id', 'verdict', 'correct', 'товар_в_базе', 'назвал_менеджер', 'пояснение'])
        for r in rows:
            w.writerow([r['id'], r['verdict'], r['correct'], r['product'], r['said'], r['why']])


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(here, '..', 'data', 'PACK_for_teams', '2_assistant_crm')
    ap = argparse.ArgumentParser(description='Проверка цен в ответах менеджеров')
    ap.add_argument('--kb', default=os.path.join(data, 'ksm_knowledge_base.json'))
    ap.add_argument('--dialogs', default=os.path.join(data, 'dialogs_open.csv'))
    ap.add_argument('--out', default='verdicts.csv')
    a = ap.parse_args(argv)
    kb = KnowledgeBase.load(a.kb)
    rows = check_file(kb, a.dialogs)
    write_verdicts(a.out, rows)
    for r in rows:
        print(r['id'], r['verdict'], r['correct'], '|', r['product'], '|', r['why'])
    print('записано:', a.out)


if __name__ == '__main__':
    main()
