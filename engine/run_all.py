#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Закрытый прогон одной командой: пять файлов результата.

    python3 engine/run_all.py \\
        --stock stock_closed_A.csv --orders orders_closed_A.csv --materials materials.csv \\
        --kb ksm_knowledge_base.json --questions questions_closed.csv \\
        --applications applications_closed.csv --dialogs dialogs_closed.csv \\
        --out closed_run

Без аргументов работает на открытых данных из data/PACK_for_teams и пишет в
closed_run_open_test. В папке --out появляются ровно пять файлов для жюри:
solution.csv, sale_cards.csv, answers.csv, picks.csv, verdicts.csv.
Пояснения (почему выбрана заявка, какой товар найден в диалоге, сводка раскроя)
лежат рядом в подпапке details.

Порядок: сначала быстрые части (ассистент, диалоги, заявки — секунды), потом
раскрой (обычно около минуты, предел 170 с) и карточки. Если одна часть упала, остальные всё равно
записываются. Только стандартная библиотека Python 3.
"""
import argparse
import csv
import json
import os
import subprocess
import sys
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import assistant
import crm
import cutting
import dialogs
import sale_cards
from kb import KnowledgeBase

ROOT = os.path.normpath(os.path.join(HERE, '..'))
PACK = os.path.join(ROOT, 'data', 'PACK_for_teams')
D1 = os.path.join(PACK, '1_ostatki')
D2 = os.path.join(PACK, '2_assistant_crm')


def say(*a):
    print(*a, flush=True)


def part(name, fn, errors):
    t0 = time.time()
    try:
        fn()
        say('  [%s] готово за %.1f с' % (name, time.time() - t0))
        return True
    except Exception:
        errors.append(name)
        say('  [%s] ОШИБКА, часть не записана:' % name)
        traceback.print_exc()
        return False


def official(script, args):
    """Запускает проверяющий скрипт организаторов и возвращает его вывод."""
    if not os.path.exists(script):
        return None
    try:
        r = subprocess.run([sys.executable, script] + args, capture_output=True, text=True, timeout=120)
        if r.returncode != 0:
            last = (r.stderr.strip().splitlines() or ['?'])[-1]
            return 'скрипт организаторов %s упал на этих файлах (%s)' % (os.path.basename(script), last)
        return (r.stdout + r.stderr).strip()
    except Exception as e:
        return 'не удалось запустить %s: %s' % (os.path.basename(script), e)


def key_for(path):
    base, ext = os.path.splitext(path)
    k = base + '_KEY' + ext
    return k if os.path.exists(k) else None


def main(argv=None):
    ap = argparse.ArgumentParser(description='Пять файлов закрытого прогона одной командой')
    ap.add_argument('--stock', default=os.path.join(D1, 'stock_open.csv'))
    ap.add_argument('--orders', default=os.path.join(D1, 'orders_open.csv'))
    ap.add_argument('--materials', default=os.path.join(D1, 'materials.csv'))
    ap.add_argument('--kb', default=os.path.join(D2, 'ksm_knowledge_base.json'))
    ap.add_argument('--questions', default=os.path.join(D2, 'questions_open.csv'))
    ap.add_argument('--applications', default=os.path.join(D2, 'applications_open.csv'))
    ap.add_argument('--dialogs', default=os.path.join(D2, 'dialogs_open.csv'))
    ap.add_argument('--train', default=os.path.join(D2, 'applications_open.csv'),
                    help='размеченные заявки для обучения (открытый набор)')
    ap.add_argument('--buyers', default=os.path.join(ROOT, 'buyers_top50.csv'))
    ap.add_argument('--out', default=os.path.join(ROOT, 'closed_run_open_test'))
    ap.add_argument('--time', type=float, default=170.0, help='предел времени на раскрой, секунд')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workers', type=int, default=None, help='сколько процессов занять под раскрой')
    ap.add_argument('--picks', choices=['model', 'reference'], default='model',
                    help='как выбирать 25 заявок: model — наша модель, reference — правило организаторов')
    ap.add_argument('--no-bound', action='store_true', help='не считать потолок раскроя (быстрее на ~20 секунд)')
    ap.add_argument('--no-check', action='store_true', help='не запускать validate.py и selfcheck.py')
    a = ap.parse_args(argv)

    t_all = time.time()
    out = a.out
    det = os.path.join(out, 'details')
    os.makedirs(det, exist_ok=True)
    errors = []
    summary = {}
    say('Пишу результаты в', out)

    kb_holder = {}

    def do_assistant():
        kb_holder['kb'] = kb = KnowledgeBase.load(a.kb)
        rows = assistant.answer_file(kb, a.questions)
        assistant.write_answers(os.path.join(out, 'answers.csv'), rows)
        kinds = {}
        for r in rows:
            kinds[r['type']] = kinds.get(r['type'], 0) + 1
        summary['assistant'] = {'questions': len(rows), 'types': kinds}
        with open(os.path.join(det, 'answers_explained.csv'), 'w', encoding='utf-8', newline='') as f:
            w = csv.writer(f, lineterminator='\n')
            w.writerow(['id', 'тип_ответа', 'answer'])
            for r in rows:
                w.writerow([r['id'], r['type'], r['answer']])
        say('  ассистент: вопросов %d; по типам %s' % (len(rows), ', '.join('%s %d' % kv for kv in sorted(kinds.items()))))

    def do_dialogs():
        kb = kb_holder.get('kb') or KnowledgeBase.load(a.kb)
        rows = dialogs.check_file(kb, a.dialogs)
        dialogs.write_verdicts(os.path.join(out, 'verdicts.csv'), rows)
        dialogs.write_explained(os.path.join(det, 'verdicts_explained.csv'), rows)
        nerr = sum(1 for r in rows if r['verdict'] == 'ERROR')
        summary['dialogs'] = {'dialogs': len(rows), 'errors_found': nerr}
        say('  диалоги: всего %d, с ошибкой в цене %d' % (len(rows), nerr))

    def do_crm():
        train = crm.read_csv(a.train)
        rows = crm.read_csv(a.applications)
        chosen, w = crm.run(train, rows, a.picks)
        crm.write_picks(os.path.join(out, 'picks.csv'), chosen)
        crm.write_explained(os.path.join(det, 'picks_explained.csv'), chosen)
        ps = [c['вероятность'] for c in chosen]
        summary['crm'] = {'applications': len(rows), 'picked': len(chosen),
                          'probability_min': min(ps), 'probability_max': max(ps),
                          'weights': dict(zip(crm.FEATURES, [round(x, 3) for x in w]))}
        say('  заявки: из %d выбрано %d (%s), вероятность возврата от %.2f до %.2f' % (
            len(rows), len(chosen), 'наша модель' if a.picks == 'model' else 'правило организаторов', min(ps), max(ps)))
        if len(chosen) != 25 or len({c['app_id'] for c in chosen}) != 25:
            raise RuntimeError('в picks.csv должно быть ровно 25 разных заявок')

    state = {}

    def do_cutting():
        stock = cutting.load_stock(cutting.read_csv(a.stock))
        orders = cutting.load_orders(cutting.read_csv(a.orders))
        materials = cutting.load_materials(cutting.read_csv(a.materials))
        state.update(stock=stock, materials=materials)
        rows, report = cutting.solve(stock, orders, materials, a.time, a.seed, a.workers, log=say,
                                     want_bound=not a.no_bound)
        cutting.write_solution(os.path.join(out, 'solution.csv'), rows)
        state['used'] = report['used_remnants']
        summary['cutting'] = {k: report[k] for k in (
            'parts', 'from_remnants', 'share', 'bound_cut_share', 'bound_share', 'money', 'seconds')}
        with open(os.path.join(det, 'cutting_report.json'), 'w', encoding='utf-8') as f:
            json.dump(report, f, ensure_ascii=False, indent=1)
        for line in cutting.report_lines(report, materials):
            say('  ' + line)
        say('  своя проверка по правилам раздела 3: все размещения из solution.csv без ошибок '
            '(сомнительные заранее отправлены в NEW)')

    def do_cards():
        if 'used' not in state:
            raise RuntimeError('нет раскроя: карточки делаются по остаткам, не вошедшим в solution.csv')
        buyers = sale_cards.load_buyers(a.buyers)
        cards = sale_cards.build_cards(state['stock'], state['materials'], state['used'], buyers)
        sale_cards.write_cards(os.path.join(out, 'sale_cards.csv'), cards)
        summary['sale_cards'] = {'cards': len(cards), 'buyers_file': bool(buyers),
                                 'total_price': sum(c['price_tg'] for c in cards)}
        for c in cards:
            say('  карточка %s: %s ₸ (%.0f %% от нового)' % (c['remnant_id'], sale_cards.fmt(c['price_tg']), 100 * c['share']))
        if not buyers:
            say('  ВНИМАНИЕ: файла buyers_top50.csv нет, в колонке top3_buyers стоит пометка, а не организации')
        bad = [c['remnant_id'] for c in cards if not (0.30 <= c['share'] <= 0.70)]
        if bad or len(cards) != 5:
            raise RuntimeError('карточек %d, вне диапазона 30–70 %%: %s' % (len(cards), bad))

    say('1. Ассистент');  part('answers.csv', do_assistant, errors)
    say('2. Диалоги');    part('verdicts.csv', do_dialogs, errors)
    say('3. Заявки');     part('picks.csv', do_crm, errors)
    say('4. Раскрой (до %.0f с)' % a.time); part('solution.csv', do_cutting, errors)
    say('5. Карточки продажи'); part('sale_cards.csv', do_cards, errors)

    if not a.no_check:
        say('\nПроверка скриптами организаторов')
        sol = os.path.join(out, 'solution.csv')
        if os.path.exists(sol):
            res = official(os.path.join(D1, 'validate.py'), [a.stock, a.orders, sol, a.materials])
            if res:
                say('  validate.py:\n    ' + res.replace('\n', '\n    '))
        sc = os.path.join(D2, 'selfcheck.py')
        qk, dk = key_for(a.questions), key_for(a.dialogs)
        if qk and os.path.exists(os.path.join(out, 'answers.csv')):
            say('  ' + str(official(sc, ['assistant', os.path.join(out, 'answers.csv'), qk])))
        if dk and os.path.exists(os.path.join(out, 'verdicts.csv')):
            say('  ' + str(official(sc, ['dialogs', os.path.join(out, 'verdicts.csv'), dk])))
        try:
            labelled = crm.LABEL in (crm.read_csv(a.applications)[0] if os.path.exists(a.applications) else {})
        except Exception:
            labelled = False
        if labelled and os.path.exists(os.path.join(out, 'picks.csv')):
            say('  ' + str(official(sc, ['crm', os.path.join(out, 'picks.csv'), a.applications])))
            if os.path.abspath(a.applications) == os.path.abspath(a.train):
                say('    (модель училась на этих же заявках; честное сравнение: python3 engine/crm.py --evaluate 1000)')
        if not (qk or dk or labelled):
            say('  ключей к этим данным нет: баллы ассистента, диалогов и заявок посчитает жюри')

    summary['seconds'] = round(time.time() - t_all, 1)
    summary['errors'] = errors
    with open(os.path.join(det, 'summary.json'), 'w', encoding='utf-8') as f:
        json.dump(summary, f, ensure_ascii=False, indent=1)
    say('\nФайлы в %s:' % out)
    for name in ('solution.csv', 'sale_cards.csv', 'answers.csv', 'picks.csv', 'verdicts.csv'):
        p = os.path.join(out, name)
        say('  %-15s %s' % (name, ('%d строк' % (sum(1 for _ in open(p, encoding='utf-8')) - 1)) if os.path.exists(p) else 'НЕТ'))
    say('Всего %.0f с.%s' % (time.time() - t_all, (' Не записаны: ' + ', '.join(errors)) if errors else ' Все пять файлов записаны.'))
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
