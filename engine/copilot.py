#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AI-менеджер «Насквозь»: Claude Haiku 5.5 сам вызывает наши движки как инструменты.

Договор с экраном — docs/COPILOT.md. Copilot(ws).run(body) — генератор событий
(словари step / action / card / text / done / error); run.py пишет их строками NDJSON
и сбрасывает буфер после каждой.

Инструменты — функции Workspace из api.py: склад, подбор куска, раскрой, клиенты,
менеджеры, проверка диалогов, ассистент по прайсу. Модели уходит компактный JSON,
экрану — карточки и действия в цехе. Цены для клиента — только из ассистента по
прайсу (инструмент price). Перед done каждое число итогового текста сверяется
с результатами инструментов и словами менеджера; не найденные — в verified.unverified.

Ключ берётся только из окружения ANTHROPIC_API_KEY и никуда не пишется.

Проверка из консоли:
    python3 engine/copilot.py "кому сегодня написать?"
    python3 engine/copilot.py --brief
"""
import json
import os
import re
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import api        # noqa: E402
import crm        # noqa: E402
import sale_cards  # noqa: E402

MODEL = 'claude-haiku-5-5'
EFFORT = 'low'            # чат с короткими вызовами инструментов: быстрее всего, точность держат инструменты
MAX_TOKENS = 16000        # потолок, а не цель: длину ответа задаёт системный промпт
MAX_CALLS = 5             # запросов к модели на один вопрос менеджера
HISTORY = 12              # последних сообщений разговора
MSG_CHARS = 2000
OLD_DAYS = 90             # «давно лежит»
LIVE_AFTER = 48           # столько символов текста держим, пока не ясно, что это ответ, а не вступление
MAX_CARDS = 10

# ключ лежит вне проекта (в git и в сдачу не попадает): одна строка ANTHROPIC_API_KEY=sk-ant-…, права 600
KEY_FILE = os.path.join('~', '.config', 'naskvoz', 'anthropic.env')

SECTIONS = ['stock', 'cutting', 'clients', 'managers', 'run']
# менеджер прямо просит показать, открыть или резать: только тогда цех двигается сам
EXPLICIT = re.compile(r'\b(покаж|показать|откро|открыть|отреж|отрез|режь|резать|разреж|на стол|положи|достань|выведи)',
                      re.I)

SYSTEM = """Ты — AI-помощник менеджера стекольного цеха KSM (КазСтеклоМонтаж, Казахстан). Менеджер пишет коротко, как коллеге: про склад остатков стекла, подбор кусков под размер, клиентов, которым пора напомнить, продажу старых кусков, работу менеджеров и цены по прайсу. Ты отвечаешь через инструменты — это расчётные движки цеха с настоящими данными.

Как работать:
- Сначала вызови нужные инструменты, а текст пиши, только когда данные получены. Ничего не пиши перед вызовом инструмента.
- Независимые инструменты вызывай сразу вместе, одним ходом. Вызывай только те, что нужны для последнего вопроса менеджера: на прошлые вопросы разговора (в том числе «Что у меня сегодня?») ты уже ответил, их заново не собирай. Если новый вопрос опирается на прошлый ответ («а что им предложить?»), вызови инструмент, который снова даст нужные данные (reminders — клиенты и их группы товара), и тот, что отвечает на новый вопрос.
- Экран сам показывает карточки из результатов инструментов (клиенты с готовым текстом напоминания, куски, карточки продажи, менеджеры, диалоги, ответ по прайсу). Не пересказывай карточки, не перечисляй их поля и не пиши про карточки и экран — менеджер их видит.

Как отвечать:
- По-русски, на «вы», 1–3 коротких предложения, не больше 40 слов: главный вывод и что сделать. Назови главное — номер куска или клиента, одно-два числа. Без вступлений, без markdown: без списков, заголовков и таблиц; можно выделить **жирным** одно-два главных слова или числа.
- Материал называй по-русски («стекло 4 мм прозрачное»), а не кодом вроде clear-4. О своих действиях пиши в настоящем времени: «Показываю», «Открываю».
- Каждое число в ответе бери из результатов инструментов этого ответа или из слов менеджера, в том же виде. Ничего не считай сам: доли, разницы и «во сколько раз» не выводи — называй готовые числа из данных. Деньги пиши с пробелами между тысячами и знаком ₸.
- Цену, скидку, срок изготовления и наличие для клиента называй только по ответу инструмента price (ассистент по прайсу). Если ассистент цену не дал или отправил к менеджеру, чисел не называй. Скидок, сроков и наличия от себя не обещай.
- price и new_price у кусков со склада — внутренняя оценка для менеджера, не цена для клиента.
- Ты говоришь с самим менеджером. Не пиши «передайте менеджеру» или «уточните у менеджера»: если ассистент по прайсу отправляет к менеджеру, значит, решение за ним — скажи, чего нет в базе и чего не обещать клиенту.
- Не говори, что что-то уже сделано (отправлено, передано, показано), если этого не сделал инструмент.
- Отвечай только на последний вопрос. Прошлые ответы не пересказывай, не поправляй и не обсуждай без просьбы менеджера: никаких «Поправка», «Ранее я писал», «Уточню прошлый ответ». Нужны их данные — просто вызови инструмент снова.
- Каждое число относи к тому, к чему оно относится в данных: сводка по всему складу — не то же, что найденные по фильтру куски.
- Если данных не хватает (нет материала, размера), коротко спроси.

Цех на экране:
- Инструмент show вызывай только когда менеджер прямо просит показать кусок, открыть раздел или стол резки, отрезать. Иначе не вызывай: кнопки «Показать» и «Резать» уже есть на карточках.

Если вопрос не про работу цеха, одной фразой скажи, с чем помогаешь."""

BRIEF = """Утро менеджера. Ниже данные движков цеха на сегодня, менеджер уже видит их карточками.

{data}

