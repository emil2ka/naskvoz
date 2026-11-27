#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Напоминания: 25 заявок, по которым клиент вероятнее всего вернётся за 60 дней.

Запуск отдельно:
    python3 engine/crm.py --train applications_open.csv --applications applications_closed.csv --out picks.csv
    python3 engine/crm.py --evaluate 1000      # сравнение с эталоном жюри на отложенных выборках

Модель: логистическая регрессия, обученная на размеченных заявках (700 штук в
открытом наборе). Признаки: сколько заявок клиент уже оставлял, была ли жалоба,
сколько дней с последнего контакта, вёл ли заявку менеджер M4, тип клиента,
была ли скидка. Для каждой новой заявки считается вероятность возврата,
берутся 25 самых высоких. Набор признаков выбран по отложенным выборкам:
«продано», канал, группа товара, сумма и время ответа точность не улучшали.

Эталон жюри (selfcheck.py, ref_precision) — сортировка по числу прошлых заявок,
затем жалоба, M4, дни с контакта. Он повторён здесь в reference_top, чтобы
сравнивать на отложенных выборках.

Только стандартная библиотека Python 3.
"""
import argparse
import csv
import math
import os
import random

LABEL = 'вернулся_за_60_дней'
CLIENT_TYPES = ['дизайнер', 'магазин', 'мебельная фабрика', 'стройкомпания', 'частный']
PAST_CAP = 4          # после 4 прошлых заявок вероятность возврата уже не растёт
L2 = 1.0              # сглаживание весов
TOP = 25

FEATURES = (['свободный член', 'прошлых заявок', 'жалоба', 'дней с последнего контакта', 'менеджер M4'] +
            ['тип клиента: ' + t for t in CLIENT_TYPES[1:]] + ['скидка'])


def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return [{(k or '').strip(): (v or '').strip() for k, v in r.items()} for r in csv.DictReader(f)]


def _num(v, default=0.0):
    try:
        return float(str(v).replace(',', '.').replace(' ', ''))
    except Exception:
        return default


def features(r):
    x = [1.0,
         min(_num(r.get('прошлых_заявок')), PAST_CAP) / 3.0,
         _num(r.get('жалоба')),
         _num(r.get('дней_с_последнего_контакта')) / 60.0,
         1.0 if r.get('manager') == 'M4' else 0.0]
    x += [1.0 if r.get('тип_клиента') == t else 0.0 for t in CLIENT_TYPES[1:]]
    x.append(_num(r.get('скидка')))
    return x


def _solve(A, b):
    n = len(b)
    M = [A[i][:] + [b[i]] for i in range(n)]
    for i in range(n):
        p = max(range(i, n), key=lambda k: abs(M[k][i]))
        M[i], M[p] = M[p], M[i]
        d = M[i][i] or 1e-12
        for j in range(i, n + 1):
            M[i][j] /= d
        for k in range(n):
            if k != i and M[k][i]:
                f = M[k][i]
                for j in range(i, n + 1):
                    M[k][j] -= f * M[i][j]
    return [M[i][n] for i in range(n)]


def fit(rows, l2=L2, iters=30):
    """Логистическая регрессия методом Ньютона. Возвращает веса признаков."""
    X = [features(r) for r in rows]
    y = [int(_num(r.get(LABEL))) for r in rows]
    n = len(X[0])
    w = [0.0] * n
    for _ in range(iters):
        g = [0.0] * n
        H = [[0.0] * n for _ in range(n)]
        for xi, yi in zip(X, y):
            z = sum(a * b for a, b in zip(w, xi))
            p = 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))
            d = p - yi
            s = p * (1.0 - p)
            nz = [i for i in range(n) if xi[i]]
            for i in nz:
                g[i] += d * xi[i]
                for j in nz:
                    H[i][j] += s * xi[i] * xi[j]
        for i in range(1, n):
            g[i] += l2 * w[i]
            H[i][i] += l2
        step = _solve(H, g)
        w = [a - b for a, b in zip(w, step)]
        if max(abs(s) for s in step) < 1e-7:
            break
    return w


def probability(w, r):
    z = sum(a * b for a, b in zip(w, features(r)))
    return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))


def pick(w, rows, top=TOP):
    """25 заявок с наибольшей вероятностью возврата (при равенстве — по порядку в файле)."""
    scored = sorted(range(len(rows)), key=lambda i: (-probability(w, rows[i]), i))
    return [rows[i] for i in scored[:top]]


def reference_top(rows, top=TOP):
    """Простое правило организаторов, как в selfcheck.py."""
    return sorted(rows, key=lambda x: (-int(_num(x.get('прошлых_заявок'))), int(_num(x.get('жалоба'))),
                                       x.get('manager') == 'M4',
                                       int(_num(x.get('дней_с_последнего_контакта')))))[:top]


def explain(w, r):
    """Причина выбора простыми словами: что сильнее всего подняло вероятность."""
    past = int(_num(r.get('прошлых_заявок')))
    days = int(_num(r.get('дней_с_последнего_контакта')))
    why = []
    if past >= 3:
        why.append('постоянный клиент: уже %d заявок' % past)
    elif past > 0:
        why.append('заявок раньше: %d' % past)
    else:
        why.append('первая заявка')
    why.append('жалоб не было' if r.get('жалоба') != '1' else 'была жалоба')
    why.append('контакт %d дн. назад' % days)
    if r.get('manager') == 'M4':
        why.append('ведёт M4 (у него возвращаются реже)')
    else:
        why.append('менеджер %s' % r.get('manager', ''))
    if r.get('тип_клиента'):
        why.append('тип клиента: %s' % r.get('тип_клиента'))
    if r.get('скидка') == '1':
        why.append('была скидка')
    return '; '.join(why)


def precision(sel):
    return sum(int(_num(r.get(LABEL))) for r in sel) / float(len(sel))


def jury_score(p, base, ref):
    return 10 * max(0.0, min(1.0, (p - base) / (ref - base))) if ref > base else 0.0


def evaluate(rows, n=1000, seed=2026, test_size=260):
    """Честное сравнение с эталоном: много раз откладываем 260 случайных заявок,
    учимся на остальных, выбираем 25 из отложенных и считаем точность."""
    rng = random.Random(seed)
    idx = list(range(len(rows)))
    ours, refs, bases, scores = [], [], [], []
    win = tie = loss = 0
    overlap = 0
    for _ in range(n):
        rng.shuffle(idx)
        test_i = sorted(idx[:test_size])
        test = [rows[i] for i in test_i]
        train = [rows[i] for i in idx[test_size:]]
        w = fit(train)
        mine = pick(w, test)
        ref = reference_top(test)
        p, rp = precision(mine), precision(ref)
        base = precision(test)
        ours.append(p)
        refs.append(rp)
        bases.append(base)
        scores.append(jury_score(p, base, rp))
        overlap += len({r['app_id'] for r in mine} & {r['app_id'] for r in ref})
        if p > rp + 1e-9:
            win += 1
        elif p < rp - 1e-9:
            loss += 1
        else:
            tie += 1
    m = lambda v: sum(v) / len(v)
    return {'n': n, 'ours': m(ours), 'ref': m(refs), 'base': m(bases), 'score': m(scores),
            'win': win, 'tie': tie, 'loss': loss, 'overlap': overlap / float(n),
            'ours_min': min(ours), 'ref_min': min(refs)}


def manager_report(rows):
    """Экран «проверка менеджеров»: по каждому менеджеру число заявок, среднее время
    ответа, конверсия в продажу, доля вернувшихся, средний чек, доля жалоб и скидок."""
    out = []
    for mgr in sorted({r.get('manager', '') for r in rows}):
        rs = [r for r in rows if r.get('manager') == mgr]
        n = float(len(rs))
        sold = [r for r in rs if r.get('продано') == '1']
        rec = {
            'manager': mgr,
            'заявок': len(rs),
            'среднее_время_ответа_мин': round(sum(_num(r.get('ответ_через_мин')) for r in rs) / n, 1),
            'конверсия': round(len(sold) / n, 3),
            'средний_чек_тг': int(round(sum(_num(r.get('сумма_тг')) for r in sold) / len(sold))) if sold else 0,
            'доля_жалоб': round(sum(_num(r.get('жалоба')) for r in rs) / n, 3),
            'доля_скидок': round(sum(_num(r.get('скидка')) for r in rs) / n, 3),
        }
        if all(LABEL in r for r in rs):
            rec['доля_вернувшихся'] = round(sum(_num(r.get(LABEL)) for r in rs) / n, 3)
        out.append(rec)
    return out


def run(train_rows, rows, strategy='model'):
    """Обучает модель и выбирает 25 заявок. Возвращает (выбранные строки с
    вероятностью и причиной, веса модели). strategy='reference' — вместо модели
    взять 25 заявок по правилу организаторов (вероятность всё равно считает модель)."""
    w = fit(train_rows)
    chosen = []
    for r in (reference_top(rows) if strategy == 'reference' else pick(w, rows)):
        chosen.append({'app_id': r.get('app_id', ''), 'client_id': r.get('client_id', ''),
                       'вероятность': round(probability(w, r), 3), 'причина': explain(w, r), 'row': r})
    return chosen, w


def write_picks(path, chosen):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['app_id'])
        for c in chosen:
            w.writerow([c['app_id']])


def write_explained(path, chosen):
    cols = ['прошлых_заявок', 'жалоба', 'дней_с_последнего_контакта', 'manager', 'тип_клиента', 'скидка']
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.writer(f, lineterminator='\n')
        w.writerow(['app_id', 'client_id', 'вероятность_возврата'] + cols + ['причина'])
        for c in chosen:
            w.writerow([c['app_id'], c['client_id'], c['вероятность']] + [c['row'].get(k, '') for k in cols] + [c['причина']])


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(here, '..', 'data', 'PACK_for_teams', '2_assistant_crm')
    ap = argparse.ArgumentParser(description='Выбор 25 заявок для напоминаний')
    ap.add_argument('--train', default=os.path.join(data, 'applications_open.csv'), help='размеченные заявки')
    ap.add_argument('--applications', default=None, help='заявки, из которых выбираем (по умолчанию те же)')
    ap.add_argument('--out', default='picks.csv')
    ap.add_argument('--evaluate', type=int, default=0, help='сколько раз сравнить с эталоном на отложенных выборках')
    ap.add_argument('--strategy', choices=['model', 'reference'], default='model',
                    help='model — наша модель; reference — правило организаторов из selfcheck.py')
    a = ap.parse_args(argv)
    train = read_csv(a.train)
    if a.evaluate:
        e = evaluate(train, a.evaluate)
        print('отложенных выборок: %d по 260 заявок' % e['n'])
        print('наша точность %.3f; эталон %.3f; случайный выбор %.3f' % (e['ours'], e['ref'], e['base']))
        print('лучше эталона %d, наравне %d, хуже %d; общих заявок с эталоном в среднем %.1f из 25' % (
            e['win'], e['tie'], e['loss'], e['overlap']))
        print('средний балл по формуле жюри %.2f из 10' % e['score'])
        return
    rows = read_csv(a.applications) if a.applications else train
    chosen, w = run(train, rows, a.strategy)
    write_picks(a.out, chosen)
    write_explained(os.path.splitext(a.out)[0] + '_explained.csv', chosen)
    for name, v in zip(FEATURES, w):
        print('  вес %-28s %+.2f' % (name, v))
    for c in chosen:
        print(c['app_id'], c['вероятность'], c['причина'])
    print('записано:', a.out)


if __name__ == '__main__':
    main()
