#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Карточки продажи: 5 остатков, которые не пошли в раскрой.

Запуск отдельно:
    python3 engine/sale_cards.py --stock stock.csv --materials materials.csv --solution solution.csv --out sale_cards.csv

Цена остатка — доля от стоимости такого же куска нового стекла
(площадь × цена за м² из materials.csv), всегда в пределах 30–70 %:
    свежий остаток без дефектов      70 %
    за каждый день на складе         −0,25 п. п. за 3,65 дня (за год −25 п. п.)
    дефект (скол или трещина)        −15 п. п.
    не ниже                          30 %
Расчёт цены написан в описании каждой карточки.

Покупатели (top3_buyers) берутся ТОЛЬКО из файла buyers_top50.csv. Если файла
ещё нет, в колонке стоит явная пометка: организации здесь не выдумываются.

Только стандартная библиотека Python 3.
"""
import argparse
import csv
import os

try:
    from cutting import load_stock, load_materials, read_csv, NEW
except ImportError:
    from .cutting import load_stock, load_materials, read_csv, NEW

K_MAX, K_MIN = 0.70, 0.30
K_AGE_YEAR = 0.25       # за год на складе
K_DEFECT = 0.15
NO_BUYERS = 'СПИСОК ПОКУПАТЕЛЕЙ ЕЩЁ НЕ ГОТОВ (нет файла buyers_top50.csv)'

# кому предлагать: категории из buyers_top50.csv в порядке убывания интереса
BUYERS = {
    'mirror': (['салон', 'мебельная фабрика', 'дизайн-студия', 'магазин', 'торговый центр', 'кафе или ресторан'],
               'салоны красоты и фитнес-залы (зеркала в зал), мебельные фабрики (зеркальные фасады и вставки), дизайн-студии'),
    'clear-thin': (['мебельная фабрика', 'магазин', 'окна и двери', 'дизайн-студия', 'строительная компания'],
                   'мебельные фабрики и мастерские (полки, вставки в фасады, дверцы), магазины мебели и фурнитуры'),
    'clear-thick': (['мебельная фабрика', 'дизайн-студия', 'кафе или ресторан', 'строительная компания', 'магазин'],
                    'мебельные фабрики (столешницы, столы), дизайн-студии и кафе (перегородки, витрины)'),
    'tinted': (['дизайн-студия', 'мебельная фабрика', 'кафе или ресторан', 'торговый центр', 'салон'],
               'дизайн-студии и мебельные фабрики (тонированные фасады, перегородки, столешницы), кафе и рестораны'),
    'tempered': (['мебельная фабрика', 'магазин', 'окна и двери', 'строительная компания', 'дизайн-студия'],
                 'мебельные фабрики и магазины: готовая калёная деталь точного размера (полка, дверца, вставка), резать её нельзя'),
}


def group_of(material_id, info):
    if info.get('tempered'):
        return 'tempered'
    name = (info.get('name') or material_id).lower()
    if 'зеркал' in name or 'mirror' in material_id:
        return 'mirror'
    if 'сер' in name or 'бронз' in name or 'grey' in material_id or 'bronze' in material_id:
        return 'tinted'
    return 'clear-thick' if info.get('thickness', 0) >= 8 else 'clear-thin'


def fmt(v):
    return format(int(round(v)), ',').replace(',', ' ')


def price_remnant(rem, info):
    """Цена остатка и её расчёт. Возвращает словарь: new_cost, k, price, steps."""
    area = rem['L'] * rem['W'] / 1e6
    new_cost = area * info.get('price_m2', 0)
    age = max(0, rem['age'])
    k_age = K_AGE_YEAR * min(age, 365) / 365.0
    k = K_MAX - k_age - (K_DEFECT if rem['defect'] else 0.0)
    k = max(K_MIN, min(K_MAX, k))
    price = round(new_cost * k / 100.0) * 100
    lo, hi = new_cost * K_MIN, new_cost * K_MAX
    if not (lo <= price <= hi):          # округление до сотен вывело за рамки: округляем мельче
        price = round(new_cost * k / 10.0) * 10
        if not (lo <= price <= hi):
            price = int(round(new_cost * k))
    return {'area': area, 'new_cost': new_cost, 'k': k, 'price': int(price),
            'share': price / new_cost if new_cost else 0.0, 'k_age': k_age}


def load_buyers(path):
    if not path or not os.path.exists(path):
        return None
    rows = read_csv(path)
    out = []
    for r in rows:
        name = (r.get('name') or '').strip()
        if not name:
            continue
        try:
            score = float((r.get('score') or '0').replace(',', '.'))
        except ValueError:
            score = 0.0
        out.append({'name': name, 'category': (r.get('category') or '').strip().lower(),
                    'city': (r.get('city') or '').strip(), 'score': score})
    return out or None


def top3(buyers, group, taken):
    """Три покупателя под группу материала: сначала подходящие категории, внутри —
    по оценке. Уже предложенных в других карточках берём в последнюю очередь."""
    if not buyers:
        return NO_BUYERS
    cats = BUYERS[group][0]

    def rank(b):
        c = b['category']
        pos = next((i for i, x in enumerate(cats) if x in c or c in x), len(cats))
        return (taken.get(b['name'], 0), pos, -b['score'], b['name'])
    pick = sorted(buyers, key=rank)[:3]
    for b in pick:
        taken[b['name']] = taken.get(b['name'], 0) + 1
    return '; '.join(b['name'] for b in pick)


def build_cards(stock, materials, used_ids, buyers=None, n=5):
    """Пять карточек: самые дорогие из неиспользованных остатков, не больше двух
    на один материал (чтобы предложения шли разным покупателям)."""
    used = set(used_ids)
    cand = []
    for rem in stock:
        if rem['id'] in used:
            continue
        info = materials.get(rem['material'])
        if not info or not info.get('price_m2'):
            continue
        cand.append((price_remnant(rem, info), rem, info))
    cand.sort(key=lambda c: (-c[0]['price'], c[1]['id']))
    chosen, per_mat = [], {}
    for limit in (2, 99):
        for c in cand:
            if len(chosen) >= n:
                break
            if c in chosen or per_mat.get(c[1]['material'], 0) >= limit:
                continue
            chosen.append(c)
            per_mat[c[1]['material']] = per_mat.get(c[1]['material'], 0) + 1
    taken = {}
    cards = []
    for pr, rem, info in chosen:
        group = group_of(rem['material'], info)
        state = 'есть дефект (скол или трещина)' if rem['defect'] else 'без дефектов'
        title = '%s, остаток %d×%d мм — %s ₸' % (info['name'], rem['L'], rem['W'], fmt(pr['price']))
        area_txt = ('%.3f' % pr['area']).rstrip('0').rstrip('.').replace('.', ',')
        calc = 'Расчёт цены: новое такое же стекло стоит %s м² × %s ₸ = %s ₸. Остаток лежит %d дн.: 70 %% − %.0f п. п. за возраст%s = %.0f %% от нового, это %s ₸ (округлено до сотен, выходит %.0f %%).' % (
            area_txt, fmt(info['price_m2']), fmt(pr['new_cost']), rem['age'], 100 * pr['k_age'],
            ' − 15 п. п. за дефект' if rem['defect'] else '', 100 * pr['k'], fmt(pr['price']), 100 * pr['share'])
        note = ''
        if info.get('tempered'):
            note = ' Калёное стекло не режут: продаётся как готовая деталь ровно в этот размер.'
        elif rem['defect']:
            note = ' Из-за дефекта подойдёт под резку на меньшие детали, где скол можно обойти.'
        desc = '%s, %d×%d мм, %s. %s%s Лежит: %s. Кому: %s.' % (
            info['name'], rem['L'], rem['W'], state, calc, note, rem['place'], BUYERS[group][1])
        cards.append({'remnant_id': rem['id'], 'title': title, 'price_tg': pr['price'], 'description': desc,
                      'target_buyer': BUYERS[group][1], 'top3_buyers': top3(buyers, group, taken),
                      'share': pr['share'], 'new_cost': pr['new_cost']})
    return cards


def used_from_solution(path):
    return {r.get('remnant_id', '').strip() for r in read_csv(path)
            if r.get('remnant_id', '').strip() and r.get('remnant_id', '').strip().upper() != NEW}


def write_cards(path, cards):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers'])
        for c in cards:
            w.writerow([c['remnant_id'], c['title'], c['price_tg'], c['description'], c['target_buyer'], c['top3_buyers']])


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.join(here, '..')
    data = os.path.join(root, 'data', 'PACK_for_teams', '1_ostatki')
    ap = argparse.ArgumentParser(description='Карточки продажи неиспользованных остатков')
    ap.add_argument('--stock', default=os.path.join(data, 'stock_open.csv'))
    ap.add_argument('--materials', default=os.path.join(data, 'materials.csv'))
    ap.add_argument('--solution', default='solution.csv', help='наш раскрой: остатки из него в продажу не идут')
    ap.add_argument('--buyers', default=os.path.join(root, 'buyers_top50.csv'))
    ap.add_argument('--out', default='sale_cards.csv')
    a = ap.parse_args(argv)
    stock = load_stock(read_csv(a.stock))
    materials = load_materials(read_csv(a.materials))
    cards = build_cards(stock, materials, used_from_solution(a.solution), load_buyers(a.buyers))
    write_cards(a.out, cards)
    for c in cards:
        print(c['remnant_id'], c['price_tg'], '(%.0f %% от %s)' % (100 * c['share'], fmt(c['new_cost'])), '|', c['top3_buyers'])
    print('записано:', a.out)


if __name__ == '__main__':
    main()
