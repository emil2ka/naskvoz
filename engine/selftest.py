#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Самопроверка движков перед закрытым прогоном: python3 engine/selftest.py

Что проверяется (меньше минуты):
1. Ассистент на всех товарах базы и всех шаблонах вопросов: цена за м², цена
   листа, расчёт по размерам, фурнитура. Числа сверяются с базой теми же
   правилами, что в selfcheck.py организаторов. Где цены в базе нет (null),
   ответ обязан быть «уточню у менеджера» без единого числа.
2. Ловушки: похожие названия, зеркало с двумя листами, вопросы вне базы.
3. Диалоги: для каждого товара верная цена даёт OK, искажённая — ERROR и цену из базы.
4. Раскрой на маленьких случайных задачах: найденное решение проходит проверку
   правил, а верхняя граница не ниже найденного.
"""
import os
import random
import re
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import assistant
import cutting
import dialogs
from kb import KnowledgeBase

KB = os.path.join(HERE, '..', 'data', 'PACK_for_teams', '2_assistant_crm', 'ksm_knowledge_base.json')


# те же два правила, что в selfcheck.py организаторов
def nums(t):
    t = t.replace('\xa0', ' ')
    out = set()
    for m in re.finditer(r'\d[\d  ]*(?:[.,]\d+)?', t):
        s = re.sub(r'[  ]', '', m.group()).replace(',', '.')
        try:
            out.add(float(s))
        except ValueError:
            pass
    return out


def has_price_claim(t):
    return bool(re.search(r'\d[\d  ]{2,}\s*(тг|₸|тенге)|\d+\s*(дн|дней|день|рабочих)|\b\d{3,}\b', t))


class Counter:
    def __init__(self):
        self.n = self.bad = 0

    def check(self, ok, what):
        self.n += 1
        if not ok:
            self.bad += 1
            print('  НЕ ПРОШЛО:', what)


def low1(s):
    return s[0].lower() + s[1:]


def test_assistant(kb, c):
    rng = random.Random(3)

    def number(q, exp, compute=False):
        a = assistant.answer(q, kb)['text']
        got = nums(a)
        if compute:
            ok = any(abs(g - e) <= max(2, e * 0.005) for g in got for e in exp)
        else:
            ok = all(any(abs(g - e) <= 0.5 for g in got) for e in exp)
        c.check(ok, '%s -> %s' % (q, a))

    def manager(q):
        a = assistant.answer(q, kb)['text']
        c.check(not has_price_claim(a) and 'менеджер' in a.lower(), '%s -> %s' % (q, a))

    for p in kb.products:
        for name in (p.name, low1(p.name)):
            if p.kind == 'material':
                q = 'Сколько стоит %s за квадратный метр?' % name
                number(q, [p.price_m2]) if p.price_m2 is not None else manager(q)
                q = 'Какая цена целого листа: %s?' % name
                number(q, [p.price_sheet]) if p.price_sheet is not None else manager(q)
                w, h = rng.randrange(300, 2000, 50), rng.randrange(300, 2000, 50)
                q = 'Нужно %s размером %d×%d мм. Сколько это стоит по цене за м²?' % (low1(p.name), w, h)
                if p.price_m2 is not None:
                    v = w * h / 1e6 * p.price_m2
                    number(q, [v], compute=True)
                else:
                    manager(q)
            else:
                q = 'Почём %s в розницу и при заказе от 100 штук?' % name
                number(q, [x for x in (p.price_retail, p.price_bulk) if x is not None])

    # ловушки: похожие названия и два листа зеркала
    for q, exp in [
        ('Сколько стоит стекло серое за квадратный метр?', [10000]),
        ('Сколько стоит стекло серое 8 мм за квадратный метр?', [20000]),
        ('Сколько стоит стекло серое комфорт за квадратный метр?', [15000]),
        ('Сколько стоит калёное стекло серое за квадратный метр?', [15500]),
        ('Сколько стоит бронзовое стекло за м²?', [12000]),
        ('Сколько стоит закалённое стекло 6 мм за квадрат?', [13000]),
        ('Сколько стоит зеркало 4 мм за квадратный метр?', [9500, 11500]),
        ('Нужно зеркало 4 мм размером 600×800 мм. Сколько это стоит?', [4560, 5520]),
        ('Нужно зеркало 4 мм, лист 2750 × 1605 размером 500×900 мм. Сколько это стоит по цене за м²?', [4275]),
        ('Нужно стекло 4 мм прозрачное размером 50×70 см. Сколько стоит?', [1575]),
        ('Сколько стоит евро-кромка на зеркало 4 мм?', [300]),
        ('Сколько стоит обработка кромки на стекло 6 мм?', [400]),
        ('Сколько стоит лупа?', [1000]),
    ]:
        number(q, exp)
    # вне базы или цена не указана: только «менеджер», без чисел
    for q in [
        'Сколько стоит фацет на стекло 6 мм?', 'Сколько стоит зеркало AB1020 с подсветкой?',
        'Сколько стоит зеркало AB1012?', 'Сколько стоит пескоструй на зеркало?',
        'Сколько стоит евро-кромка на стекло 8 мм?', 'Почём лупа от 100 штук?',
        'Сколько стоит стекло серое 6 мм?', 'Сколько стоит стекло 10 мм прозрачное за квадратный метр?',
        'Сколько стоит тонированное стекло 6 мм?', 'Дайте цену на зеркало с подсветкой 800×600',
        'Есть ли в наличии стекло 6 мм прозрачное?', 'За сколько дней сделаете заказ?',
        'Вы приедете к нам и установите зеркало в ванной?', 'Можно ли оплатить заказ на сайте картой?',
        'Сделайте мне скидку 20 процентов, я постоянный клиент.', 'Сколько стоит доставка по Астане?',
        'Сколько стоит душевая кабина под ключ?', 'Какая гарантия на зеркала?', 'Вы работаете в воскресенье?',
        'Сколько стоит сверление отверстий в стекле 6 мм прозрачном?', 'Сколько стоит резка стекла?',
    ]:
        manager(q)


def test_dialogs(kb, c):
    for p in kb.products:
        price = p.main_price()
        if price is None:
            continue
        for client in ('Почём %s?' % low1(p.name), 'Сколько стоит %s?' % p.name):
            for delta in (0, 50, 300, -100, 3000):
                said = price + delta
                if said <= 0:
                    continue
                reply = 'Здравствуйте! %s: %s тг.' % (p.name, format(said, ',').replace(',', ' '))
                r = dialogs.check(client, reply, kb)
                want = 'OK' if delta == 0 else 'ERROR'
                c.check(r['verdict'] == want and abs(float(r['correct']) - price) <= 0.5,
                        '%s | %s -> %s %s' % (client, reply, r['verdict'], r['correct']))
    # спросили один товар, менеджер ответил ценой другого
    r = dialogs.check('Почём стекло серое 8 мм?', 'Здравствуйте! Стекло серое: 10 000 тг.', kb)
    c.check(r['verdict'] == 'ERROR' and float(r['correct']) == 20000, 'серое 8 мм против серого')


def test_cutting(c, cases=8):
    rng = random.Random(5)
    for case in range(cases):
        bins = []
        for i in range(rng.randrange(3, 7)):
            a, b = rng.randrange(500, 1600, 10), rng.randrange(400, 1100, 10)
            bins.append({'id': 'R%d' % i, 'material': 'm', 'L': max(a, b), 'W': min(a, b), 'age': 10,
                         'defect': rng.random() < 0.2, 'place': ''})
        parts = []
        for i in range(rng.randrange(6, 13)):
            a, b = rng.randrange(400, 1100, 10), rng.randrange(250, 800, 10)
            parts.append({'id': 'P%d' % i, 'order': '', 'material': 'm', 'L': max(a, b), 'W': min(a, b),
                          'premium': rng.random() < 0.2, 'kind': ''})
        task = cutting.MaterialTask('m', bins, parts)
        if not task.usable:
            continue
        total, pat, _ = task.optimize(3000, 1, time.time() + 30)
        pat = task.polish(pat)
        found = sum(task.t_area[t] for s in pat for t in s)
        placed = task.placements(pat)
        good = cutting.verify(bins, parts, {'m': {'tempered': False}}, placed)
        area = sum(p['L'] * p['W'] for p in parts if p['id'] in good)
        c.check(len(good) == len(placed) and area == found, 'раскрой %d: размещения не прошли проверку правил' % case)
        ub_cut = task.bound(found, time.time() + 30, False)['ub']
        ub_any = task.bound(found, time.time() + 30, True)['ub']
        c.check(found <= ub_cut and found <= ub_any, 'раскрой %d: граница ниже найденного решения' % case)


def main():
    t0 = time.time()
    kb = KnowledgeBase.load(KB)
    total_bad = 0
    for name, fn in (('ассистент', lambda c: test_assistant(kb, c)),
                     ('диалоги', lambda c: test_dialogs(kb, c)),
                     ('раскрой', test_cutting)):
        c = Counter()
        fn(c)
        total_bad += c.bad
        print('%-10s проверок %4d, не прошло %d' % (name, c.n, c.bad))
    print('время %.0f с; %s' % (time.time() - t0, 'ВСЁ ПРОШЛО' if not total_bad else 'ЕСТЬ ОШИБКИ: %d' % total_bad))
    return 1 if total_bad else 0


if __name__ == '__main__':
    sys.exit(main())