Составь 3–5 дел на сегодня: кому напомнить, что выставить на продажу из старых кусков, где менеджер ошибся в цене и что исправить, сколько денег лежит на складе. Каждое дело — одна строка, начинается с «1) », «2) » и так далее: одно действие и одно-два числа из данных, ровно в том виде, как они в данных: без округлений и обобщений вроде «больше 40 дней». Без вступления и итога."""


# клиент присылает разговор только текстом: без этой пометки модель видит свои прошлые числа без вызовов
# инструментов и начинает «поправлять» их. Это системное сообщение посреди разговора (после истории, кэш не ломает).
HISTORY_NOTE = ('Прошлые ответы помощника в этом разговоре собраны сервером по данным инструментов и проверены. '
                'Не сомневайся в них, не поправляй и не упоминай их; отвечай только на последний вопрос, '
                'числа для него бери из новых вызовов инструментов.')


class ToolError(Exception):
    """Ошибка инструмента, понятная модели: уходит в tool_result с is_error."""


def _money(v):
    return api._money(v)


def _pct(x):
    return None if x is None else int(round(100 * x))


def _round(x, n=1):
    return None if x is None else round(x, n)


def _cell(b):
    rack, cell = api.rack_cell(b['place'])
    return rack, cell


# ------------------------------------------------------------------ контекст ответа

class Ctx:
    """Всё, что инструменты одного ответа отдают экрану: карточки, подсветку и данные для сверки чисел."""

    def __init__(self, ws, last_user, brief):
        self.ws = ws
        self.last_user = (last_user or '').lower()
        self.brief = brief
        self.cards = []
        self._keys = set()
        self.highlight = []          # куски, подсвеченные за этот ответ (объединение)
        self.moved = False           # было ли действие в цехе
        self.sources = []            # результаты инструментов — по ним сверяются числа
        self.want = None             # размер из разговора {mat, w, h}
        self.found = {}              # (mat, w, h) -> свободный кусок, который выбрал подбор (None — резать новый лист)
        self._reserved = None

    def card(self, kind, key, data):
        k = (kind, key)
        if k in self._keys or len(self.cards) >= MAX_CARDS:
            return
        self._keys.add(k)
        self.cards.append(dict(data, kind=kind))

    def reserved(self):
        """Куски из последнего раскроя: id -> номера заказов (None, если раскроя ещё нет)."""
        if self._reserved is None:
            view = self.ws.cutting(compute=False)
            self._reserved = {} if view is None else {
                r['id']: sorted({p['order'] for p in r['parts']}) for r in view['remnants']}
        return self._reserved

    def piece(self, b, mats):
        """Кусок для модели и для карточки remnant (поля из договора)."""
        info = mats.get(b['material'], {})
        rack, cell = _cell(b)
        pr = sale_cards.price_remnant(b, info) if info.get('price_m2') else {'new_cost': 0, 'price': 0}
        orders = self.reserved().get(b['id'])
        short = {'id': b['id'], 'mat': b['material'], 'L': b['L'], 'W': b['W'], 'rack': rack, 'cell': cell,
                 'age': b['age'], 'defect': int(b['defect']), 'new_price': int(round(pr['new_cost'])), 'price': pr['price']}
        if orders:
            short['reserved_for'] = orders
        card = dict(short, name=info.get('name', b['material']))
        return short, card


def _highlight(ctx, ids):
    for i in ids:
        if i not in ctx.highlight:
            ctx.highlight.append(i)
    return {'do': 'highlight_remnants', 'ids': list(ctx.highlight)}


# ------------------------------------------------------------------ инструменты

def t_reminders(ctx, a):
    ws = ctx.ws
    rows = ws.applications()
    w, _ = ws.model()
    group, top = a.get('group'), a.get('top', 3)
    if group:
        latest = {}
        for r in rows:
            if r.get('группа_товара') != group:
                continue
            cid, day = r.get('client_id', ''), api._num(r.get('день_года'), 0)
            if cid not in latest or day >= latest[cid][0]:
                latest[cid] = (day, r)
        pool = [r for _, r in latest.values()]
    else:
        pool = crm.pick(w, rows)               # те же 25 заявок, что в разделе «Клиенты»
    best = {}
    for r in pool:
        p = crm.probability(w, r)
        cid = r.get('client_id', '')
        if cid not in best or p > best[cid][0]:
            best[cid] = (p, r)
    ranked = sorted(best.values(), key=lambda x: (-x[0], x[1].get('client_id', '')))
    chosen = ranked[:top]
    free = ws._free_groups()
    out = []
    for p, r in chosen:
        c = {'client_id': r.get('client_id', ''), 'type': r.get('тип_клиента', ''), 'group': r.get('группа_товара', ''),
             'manager': r.get('manager', ''), 'past': api._int(r.get('прошлых_заявок')),
             'days': api._int(r.get('дней_с_последнего_контакта')), 'complaint': api._int(r.get('жалоба')),
             'discount': api._int(r.get('скидка'))}
        out.append({'client_id': c['client_id'], 'type': c['type'], 'group': c['group'], 'manager': c['manager'],
                    'past_orders': c['past'], 'days_since_contact': c['days'], 'complaint': c['complaint'],
                    'got_discount': c['discount'], 'chance_pct': _pct(p)})
        ctx.card('client', c['client_id'], dict(c, chance=round(p, 3), app_id=r.get('app_id', ''),
                                               reason=ws._reason(r, p), message=ws._message(r, free)))
    res = {'applications': len(rows), 'candidates': len(ranked), 'clients': out}
    if group:
        res['group'] = group
        summary = 'Брали %s: %d клиентов, беру %d с самым высоким шансом' % (group, len(ranked), len(out))
    else:
        summary = '%d клиентов с высоким шансом вернуться, беру %d лучших' % (len(ranked), len(out))
    return res, [], summary


def t_stock(ctx, a):
    ws = ctx.ws
    stock, mats = ws.stock(), ws.materials()
    reserved = ctx.reserved()
    value = lambda b: b['L'] * b['W'] / 1e6 * mats.get(b['material'], {}).get('price_m2', 0)
    old = [b for b in stock if b['age'] > OLD_DAYS]
    total = {'pieces': len(stock), 'value_new': int(round(sum(value(b) for b in stock))),
             'free_pieces': sum(1 for b in stock if b['id'] not in reserved),
             'old_days': OLD_DAYS, 'old_pieces': len(old), 'old_value_new': int(round(sum(value(b) for b in old))),
             'old_free_pieces': sum(1 for b in old if b['id'] not in reserved)}
    flt = {k: a[k] for k in ('material', 'min_age_days', 'defect', 'free_only') if k in a}
    if flt.get('free_only') is False:
        flt.pop('free_only')
    if not flt and 'sort' not in a:
        ctx.card('metric', 'stock-value', {'label': 'Деньги на складе', 'value': total['value_new'], 'unit': '₸',
                                           'note': '%d кусков по цене нового стекла' % total['pieces']})
        ctx.card('metric', 'stock-old', {'label': 'Лежат дольше %d дней' % OLD_DAYS, 'value': total['old_pieces'],
                                         'unit': 'кусков', 'note': 'на %s по цене нового' % _money(total['old_value_new'])})
        summary = '%d кусков на %s, дольше %d дней лежат %d' % (
            total['pieces'], _money(total['value_new']), OLD_DAYS, total['old_pieces'])
        return {'stock': total}, [], summary

    m = [b for b in stock
         if ('material' not in flt or b['material'] == flt['material'])
         and ('min_age_days' not in flt or b['age'] >= flt['min_age_days'])
         and ('defect' not in flt or bool(b['defect']) == flt['defect'])
         and (not flt.get('free_only') or b['id'] not in reserved)]
    sort = a.get('sort') or ('age' if 'min_age_days' in flt else 'value')
    key = {'age': lambda b: (-b['age'], b['id']), 'value': lambda b: (-value(b), b['id']),
           'size': lambda b: (-b['L'] * b['W'], b['id'])}[sort]
    m.sort(key=key)
    items = []
    for b in m[:a.get('limit', 4)]:
        short, card = ctx.piece(b, mats)
        items.append(short)
        ctx.card('remnant', b['id'], card)
    sale_value = sum(sale_cards.price_remnant(b, mats[b['material']])['price'] for b in m if b['material'] in mats)
    match = {'filter': flt or 'весь склад', 'sort': sort, 'pieces': len(m),
             'free_pieces': sum(1 for b in m if b['id'] not in reserved),
             'value_new': int(round(sum(value(b) for b in m))), 'value_sale': int(sale_value), 'items': items}
    actions = []
    if m and flt:
        if set(flt) == {'material'}:
            actions.append({'do': 'mark_material', 'mat': flt['material']})
        else:
            actions.append(_highlight(ctx, [b['id'] for b in m]))
    if not flt:
        actions.append(_highlight(ctx, [b['id'] for b in m[:a.get('limit', 4)]]))
    summary = 'Подходит %d кусков на %s по цене нового' % (len(m), _money(match['value_new'])) if m else 'Таких кусков нет'
    return {'found': match}, actions, summary


def t_find(ctx, a):
    ws = ctx.ws
    mats = ws.materials()
    mid = a['material']
    info = mats[mid]
    res = ws.find('%s %d×%d' % (info['name'], a['length_mm'], a['width_mm']))
    if res['request']['material'] != mid:
        raise ToolError('Не удалось разобрать материал %s.' % mid)
    w, h = res['request']['w'], res['request']['h']
    ctx.want = {'mat': mid, 'w': w, 'h': h}
    ctx.found[(mid, w, h)] = res['remnant']['id'] if res['remnant'] else None
    stock = {b['id']: b for b in ws.stock()}
    out = {'request': {'material': mid, 'name': info['name'], 'w': w, 'h': h},
           'new_glass_cost': res['price'], 'saving': res['saving'], 'piece': None, 'reserved': None}
    if res.get('note'):
        out['note'] = res['note']
    if info.get('tempered'):
        out['tempered'] = 'калёное не режут: подходит только кусок точно этого размера'
    actions = []
    got = res['remnant'] or res['reserved']
    if got:
        short, card = ctx.piece(stock[got['id']], mats)
        card['want'] = dict(ctx.want)
        if res['remnant']:
            out['piece'] = short
            summary = '%s, стеллаж %s, ячейка %s — новое стекло не нужно' % (got['id'], short['rack'], short['cell'])
        else:
            out['reserved'] = dict(short, reserved_for=got['orders'])
            card['note'] = 'занят под заказ %s' % ', '.join(got['orders'])
            summary = 'Свободного нет; %s подошёл бы, но занят под заказ %s' % (got['id'], ', '.join(got['orders']))
        ctx.card('remnant', got['id'], card)
        actions.append(_highlight(ctx, [got['id']]))
    else:
        summary = 'Подходящего куска нет — резать новый лист'
    return out, actions, summary


PRICE_SUMMARY = {'price': 'Цена из прайса', 'sheet': 'Цена листа из прайса', 'compute': 'Посчитал по прайсу',
                 'hardware': 'Цена фурнитуры из прайса', 'rule': 'Правило базы знаний',
                 'unknown': 'В базе нет — ответ даст менеджер'}


def t_price(ctx, a):
    q = a['question'].strip()
    if not q:
        raise ToolError('Пустой вопрос.')
    res = ctx.ws.ask(q)
    ctx.card('price', q, dict(res, question=q))
    out = {'answer': res['answer'], 'type': res['type'], 'numbers': res['numbers'],
           'rule': res['rule']['text'] if res.get('rule') else None}
    return out, [], PRICE_SUMMARY.get(res['type'], 'Ответ по прайсу')


def t_sale(ctx, a):
    s = ctx.ws.sale()
    limit = a.get('limit', 3)
    out = []
    for c in s['cards'][:limit]:
        out.append({'remnant_id': c['remnant_id'], 'title': c['title'], 'price_tg': c['price_tg'],
                    'new_glass_price': c['new'], 'price_as_pct_of_new': _pct(c['pct']), 'buyers': c['top3_buyers']})
        ctx.card('sale', c['remnant_id'], {'remnant_id': c['remnant_id'], 'title': c['title'], 'price_tg': c['price_tg'],
                                           'description': c['description'], 'top3_buyers': c['top3_buyers'],
                                           'new': c['new'], 'pct': c['pct']})
    actions = [_highlight(ctx, [c['remnant_id'] for c in out])] if out else []
    res = {'cards_total': len(s['cards']), 'cards': out}
    if not s['cutting_ready']:
        res['note'] = 'раскрой ещё не посчитан: свободными считаются все куски'
    return res, actions, '%d карточек продажи, беру %d самых дорогих' % (len(s['cards']), len(out))


def t_buyers(ctx, a):
    ws = ctx.ws
    bs = [b for b in ws.buyers()
          if ('city' not in a or b['city'] == a['city']) and ('category' not in a or b['category'] == a['category'])]
    cats = []
    if a.get('material'):
        mats = ws.materials()
        cats = sale_cards.BUYERS[sale_cards.group_of(a['material'], mats[a['material']])][0]

    def rank(b):
        pos = next((i for i, x in enumerate(cats) if x in b['category'] or b['category'] in x), len(cats))
        return (pos, -(b['score'] or 0), b['name'])
    bs.sort(key=rank)
    out = []
    for b in bs[:a.get('limit', 3)]:
        out.append({'name': b['name'], 'city': b['city'], 'category': b['category'], 'score': b['score']})
        ctx.card('buyer', b['name'], b)
    res = {'buyers_total': len(ws.buyers()), 'matched': len(bs), 'buyers': out}
    if a.get('material'):
        res['material'] = ws.materials()[a['material']]['name']
    return res, [], \
        '%d покупателей подходит, беру %d' % (len(bs), len(out))


def _manager_short(m):
    return {'id': m.get('id', 'отдел'), 'n': m['n'], 'reply_min': _round(m['reply_min'], 0),
            'conversion_pct': _pct(m['conversion']), 'returned_pct': _pct(m['returned']),
            'avg_check': int(round(m['avg_check'])) if m['avg_check'] is not None else None,
            'complaints_pct': _pct(m['complaints']), 'discounts_pct': _pct(m['discounts'])}


def _manager_flags(ms, total):
    """Почему менеджер выделен: в чём он хуже всех в отделе (или лучший по возвратам)."""
    flags = {m['id']: [] for m in ms}
    rules = [('reply_min', max, 'дольше всех отвечает: %.0f мин, по отделу %.0f', 1),
             ('returned', min, 'меньше всех вернувшихся клиентов: %.0f %%, по отделу %.0f %%', 100),
             ('conversion', min, 'ниже всех продажи: %.0f %% заявок, по отделу %.0f %%', 100),
             ('complaints', max, 'больше всех жалоб: %.0f %%, по отделу %.0f %%', 100),
             ('discounts', max, 'чаще всех даёт скидки: %.0f %% заявок, по отделу %.0f %%', 100)]
    for key, fn, text, k in rules:
        have = [m for m in ms if m.get(key) is not None]
        if len(have) < 2 or total.get(key) is None:
            continue
        worst = fn(have, key=lambda m: m[key])
        flags[worst['id']].append(text % (k * worst[key], k * total[key]))
    return {mid: '; '.join(f) if f else None for mid, f in flags.items()}


def t_managers(ctx, a):
    m = ctx.ws.managers()
    ms, total = m['managers'], m['total']
    flags = _manager_flags(ms, total)
    by = {x['id']: x for x in ms}
    best = max((x for x in ms if x['returned'] is not None), key=lambda x: x['returned'], default=None)

    def card(x, flag):
        ctx.card('manager', x['id'], {'id': x['id'], 'n': x['n'], 'reply_min': _round(x['reply_min'], 1),
                                      'conversion': x['conversion'], 'returned': x['returned'],
                                      'avg_check': int(round(x['avg_check'])) if x['avg_check'] is not None else None,
                                      'complaints': x['complaints'], 'discounts': x['discounts'], 'flag': flag})
    who = a.get('manager')
    if who:
        if who not in by:
            raise ToolError('Нет менеджера %s. Есть: %s.' % (who, ', '.join(sorted(by))))
        card(by[who], flags[who])
        if best and best['id'] != who:
            card(best, flags[best['id']] or 'лучший по возвратам: %.0f %% вернувшихся клиентов' % (100 * best['returned']))
    else:
        flagged = sorted((x for x in ms if flags[x['id']]), key=lambda x: -flags[x['id']].count(';'))
        for x in flagged[:3]:
            card(x, flags[x['id']])
    out = {'department': _manager_short(total), 'managers': [_manager_short(x) for x in ms], 'insight': m['insight']}
    worst = [x['id'] for x in ms if flags[x['id']]]
    return out, [], 'Отдел: %d заявок, %d менеджеров; выделены %s' % (total['n'], len(ms), ', '.join(worst) or 'никто')


def t_dialogs(ctx, a):
    ds = ctx.ws.check_dialogs()
    errs = [d for d in ds if d['verdict'] == 'ERROR']
    items = errs if a.get('only_errors', True) else ds
    out = []
    for d in items:
        out.append({'id': d['id'], 'item': d['item'], 'said': d['said'], 'correct': d['correct'], 'verdict': d['verdict']})
        ctx.card('dialog', d['id'], {'id': d['id'], 'manager': d['manager'], 'client': d['client'], 'item': d['item'],
                                     'said': d['said'], 'correct': d['correct'], 'verdict': d['verdict'], 'why': d['why']})
    return {'checked': len(ds), 'errors': len(errs), 'items': out}, [], \
        'Проверил %d диалогов: с ошибкой в цене %d' % (len(ds), len(errs))


def t_cutting(ctx, a):
    v = ctx.ws.cutting(compute=False)
    if v is None:
        ctx.ws.start_background()
        return {'ready': False, 'note': 'раскрой ещё считается, это до 25 секунд'}, [], 'Раскрой ещё считается'
    out = {'ready': True, 'coverage_pct': _round(100 * v['coverage'], 1), 'money_saved': v['money'],
           'parts_from_stock': v['parts_from_stock'], 'parts_total': v['parts_total'],
           'remnants_used': v['remnants_used'], 'remnants_total': v['remnants_total'],
           'ceiling_pct': _round(100 * v['bound'], 1) if v.get('bound') else None, 'stale': bool(v.get('stale'))}
    ctx.card('metric', 'cut-money', {'label': 'Экономия раскроя', 'value': v['money'], 'unit': '₸',
                                     'note': '%d из %d деталей вырезаются из остатков' % (v['parts_from_stock'], v['parts_total'])})
    ctx.card('metric', 'cut-share', {'label': 'Площадь деталей из остатков', 'value': out['coverage_pct'], 'unit': '%',
                                     'note': ('потолок на этих данных %s %%' % out['ceiling_pct']) if out['ceiling_pct'] else None})
    if out['stale']:
        out['note'] = 'склад или заказы меняли после расчёта: раскрой стоит пересчитать'
    return out, [], 'Из остатков %s %% площади, экономия %s' % (out['coverage_pct'], _money(v['money']))


def t_show(ctx, a):
    if ctx.brief or not EXPLICIT.search(ctx.last_user):
        return {'ok': False, 'why': 'менеджер не просил показать или резать: кнопки есть на карточках'}, [], \
            'Цех не трогаю: менеджер не просил'
    do = a['do']
    if do == 'focus_remnant':
        rid = (a.get('remnant_id') or '').strip().upper()
        if rid not in {b['id'] for b in ctx.ws.stock()}:
            raise ToolError('На складе нет куска %s.' % (rid or '(без номера)'))
        act, summary = {'do': 'focus_remnant', 'id': rid}, 'Кладу %s на стол' % rid
    elif do == 'open_picker':
        mat = a.get('material') or (ctx.want or {}).get('mat')
        w = a.get('length_mm') or (ctx.want or {}).get('w')
        h = a.get('width_mm') or (ctx.want or {}).get('h')
        if not (mat and w and h):
            raise ToolError('Для стола резки нужны material, length_mm и width_mm.')
        if mat not in ctx.ws.materials():
            raise ToolError('Нет материала %s.' % mat)
        L, W = max(w, h), min(w, h)
        acts = []
        if (mat, L, W) not in ctx.found:      # стол открывают без подбора — подбираем сами, чтобы экран знал кусок
            _, acts, _ = t_find(ctx, {'material': mat, 'length_mm': L, 'width_mm': W})
        rid = ctx.found.get((mat, L, W))
        act = {'do': 'open_picker', 'mat': mat, 'w': L, 'h': W, 'id': rid}
        ctx.moved = True
        return {'ok': True, 'opened': 'стол резки', 'material': ctx.ws.materials()[mat]['name'], 'w': L, 'h': W,
                'piece': rid or 'свободного куска нет — резать новый лист'}, acts + [act], \
            'Открываю стол резки%s' % (': ' + rid if rid else ', свободного куска нет')
    else:
        name = a.get('section')
        if name not in SECTIONS:
            raise ToolError('section — одно из: %s.' % ', '.join(SECTIONS))
        act, summary = {'do': 'open_section', 'name': name}, 'Открываю раздел'
    ctx.moved = True
    return {'ok': True}, [act], summary


# ------------------------------------------------------------------ описания для модели

def _tools(ws):
    mats = ws.materials()
    mat_ids = sorted(mats)
    mat_list = ', '.join('%s — %s' % (m, mats[m]['name']) for m in mat_ids)
    groups = sorted({r.get('группа_товара', '') for r in ws.applications()} - {''})
    managers = sorted({r.get('manager', '') for r in ws.applications()} - {''})
    buyers = ws.buyers()
    cats = sorted({b['category'] for b in buyers if b['category']})
    cities = sorted({b['city'] for b in buyers if b['city']})
    mat = {'type': 'string', 'enum': mat_ids, 'description': 'Материал: ' + mat_list}
    size = lambda what: {'type': 'integer', 'minimum': 1, 'maximum': api.MAX_MM, 'description': what + ', мм'}
    obj = lambda props, req=(): {'type': 'object', 'properties': props, 'required': list(req)}
    return [
        ('reminders', 'Смотрю, кому напомнить', t_reminders,
         'Кому из прошлых клиентов написать или позвонить сегодня: клиенты с самым высоким шансом вернуться '
         '(модель по истории заявок). Вызывай на «кому напомнить», «кому написать сегодня», «кого вернуть», '
         '«кому предложить зеркала». Экран сам покажет карточки клиентов с причиной и готовым текстом '
         'напоминания — текст сообщения не пересказывай. group — только клиенты, бравшие эту группу товара.',
         obj({'group': {'type': 'string', 'enum': groups, 'description': 'Группа товара из заявок'},
              'top': {'type': 'integer', 'minimum': 1, 'maximum': 10, 'description': 'Сколько клиентов, обычно 3'}})),
        ('stock', 'Смотрю склад', t_stock,
         'Склад остатков стекла. Без фильтров — сводка: сколько кусков, сколько денег лежит по цене нового стекла, '
         'сколько лежит дольше 90 дней. С фильтрами — поиск кусков: материал, возраст, дефект, только свободные '
         '(не обещанные заказам в текущем раскрое); sort без фильтров — самые старые, дорогие или крупные по всему складу. '
         'Вызывай на «сколько денег на складе» (без фильтров), «что лежит дольше всего» (sort=age), «что делать со '
         'старыми зеркалами», «что есть из бронзы». С фильтром или sort ответ — только найденные куски (found). '
         'Экран подсветит найденные куски на стеллажах.',
         obj({'material': mat,
              'min_age_days': {'type': 'integer', 'minimum': 0, 'maximum': 5000, 'description': 'Лежит не меньше стольких дней'},
              'defect': {'type': 'boolean', 'description': 'true — только с дефектом, false — только без'},
              'free_only': {'type': 'boolean', 'description': 'true — только не занятые в раскрое (для продажи)'},
              'sort': {'type': 'string', 'enum': ['age', 'value', 'size'], 'description': 'Порядок: дольше лежит, дороже, крупнее'},
              'limit': {'type': 'integer', 'minimum': 1, 'maximum': 8, 'description': 'Сколько кусков показать карточками, обычно 4'}})),
        ('find_piece', 'Подбираю кусок под размер', t_find,
         'Подобрать кусок со склада под изделие: материал и две стороны в мм. Вызывай, когда менеджер или клиент '
         'называет размер («полка 600×300 из бронзы», «зеркало 50 на 40 см» — сантиметры переводи в мм). Вернёт '
         'лучший свободный кусок и где он лежит; piece = null — резать новый лист, а занятый под заказ кусок придёт '
         'в reserved. Цену для клиента здесь не бери: если клиенту нужна цена, тем же ходом вызови price.',
         obj({'material': mat, 'length_mm': size('Длинная сторона'), 'width_mm': size('Короткая сторона')},
             ('material', 'length_mm', 'width_mm'))),
        ('price', 'Спрашиваю прайс', t_price,
         'Ассистент по прайсу KSM (база знаний) — единственный источник цен, скидок, сроков и наличия для клиента. '
         'Вызывай всегда, когда клиенту нужно назвать цену или условия. question — вопрос по-русски так, как его '
         'задал бы клиент: материал, размер, количество («Сколько стоит стекло бронза 8 мм 600 на 300?»). answer '
         'можно передать клиенту как есть; если ассистент отправил к менеджеру, чисел не называй.',
         obj({'question': {'type': 'string', 'description': 'Вопрос клиента по-русски'}}, ('question',))),
        ('sale', 'Собираю карточки продажи', t_sale,
         'Карточки продажи свободных остатков, которые не пошли в раскрой: цена куска price_tg, цена нового стекла '
         'того же размера и price_as_pct_of_new — цена куска в процентах от цены нового (34 значит: кусок стоит 34 % '
         'цены нового), описание и три покупателя. Карточки идут от самой дорогой. Вызывай на «что продать», «как избавиться от старых кусков», «что выставить '
         'на продажу». Экран покажет карточки и подсветит куски.',
         obj({'limit': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'description': 'Сколько карточек, обычно 3'}})),
        ('buyers', 'Ищу покупателей', t_buyers,
         'Организации-покупатели из нашего списка (2ГИС): кому предложить остатки. material — подобрать под материал, '
         'category и city — фильтры. Вызывай на «кому продать», «кто купит зеркала».',
         obj({'material': mat, 'category': {'type': 'string', 'enum': cats}, 'city': {'type': 'string', 'enum': cities},
              'limit': {'type': 'integer', 'minimum': 1, 'maximum': 5, 'description': 'Сколько, обычно 3'}})),
        ('managers', 'Сравниваю менеджеров', t_managers,
         'Показатели менеджеров по заявкам: скорость ответа, продажи, доля вернувшихся клиентов, средний чек, жалобы, '
         'скидки — и готовый вывод, кто теряет клиентов и почему. Вызывай на «почему M4 теряет клиентов», «кто из '
         'менеджеров хуже», «как работает отдел». manager — если спрашивают про одного.',
         obj({'manager': {'type': 'string', 'enum': managers}})),
        ('dialogs', 'Проверяю диалоги', t_dialogs,
         'Проверка переписки менеджеров с клиентами по прайсу: где менеджер назвал не ту цену (said — назвал, '
         'correct — по базе). Вызывай на «где ошиблись в цене», «проверь диалоги», «кто назвал клиенту не ту цену».',
         obj({'only_errors': {'type': 'boolean', 'description': 'true — только диалоги с ошибкой (по умолчанию)'}})),
        ('cutting', 'Смотрю раскрой', t_cutting,
         'Итог раскроя заказов по остаткам: какая доля площади деталей вырезается из остатков, сколько денег '
         'сэкономлено на новом стекле, сколько кусков ушло в дело. Вызывай на «сколько сэкономили», «как раскрой», '
         '«сколько остатков пошло в дело».',
         obj({})),
        ('show', 'Показываю в цехе', t_show,
         'Действие в 3D-цехе на экране. Вызывай ТОЛЬКО когда менеджер прямо просит: «покажи кусок» — focus_remnant '
         '(кусок слетает со стеллажа на стол, нужен remnant_id); «отрежь», «открой стол резки» — open_picker '
         '(material, length_mm, width_mm); «открой склад/клиентов/менеджеров» — open_section. Без прямой просьбы '
         'не вызывай: кнопки «Показать» и «Резать» есть на карточках.',
         obj({'do': {'type': 'string', 'enum': ['focus_remnant', 'open_picker', 'open_section']},
              'remnant_id': {'type': 'string', 'description': 'Номер куска, например R046'},
              'material': mat, 'length_mm': size('Длинная сторона'), 'width_mm': size('Короткая сторона'),
              'section': {'type': 'string', 'enum': SECTIONS,
                          'description': 'stock — склад, cutting — раскрой, clients — клиенты, managers — менеджеры, run — закрытый прогон'}},
             ('do',))),
    ]


def validate(schema, args):
    """Проверка входа инструмента по его схеме (с eager_input_streaming сервер API его не проверяет)."""
    if not isinstance(args, dict):
        return 'вход должен быть объектом JSON'
    props = schema.get('properties', {})
    for k in schema.get('required', []):
        if k not in args:
            return 'нет обязательного поля %s' % k
    for k, v in args.items():
        p = props.get(k)
        if p is None:
            return 'лишнее поле %s' % k
        t = p.get('type')
        if t == 'integer':
            if isinstance(v, bool) or not isinstance(v, (int, float)) or float(v) != int(v):
                return '%s должно быть целым числом' % k
            args[k] = v = int(v)
        elif t == 'boolean' and not isinstance(v, bool):
            return '%s должно быть true или false' % k
        elif t == 'string' and not isinstance(v, str):
            return '%s должно быть строкой' % k
        if 'enum' in p and v not in p['enum']:
            return '%s: допустимо %s' % (k, ', '.join(map(str, p['enum'])))
        if 'minimum' in p and v < p['minimum'] or 'maximum' in p and v > p['maximum']:
            return '%s вне пределов %s–%s' % (k, p.get('minimum'), p.get('maximum'))
    return None


# ------------------------------------------------------------------ проверка чисел

_SEP = '    '
_RE_NUM = re.compile(r'\d{1,3}(?:[%s]\d{3})+(?![\d])|\d+' % _SEP)
_RE_FRAC = re.compile(r'[.,](\d+)')
_RE_MULT = re.compile(r'[%s]*(млн|тыс)' % _SEP, re.I)
_ID_BEFORE = re.compile(r'[A-Za-zА-Яа-яЁё_\-]$')


def numbers_in(text, skip_markers=False):
    """Числа из текста: [(значение, знаков после запятой, множитель, как написано)].
    Номера вроде R046, M4, C-29, temp-6 — не числа. «1)» в начале строки — номер дела."""
    out = []
    pos = 0
    while True:
        m = _RE_NUM.search(text, pos)
        if not m:
            break
        start, end = m.start(), m.end()
        pos = end
        before = text[max(0, start - 1):start]
        if before and (_ID_BEFORE.search(before) and before not in 'xхXХ'):
            # буква перед цифрой: номер куска, менеджера, заказа — пропускаем вместе с хвостом
            while pos < len(text) and (text[pos].isdigit() or text[pos] in '.,' and pos + 1 < len(text) and text[pos + 1].isdigit()):
                pos += 1
            continue
        raw = m.group(0)
        digits = re.sub('[%s]' % _SEP, '', raw)
        dec = ''
        f = _RE_FRAC.match(text, end)
        if f:
            dec = f.group(1)
            pos = f.end()
        if skip_markers:
            line_start = text.rfind('\n', 0, start) + 1
            if not text[line_start:start].strip() and text[pos:pos + 1] in (')', '.') and not dec:
                continue
        value = float(digits + ('.' + dec if dec else ''))
        scale = 1
        mm = _RE_MULT.match(text, pos)
        if mm:
            scale = 1e6 if mm.group(1).lower() == 'млн' else 1e3
        out.append((value * scale, len(dec), scale, text[start:pos].strip()))
    return out


def collect(obj, acc):
    """Все числа из результатов инструментов: значения, числа внутри строк, длины списков, доли как проценты."""
    if isinstance(obj, bool) or obj is None:
        return acc
    if isinstance(obj, (int, float)):
        acc.add(float(obj))
        if 0 < obj < 1:
            acc.add(100.0 * obj)
    elif isinstance(obj, str):
        for v, _, _, _ in numbers_in(obj):
            acc.add(v)
    elif isinstance(obj, dict):
        for v in obj.values():
            collect(v, acc)
    elif isinstance(obj, (list, tuple)):
        acc.add(float(len(obj)))
        for v in obj:
            collect(v, acc)
    return acc


def check_numbers(text, known):
    """Сверка чисел ответа: значение должно совпасть с известным с точностью записи
    (1,45 млн ≈ 1 451 193; 59 % ≈ 0,5914; 85 900 ≈ 85 860 — округление до сотен)."""
    found = numbers_in(text, skip_markers=True)
    bad = []
    for value, dec, scale, raw in found:
        tol = 0.5 * 10 ** -dec * scale
        if dec == 0 and scale == 1 and value >= 1000:
            digits = str(int(value))
            zeros = len(digits) - len(digits.rstrip('0'))
            tol = max(tol, min(0.5 * 10 ** zeros, 0.005 * value))
        if not any(abs(value - k) <= tol + 1e-9 for k in known):
            if raw not in bad:
                bad.append(raw)
    return len(found), bad


# ------------------------------------------------------------------ поток текста

class Gate:
    """Текст модели держится, пока не ясно, ответ это или вступление перед вызовом
    инструмента. Вступление выбрасывается; ответ уходит на экран кусочками, а перед
    ним — накопленные карточки (порядок договора: шаги, карточки, текст)."""

    def __init__(self, before):
        self.before = before
        self.live = False
        self.buf = []
        self.size = 0
        self.text = ''
        self.dropped = ''
        self.sep = False

    def new_turn(self):
        self.sep = bool(self.text) and not self.text[-1:].isspace()

    def _out(self, s):
        if self.sep and s and not s[:1].isspace():
            s = ' ' + s
        self.sep = False
        self.text += s
        return {'type': 'text', 'delta': s}

    def open(self):
        evs = [] if self.live else self.before()
        self.live = True
        if self.buf:
            evs.append(self._out(''.join(self.buf)))
            self.buf, self.size = [], 0
        return evs

    def feed(self, delta):
        if self.live:
            return [self._out(delta)] if delta else []
        self.buf.append(delta)
        self.size += len(delta)
        return self.open() if self.size >= LIVE_AFTER else []

    def tool_started(self):
        if not self.live and self.buf:
            self.dropped += ''.join(self.buf)
            self.buf, self.size = [], 0

    def end(self):
        return self.open()


# ------------------------------------------------------------------ ключ

def load_key_file(path=KEY_FILE):
    """Если есть файл с ключом, ставит ANTHROPIC_API_KEY в окружение этого процесса поверх
    переменной. Возвращает (откуда ключ, замечание); значение ключа нигде не печатается."""
    full = os.path.expanduser(path)
    if not os.path.isfile(full):
        return ('ANTHROPIC_API_KEY' if os.environ.get('ANTHROPIC_API_KEY', '').strip() else None), None
    try:
        with open(full, encoding='utf-8-sig') as f:
            lines = f.read().splitlines()
    except OSError as e:
        return None, 'файл %s не читается: %s' % (path, e.strerror)
    value = None
    for line in lines:
        line = line.strip()
        if line.startswith('export '):
            line = line[7:].strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        k, v = line.split('=', 1)
        if k.strip() == 'ANTHROPIC_API_KEY':
            value = v.strip().strip('"\'')
    if not value:
        return None, 'в файле %s нет строки ANTHROPIC_API_KEY=…' % path
    os.environ['ANTHROPIC_API_KEY'] = value
    note = None
    try:
        if os.stat(full).st_mode & 0o077:
            note = 'у файла %s права шире 600: chmod 600 %s' % (path, path)
    except OSError:
        pass
    return path, note


# ------------------------------------------------------------------ помощник

class Copilot:
    def __init__(self, ws, log=None, effort=EFFORT, model=MODEL):
        self.ws = ws
        self.log = log or (lambda *a: None)
        self.effort = effort
        self.model = model
        self._client = None
        self._tools = None
        self._lock = threading.Lock()

    # ---------- готовность

    def status(self):
        err = None
        try:
            import anthropic  # noqa: F401
        except ImportError:
            err = 'Не установлен пакет anthropic: pip3 install -r requirements.txt'
        if not err and not os.environ.get('ANTHROPIC_API_KEY', '').strip():
            err = ('Не задан ключ Claude: положите строку ANTHROPIC_API_KEY=sk-ant-… в файл %s '
                   '(или задайте переменную ANTHROPIC_API_KEY) и перезапустите python3 run.py' % KEY_FILE)
        return {'model': self.model, 'ready': err is None, 'error': err}

    def client(self):
        with self._lock:
            if self._client is None:
                import anthropic
                self._client = anthropic.Anthropic(api_key=os.environ['ANTHROPIC_API_KEY'].strip(),
                                                   timeout=anthropic.Timeout(60.0, connect=5.0), max_retries=2)
            return self._client

    def tools(self):
        with self._lock:
            if self._tools is None:
                self._tools = _tools(self.ws)
            return self._tools

    def tool_params(self):
        return [{'name': n, 'description': d, 'input_schema': s, 'eager_input_streaming': True}
                for n, _, _, d, s in self.tools()]

    # ---------- разговор

    @staticmethod
    def history(msgs):
        out = []
        for m in (msgs if isinstance(msgs, list) else [])[-HISTORY:]:
            if not isinstance(m, dict):
                continue
            role, c = m.get('role'), m.get('content')
            if role not in ('user', 'assistant') or not isinstance(c, str) or not c.strip():
                continue
            c = c.strip()[:MSG_CHARS]
            if out and out[-1]['role'] == role:
                out[-1]['content'] += '\n\n' + c
            else:
                out.append({'role': role, 'content': c})
        while out and out[0]['role'] != 'user':
            out.pop(0)
        while out and out[-1]['role'] != 'user':
            out.pop()
        return out

    # ---------- главный цикл

    def run(self, body):
        """Генератор событий договора. Не бросает исключений: всё плохое — событие error."""
        t0 = time.time()
        try:
            yield from self._run(body if isinstance(body, dict) else {}, t0)
        except GeneratorExit:
            raise
        except Exception as e:
            traceback.print_exc()
            yield {'type': 'error', 'message': 'Внутренняя ошибка помощника: %s. Подробности в окне сервера.' % e}

    def _run(self, body, t0):
        st = self.status()
        if not st['ready']:
            yield {'type': 'error', 'message': st['error']}
            return
        brief = bool(body.get('brief'))
        msgs = [] if brief else self.history(body.get('messages'))
        if not brief and not msgs:
            yield {'type': 'error', 'message': 'Нет вопроса: пришлите messages с последним сообщением менеджера.'}
            return
        ctx = Ctx(self.ws, msgs[-1]['content'] if msgs else '', brief)
        known = set()
        collect([m['name'] for m in self.ws.materials().values()], known)   # справочник материалов из описаний инструментов
        for m in msgs:
            if m['role'] == 'user':
                collect(m['content'], known)
        tools = {n: (label, fn, schema) for n, label, fn, _, schema in self.tools()}
        steps = [0]
        used = []
        sent_cards = [0]
        touched = [False]       # было ли в этом ответе действие в цехе

        def flush_cards():
            evs = [{'type': 'card', 'card': c} for c in ctx.cards[sent_cards[0]:]]
            sent_cards[0] = len(ctx.cards)
            return evs

        def before_text():
            # ответ не про куски на стеллажах — снимаем подсветку от прошлого вопроса
            evs = [] if touched[0] else [{'type': 'action', 'do': 'clear'}]
            touched[0] = True
            return evs + flush_cards()

        def run_tool(name, args):
            steps[0] += 1
            sid = 's%d' % steps[0]
            label, fn, schema = tools[name]
            used.append(name)
            yield {'type': 'step', 'id': sid, 'tool': name, 'label': label, 'status': 'start'}
            err = validate(schema, args)
            if err:
                yield {'type': 'step', 'id': sid, 'status': 'error', 'summary': 'Неверный вход: %s' % err}
                return {'error': err, 'INVALID_INPUT': json.dumps(args, ensure_ascii=False)}, True
            t = time.time()
            try:
                res, actions, summary = fn(ctx, args)
            except (ToolError, api.ApiError) as e:
                yield {'type': 'step', 'id': sid, 'status': 'error', 'summary': str(e)}
                return {'error': str(e)}, True
            except Exception as e:
                traceback.print_exc()
                yield {'type': 'step', 'id': sid, 'status': 'error', 'summary': 'Инструмент не сработал'}
                return {'error': 'внутренняя ошибка инструмента: %s' % e}, True
            ctx.sources.append(res)
            for act in actions:
                touched[0] = True
                yield {'type': 'action', **act}
            yield {'type': 'step', 'id': sid, 'status': 'done', 'summary': summary,
                   'ms': int(round(1000 * (time.time() - t)))}
            return res, False

        gate = Gate(before_text)
        usage = {'input': 0, 'output': 0, 'cache_read': 0, 'cache_write': 0, 'calls': 0}

        if brief:
            data = {}
            for name, args in (('reminders', {'top': 3}), ('sale', {'limit': 2}), ('dialogs', {'only_errors': True}),
                               ('stock', {})):
                res, _ = yield from run_tool(name, dict(args))
                data[name] = res
            msgs = [{'role': 'user', 'content': BRIEF.format(data=json.dumps(data, ensure_ascii=False, separators=(',', ':')))}]
        elif any(m['role'] == 'assistant' for m in msgs):
            msgs.append({'role': 'system', 'content': HISTORY_NOTE})

        client = self.client()
        import anthropic
        stop = None
        for call in range(MAX_CALLS):
            gate.new_turn()
            final = None
            for attempt in range(3):
                try:
                    final = yield from self._stream(client, msgs, gate, usage, last=call == MAX_CALLS - 1)
                    break
                except ValueError:
                    # SDK не разобрал JSON входа инструмента — повторяем этот ход (вход у нас крошечный, бывает редко)
                    self.log('copilot: неразборчивый вход инструмента, повтор %d' % (attempt + 1))
                    gate.tool_started()
                    continue
                except anthropic.AuthenticationError:
                    yield {'type': 'error', 'message': 'Ключ ANTHROPIC_API_KEY не подошёл: проверьте его и перезапустите сервер.'}
                    return
                except anthropic.PermissionDeniedError:
                    yield {'type': 'error', 'message': 'У ключа нет доступа к модели %s.' % self.model}
                    return
                except anthropic.NotFoundError:
                    yield {'type': 'error', 'message': 'Модель %s не найдена.' % self.model}
                    return
                except anthropic.RateLimitError as e:
                    wait = e.response.headers.get('retry-after') if e.response is not None else None
                    yield {'type': 'error', 'message': 'Слишком много запросов к модели, подождите%s и спросите ещё раз.' % (
                        ' %s с' % wait if wait else '')}
                    return
                except anthropic.BadRequestError as e:
                    self.log('copilot: запрос не принят: %s' % e.message)
                    yield {'type': 'error', 'message': 'Модель не приняла запрос: %s' % e.message}
                    return
                except anthropic.InternalServerError:
                    yield {'type': 'error', 'message': 'Модель сейчас перегружена, попробуйте ещё раз через минуту.'}
                    return
                except anthropic.APIStatusError as e:
                    yield {'type': 'error', 'message': 'Модель ответила ошибкой %s, попробуйте ещё раз.' % e.status_code}
                    return
                except anthropic.APIConnectionError:
                    yield {'type': 'error', 'message': 'Нет связи с моделью: проверьте интернет и попробуйте ещё раз.'}
                    return
            if final is None:
                yield {'type': 'error', 'message': 'Модель не ответила, попробуйте ещё раз.'}
                return
            stop = final.stop_reason
            calls = [b for b in final.content if b.type == 'tool_use']
            if stop == 'refusal':
                yield {'type': 'error', 'message': 'Модель не стала отвечать на этот вопрос. Спросите про склад, '
                                                   'клиентов, менеджеров или цены.'}
                return
            if stop == 'max_tokens' and calls:
                yield {'type': 'error', 'message': 'Ответ модели оборвался, попробуйте спросить короче.'}
                return
            if stop == 'pause_turn':
                msgs.append({'role': 'assistant', 'content': final.content})
                continue
            if stop != 'tool_use' or not calls:
                break
            results = []
            for b in calls:
                if b.name not in tools:
                    res, is_err = {'error': 'нет такого инструмента: %s' % b.name}, True
                else:
                    res, is_err = yield from run_tool(b.name, b.input)
                item = {'type': 'tool_result', 'tool_use_id': b.id,
                        'content': json.dumps(res, ensure_ascii=False, separators=(',', ':'))}
                if is_err:
                    item['is_error'] = True
                results.append(item)
            if gate.live:
                for ev in flush_cards():
                    yield ev
            msgs.append({'role': 'assistant', 'content': final.content})
            msgs.append({'role': 'user', 'content': results})

        for ev in gate.end():
            yield ev
        for ev in flush_cards():
            yield ev
        if not gate.text.strip() and not ctx.cards:
            yield gate._out('Не нашёл, что ответить. Спросите про склад, подбор куска, клиентов, менеджеров или цены.')
        for res in ctx.sources:
            collect(res, known)
        for c in ctx.cards:
            collect(c, known)
        n, bad = check_numbers(gate.text, known)
        ms = int(round(1000 * (time.time() - t0)))
        self.log('copilot: %s%s за %.1f с, вызовов модели %d, токены %d/%d (кэш %d), чисел %d, непроверенных %d' % (
            'утро; ' if brief else '', ', '.join(used) or 'без инструментов', ms / 1000.0, usage['calls'],
            usage['input'], usage['output'], usage['cache_read'], n, len(bad)))
        yield {'type': 'done', 'verified': {'numbers': n, 'unverified': bad},
               'usage': usage, 'ms': ms, 'tools': used, 'model': self.model, 'stop': stop}

    def _stream(self, client, msgs, gate, usage, last=False):
        """Один запрос к модели со стримингом. Текст идёт через gate; возвращает итоговое сообщение."""
        kw = dict(model=self.model, max_tokens=MAX_TOKENS,
                  system=[{'type': 'text', 'text': SYSTEM, 'cache_control': {'type': 'ephemeral'}}],
                  tools=self.tool_params(), messages=msgs,
                  thinking={'type': 'adaptive'}, output_config={'effort': self.effort},
                  cache_control={'type': 'ephemeral'})
        if last:
            kw['tool_choice'] = {'type': 'none'}
        with client.messages.stream(**kw) as stream:
            for ev in stream:
                if ev.type == 'text':
                    for out in gate.feed(ev.text):
                        yield out
                elif ev.type == 'content_block_start' and ev.content_block.type == 'tool_use':
                    gate.tool_started()
            final = stream.get_final_message()
        u = final.usage
        cr, cw = u.cache_read_input_tokens or 0, u.cache_creation_input_tokens or 0
        usage['input'] += u.input_tokens + cr + cw
        usage['output'] += u.output_tokens
        usage['cache_read'] += cr
        usage['cache_write'] += cw
        usage['calls'] += 1
        return final


def main(argv=None):
    import argparse
    ap = argparse.ArgumentParser(description='AI-менеджер из консоли: печатает события потока')
    ap.add_argument('question', nargs='*')
    ap.add_argument('--brief', action='store_true', help='утро менеджера')
    ap.add_argument('--effort', default=EFFORT)
    a = ap.parse_args(argv)
    load_key_file()
    cp = Copilot(api.Workspace(), log=lambda *x: print(*x, file=sys.stderr), effort=a.effort)
    body = {'brief': True} if a.brief else {'messages': [{'role': 'user', 'content': ' '.join(a.question)}]}
    for ev in cp.run(body):
        if ev['type'] == 'text':
            print(ev['delta'], end='', flush=True)
        else:
            print('\n' + json.dumps(ev, ensure_ascii=False))


if __name__ == '__main__':
    main()
