#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка buyers_top50.csv по правилам кейса (раздел 5).

    python3 tools/check_buyers.py                 проверить buyers_top50.csv в корне проекта
    python3 tools/check_buyers.py другой.csv      проверить другой файл

Правила: колонки name, city, category, url, why, source_url, score; ровно 50 разных организаций;
не меньше 5 категорий; не меньше 30 в Астане; категории только из списка кейса; why — одно предложение;
score — целое от 0 до 100; ссылки начинаются с http. Ссылки не открывает: это делается руками.
Только стандартная библиотека Python 3.
"""
import collections
import csv
import os
import re
import sys

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
COLUMNS = ['name', 'city', 'category', 'url', 'why', 'source_url', 'score']
CATEGORIES = {'мебельная фабрика', 'дизайн-студия', 'строительная компания', 'окна и двери', 'магазин',
              'торговый центр', 'кафе или ресторан', 'салон', 'другое'}
PRIVATE = re.compile(r'\bИП\b|@|\+7|\b8[\s(-]*7\d{2}', re.I)       # ИП с именем, почта, телефон


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'buyers_top50.csv')
    with open(path, encoding='utf-8-sig') as f:
        reader = csv.DictReader(f)
        header = reader.fieldnames or []
        rows = list(reader)
    errors, warnings = [], []
    if header != COLUMNS:
        errors.append('колонки %s, нужно %s' % (','.join(header), ','.join(COLUMNS)))
    names = [r.get('name', '').strip() for r in rows]
    if len(rows) != 50:
        errors.append('строк %d, нужно ровно 50' % len(rows))
    dup = [n for n, k in collections.Counter(n.lower() for n in names).items() if k > 1]
    if dup:
        errors.append('организации повторяются: %s' % ', '.join(dup))
    cats = collections.Counter(r.get('category', '').strip() for r in rows)
    if len(cats) < 5:
        errors.append('категорий %d, нужно не меньше 5' % len(cats))
    astana = sum(1 for r in rows if r.get('city', '').strip() == 'Астана')
    if astana < 30:
        errors.append('в Астане %d, нужно не меньше 30' % astana)
    for i, r in enumerate(rows, start=2):                         # номер строки в файле с заголовком
        where = 'строка %d (%s)' % (i, r.get('name', '').strip() or 'без имени')
        if not r.get('name', '').strip():
            errors.append(where + ': пустое name')
        if r.get('category', '').strip() not in CATEGORIES:
            errors.append(where + ': категории «%s» нет в списке кейса' % r.get('category', ''))
        for col in ('url', 'source_url'):
            if not r.get(col, '').strip().startswith('http'):
                errors.append(where + ': %s не ссылка' % col)
        why = r.get('why', '').strip()
        if not why:
            errors.append(where + ': пустое why')
        elif len(re.findall(r'[.!?](\s|$)', why)) > 1:
            warnings.append(where + ': в why больше одного предложения')
        try:
            score = int(r.get('score', ''))
            if not 0 <= score <= 100:
                raise ValueError
        except ValueError:
            errors.append(where + ': score «%s» — нужно целое от 0 до 100' % r.get('score', ''))
        if any(PRIVATE.search(r.get(c, '')) for c in ('name', 'why')):
            warnings.append(where + ': похоже на ИП, телефон или почту — личные данные в список не берём')
    print('строк %d, разных организаций %d, категорий %d, в Астане %d' % (len(rows), len(set(n.lower() for n in names)), len(cats), astana))
    for w in warnings:
        print('  внимание:', w)
    for e in errors:
        print('  ОШИБКА:', e)
    print('всё по правилам' if not errors else 'есть ошибки: %d' % len(errors))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
