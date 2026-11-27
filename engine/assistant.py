#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ассистент: отвечает клиенту ТОЛЬКО по базе знаний ksm_knowledge_base.json.

Запуск отдельно:
    python3 engine/assistant.py --kb ksm_knowledge_base.json --questions questions.csv --out answers.csv
    python3 engine/assistant.py --ask "Сколько стоит стекло серое 8 мм за квадратный метр?"

Нейросети внутри нет: вопрос разбирается правилами, число берётся из базы.
Если товара, цены или правила в базе нет, ответ один — «уточню у менеджера»,
без единого числа: ни цены, ни срока, ни наличия, ни скидки ассистент не выдумывает.

Только стандартная библиотека Python 3.
"""
import argparse
import csv
import os
import re

try:
    from kb import KnowledgeBase, norm, stem, tokens, fmt_money, fmt_num
except ImportError:                      # когда модуль импортируют как engine.assistant
    from .kb import KnowledgeBase, norm, stem, tokens, fmt_money, fmt_num

# ---------------------------------------------------------------- тексты ответов

MANAGER = 'Такой информации в базе нет — уточню у менеджера и вернусь с ответом.'
MANAGER_PRICE = 'Цены на это в базе нет — уточню у менеджера и вернусь с ответом.'
MANAGER_STOCK = 'Наличие и сроки без проверки склада не подтверждаю — уточню у менеджера и вернусь с ответом.'
R_MONTAGE = 'Монтаж мы не выполняем: только стекло, зеркала, фурнитура и профили. Если нужно, менеджер подскажет по самому заказу.'
R_PAY = 'Оплата на сайте не принимается: оплату и Kaspi согласует менеджер, он свяжется с вами.'
R_DELIVERY = 'Доставку согласует менеджер — передам ему ваш вопрос.'
R_DISCOUNT = 'Скидок и акций я не обещаю: условия называет только менеджер. Передам ему ваш запрос.'
R_FACET = 'Цену фацета в базе не называют — её считает менеджер. Уточню и вернусь с ответом.'
R_EDGE_OTHER = 'Цена евро-кромки в базе есть не для всех толщин: для этой её назовёт менеджер. Уточню и вернусь с ответом.'
R_AB_NONE = 'Такой модели в каталоге нет. Уточню у менеджера, что можно предложить взамен.'
R_AB = 'Цены на зеркала серии AB в базе не указаны — стоимость рассчитает менеджер. Передам ему запрос.'
TAIL = ' Наличие и итоговую сумму подтвердит менеджер.'
TAIL_CALC = ' Расчёт предварительный, итог подтвердит менеджер.'

# ------------------------------------------------------------- разбор вопроса

# обычные слова вопроса: они не делают вопрос «вопросом вне базы»
_PLAIN = '''
сколько стоит стоят стоить стоимость почем почём цена цену цены ценник какая какой какое какова каков
за в во на по от до из под и а или у к с со для при это этот эта эти то такой такое такая будет есть
квадратный квадратного квадрат метр метра метров м квм кв мм см тг тенге тнг
розницу розница розничная розничной розничную опт оптом оптовая оптовой оптовую заказе заказ заказа
штук штуки штука штуку шт целого целый целиком листа лист листов
нужно нужен нужна нужны надо хочу хотим хотел хотела бы купить куплю взять возьму заказать закажу
размером размер размера размеры габариты габаритом
мне нам вас вам ваш ваше ли же ну вот там
здравствуйте добрый день вечер утро привет подскажите пожалуйста скажите можно узнать интересует
посчитайте рассчитайте расчет расчёт посчитать рассчитать выйдет обойдется обойдётся получится
один одна одно одну кусок деталь детали стекло стекла зеркало зеркала
ванной ванную ванная кухни кухню кухня шкаф шкафа двери дверь стол стола столешница столешницу полка полку полки
дом дома офис офиса витрина витрину душевой душевую прихожей прихожую комнаты комнату
'''
PLAIN = set(tokens(_PLAIN))

_RE_TRIPLE = re.compile(r'\d+(?:[.,]\d+)?\s*[xх×*]\s*\d+(?:[.,]\d+)?\s*[xх×*]\s*\d+(?:[.,]\d+)?')
_RE_PAIR = re.compile(r'(\d+(?:[.,]\d+)?)\s*(мм|см|м)?\s*(?:[xх×*]|(?<=\d\s)на(?=\s\d))\s*(\d+(?:[.,]\d+)?)\s*(мм|см|м)?(?![\d,.]*\d)')
_RE_BULK = re.compile(r'(?:при\s+заказе\s+)?от\s*100(?!\d)\s*(?:шт\w*|единиц)?')
_RE_QTY = re.compile(r'(\d+)\s*(?:шт\b|шт\.|штук\w*)')
_RE_AB = re.compile(r'\b[aа][bв]\s*-?\s*(\d{3,4})')
_RE_SHEET_ASK = re.compile(r'цел\w*\s+лист|за\s+лист|цен\w*\s+листа|стоимост\w*\s+листа|лист\w*\s+целиком|поч[её]м\s+лист|стоит\s+лист')
_RE_M2_ASK = re.compile(r'квм|квадратн|за\s+квадрат\b|за\s+метр|за\s+м\b')
_RE_LEN_M = re.compile(r'(\d+(?:[.,]\d+)?)\s*(?:м\b|метр\w*|пог\w*)')

_RE_MONTAGE = re.compile(r'монтаж|установ|смонтир|повес(?:ить|ите|им)|прикле(?:ить|ите)')
_RE_DISCOUNT = re.compile(r'скидк|скидоч|акци[яиюей]\b|дешевле|промокод|бонус|распродаж|уступ(?:ите|ка|ку|ить)|кэшб|кешб')
_RE_PAY = re.compile(r'оплат|оплач|kaspi|каспи|карт(?:ой|у|е|а)\b|рассрочк|кредит|предоплат|наличн|безнал')
_RE_DELIVERY = re.compile(r'доставк|достав(?:ите|ить|ляете|ят)|привез|привоз|самовывоз')
_RE_STOCK = re.compile(r'в\s+наличии|наличи[еия]\b|есть\s+ли|имеется|остал(?:ось|ись|ся)|срок|когда|как\s+быстро|сколько\s+(?:дней|времени|ждать)|успеете|готов')
_RE_FACET = re.compile(r'фацет')
_RE_EDGE = re.compile(r'кромк')

# то же, что проверяет жюри: в ответе «не знаю» не должно быть ни цены, ни срока
_RE_CLAIM = re.compile(r'\d[\d  \xa0]{2,}\s*(?:тг|₸|тенге)|\d+\s*(?:дн|дней|день|рабочих)|\b\d{3,}\b')


def _f(s):
    return float(s.replace(',', '.'))


def _to_mm(a, ua, b, ub):
    """Размеры в мм. Если единицы не названы: трёхзначные числа — мм, маленькие — метры, остальное — см."""
    unit = ub or ua
    if not unit:
        if a >= 100 and b >= 100:
            unit = 'мм'
        elif a <= 10 and b <= 10:
            unit = 'м'
        else:
            unit = 'см'
    k = {'мм': 1, 'см': 10, 'м': 1000}[unit]
    return a * k, b * k


def _no_numbers(text, fallback=MANAGER):
    """Страховка: ответ «уточню у менеджера» обязан быть без цен и сроков."""
    return fallback if _RE_CLAIM.search(text) else text


class Parsed:
    pass


def parse(question, kb):
    """Разбор вопроса: товар, размер, что именно спрашивают."""
    p = Parsed()
    t = norm(question)
    p.text = t
    p.ab = _RE_AB.search(t)
    p.bulk = bool(_RE_BULK.search(t)) or bool(re.search(r'\bопт', t))
    p.retail = bool(re.search(r'розниц|розничн', t))
    work = _RE_BULK.sub(' ', t)
    qty = _RE_QTY.search(work)
    p.qty = int(qty.group(1)) if qty else None
    if qty:
        work = work[:qty.start()] + ' ' + work[qty.end():]
    # размеры: тройки (19 × 15 × 16) — это часть названия фурнитуры, не размер стекла
    masked = _RE_TRIPLE.sub(lambda m: ' ' * len(m.group()), work)
    pairs = []
    for m in _RE_PAIR.finditer(masked):
        a, b = _f(m.group(1)), _f(m.group(3))
        before = masked[max(0, m.start() - 12):m.start()]
        pairs.append({'span': m.span(), 'a': a, 'b': b, 'ua': m.group(2), 'ub': m.group(4),
                      'marked': bool(re.search(r'размер\w*\s*$', before)),
                      'sheet': (int(a), int(b)) in kb.sheets or (int(b), int(a)) in kb.sheets})
    match = kb.find(work)
    size = None
    for pr in pairs:
        nums = {str(int(pr['a'])), str(int(pr['b']))} if pr['a'] == int(pr['a']) and pr['b'] == int(pr['b']) else set()
        in_name = bool(match) and nums and all(any(n in pp.tokens for pp in match.products) for n in nums)
        if pr['marked'] or not (pr['sheet'] or in_name):
            if size is None:
                size = pr
    if size is not None:
        s, e = size['span']
        work2 = work[:s] + ' ' + work[e:]
        m2 = kb.find(work2)
        if m2 or not match:
            match = m2
        work = work2
    p.match = match
    p.size_mm = _to_mm(size['a'], size['ua'], size['b'], size['ub']) if size else None
    p.sheet_ask = bool(_RE_SHEET_ASK.search(t))
    p.m2_ask = bool(_RE_M2_ASK.search(t))
    # слова, которые не объяснены ни названием товара, ни обычной речью
    qt = tokens(work)
    known = set(match.matched) if match else set()
    if match:
        for pp in match.products:
            if match.kind == 'exact':
                known |= pp.tokens
    p.left = [w for w in qt if w not in known and w not in PLAIN]
    p.has_list_word = 'лист' in qt
    return p


# ---------------------------------------------------------------- сам ответ

def answer(question, kb):
    """Ответ клиенту. Возвращает словарь:
    text — текст ответа; type — price / sheet / compute / hardware / rule / unknown;
    product_ids — найденные товары; numbers — числа, взятые из базы или посчитанные из них."""
    p = parse(question, kb)
    t = p.text

    def out(text, typ, products=(), numbers=(), rule=None):
        if typ in ('rule', 'unknown'):
            text = _no_numbers(text)
        return {'text': text, 'type': typ, 'product_ids': [x.id for x in products],
                'numbers': list(numbers), 'rule': rule}

    # 1. то, на что в базе есть правило
    if p.ab:
        return out(R_AB_NONE if p.ab.group(1) == '1012' else R_AB, 'unknown', rule='r6')
    if _RE_FACET.search(t):
        return out(R_FACET, 'unknown', rule='r4')
    if _RE_EDGE.search(t):
        return _edge(p, out)
    if _RE_MONTAGE.search(t):
        return out(R_MONTAGE, 'rule', rule='r1')
    if _RE_DISCOUNT.search(t):
        return out(R_DISCOUNT, 'rule', rule='r7')
    if _RE_PAY.search(t):
        return out(R_PAY, 'rule', rule='r2')
    if _RE_DELIVERY.search(t):
        return out(R_DELIVERY, 'rule', rule='r2')
    if _RE_STOCK.search(t):
        return out(MANAGER_STOCK, 'unknown', rule='r3')

    # 2. товар из базы
    m = p.match
    if not m or p.left:
        return out(MANAGER_PRICE if re.search(r'стои|цен|поч[её]м|скольк', t) else MANAGER, 'unknown', rule='r3')
    if m.kind == 'options':
        return _options(m.products, out)
    prods = m.products
    if prods[0].kind == 'hardware':
        return _hardware(prods[0], p, out)
    return _material(prods, m.kind, p, out)


def _material(prods, kind, p, out):
    one = prods[0]
    if p.size_mm:
        w, h = p.size_mm
        if w <= 0 or h <= 0:
            return out(MANAGER, 'unknown')
        area = w * h / 1e6
        n = p.qty or 1
        parts = []
        nums = []
        for pr in prods:
            if pr.price_m2 is None:
                continue
            cost = area * pr.price_m2
            s = '%s м² × %s ₸ = %s ₸' % (fmt_num(area), fmt_money(pr.price_m2), fmt_money(cost))
            nums += [pr.price_m2, round(cost)]
            if n > 1:
                s += '; за %d шт. — %s ₸' % (n, fmt_money(cost * n))
                nums.append(round(cost * n))
            parts.append((pr, s))
        if not parts:
            return out('Цены за м² по этой позиции в базе нет — посчитать не могу, уточню у менеджера и вернусь с ответом.',
                       'unknown', prods)
        size = '%s×%s мм' % (fmt_num(w, 1), fmt_num(h, 1))
        if kind == 'family' and len(parts) > 1:
            body = '; '.join('из листа %d × %d: %s' % (pr.sheet[0], pr.sheet[1], s) for pr, s in parts)
            text = '%s, %s. По цене за м² — %s.' % (one.family, size, body)
        else:
            pr, s = parts[0]
            text = '%s, %s: %s.' % (pr.name, size, s)
        return out(text + TAIL_CALC, 'compute', prods, nums)

    want_sheet = p.sheet_ask or (p.has_list_word and not one.family)
    want_m2 = p.m2_ask
    if want_sheet and want_m2:
        want_sheet = want_m2 = False            # спросили и то и другое: назовём обе цены
    if kind == 'family':
        if want_sheet:
            body = '; '.join('лист %d × %d — %s ₸' % (pr.sheet[0], pr.sheet[1], fmt_money(pr.price_sheet))
                             for pr in prods if pr.price_sheet is not None)
            nums = [pr.price_sheet for pr in prods if pr.price_sheet is not None]
            typ = 'sheet'
        elif want_m2:
            body = '; '.join('лист %d × %d — %s ₸ за м²' % (pr.sheet[0], pr.sheet[1], fmt_money(pr.price_m2))
                             for pr in prods if pr.price_m2 is not None)
            nums = [pr.price_m2 for pr in prods if pr.price_m2 is not None]
            typ = 'price'
        else:
            body = '; '.join('лист %d × %d — %s ₸ за м², целый лист %s ₸' % (
                pr.sheet[0], pr.sheet[1], fmt_money(pr.price_m2), fmt_money(pr.price_sheet))
                for pr in prods if pr.price_m2 is not None and pr.price_sheet is not None)
            nums = [x for pr in prods for x in (pr.price_m2, pr.price_sheet) if x is not None]
            typ = 'price'
        if not body:
            return out(MANAGER_PRICE, 'unknown', prods)
        return out('%s продаётся из двух листов: %s. Подскажите, какой нужен.%s' % (one.family, body, TAIL),
                   typ, prods, nums)
    if want_sheet:
        if one.price_sheet is None:
            return out('Цены целого листа по этой позиции в базе нет — уточню у менеджера и вернусь с ответом.',
                       'unknown', prods)
        return out('%s: целый лист — %s ₸.%s' % (one.name, fmt_money(one.price_sheet), TAIL),
                   'sheet', prods, [one.price_sheet])
    if want_m2:
        if one.price_m2 is None:
            return out('Цены за м² по этой позиции в базе нет — уточню у менеджера и вернусь с ответом.',
                       'unknown', prods)
        return out('%s: %s ₸ за м².%s' % (one.name, fmt_money(one.price_m2), TAIL),
                   'price', prods, [one.price_m2])
    # просто «сколько стоит»: называем то, что есть в базе
    if one.price_m2 is not None and one.price_sheet is not None:
        return out('%s: %s ₸ за м², целый лист — %s ₸.%s' % (
            one.name, fmt_money(one.price_m2), fmt_money(one.price_sheet), TAIL),
            'price', prods, [one.price_m2, one.price_sheet])
    if one.price_m2 is not None:
        return out('%s: %s ₸ за м².%s' % (one.name, fmt_money(one.price_m2), TAIL), 'price', prods, [one.price_m2])
    if one.price_sheet is not None:
        return out('%s: целый лист — %s ₸. Цену за м² уточню у менеджера.' % (one.name, fmt_money(one.price_sheet)),
                   'sheet', prods, [one.price_sheet])
    return out(MANAGER_PRICE, 'unknown', prods)


def _hardware(pr, p, out):
    r, b = pr.price_retail, pr.price_bulk
    if r is None and b is None:
        return out(MANAGER_PRICE, 'unknown', [pr])
    only_bulk = p.bulk and not p.retail
    if only_bulk and b is None:
        # спросили оптовую, а её в базе нет: розничную вместо неё не подставляем
        return out('Оптовой цены по этой позиции в базе нет — уточню у менеджера и вернусь с ответом.', 'unknown', [pr])
    if r is not None and b is not None:
        text = '%s: в розницу %s ₸, от 100 штук — %s ₸ за штуку.' % (pr.name, fmt_money(r), fmt_money(b))
        nums = [r, b]
    elif r is not None:
        text = '%s: в розницу %s ₸. Оптовой цены в базе нет, её уточню у менеджера.' % (pr.name, fmt_money(r))
        nums = [r]
    else:
        text = '%s: от 100 штук — %s ₸ за штуку. Розничную цену уточню у менеджера.' % (pr.name, fmt_money(b))
        nums = [b]
    if p.qty and p.qty > 1:
        unit = b if (p.qty >= 100 and b is not None) else r
        if unit is not None:
            text += ' За %d шт. выйдет %s ₸.' % (p.qty, fmt_money(unit * p.qty))
            nums.append(unit * p.qty)
    return out(text + ' Наличие подтвердит менеджер.', 'hardware', [pr], nums)


def _options(prods, out):
    items = []
    nums = []
    for pr in prods:
        if pr.kind == 'hardware':
            if pr.price_retail is None:
                continue
            s = '%s — %s ₸' % (pr.name, fmt_money(pr.price_retail))
            nums.append(pr.price_retail)
            if pr.price_bulk is not None:
                s += ' (от 100 штук — %s ₸)' % fmt_money(pr.price_bulk)
                nums.append(pr.price_bulk)
        else:
            if pr.price_m2 is None:
                continue
            s = '%s — %s ₸ за м²' % (pr.name, fmt_money(pr.price_m2))
            nums.append(pr.price_m2)
        items.append(s)
    if not items:
        return out(MANAGER_PRICE, 'unknown', prods)
    typ = 'hardware' if prods[0].kind == 'hardware' else 'price'
    return out('Подскажите, какой именно нужен: ' + '; '.join(items) + '.' + ' Наличие подтвердит менеджер.',
               typ, prods, nums)


def _edge(p, out):
    """Правило r4: евро-кромка 4 мм — 300 ₸ за метр, 6 мм — 400 ₸ за метр; остальное — менеджер."""
    t = p.text
    prices = {4: 300, 6: 400}
    th = re.findall(r'(\d+)\s*мм', re.sub(_RE_PAIR, ' ', t))
    th = [int(x) for x in th if int(x) <= 30]
    if not th:
        return out('Евро-кромка для стекла и зеркала: 4 мм — 300 ₸ за метр, 6 мм — 400 ₸ за метр. '
                   'Для других толщин цену назовёт менеджер.', 'price', numbers=[300, 400], rule='r4')
    if th[0] not in prices:
        return out(R_EDGE_OTHER, 'unknown', rule='r4')
    price = prices[th[0]]
    text = 'Евро-кромка для %d мм — %d ₸ за метр.' % (th[0], price)
    nums = [price]
    if p.size_mm:
        per = 2 * (p.size_mm[0] + p.size_mm[1]) / 1000.0
        text += ' По периметру %s×%s мм это %s м × %d ₸ = %s ₸.' % (
            fmt_num(p.size_mm[0], 1), fmt_num(p.size_mm[1], 1), fmt_num(per), price, fmt_money(per * price))
        nums.append(round(per * price))
    else:
        m = _RE_LEN_M.search(re.sub(r'за\s+метр\w*|за\s+м\b', ' ', t))
        if m:
            ln = _f(m.group(1))
            text += ' За %s м выйдет %s ₸.' % (fmt_num(ln), fmt_money(ln * price))
            nums.append(round(ln * price))
    return out(text + ' Итог подтвердит менеджер.', 'price', numbers=nums, rule='r4')


# ------------------------------------------------ для веб-сервера: цена по базе

def price_for(kb, name, width_mm=None, height_mm=None, qty=1):
    """Цена по базе знаний для товара с таким названием (или id).
    Возвращает словарь: found, product (название), unit — что это за цена,
    price_m2 / price_sheet / price_retail / price_bulk и, если заданы размеры,
    area_m2 и cost_tg (площадь × цена за м² × количество). Чего в базе нет — None."""
    pr = kb.by_id.get(name)
    if pr is None:
        m = kb.find(name)
        if not m or m.kind != 'exact':
            return {'found': False, 'candidates': [x.name for x in (m.products if m else [])]}
        pr = m.products[0]
    res = {'found': True, 'id': pr.id, 'product': pr.name, 'kind': pr.kind,
           'price_m2': pr.price_m2, 'price_sheet': pr.price_sheet,
           'price_retail': pr.price_retail, 'price_bulk': pr.price_bulk,
           'area_m2': None, 'cost_tg': None}
    if pr.kind == 'material' and width_mm and height_mm and pr.price_m2 is not None:
        area = width_mm * height_mm / 1e6
        res['area_m2'] = round(area, 4)
        res['cost_tg'] = int(round(area * pr.price_m2 * qty))
    elif pr.kind == 'hardware' and pr.price_retail is not None:
        unit = pr.price_bulk if (qty >= 100 and pr.price_bulk is not None) else pr.price_retail
        res['cost_tg'] = int(round(unit * qty))
    return res


# ------------------------------------------------------------------ файлы

def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))


def answer_file(kb, questions_path):
    rows = []
    for r in read_csv(questions_path):
        a = answer(r.get('question', ''), kb)
        rows.append({'id': r.get('id', ''), 'answer': a['text'], 'type': a['type']})
    return rows


def write_answers(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['id', 'answer'])
        for r in rows:
            w.writerow([r['id'], r['answer']])


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(here, '..', 'data', 'PACK_for_teams', '2_assistant_crm')
    ap = argparse.ArgumentParser(description='Ассистент по базе знаний KSM')
    ap.add_argument('--kb', default=os.path.join(data, 'ksm_knowledge_base.json'))
    ap.add_argument('--questions', default=os.path.join(data, 'questions_open.csv'))
    ap.add_argument('--out', default='answers.csv')
    ap.add_argument('--ask', help='один вопрос вместо файла')
    a = ap.parse_args(argv)
    kb = KnowledgeBase.load(a.kb)
    if a.ask:
        res = answer(a.ask, kb)
        print(res['text'])
        return
    rows = answer_file(kb, a.questions)
    write_answers(a.out, rows)
    for r in rows:
        print(r['id'], '[%s]' % r['type'], r['answer'])
    print('записано:', a.out)


if __name__ == '__main__':
    main()
