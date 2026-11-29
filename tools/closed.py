#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Воскресенье, 10:00: закрытый прогон и папка для Google Диска одной командой.

    python3 tools/closed.py ~/Downloads/closed          папка или zip с пятью файлами организаторов
    python3 tools/closed.py --folder-only               собрать папку сдачи заранее, без closed_run

Что делает:
  1. Находит пять файлов (stock_closed*, orders_closed*, questions_closed*, applications_closed*,
     dialogs_closed*) и сверяет их колонки с открытыми файлами того же вида.
  2. Запускает engine/run_all.py, результат пишет в closed_run/.
  3. Строго проверяет каждый из пяти файлов по формату из раздела 5 кейса и запускает validate.py.
  4. Собирает submit/ — то, что лежит на Google Диске: README.md, code/, economics.pdf, examples.pdf,
     buyers_top50.csv, closed_run/ (только пять файлов).

Дальше руками: перетащить пять файлов из submit/closed_run в папку closed_run на Диске (до 11:00).
Только стандартная библиотека Python 3.
"""
import argparse
import csv
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..'))
PACK = os.path.join(ROOT, 'data', 'PACK_for_teams')
D1, D2 = os.path.join(PACK, '1_ostatki'), os.path.join(PACK, '2_assistant_crm')
OUT = os.path.join(ROOT, 'closed_run')
SUBMIT = os.path.join(ROOT, 'submit')
FILES = ('solution.csv', 'sale_cards.csv', 'answers.csv', 'picks.csv', 'verdicts.csv')
KINDS = {   # вид файла -> (шаблон имени, открытый файл с теми же колонками)
    'stock': ('stock_closed*.csv', os.path.join(D1, 'stock_open.csv')),
    'orders': ('orders_closed*.csv', os.path.join(D1, 'orders_open.csv')),
    'questions': ('questions_closed*.csv', os.path.join(D2, 'questions_open.csv')),
    'applications': ('applications_closed*.csv', os.path.join(D2, 'applications_open.csv')),
    'dialogs': ('dialogs_closed*.csv', os.path.join(D2, 'dialogs_open.csv')),
}
LABEL = 'вернулся_за_60_дней'
T0 = time.time()


def say(*a):
    print('[%5.0f с]' % (time.time() - T0), *a, flush=True)


def rows(path):
    with open(path, encoding='utf-8-sig') as f:
        return list(csv.DictReader(f))


def header(path):
    with open(path, encoding='utf-8-sig') as f:
        return next(csv.reader(f), [])


def money(n):
    return format(int(round(n)), ',').replace(',', ' ')


# ---------------------------------------------------------------- 1. входные файлы

def find_inputs(src):
    if zipfile.is_zipfile(src):
        dst = tempfile.mkdtemp(prefix='closed_input_', dir=ROOT)
        with zipfile.ZipFile(src) as z:
            for m in z.namelist():
                if m.lower().endswith(('.csv', '.json')) and not m.startswith('__MACOSX'):
                    z.extract(m, dst)
        src = dst
        say('zip распакован в', os.path.relpath(src, ROOT))
    found, problems = {}, []
    for kind, (pattern, ref) in KINDS.items():
        hits = sorted(p for p in glob.glob(os.path.join(src, '**', pattern), recursive=True) if '_KEY' not in p)
        if not hits:
            problems.append('нет файла %s' % pattern)
            continue
        if len(hits) > 1:
            say('  несколько файлов %s, беру %s' % (pattern, os.path.basename(hits[0])))
        found[kind] = hits[0]
        got, want = header(hits[0]), header(ref)
        need = [c for c in want if c != LABEL]
        missing = [c for c in need if c not in got]
        if missing:
            problems.append('%s: нет колонок %s' % (os.path.basename(hits[0]), ', '.join(missing)))
        say('  %-12s %-32s %d строк' % (kind, os.path.basename(hits[0]), len(rows(hits[0]))))
    extra = {}
    for name, pattern in (('materials', 'materials*.csv'), ('kb', '*knowledge_base*.json')):
        hits = glob.glob(os.path.join(src, '**', pattern), recursive=True)
        if hits:
            extra[name] = hits[0]
            say('  %-12s %s (из закрытого набора)' % (name, os.path.basename(hits[0])))
    return found, extra, problems


# ---------------------------------------------------------------- 3. проверка формата

def check_outputs(inp, materials_path, buyers_path):
    """Возвращает список ошибок; пустой — всё по формату."""
    err = []
    exists = {f: os.path.exists(os.path.join(OUT, f)) for f in FILES}
    for f, ok in exists.items():
        if not ok:
            err.append('нет файла %s' % f)

    def cols(f, need):
        h = header(os.path.join(OUT, f))
        if h != need:
            err.append('%s: колонки %s, нужно %s' % (f, ','.join(h), ','.join(need)))

    orders = rows(inp['orders'])
    stock = {r['remnant_id']: r for r in rows(inp['stock'])}
    mats = {r['material_id']: r for r in rows(materials_path)}
    if exists['solution.csv']:
        cols('solution.csv', ['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot'])
        sol = rows(os.path.join(OUT, 'solution.csv'))
        ids = [r['part_id'] for r in sol]
        want = {r['part_id'] for r in orders}
        if len(ids) != len(set(ids)):
            err.append('solution.csv: деталь повторяется')
        if set(ids) != want:
            err.append('solution.csv: деталей %d из %d, лишних %d' % (len(set(ids) & want), len(want), len(set(ids) - want)))
        used = {r['remnant_id'] for r in sol if r['remnant_id'] not in ('', 'NEW')}
    else:
        used = set()
    if exists['sale_cards.csv']:
        cols('sale_cards.csv', ['remnant_id', 'title', 'price_tg', 'description', 'target_buyer', 'top3_buyers'])
        cards = rows(os.path.join(OUT, 'sale_cards.csv'))
        names = {r['name'].strip() for r in rows(buyers_path)} if os.path.exists(buyers_path) else set()
        if len(cards) != 5:
            err.append('sale_cards.csv: строк %d, нужно 5' % len(cards))
        for c in cards:
            rid = c['remnant_id']
            if rid not in stock:
                err.append('sale_cards.csv: остатка %s нет на складе' % rid); continue
            if rid in used:
                err.append('sale_cards.csv: %s уже занят в solution.csv' % rid)
            s = stock[rid]
            new = int(s['длина_мм']) * int(s['ширина_мм']) / 1e6 * float(mats[s['material_id']]['цена_нового_стекла_тг_за_м2'])
            share = float(c['price_tg']) / new if new else 0
            if not 0.30 <= share <= 0.70:
                err.append('sale_cards.csv: %s цена %.0f %% от нового, нужно 30–70 %%' % (rid, share * 100))
            top = [x.strip() for x in c['top3_buyers'].split(';') if x.strip()]
            if len(top) != 3 or (names and any(t not in names for t in top)):
                err.append('sale_cards.csv: %s — в top3_buyers не три названия из buyers_top50.csv' % rid)
    if exists['answers.csv']:
        cols('answers.csv', ['id', 'answer'])
        ans = rows(os.path.join(OUT, 'answers.csv'))
        qids = [r['id'] for r in rows(inp['questions'])]
        if [r['id'] for r in ans] != qids:
            err.append('answers.csv: id не совпадают с вопросами (%d ответов, %d вопросов)' % (len(ans), len(qids)))
        empty = [r['id'] for r in ans if not r['answer'].strip()]
        if empty:
            err.append('answers.csv: пустые ответы %s' % ', '.join(empty))
    if exists['picks.csv']:
        cols('picks.csv', ['app_id'])
        picks = [r['app_id'] for r in rows(os.path.join(OUT, 'picks.csv'))]
        apps = {r['app_id'] for r in rows(inp['applications'])}
        if len(picks) != 25 or len(set(picks)) != 25:
            err.append('picks.csv: нужно ровно 25 разных заявок, сейчас %d (%d разных)' % (len(picks), len(set(picks))))
        if set(picks) - apps:
            err.append('picks.csv: заявок нет в закрытом наборе: %s' % ', '.join(sorted(set(picks) - apps)[:5]))
    if exists['verdicts.csv']:
        cols('verdicts.csv', ['id', 'verdict', 'correct'])
        ver = rows(os.path.join(OUT, 'verdicts.csv'))
        dids = [r['id'] for r in rows(inp['dialogs'])]
        if [r['id'] for r in ver] != dids:
            err.append('verdicts.csv: id не совпадают с диалогами (%d из %d)' % (len(ver), len(dids)))
        for r in ver:
            if r['verdict'] not in ('OK', 'ERROR'):
                err.append('verdicts.csv: %s — вердикт «%s»' % (r['id'], r['verdict']))
            elif r['verdict'] == 'ERROR':
                try:
                    float(r['correct'].replace(',', '.'))
                except ValueError:
                    err.append('verdicts.csv: %s — у ERROR нет верной цены числом' % r['id'])
    return err


def run_validate(inp, materials_path):
    r = subprocess.run([sys.executable, os.path.join(D1, 'validate.py'), inp['stock'], inp['orders'],
                        os.path.join(OUT, 'solution.csv'), materials_path], capture_output=True, text=True, timeout=120)
    text = (r.stdout + r.stderr).strip()
    return r.returncode, text


# ---------------------------------------------------------------- 4. папка для Диска

CODE_DIRS = ('engine', 'web', 'tools', 'docs', os.path.join('data', 'PACK_for_teams'))
CODE_FILES = ('run.py', 'requirements.txt', 'README.md', 'buyers_top50.csv', os.path.join('blender', 'build_hall.py'),
              os.path.join('blender', 'build_rooms.py'))
SKIP = shutil.ignore_patterns('__pycache__', '*.pyc', '.DS_Store', '*_KEY.csv')


def build_submit(with_closed):
    if os.path.exists(SUBMIT):
        shutil.rmtree(SUBMIT)
    os.makedirs(SUBMIT)
    missing = []
    for name in ('README.md', 'economics.pdf', 'examples.pdf', 'buyers_top50.csv'):
        p = os.path.join(ROOT, name)
        if os.path.exists(p):
            shutil.copy2(p, SUBMIT)
        else:
            missing.append(name)
    code = os.path.join(SUBMIT, 'code')
    for d in CODE_DIRS:
        shutil.copytree(os.path.join(ROOT, d), os.path.join(code, d), ignore=SKIP)
    for f in CODE_FILES:
        dst = os.path.join(code, f)
        os.makedirs(os.path.dirname(dst), exist_ok=True)
        shutil.copy2(os.path.join(ROOT, f), dst)
    if with_closed:
        os.makedirs(os.path.join(SUBMIT, 'closed_run'))
        for f in FILES:
            shutil.copy2(os.path.join(OUT, f), os.path.join(SUBMIT, 'closed_run', f))
    size = sum(os.path.getsize(os.path.join(dp, f)) for dp, _, fs in os.walk(SUBMIT) for f in fs)
    say('папка сдачи: %s (%.1f МБ)%s' % (os.path.relpath(SUBMIT, ROOT), size / 1e6,
                                         ('; НЕТ: ' + ', '.join(missing)) if missing else ''))
    if 'НАЗВАНИЕ КОМАНДЫ' in open(os.path.join(ROOT, 'README.md'), encoding='utf-8').read():
        say('ВНИМАНИЕ: в README.md не вписано название команды')
    return missing


# ---------------------------------------------------------------- main

def main():
    ap = argparse.ArgumentParser(description='Закрытый прогон и папка для Google Диска')
    ap.add_argument('src', nargs='?', help='папка или zip с пятью файлами организаторов')
    ap.add_argument('--folder-only', action='store_true', help='только папка сдачи, без прогона')
    ap.add_argument('--time', type=float, default=170.0, help='предел на раскрой, секунд')
    a = ap.parse_args()

    if a.folder_only:
        build_submit(with_closed=False)
        return 0
    if not a.src:
        ap.error('укажите папку или zip с файлами организаторов')

    say('1. Ищу пять файлов в', a.src)
    inp, extra, problems = find_inputs(os.path.expanduser(a.src))
    if problems:
        for p in problems:
            say('  СТОП:', p)
        return 2
    materials = extra.get('materials', os.path.join(D1, 'materials.csv'))
    kb = extra.get('kb', os.path.join(D2, 'ksm_knowledge_base.json'))

    say('2. Прогон (раскрой до %.0f с)' % a.time)
    if os.path.exists(OUT):
        shutil.move(OUT, OUT + time.strftime('_prev_%H%M%S'))
    cmd = [sys.executable, os.path.join(ROOT, 'engine', 'run_all.py'), '--stock', inp['stock'], '--orders', inp['orders'],
           '--materials', materials, '--kb', kb, '--questions', inp['questions'], '--applications', inp['applications'],
           '--dialogs', inp['dialogs'], '--out', OUT, '--time', str(a.time)]
    code = subprocess.call(cmd)
    say('   run_all.py закончил с кодом', code)

    say('3. Проверка формата')
    errors = check_outputs(inp, materials, os.path.join(ROOT, 'buyers_top50.csv'))
    rc, text = run_validate(inp, materials)
    for line in text.splitlines()[:6]:
        say('   validate.py:', line)
    if rc != 0:
        errors.append('validate.py упал')
    for e in errors:
        say('  ОШИБКА:', e)
    if not errors:
        say('   все пять файлов по формату')

    say('4. Папка для Диска')
    build_submit(with_closed=not any(e.startswith('нет файла') for e in errors))

    say('')
    say('ГОТОВО за %.0f с. Дальше руками, до 11:00:' % (time.time() - T0))
    say('  перетащить пять файлов из submit/closed_run в папку closed_run на Google Диске;')
    say('  проверить, что на Диске их ровно пять и у папки доступ «все, у кого есть ссылка».')
    return 1 if errors else 0


if __name__ == '__main__':
    sys.exit(main())
