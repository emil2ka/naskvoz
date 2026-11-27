#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Проверка AI-менеджера на типичных вопросах менеджера цеха.

Для каждого вопроса: какие инструменты вызваны (и те ли), есть ли непроверенные
числа, нет ли лишних действий в цехе, время до первого события, до первого текста
и до конца, токены. В конце — среднее время, расход токенов и стоимость.

    python3 run.py --no-browser --port 8772          сервер для проверки (ключ в ~/.config/naskvoz/anthropic.env)
    python3 tools/copilot_check.py                    вопросы по HTTP к http://127.0.0.1:8772
    python3 tools/copilot_check.py --local            без сервера, в этом же процессе
    python3 tools/copilot_check.py --only 4,7 -v      часть вопросов, с текстом ответов
    python3 tools/copilot_check.py --out report.json  сохранить подробный отчёт

Код выхода 0 — все ответы без ошибок, без непроверенных чисел и с нужными инструментами.
"""
import argparse
import json
import os
import re
import sys
import time
import urllib.request

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))

# цены Claude Haiku 5.5, $ за 1 млн токенов, запрос до 100 000 токенов (platform.claude.com/docs/en/about-claude/pricing)
PRICE = {'input': 0.10, 'cache_write': 0.125, 'cache_read': 0.01, 'output': 0.50}
TENGE_PER_USD = 520             # для README: курс округлён

ANY = None
# ответ на последний вопрос не должен пересказывать и поправлять прошлые
BANNED = re.compile(r'поправк|ранее я|я писал|я назвал|прошл(ый|ом|ого) (мой )?ответ|мой прошл|уточн(ю|яю) прошл', re.I)
MORNING = ('1) Напомнить клиенту C005 (мебельная фабрика, рифлёное): 47 дней без контакта, шанс 88%.\n'
           '2) Выставить на продажу R187, калёное стекло 6 мм, 1200×1200 мм, за 11 700 ₸.\n'
           '3) Исправить цену по D07: стекло серое назвали 13 000 ₸, по базе 10 000 ₸.')
CASES = [
    # (вопрос или разговор, инструменты: хотя бы один из каждого набора, действие в цехе, которое должно прийти,
    #  [какие инструменты вообще допустимы])
    ('кому сегодня написать?', [{'reminders'}], None),
    ('кому из клиентов предложить зеркала?', [{'reminders', 'buyers'}], None),
    ('что делать со старыми зеркалами?', [{'stock', 'sale'}], None),
    ('клиент хочет полку 600×300 из бронзы', [{'find_piece'}], None),
    ('есть кусок зеркала 50 на 40 см?', [{'find_piece'}], None),
    ('сколько стоит для клиента стекло серое 8 мм 500 на 500?', [{'price'}], None),
    ('почему M4 теряет клиентов?', [{'managers'}], None),
    ('кто из менеджеров работает хуже всех?', [{'managers'}], None),
    ('где менеджеры ошиблись в цене?', [{'dialogs'}], None),
    ('сколько денег лежит на складе?', [{'stock'}], None),
    ('сколько мы сэкономили на раскрое?', [{'cutting'}], None),
    ('что продать из старых кусков?', [{'sale', 'stock'}], None),
    ('кто купит остатки калёного стекла?', [{'buyers', 'sale'}], None),
    ('клиент просит скидку 10% на 50 полкодержателей, что ответить?', [{'price'}], None),
    ('есть ли в наличии стекло 10 мм и какой срок изготовления?', [{'price'}], None),
    ('покажи кусок {RID}', [{'show'}], 'focus_remnant'),       # {RID} — кусок, который сейчас есть на складе
    ('отрежь зеркало 600 на 400', [{'find_piece', 'show'}], 'open_picker'),
    ('что лежит на складе дольше всего?', [{'stock'}], None),
    ([('user', 'кому сегодня написать?'),
      ('assistant', 'Сегодня стоит написать трём постоянным клиентам с самым высоким шансом вернуться: C028, C005 и C149.'),
      ('user', 'а что им предложить из того, что лежит на складе?')], [ANY], None),
    ('BRIEF', [{'reminders'}, {'sale'}, {'dialogs'}, {'stock'}], None),
    ([('user', 'Что у меня сегодня?'), ('assistant', MORNING), ('user', 'кому написать?')],
     [{'reminders'}], None, {'reminders'}),
    ([('user', 'клиент хочет полку 600×300 из бронзы'),
      ('assistant', 'Подходит свободный кусок R198, стеллаж E, ячейка 38. Цена для клиента по прайсу: 3 600 ₸.'),
      ('user', 'а если 700 на 400?')], [{'find_piece'}], None),
]
MOVES = ('focus_remnant', 'open_picker', 'open_section')


RID = {'id': 'R001'}


def body_of(q):
    if q == 'BRIEF':
        return {'brief': True}
    if isinstance(q, str):
        q = [('user', q)]
    return {'messages': [{'role': r, 'content': c.replace('{RID}', RID['id'])} for r, c in q]}


def pick_remnant(stock):
    """Склад общий и меняется (другие экраны режут куски): берём кусок, который есть сейчас."""
    ids = sorted(b['id'] for b in stock)
    return ids[len(ids) // 2] if ids else 'R001'


def title_of(q):
    if q == 'BRIEF':
        return 'Утро менеджера (brief)'
    return (q if isinstance(q, str) else ' → '.join(c for r, c in q if r == 'user')).replace('{RID}', RID['id'])


def events_http(url, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body, ensure_ascii=False).encode('utf-8'),
                                 headers={'Content-Type': 'application/json'}, method='POST')
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        ctype = resp.headers.get('Content-Type', '')
        if 'ndjson' not in ctype:
            raise SystemExit('Ответ не NDJSON (%s): это точно сервер с /api/copilot?' % ctype)
        while True:
            line = resp.readline()
            if not line:
                break
            if line.strip():
                yield json.loads(line.decode('utf-8'))


def events_local(cp, body):
    for ev in cp.run(body):
        yield json.loads(json.dumps(ev, ensure_ascii=False))     # как по сети: только JSON


def run_case(get_events, q, want, move, allowed=None):
    t0 = time.time()
    first = first_text = None
    tools, actions, kinds, text, done, error, order = [], [], [], '', None, None, []
    for ev in get_events(body_of(q)):
        t = time.time() - t0
        first = first if first is not None else t
        order.append(ev['type'])
        if ev['type'] == 'step' and ev.get('status') == 'start':
            tools.append(ev['tool'])
        elif ev['type'] == 'action':
            actions.append(ev['do'])
        elif ev['type'] == 'card':
            kinds.append(ev['card']['kind'])
        elif ev['type'] == 'text':
            first_text = first_text if first_text is not None else t
            text += ev['delta']
        elif ev['type'] == 'done':
            done = ev
        elif ev['type'] == 'error':
            error = ev['message']
    total = time.time() - t0
    problems = []
    if error:
        problems.append('ошибка: ' + error)
    if done is None and not error:
        problems.append('нет события done')
    for need in want:
        if need is not ANY and not (need & set(tools)):
            problems.append('не вызван ни один из: ' + ', '.join(sorted(need)))
    if move and move not in actions:
        problems.append('нет действия ' + move)
    extra = [a for a in actions if a in MOVES and a != move]
    if extra:
        problems.append('лишнее действие в цехе: ' + ', '.join(extra))
    if allowed is not None and set(tools) - allowed:
        problems.append('лишние инструменты: ' + ', '.join(sorted(set(tools) - allowed)))
    if BANNED.search(text):
        problems.append('пересказ или поправка прошлого ответа: «%s»' % BANNED.search(text).group(0))
    if done and done['verified']['unverified']:
        problems.append('непроверенные числа: ' + ', '.join(done['verified']['unverified']))
    if 'text' in order and 'card' in order and max(i for i, x in enumerate(order) if x == 'card') > order.index('text'):
        problems.append('карточка после текста')
    return {'question': title_of(q), 'tools': tools, 'actions': actions, 'cards': kinds, 'text': text,
            'first_event_s': round(first or 0, 2), 'first_text_s': round(first_text, 2) if first_text is not None else None,
            'total_s': round(total, 2), 'server_ms': done['ms'] if done else None,
            'usage': done['usage'] if done else None, 'verified': done['verified'] if done else None,
            'problems': problems}


def cost(u):
    plain = u['input'] - u['cache_read'] - u['cache_write']
    return (plain * PRICE['input'] + u['cache_read'] * PRICE['cache_read'] + u['cache_write'] * PRICE['cache_write']
            + u['output'] * PRICE['output']) / 1e6


def main(argv=None):
    ap = argparse.ArgumentParser(description='Проверка AI-менеджера на типичных вопросах (22 вопроса)')
    ap.add_argument('--url', default='http://127.0.0.1:8772/api/copilot')
    ap.add_argument('--local', action='store_true', help='без сервера: Copilot в этом процессе')
    ap.add_argument('--effort', default=None, help='только с --local: low / medium / high')
    ap.add_argument('--only', default='', help='номера вопросов через запятую, с 1')
    ap.add_argument('--repeat', type=int, default=1, help='прогнать каждый вопрос N раз')
    ap.add_argument('--per-day', type=int, default=60, help='вопросов в день на расчёт месяца')
    ap.add_argument('--timeout', type=float, default=90)
    ap.add_argument('--out', default='', help='записать подробный отчёт JSON')
    ap.add_argument('-v', '--verbose', action='store_true', help='печатать тексты ответов')
    a = ap.parse_args(argv)

    if a.local:
        sys.path.insert(0, os.path.join(ROOT, 'engine'))
        import api
        import copilot
        copilot.load_key_file()
        kw = {'effort': a.effort} if a.effort else {}
        cp = copilot.Copilot(api.Workspace(), **kw)
        RID['id'] = pick_remnant(cp.ws.stock())
        get_events = lambda body: events_local(cp, body)
        where = 'в процессе, effort %s' % cp.effort
    else:
        get_events = lambda body: events_http(a.url, body, a.timeout)
        where = a.url
        base = a.url.rsplit('/api/', 1)[0]
        with urllib.request.urlopen(base + '/api/stock', timeout=a.timeout) as resp:
            RID['id'] = pick_remnant(json.loads(resp.read().decode('utf-8'))['stock'])
    pick = {int(x) for x in a.only.split(',') if x.strip()}
    cases = [(i, c) for i, c in enumerate(CASES, 1) if not pick or i in pick]
    print('AI-менеджер: %d вопросов × %d, %s\n' % (len(cases), a.repeat, where))

    rows = []
    for rep in range(a.repeat):
        for i, case in cases:
            r = run_case(get_events, *case)
            r['n'] = i
            rows.append(r)
            u = r['usage'] or {}
            mark = 'OK ' if not r['problems'] else 'ПЛОХО'
            print('%2d %s %-58s %5.1f с (текст %s) | %s | токены %s/%s | чисел %s' % (
                i, mark, r['question'][:58], r['total_s'],
                '%.1f' % r['first_text_s'] if r['first_text_s'] is not None else '—',
                ', '.join(r['tools']) or 'без инструментов', u.get('input', '—'), u.get('output', '—'),
                (r['verified'] or {}).get('numbers', '—')))
            for p in r['problems']:
                print('     ! ' + p)
            if a.verbose:
                print('     ' + r['text'].replace('\n', '\n     '))
                print('     карточки: %s; действия: %s' % (', '.join(r['cards']) or '—', ', '.join(r['actions']) or '—'))

    ok = [r for r in rows if not r['problems']]
    done = [r for r in rows if r['usage']]
    times = sorted(r['total_s'] for r in rows)
    ftext = sorted(r['first_text_s'] for r in rows if r['first_text_s'] is not None)
    tot = {k: sum(r['usage'][k] for r in done) for k in ('input', 'output', 'cache_read', 'cache_write', 'calls')} if done else {}
    usd = sum(cost(r['usage']) for r in done)
    per_q = usd / len(done) if done else 0
    p90 = lambda xs: xs[min(len(xs) - 1, int(round(0.9 * (len(xs) - 1))))] if xs else 0
    print('\nИтог: %d из %d без замечаний' % (len(ok), len(rows)))
    if times:
        print('Время ответа: среднее %.1f с, медиана %.1f с, 90 %% — %.1f с, худшее %.1f с' % (
            sum(times) / len(times), times[len(times) // 2], p90(times), times[-1]))
    if ftext:
        print('До первого текста: среднее %.1f с, 90 %% — %.1f с' % (sum(ftext) / len(ftext), p90(ftext)))
    if done:
        print('Токены на вопрос: вход %.0f (из них из кэша %.0f, запись в кэш %.0f), выход %.0f; вызовов модели %.1f' % (
            tot['input'] / len(done), tot['cache_read'] / len(done), tot['cache_write'] / len(done),
            tot['output'] / len(done), tot['calls'] / len(done)))
        month = per_q * a.per_day * 30
        print('Стоимость: $%.5f за вопрос; при %d вопросах в день — $%.2f в месяц (около %d ₸)' % (
            per_q, a.per_day, month, round(month * TENGE_PER_USD)))
    unverified = sum(len(r['verified']['unverified']) for r in done)
    print('Непроверенных чисел: %d' % unverified)
    if a.out:
        with open(a.out, 'w', encoding='utf-8') as f:
            json.dump({'where': where, 'rows': rows, 'tokens': tot, 'usd_total': usd, 'usd_per_question': per_q,
                       'price_per_mtok': PRICE}, f, ensure_ascii=False, indent=1)
        print('Отчёт: %s' % a.out)
    return 0 if len(ok) == len(rows) else 1


if __name__ == '__main__':
    sys.exit(main())
