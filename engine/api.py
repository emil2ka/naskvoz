#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Ответы на запросы /api/… из docs/API.md. Общий слой для run.py и export_static.py.

Каждый метод Workspace возвращает готовый словарь для JSON. Рабочие данные
лежат в work/: при первом запуске туда копируются открытые данные из
data/PACK_for_teams, загрузки с экранов заменяют эти копии.

Раскрой считается долго, поэтому запросы чтения его не ждут. Он хранится:
    work/cutting.json      последний посчитанный раскрой (его отдаёт /api/cutting);
    work/solution.csv      он же в формате жюри;
    work/cache/            лучший раскрой для каждого набора входных файлов, чтобы
                           после «вернуть открытые данные» не считать заново.
Если cutting.json нет, ответ собирается без пересчёта из готового solution.csv
(рабочего, closed_run_open_test/ для открытого набора, closed_run/ для его входа),
если он проходит те же правила, что validate.py. Только когда нет ничего, раскрой
считается с пределом 25 с. Если склад поменяли после расчёта, приходит stale: true.

Только стандартная библиотека Python 3.
"""
import csv
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import assistant
import crm
import cutting
import dialogs
import run_all
import sale_cards
from kb import KnowledgeBase, norm

ROOT = os.path.normpath(os.path.join(HERE, '..'))
PACK = os.path.join(ROOT, 'data', 'PACK_for_teams')
WORK = os.path.join(ROOT, 'work')
CLOSED = os.path.join(ROOT, 'closed_run')
BUYERS = os.path.join(ROOT, 'buyers_top50.csv')
VALIDATE = os.path.join(PACK, '1_ostatki', 'validate.py')
TRAIN = os.path.join(PACK, '2_assistant_crm', 'applications_open.csv')

AUTO_SECONDS = 25        # раскрой «сам по себе» (нет ни сохранённого, ни готового solution.csv)
MAX_MM = 6000

# вид файла: (путь в пакете организаторов, имя рабочей копии, обязательные колонки)
FILES = {
    'stock': ('1_ostatki/stock_open.csv', 'stock.csv',
              ['remnant_id', 'material_id', 'длина_мм', 'ширина_мм', 'возраст_дней', 'дефект', 'место']),
    'orders': ('1_ostatki/orders_open.csv', 'orders.csv',
               ['order_id', 'part_id', 'material_id', 'длина_мм', 'ширина_мм', 'премиум', 'тип_изделия']),
    'materials': ('1_ostatki/materials.csv', 'materials.csv',
                  ['material_id', 'название', 'толщина_мм', 'цена_нового_стекла_тг_за_м2', 'закалённое']),
    'kb': ('2_assistant_crm/ksm_knowledge_base.json', 'kb.json', None),
    'questions': ('2_assistant_crm/questions_open.csv', 'questions.csv', ['id', 'question']),
    'applications': ('2_assistant_crm/applications_open.csv', 'applications.csv',
                     ['app_id', 'client_id', 'manager', 'прошлых_заявок', 'дней_с_последнего_контакта',
                      'жалоба', 'тип_клиента', 'скидка']),
    'dialogs': ('2_assistant_crm/dialogs_open.csv', 'dialogs.csv', ['id', 'client', 'manager']),
}
UPLOADS = ('stock', 'orders', 'questions', 'applications', 'dialogs')
TITLES = {'stock': 'склад остатков', 'orders': 'заказы', 'materials': 'материалы', 'questions': 'вопросы клиентов',
          'applications': 'заявки', 'dialogs': 'диалоги', 'kb': 'база знаний'}
KEY_COLUMN = {'stock': 'remnant_id', 'orders': 'part_id', 'questions': 'id', 'applications': 'app_id', 'dialogs': 'id',
              'materials': 'material_id'}
SIZE_COLUMNS = {'stock': ['длина_мм', 'ширина_мм'], 'orders': ['длина_мм', 'ширина_мм']}

# изделия витрины: размеры (мин, макс, по умолчанию) и фурнитура по умолчанию; цены фурнитуры берутся из базы знаний
PRODUCTS = [
    ('mirror', 'Зеркало', ['mirror-4'], [300, 1700, 500], [250, 1600, 400],
     [('Подвес для скрытого крепления зеркала', 1, 'подвес'), ('Силикон для зеркал ZUNXIN 997', 1, 'силикон')]),
    ('shelf', 'Полка', ['clear-6', 'clear-8', 'grey-8', 'bronze-8'], [300, 1300, 700], [150, 450, 250],
     [('Полкодержатель 19 × 15 × 16 мм', 4, 'полкодержатели')]),
    ('top', 'Столешница', ['clear-8', 'grey-8', 'bronze-8'], [500, 1800, 1100], [400, 1100, 700], []),
    ('insert', 'Вставка', ['clear-4', 'clear-6', 'bronze-8', 'grey-8'], [250, 1200, 600], [200, 800, 400],
     [('Навес для стекла (петля), чашка 26 мм, внутренний', 2, 'петли')]),
    ('wall', 'Перегородка', ['clear-8', 'clear-6', 'grey-8', 'bronze-8'], [500, 1850, 1200], [500, 1250, 1000], []),
    ('backsplash', 'Фартук', ['temp-4', 'temp-6'], [500, 2500, 1200], [300, 650, 600], []),
    ('shower', 'Шторка', ['temp-6', 'temp-4'], [600, 1000, 800], [1000, 1500, 1400], []),
    ('door', 'Дверца', ['temp-4', 'temp-6'], [250, 600, 400], [300, 900, 700],
     [('Навес для стекла (петля), чашка 26 мм, внутренний', 2, 'петли')]),
]
# Фурнитура на выбор: (название в базе, штук, коротко, группа, включена сразу). В одной группе — что-то одно.
FITTINGS = {
    'mirror': [('Подвес для скрытого крепления зеркала', 1, 'подвес', None, True),
               ('Силикон для зеркал ZUNXIN 997', 1, 'силикон', None, True),
               ('Увеличивающее зеркало (лупа)', 1, 'лупа', None, False),
               ('Сенсорный переключатель одинарный YZKJ-TCW', 1, 'сенсор', None, False),
               ('Bluetooth-динамик + переключатель одинарный YZKJ-Y2-24BLE', 1, 'колонка', None, False)],
    'shelf': [('Полкодержатель 19 × 15 × 16 мм', 4, 'держатели 19 мм', 'hold', True),
              ('Полкодержатель 13 × 15 × 14 мм', 4, 'держатели 13 мм', 'hold', False),
              ('Полкодержатель 10 × 14 × 12 мм', 4, 'держатели 10 мм', 'hold', False)],
    'insert': [('Навес для стекла (петля), чашка 26 мм, внутренний', 2, 'петли', 'hinge', True),
               ('Навес для алюминиевых фасадов 20 × 20, 3D, чёрный', 2, 'петли чёрные', 'hinge', False),
               ('Навес для алюминиевых фасадов 20 × 20, 3D, золотой', 2, 'петли золотые', 'hinge', False),
               ('Уголок для сборки рамочного фасада, большой', 4, 'уголки рамки', None, False)],
    'door': [('Навес для стекла (петля), чашка 26 мм, внутренний', 2, 'петли внутр.', 'hinge', True),
             ('Навес для стекла (петля), чашка 26 мм, внешний', 2, 'петли внешн.', 'hinge', False)],
}
EDGE_RE = re.compile(r'(\d+)\s*мм\s*—\s*(\d[\d\s\xa0]*)\s*₸\s*за\s*метр')

# как группа товара из заявок называется в тексте напоминания
GROUP_WORDS = {'зеркала': ('зеркала', 'зеркала'), 'стекло': ('стекло', 'стекла'), 'калёное': ('калёное стекло', 'калёного стекла'),
               'рифлёное': ('рифлёное стекло', 'рифлёного стекла'), 'фурнитура': ('фурнитуру', 'фурнитуры')}


class ApiError(Exception):
    """Ошибка, понятная менеджеру: уходит на экран как {"ok": false, "error": …} с кодом 400."""

    def __init__(self, message, extra=None):
        Exception.__init__(self, message)
        self.extra = extra or {}


# ------------------------------------------------------------------ мелочи

def _num(v, default=None):
    try:
        return float(str(v).replace(',', '.').replace(' ', '').replace('\xa0', ''))
    except (TypeError, ValueError):
        return default


def _int(v, default=0):
    x = _num(v)
    return int(round(x)) if x is not None else default


def _clean(v):
    if isinstance(v, list):
        v = ','.join(x or '' for x in v)
    return (v or '').strip()


def _low1(s):
    return s[:1].lower() + s[1:]


def _plural(n, one, few, many):
    n = abs(int(n))
    if n % 10 == 1 and n % 100 != 11:
        return one
    if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
        return few
    return many


def _pct(x):
    return ('%.0f' % (100 * x)) + ' %'


def _money(v):
    return format(int(round(v)), ',').replace(',', ' ') + ' ₸'


def _clean_number(v):
    if v in (None, ''):
        return None
    x = _num(v)
    if x is None:
        return None
    return int(x) if float(x).is_integer() else x


_RE_PLACE = re.compile(r'стеллаж\s+([^,\s]+)\s*,?\s*ячейка\s+(\d+)', re.I)


def rack_cell(place):
    m = _RE_PLACE.search(place or '')
    return (m.group(1), int(m.group(2))) if m else ('', None)


def read_rows(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        reader = csv.DictReader(f)
        head = [(h or '').strip() for h in (reader.fieldnames or [])]
        rows = [{(k or '').strip(): _clean(v) for k, v in r.items()} for r in reader]
    return head, [r for r in rows if any(r.values())]


def parse_csv_text(kind, text):
    """Проверка загруженного CSV: заголовки, хотя бы одна строка, размеры — целые
    миллиметры, номера не повторяются. Возвращает (текст для записи, строки)."""
    title = TITLES.get(kind, kind)
    if not isinstance(text, str) or not text.strip():
        raise ApiError('Файл «%s» пустой: пришлите текст CSV.' % title)
    text = text.lstrip('﻿').replace('\r\n', '\n').replace('\r', '\n')
    if not text.endswith('\n'):
        text += '\n'
    reader = csv.DictReader(io.StringIO(text))
    head = [(h or '').strip().lstrip('﻿') for h in (reader.fieldnames or [])]
    need = FILES[kind][2]
    miss = [c for c in need if c not in head]
    if miss:
        raise ApiError('В файле «%s» нет колонок: %s. Первая строка должна быть такой: %s.' % (
            title, ', '.join(miss), ','.join(need)))
    rows = [{(k or '').strip(): _clean(v) for k, v in r.items()} for r in reader]
    rows = [r for r in rows if any(r.values())]
    if not rows:
        raise ApiError('В файле «%s» есть заголовок, но нет ни одной строки.' % title)
    seen = set()
    key = KEY_COLUMN.get(kind)
    for i, r in enumerate(rows, 2):
        for c in SIZE_COLUMNS.get(kind, []):
            v = _num(r.get(c))
            if v is None or v <= 0 or v != int(v) or v > MAX_MM:
                raise ApiError('Файл «%s», строка %d: в колонке %s нужно целое число миллиметров от 1 до %d, а стоит «%s».' % (
                    title, i, c, MAX_MM, r.get(c, '')))
        if key:
            k = r.get(key, '')
            if not k:
                raise ApiError('Файл «%s», строка %d: пустая колонка %s.' % (title, i, key))
            if k in seen:
                raise ApiError('Файл «%s», строка %d: номер %s повторяется.' % (title, i, k))
            seen.add(k)
    return text, rows


def _write_text(path, text):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(text)
    os.replace(tmp, path)


def _write_json(path, data):
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _read_json(path):
    try:
        with open(path, encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def material_group(material_id, info):
    """Группа товара в заявках для этого материала (по ней ищем, кому напомнить)."""
    name = norm(info.get('name') or material_id)
    if 'зеркал' in name or 'mirror' in material_id:
        return 'зеркала'
    if info.get('tempered'):
        return 'калёное'
    return 'стекло'


# --------------------------------------------------- разбор запроса менеджера

_RE_THICK = re.compile(r'(\d+)\s*мм')
_FEATURES = [('mirror', r'зеркал'), ('temp', r'кален|закал'), ('grey', r'сер(?!ебр)'), ('bronze', r'бронз')]


def parse_request(text, materials):
    """«серое 8 мм, 500×500» -> материал, длинная и короткая сторона в мм.
    Материал выбирается из materials.csv: совпадение признаков (зеркало, калёное,
    серое, бронза) и толщины; без толщины берётся самое тонкое подходящее."""
    t = norm(text)
    size = None
    for m in assistant._RE_PAIR.finditer(t):
        size = m
        break
    if size is None:
        raise ApiError('Не понял размер. Напишите, например: серое 8 мм, 500×500.')
    a, b = assistant._to_mm(assistant._f(size.group(1)), size.group(2), assistant._f(size.group(3)), size.group(4))
    w, h = int(round(max(a, b))), int(round(min(a, b)))
    if h <= 0 or w > MAX_MM:
        raise ApiError('Размер %d×%d мм вне разумных пределов: стороны от 1 до %d мм.' % (w, h, MAX_MM))
    rest = t[:size.start()] + ' ' + t[size.end():]
    th = _RE_THICK.search(rest)
    thick = int(th.group(1)) if th else None
    want = {f for f, rx in _FEATURES if re.search(rx, rest)}
    best = None
    for mid, info in materials.items():
        name = norm(info.get('name', ''))
        has = {f for f, rx in _FEATURES if re.search(rx, name)}
        if info.get('tempered'):
            has.add('temp')
        score = -10 * len(want ^ has)
        if thick is not None:
            score += 5 if info.get('thickness') == thick else -3
        key = (-score, info.get('thickness', 0), info.get('price_m2', 0), mid)
        if best is None or key < best[0]:
            best = (key, mid)
    if best is None:
        raise ApiError('В materials.csv нет ни одного материала.')
    mid = best[1]
    info = materials[mid]
    note = None
    if thick is not None and info.get('thickness') != thick:
        note = 'Такой толщины (%d мм) в материалах нет, взял %s.' % (thick, _low1(info['name']))
    elif best[0][0] > 0:
        note = 'Точного совпадения по материалу нет, взял %s.' % _low1(info['name'])
    return mid, w, h, note


# ------------------------------------------------------------- раскрой для экрана

def cutting_view(stock, orders, materials, rows, report, errors):
    """Раскрой в форме из docs/API.md. Координаты берутся прямо из строк solution.csv:
    x, y — левый верхний угол детали, w, h — её размеры с учётом поворота."""
    S = {b['id']: b for b in stock}
    P = {p['id']: p for p in orders}
    rem, new_parts = {}, []
    for r in rows:
        p = P.get(r['part_id'])
        if p is None:
            continue
        if r['remnant_id'] == cutting.NEW:
            new_parts.append({'id': p['id'], 'order': p['order'], 'material': p['material'], 'L': p['L'], 'W': p['W'],
                              'type': p['kind'], 'premium': int(p['premium'])})
            continue
        b = S[r['remnant_id']]
        info = materials.get(b['material'], {})
        if b['id'] not in rem:
            rack, cell = rack_cell(b['place'])
            rem[b['id']] = {'id': b['id'], 'material': b['material'], 'name': info.get('name', b['material']),
                            'L': b['L'], 'W': b['W'], 'age': b['age'], 'defect': int(b['defect']),
                            'rack': rack, 'cell': cell, 'place': b['place'], 'parts': []}
        rot = _int(r['rot'])
        if info.get('tempered'):
            direct = abs(p['L'] - b['L']) <= cutting.TOL and abs(p['W'] - b['W']) <= cutting.TOL
            w, h = (p['L'], p['W']) if direct else (p['W'], p['L'])
        else:
            w, h = (p['W'], p['L']) if rot else (p['L'], p['W'])
        rem[b['id']]['parts'].append({'id': p['id'], 'order': p['order'], 'x': _int(r['x_mm']), 'y': _int(r['y_mm']),
                                      'w': w, 'h': h, 'rot': rot, 'type': p['kind'], 'premium': int(p['premium'])})
    remnants = []
    for rid in sorted(rem):
        x = rem[rid]
        x['parts'].sort(key=lambda q: (q['y'], q['x']))
        x['used_share'] = sum(q['w'] * q['h'] for q in x['parts']) / float(x['L'] * x['W'])
        remnants.append(x)
    by_mat = []
    for m in sorted(report['materials']):
        v = report['materials'][m]
        if not v['parts']:
            continue
        by_mat.append({'material': m, 'name': materials.get(m, {}).get('name', m), 'parts': v['parts'],
                       'remnants': v['remnants'], 'part_area_m2': v['part_area'] / 1e6, 'covered_m2': v['covered'] / 1e6,
                       'bound_cut_m2': v['bound_cut'] / 1e6 if report.get('bound_ready') else None,
                       'bound_m2': v['bound_any'] / 1e6 if report.get('bound_ready') else None})
    sec = report.get('seconds')
    return {
        'coverage': report['share'], 'money': int(round(report['money'])),
        'parts_total': report['parts'], 'parts_from_stock': report['from_remnants'], 'errors': errors,
        'bound': report.get('bound_share'), 'bound_cut': report.get('bound_cut_share'),
        'seconds': round(sec, 1) if sec is not None else None, 'computed_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'source': 'расчёт', 'remnants_used': len(remnants), 'remnants_total': len(stock),
        'remnants': remnants, 'new_parts': new_parts, 'by_material': by_mat,
    }


def report_from_rows(stock, orders, materials, rows):
    """Сводка раскроя (как у cutting.solve) по готовым строкам solution.csv, без потолка."""
    mats = {}

    def rec(m):
        return mats.setdefault(m, {'parts': 0, 'remnants': 0, 'part_area': 0, 'covered': 0,
                                   'bound_cut': 0, 'bound_any': 0})
    for b in stock:
        rec(b['material'])['remnants'] += 1
    for p in orders:
        v = rec(p['material'])
        v['parts'] += 1
        v['part_area'] += p['L'] * p['W']
    P = {p['id']: p for p in orders}
    money, n = 0.0, 0
    for r in rows:
        if r['remnant_id'] == cutting.NEW:
            continue
        p = P[r['part_id']]
        rec(p['material'])['covered'] += p['L'] * p['W']
        money += p['L'] * p['W'] / 1e6 * materials.get(p['material'], {}).get('price_m2', 0)
        n += 1
    total = sum(v['part_area'] for v in mats.values())
    covered = sum(v['covered'] for v in mats.values())
    return {'materials': mats, 'parts': len(orders), 'from_remnants': n, 'total_area': total, 'covered': covered,
            'share': covered / total if total else 0.0, 'money': money, 'seconds': None,
            'bound_ready': False, 'bound_share': None, 'bound_cut_share': None}


def data_hash(stock, orders, materials):
    data = [stock, orders, sorted(materials.items())]
    return hashlib.sha1(json.dumps(data, ensure_ascii=False, sort_keys=True).encode('utf-8')).hexdigest()


def files_hash(stock_p, orders_p, materials_p):
    return data_hash(cutting.load_stock(cutting.read_csv(stock_p)), cutting.load_orders(cutting.read_csv(orders_p)),
                     cutting.load_materials(cutting.read_csv(materials_p)))


def run_validate(stock_p, orders_p, sol_p, mat_p):
    """Скрипт организаторов validate.py. Возвращает (ошибок, доля, вывод) или (None, None, текст)."""
    if not os.path.exists(VALIDATE):
        return None, None, 'validate.py не найден'
    try:
        env = dict(os.environ, PYTHONIOENCODING='utf-8')
        r = subprocess.run([sys.executable, VALIDATE, stock_p, orders_p, sol_p, mat_p],
                           capture_output=True, text=True, timeout=120, env=env)
    except Exception as e:
        return None, None, 'validate.py не запустился: %s' % e
    m = re.search(r'RESULT coverage=([\d.]+) invalid=(\d+)', r.stdout)
    if not m:
        return None, None, (r.stdout + r.stderr).strip()[-500:]
    return int(m.group(2)), float(m.group(1)), r.stdout.strip()


# ------------------------------------------------------------------ рабочая папка

class Workspace:
    def __init__(self, work=WORK, log=None):
        self.work = work
        self.cache_dir = os.path.join(work, 'cache')
        self.lock = threading.RLock()       # файлы work/
        self.heavy = threading.Lock()       # раскрой и закрытый прогон: по одному за раз
        self.log = log or (lambda *a: None)
        self.busy = None
        self._memo = {}
        self.init()

    # ---------- файлы

    def path(self, kind):
        return os.path.join(self.work, FILES[kind][1])

    def init(self, force=False):
        """Копирует открытые данные в work/ (все — если force, иначе только недостающие)."""
        with self.lock:
            os.makedirs(self.cache_dir, exist_ok=True)
            copied = []
            for kind, (src, name, _) in FILES.items():
                dst = os.path.join(self.work, name)
                if force or not os.path.exists(dst):
                    shutil.copyfile(os.path.join(PACK, src), dst)
                    copied.append(name)
            if copied:
                self._memo.clear()
            return copied

    def _memo_get(self, key, kinds, build):
        sig = []
        for k in kinds:
            st = os.stat(self.path(k))
            sig.append((st.st_mtime_ns, st.st_size))
        sig = tuple(sig)
        hit = self._memo.get(key)
        if hit and hit[0] == sig:
            return hit[1]
        val = build()
        self._memo[key] = (sig, val)
        return val

    def stock(self):
        with self.lock:
            return self._memo_get('stock', ['stock'], lambda: cutting.load_stock(cutting.read_csv(self.path('stock'))))

    def orders(self):
        with self.lock:
            return self._memo_get('orders', ['orders'], lambda: cutting.load_orders(cutting.read_csv(self.path('orders'))))

    def materials(self):
        with self.lock:
            return self._memo_get('materials', ['materials'],
                                  lambda: cutting.load_materials(cutting.read_csv(self.path('materials'))))

    def kb(self):
        with self.lock:
            return self._memo_get('kb', ['kb'], lambda: KnowledgeBase.load(self.path('kb')))

    def applications(self):
        with self.lock:
            return self._memo_get('applications', ['applications'], lambda: crm.read_csv(self.path('applications')))

    def dialog_rows(self):
        with self.lock:
            return self._memo_get('dialogs', ['dialogs'], lambda: read_rows(self.path('dialogs'))[1])

    def model(self):
        """Веса модели возврата. Учимся на рабочих заявках, если в них есть ответ
        «вернулся_за_60_дней» (хотя бы 100 строк и оба исхода), иначе — на открытом наборе."""
        def build():
            rows = self.applications()
            ys = {r.get(crm.LABEL, '') for r in rows}
            if len(rows) >= 100 and ys <= {'0', '1'} and len(ys) == 2:
                return crm.fit(rows), 'рабочие заявки (%d)' % len(rows)
            train = crm.read_csv(TRAIN)
            return crm.fit(train), 'открытые заявки организаторов (%d)' % len(train)
        with self.lock:
            return self._memo_get('model', ['applications'], build)

    def input_hash(self):
        """Отпечаток входа раскроя по содержимому (не по байтам файла: BOM и переводы
        строк не важны), чтобы тот же склад с теми же заказами не считать дважды."""
        with self.lock:
            return data_hash(self.stock(), self.orders(), self.materials())

    # ---------- раскрой

    def _last_path(self):
        return os.path.join(self.work, 'cutting.json')

    def _cache_path(self, h):
        return os.path.join(self.cache_dir, 'cutting-%s.json' % h[:20])

    def _install(self, d):
        _write_json(self._last_path(), d)
        cutting.write_solution(os.path.join(self.work, 'solution.csv'), d['rows'])

    def _sync_cutting(self):
        """После замены склада или заказов: берём раскрой из кэша для новых файлов,
        а если его нет — старый убираем (следующий /api/cutting посчитает заново)."""
        with self.lock:
            d = _read_json(self._cache_path(self.input_hash()))
            if d and 'view' in d:
                self._install(d)
            else:
                for p in (self._last_path(), os.path.join(self.work, 'solution.csv')):
                    if os.path.exists(p):
                        os.remove(p)

    def _last(self):
        """Сохранённый раскрой без пересчёта: work/cutting.json, потом кэш для этих
        данных, потом готовый solution.csv, который проходит проверку правил."""
        with self.lock:
            d = _read_json(self._last_path())
            if d and 'view' in d:
                return d
            h = self.input_hash()
            d = _read_json(self._cache_path(h))
            if d and 'view' in d:
                self._install(d)
                return d
            best = None
            rank = lambda d: (d['view']['coverage'], d['view']['bound'] is not None)
            for sol, rep in self._solution_candidates(h):
                got = self._from_solution(sol, rep, h)
                if got and (best is None or rank(got) > rank(best)):
                    best = got
            if best:
                self._install(best)
                self._to_cache(best)
                self.log('раскрой взят из готового %s: %.2f %%, ошибок %s' % (
                    best['view']['source'], 100 * best['view']['coverage'], best['view']['errors']))
            return best

    def _solution_candidates(self, h):
        """Готовые решения, которые относятся к текущим данным: рабочий solution.csv;
        прогон на открытых данных, если в work/ открытый набор; closed_run/, если в
        work/ те же файлы, что в closed_run/input/."""
        out = [(os.path.join(self.work, 'solution.csv'), None)]
        sets = [(os.path.join(ROOT, 'closed_run_open_test'),
                 [os.path.join(PACK, FILES[k][0]) for k in ('stock', 'orders', 'materials')]),
                (CLOSED, [os.path.join(CLOSED, 'input', k + '.csv') for k in ('stock', 'orders', 'materials')])]
        for folder, inputs in sets:
            sol = os.path.join(folder, 'solution.csv')
            if not os.path.exists(sol) or not all(os.path.exists(p) for p in inputs):
                continue
            try:
                same = files_hash(*inputs) == h
            except Exception:
                same = False
            if same:
                out.append((sol, os.path.join(folder, 'details', 'cutting_report.json')))
        return out

    def _from_solution(self, path, report_path, h):
        """Раскрой из готового solution.csv. Берём только если в нём ровно все детали
        текущих заказов и каждое размещение проходит правила (как validate.py)."""
        if not os.path.exists(path):
            return None
        stock, orders, materials = self.stock(), self.orders(), self.materials()
        try:
            raw = cutting.read_csv(path)
        except Exception:
            return None
        ids = {p['id'] for p in orders}
        seen, placed = set(), {}
        for r in raw:
            pid = r.get('part_id', '')
            if pid not in ids or pid in seen:
                return None
            seen.add(pid)
            rid = r.get('remnant_id', '')
            if not rid or rid.upper() == cutting.NEW:
                continue
            try:
                placed[pid] = (rid, int(r['x_mm']), int(r['y_mm']), int(r.get('rot') or 0))
            except (KeyError, ValueError):
                return None
        if seen != ids or len(cutting.verify(stock, orders, materials, placed)) != len(placed):
            return None
        errors, _, out = run_validate(self.path('stock'), self.path('orders'), path, self.path('materials'))
        if errors:
            return None
        rows = cutting.build_rows(stock, orders, materials, placed)
        report = report_from_rows(stock, orders, materials, rows)
        old = _read_json(report_path) if report_path else None
        if old and old.get('covered') == report['covered'] and old.get('from_remnants') == report['from_remnants']:
            report['seconds'] = old.get('seconds')
            if old.get('bound_ready'):
                report.update({k: old.get(k) for k in ('bound_ready', 'bound_share', 'bound_cut_share')})
                for m, v in report['materials'].items():
                    o = old.get('materials', {}).get(m, {})
                    v['bound_cut'], v['bound_any'] = o.get('bound_cut', 0), o.get('bound_any', 0)
        view = cutting_view(stock, orders, materials, rows, report, errors or 0)
        view['source'] = os.path.relpath(path, ROOT)
        return {'hash': h, 'limit_seconds': None, 'validate': out, 'view': view, 'rows': rows}

    def _to_cache(self, d):
        old = _read_json(self._cache_path(d['hash']))
        if not (old and 'view' in old and old['view']['errors'] == 0 and old['view']['coverage'] >= d['view']['coverage']):
            _write_json(self._cache_path(d['hash']), d)

    def has_cutting(self):
        return self._last() is not None

    def start_background(self):
        """Посчитать раскрой в фоне, если его нет и сейчас ничего не считается."""
        if self.heavy.locked():
            return False

        def work():
            try:
                self.cutting()
            except Exception as e:
                self.log('раскрой в фоне не получился: %s' % e)
        threading.Thread(target=work, daemon=True).start()
        return True

    def _with_stale(self, d):
        view = dict(d['view'])
        view.setdefault('source', 'расчёт')
        view['stale'] = d.get('hash') != self.input_hash()
        return view

    def cutting(self, compute=True):
        """Последний сохранённый раскрой; если его нет совсем — считаем (до AUTO_SECONDS)."""
        d = self._last()
        if d is None and compute:
            with self.heavy:
                d = self._last()
                if d is None:
                    d = self._compute_cutting(AUTO_SECONDS)
        return self._with_stale(d) if d else None

    def run_cutting(self, seconds=None):
        s = _num(seconds, 60.0)
        s = max(5.0, min(600.0, s))
        with self.heavy:
            d = self._compute_cutting(s)
        return self._with_stale(d)

    def used_remnants(self, compute=True):
        view = self.cutting(compute)
        return None if view is None else {r['id'] for r in view['remnants']}

    def _compute_cutting(self, seconds):
        snap = os.path.join(self.cache_dir, 'run')
        os.makedirs(snap, exist_ok=True)
        with self.lock:
            stock, orders, materials = self.stock(), self.orders(), self.materials()
            h = self.input_hash()
            paths = {}
            for k in ('stock', 'orders', 'materials'):
                paths[k] = os.path.join(snap, k + '.csv')
                shutil.copyfile(self.path(k), paths[k])
        self.busy = 'раскрой'
        self.log('раскрой: считаю на %d остатках и %d деталях, предел %.0f с' % (len(stock), len(orders), seconds))
        try:
            rows, report = cutting.solve(stock, orders, materials, time_limit=seconds, log=self.log, want_bound=True)
        finally:
            self.busy = None
        paths['solution'] = os.path.join(snap, 'solution.csv')
        cutting.write_solution(paths['solution'], rows)
        good = cutting.verify(stock, orders, materials, {
            r['part_id']: (r['remnant_id'], _int(r['x_mm']), _int(r['y_mm']), _int(r['rot']))
            for r in rows if r['remnant_id'] != cutting.NEW})
        errors = sum(1 for r in rows if r['remnant_id'] != cutting.NEW and r['part_id'] not in good)
        official, _, out = run_validate(paths['stock'], paths['orders'], paths['solution'], paths['materials'])
        if official is not None:
            errors = official
        view = cutting_view(stock, orders, materials, rows, report, errors)
        d = {'hash': h, 'limit_seconds': seconds, 'validate': out, 'view': view, 'rows': rows}
        with self.lock:
            self._install(d)
            self._to_cache(d)
        self.log('раскрой готов: %.2f %%, ошибок %s, %.0f с' % (100 * view['coverage'], errors, view['seconds']))
        return d

    # ---------- чтение

    def materials_view(self):
        return {mid: {'name': m['name'], 'price': m['price_m2'], 'thick': m['thickness'], 'temp': m['tempered']}
                for mid, m in self.materials().items()}

    @staticmethod
    def remnant_view(b):
        rack, cell = rack_cell(b['place'])
        return {'id': b['id'], 'material': b['material'], 'L': b['L'], 'W': b['W'], 'age': b['age'],
                'defect': int(b['defect']), 'rack': rack, 'cell': cell, 'place': b['place']}

    def stock_view(self):
        stock, mats = self.stock(), self.materials()
        total = sum(b['L'] * b['W'] / 1e6 * mats.get(b['material'], {}).get('price_m2', 0) for b in stock)
        return {'materials': self.materials_view(), 'stock': [self.remnant_view(b) for b in stock],
                'total_value': int(round(total))}

    def _reason(self, r, p):
        past = _int(r.get('прошлых_заявок'))
        days = _int(r.get('дней_с_последнего_контакта'))
        if past >= 2:
            who = 'Постоянный клиент: уже %d %s' % (past, _plural(past, 'заявка', 'заявки', 'заявок'))
        elif past == 1:
            who = 'Уже обращался к нам раньше'
        else:
            who = 'Первая заявка'
        bits = [who, 'жалоб не было' if r.get('жалоба') != '1' else 'несмотря на жалобу']
        bits.append(('последний контакт всего %d дн. назад' if days <= 30 else 'последний контакт %d дн. назад') % days)
        if r.get('скидка') == '1':
            bits.append('получал скидку')
        return '%s — вернётся с вероятностью около %s.' % (', '.join(bits), _pct(p))

    def _message(self, r, free_groups):
        group = r.get('группа_товара', '')
        acc, gen = GROUP_WORDS.get(group, ('стекло', 'стекла'))
        text = 'Здравствуйте! Это KSM КазСтеклоМонтаж. Вы уже брали у нас %s.' % acc
        if group == 'калёное' and group in free_groups:
            text += (' Сейчас на складе есть готовые детали из калёного стекла: если нужна полка или вставка, '
                     'напишите размер — менеджер проверит, есть ли подходящая.')
        elif group in free_groups:
            text += (' Сейчас на складе есть куски %s: небольшие изделия можно сделать из них, без нового листа. '
                     'Напишите размер — менеджер посчитает.' % gen)
        else:
            text += ' Если снова понадобится, напишите — менеджер подберёт и посчитает.'
        return text

    def _free_groups(self):
        used = self.used_remnants(compute=False) or set()
        mats = self.materials()
        return {material_group(b['material'], mats.get(b['material'], {})) for b in self.stock() if b['id'] not in used}

    def clients(self):
        rows = self.applications()
        w, source = self.model()
        free_groups = self._free_groups()
        picks = []
        for r in crm.pick(w, rows):
            p = crm.probability(w, r)
            picks.append({'app_id': r.get('app_id', ''), 'client_id': r.get('client_id', ''),
                          'type': r.get('тип_клиента', ''), 'group': r.get('группа_товара', ''),
                          'past': _int(r.get('прошлых_заявок')), 'days': _int(r.get('дней_с_последнего_контакта')),
                          'complaint': _int(r.get('жалоба')), 'manager': r.get('manager', ''),
                          'sum': _int(r.get('сумма_тг')), 'score': p,
                          'reason': self._reason(r, p), 'message': self._message(r, free_groups)})
        labels = [r.get(crm.LABEL, '') for r in rows]
        base = (sum(1 for x in labels if x == '1') / float(len(rows))) if rows and set(labels) <= {'0', '1'} else None
        return {'picks': picks, 'base_rate': base, 'n': len(rows), 'trained_on': source,
                'weights': dict(zip(crm.FEATURES, w))}

    def remind(self, group, top=3):
        """Кому из прошлых клиентов напомнить: заявки этой группы товара, по одной
        (последней) на клиента, самые вероятные к возврату по модели."""
        rows = self.applications()
        w, _ = self.model()
        latest = {}
        for r in rows:
            if r.get('группа_товара') != group:
                continue
            cid = r.get('client_id', '')
            day = _num(r.get('день_года'), 0)
            if cid not in latest or day >= latest[cid][0]:
                latest[cid] = (day, r)
        ranked = sorted((r for _, r in latest.values()), key=lambda r: (-crm.probability(w, r), r.get('client_id', '')))
        return [{'client_id': r.get('client_id', ''), 'type': r.get('тип_клиента', ''),
                 'past': _int(r.get('прошлых_заявок')), 'days': _int(r.get('дней_с_последнего_контакта')),
                 'complaint': _int(r.get('жалоба')), 'score': crm.probability(w, r), 'app_id': r.get('app_id', '')}
                for r in ranked[:top]]

    @staticmethod
    def _manager_stats(rs):
        def mean(col, sel=None):
            vals = [_num(r.get(col)) for r in rs if (sel is None or sel(r)) and r.get(col, '') != '']
            vals = [v for v in vals if v is not None]
            return sum(vals) / len(vals) if vals else None
        sold = lambda r: r.get('продано') == '1'
        return {'n': len(rs), 'reply_min': mean('ответ_через_мин'), 'conversion': mean('продано'),
                'returned': mean(crm.LABEL), 'avg_check': mean('сумма_тг', sold), 'avg_check_all': mean('сумма_тг'),
                'complaints': mean('жалоба'), 'discounts': mean('скидка'),
                'repeat': (sum(1 for r in rs if _num(r.get('прошлых_заявок'), 0) > 0) / float(len(rs))) if rs else None}

    @staticmethod
    def _insight(ms, total):
        have = [m for m in ms if m['returned'] is not None]
        key, word, avg = ('returned', 'вернувшихся клиентов', total['returned'])
        if not have:
            have = [m for m in ms if m['conversion'] is not None]
            key, word, avg = ('conversion', 'продаж', total['conversion'])
        timed = [m for m in ms if m['reply_min'] is not None]
        if not have or not timed:
            return 'В файле заявок не хватает колонок, чтобы сравнить менеджеров.'
        worst = min(have, key=lambda m: m[key])
        slow = max(timed, key=lambda m: m['reply_min'])
        fast = min(timed, key=lambda m: m['reply_min'])
        if worst is slow:
            return ('%s отвечает дольше всех — в среднем %.0f мин, у %s %.0f мин, — и у него меньше всего %s: '
                    '%s при %s по отделу. Начинать стоит со скорости ответа %s.' % (
                        slow['id'], slow['reply_min'], fast['id'], fast['reply_min'], word,
                        _pct(worst[key]), _pct(avg), slow['id']))
        return ('Меньше всего %s у %s: %s при %s по отделу; дольше всех отвечает %s — в среднем %.0f мин.' % (
            word, worst['id'], _pct(worst[key]), _pct(avg), slow['id'], slow['reply_min']))

    def check_dialogs(self):
        kb = self.kb()
        out = []
        for r in self.dialog_rows():
            res = dialogs.check(r.get('client', ''), r.get('manager', ''), kb)
            out.append({'id': r.get('id', ''), 'client': r.get('client', ''), 'manager': r.get('manager', ''),
                        'verdict': res['verdict'], 'said': _clean_number(res['said']),
                        'correct': _clean_number(res['correct']), 'item': res['product'] or None, 'why': res['why']})
        return out

    def managers(self):
        rows = self.applications()
        by = {}
        for r in rows:
            by.setdefault(r.get('manager', ''), []).append(r)
        ms = []
        for mid in sorted(by):
            rec = {'id': mid}
            rec.update(self._manager_stats(by[mid]))
            ms.append(rec)
        total = self._manager_stats(rows)
        return {'managers': ms, 'total': total, 'insight': self._insight(ms, total), 'dialogs': self.check_dialogs()}

    def buyers(self):
        if not os.path.exists(BUYERS):
            return []
        _, rows = read_rows(BUYERS)
        return [{'name': r.get('name', ''), 'city': r.get('city', ''), 'category': r.get('category', ''),
                 'url': r.get('url', ''), 'why': r.get('why', ''), 'score': _clean_number(r.get('score'))}
                for r in rows if r.get('name')]

    def _used_now(self):
        """Остатки из последнего сохранённого раскроя, без ожидания расчёта. Если раскроя
        нет совсем, запускаем его в фоне, а пока считаем свободными все остатки."""
        used = self.used_remnants(compute=False)
        if used is None:
            self.start_background()
            return set(), False
        return used, True

    def sale(self):
        used, ready = self._used_now()
        cards = sale_cards.build_cards(self.stock(), self.materials(), used, sale_cards.load_buyers(BUYERS))
        out = []
        for c in cards:
            out.append({'remnant_id': c['remnant_id'], 'title': c['title'], 'price_tg': c['price_tg'],
                        'description': c['description'], 'target_buyer': c['target_buyer'], 'top3_buyers': c['top3_buyers'],
                        'new': int(round(c['new_cost'])), 'pct': c['share']})
        return {'cards': out, 'buyers': self.buyers(), 'buyers_ready': os.path.exists(BUYERS), 'cutting_ready': ready}

    def products_view(self):
        kb, mats = self.kb(), self.materials()
        by_name = {p.name: p for p in kb.products}
        out = {}
        for key, title, ms, w, h, hw in PRODUCTS:
            items = []
            for name, qty, short in hw:
                p = by_name.get(name)
                if p is not None and p.price_retail is not None:
                    items.append({'name': name, 'price': p.price_retail, 'qty': qty, 'short': short})
            fit = []
            for name, qty, short, group, on in FITTINGS.get(key, []):
                p = by_name.get(name)
                if p is not None and p.price_retail is not None:          # нет цены в базе — не предлагаем
                    fit.append({'id': p.id, 'name': name, 'price': p.price_retail, 'qty': qty, 'short': short,
                                'group': group, 'on': on})
            out[key] = {'title': title, 'mats': [m for m in ms if m in mats], 'w': list(w), 'h': list(h), 'hardware': items,
                        'fittings': fit}
        return out

    def edge_view(self):
        """Обработка кромки из правила базы знаний: цена за метр по толщине; остальное — менеджер."""
        kb = self.kb()
        for rid, text in kb.rules.items():
            if 'кромк' in text.lower():
                per = {int(t): int(re.sub(r'\D', '', v)) for t, v in EDGE_RE.findall(text)}
                if per:
                    return {'per_m': per, 'rule': rid, 'text': text}
        return {'per_m': {}, 'rule': None, 'text': ''}

    def vitrina(self):
        used, ready = self._used_now()
        mats = self.materials()
        free = []
        for b in sorted(self.stock(), key=lambda x: x['id']):
            info = mats.get(b['material'])
            if b['id'] in used or not info or not info.get('price_m2'):
                continue
            pr = sale_cards.price_remnant(b, info)
            rack, cell = rack_cell(b['place'])
            free.append({'id': b['id'], 'mat': b['material'], 'L': b['L'], 'W': b['W'], 'age': b['age'],
                         'defect': int(b['defect']), 'rack': rack, 'cell': cell, 'new': int(round(pr['new_cost'])),
                         'price': pr['price'], 'pct': int(round(100 * pr['share']))})
        return {'materials': self.materials_view(), 'free': free, 'products': self.products_view(), 'edge': self.edge_view(),
                'cutting_ready': ready}

    # ---------- действия

    def ask(self, question):
        if not isinstance(question, str) or not question.strip():
            raise ApiError('Пустой вопрос: напишите, что спрашивает клиент.')
        kb = self.kb()
        a = assistant.answer(question, kb)
        # откуда каждое число ответа: строки прайса найденных товаров и правило базы
        fields = (('price_m2', 'за м²'), ('price_sheet', 'целый лист'), ('price_retail', 'в розницу'), ('price_bulk', 'от 100 шт.'))
        sources = [{'id': p.id, 'name': p.name,
                    'prices': [{'label': label, 'value': getattr(p, k)} for k, label in fields if getattr(p, k) is not None]}
                   for p in (kb.by_id[i] for i in a['product_ids'] if i in kb.by_id)]
        rule = {'id': a['rule'], 'text': kb.rules.get(a['rule'], '')} if a.get('rule') else None
        return {'answer': a['text'], 'type': a['type'], 'numbers': a['numbers'], 'sources': sources, 'rule': rule,
                'base': kb.data.get('источник', '')}

    def _reply(self, mid, info, w, h):
        kb = self.kb()
        q = 'Нужно %s размером %d×%d мм. Сколько это стоит по цене за м²?'
        a = assistant.answer(q % (_low1(info['name']), w, h), kb)
        if len(a['product_ids']) > 1:        # зеркало 4 мм: два листа — берём тот, чья цена в materials.csv
            same = [kb.by_id[i] for i in a['product_ids'] if kb.by_id[i].price_m2 == info['price_m2']]
            if len(same) == 1:
                a = assistant.answer(q % (_low1(same[0].name), w, h), kb)
        return 'Здравствуйте! ' + a['text']

    def find(self, text):
        if not isinstance(text, str) or not text.strip():
            raise ApiError('Пустой запрос. Напишите, например: серое 8 мм, 500×500.')
        mats = self.materials()
        mid, w, h, note = parse_request(text, mats)
        info = mats[mid]
        view = self.cutting(compute=False)
        used = None if view is None else {r['id']: r for r in view['remnants']}
        stock = self.stock()

        def pick(cands):
            best = cutting.best_remnant(cands, mats, mid, w, h)
            if not best:
                return None
            v = self.remnant_view(next(x for x in stock if x['id'] == best['remnant_id']))
            v.update({'x': best['x_mm'], 'y': best['y_mm'], 'rot': best['rot']})
            return v
        # остатки из последнего раскроя уже обещаны текущим заказам: предлагаем только свободные
        remnant = pick([b for b in stock if used is None or b['id'] not in used])
        reserved = None
        if remnant is None and used:
            reserved = pick([b for b in stock if b['id'] in used])
            if reserved:
                reserved['orders'] = sorted({p['order'] for p in used[reserved['id']]['parts']})
        price = int(round(w * h / 1e6 * info['price_m2']))
        res = {'ok': True, 'request': {'material': mid, 'name': info['name'], 'w': w, 'h': h},
               'remnant': remnant, 'price': price, 'saving': price if remnant else 0,
               'reply': self._reply(mid, info, w, h), 'remind': self.remind(material_group(mid, info)),
               'reserved': reserved, 'reserved_checked': used is not None}
        if note:
            res['note'] = note
        return res

    def stock_add(self, body):
        mats = self.materials()
        mid = str(body.get('material', '')).strip()
        if mid not in mats:
            raise ApiError('Нет такого материала: «%s». Есть: %s.' % (mid, ', '.join(sorted(mats))))
        L, W = _num(body.get('L')), _num(body.get('W'))
        if L is None or W is None or L <= 0 or W <= 0 or L != int(L) or W != int(W) or max(L, W) > MAX_MM:
            raise ApiError('Размеры остатка — целые миллиметры от 1 до %d.' % MAX_MM)
        L, W = int(max(L, W)), int(min(L, W))
        defect = 1 if str(body.get('defect', 0)).strip().lower() in ('1', 'true', 'да') else 0
        age = max(0, _int(body.get('age'), 0))
        with self.lock:
            head, rows = read_rows(self.path('stock'))
            stock = self.stock()
            taken = {rack_cell(b['place']) for b in stock}
            place = str(body.get('place') or '').strip()
            if not place and body.get('rack') and body.get('cell'):
                place = 'Стеллаж %s, ячейка %d' % (str(body['rack']).strip(), _int(body['cell']))
            if place:
                rc = rack_cell(place)
                if rc[0] and rc in taken:
                    raise ApiError('%s уже занята. Уберите оттуда остаток или выберите другую ячейку.' % place)
            else:
                rack, cell = self._free_cell(stock)
                place = 'Стеллаж %s, ячейка %d' % (rack, cell)
            nums = [_int(b['id'][1:], 0) for b in stock if b['id'][:1].upper() == 'R']
            rid = 'R%03d' % (max(nums + [0]) + 1)
            row = {c: '' for c in head}
            row.update({'remnant_id': rid, 'material_id': mid, 'длина_мм': str(L), 'ширина_мм': str(W),
                        'возраст_дней': str(age), 'дефект': str(defect), 'место': place})
            rows.append(row)
            self._write_rows('stock', head, rows)
            b = next(x for x in self.stock() if x['id'] == rid)
        return {'ok': True, 'remnant': self.remnant_view(b)}

    @staticmethod
    def _free_cell(stock):
        taken, cap = set(), {}
        for b in stock:
            rack, cell = rack_cell(b['place'])
            if rack and cell:
                taken.add((rack, cell))
                cap[rack] = max(cap.get(rack, 0), cell)
        size = max(cap.values()) if cap else 40
        for rack in sorted(cap):
            for cell in range(1, size + 1):
                if (rack, cell) not in taken:
                    return rack, cell
        last = max(cap) if cap else '@'
        return (chr(ord(last[-1]) + 1) if len(last) == 1 and last.isalpha() else 'Новый'), 1

    def stock_remove(self, body):
        rid = str(body.get('id', '')).strip()
        with self.lock:
            head, rows = read_rows(self.path('stock'))
            keep = [r for r in rows if r.get('remnant_id') != rid]
            if len(keep) == len(rows):
                raise ApiError('Остатка %s на складе нет.' % (rid or '(без номера)'))
            self._write_rows('stock', head, keep)
        return {'ok': True}

    def _write_rows(self, kind, head, rows):
        buf = io.StringIO()
        w = csv.DictWriter(buf, fieldnames=head, lineterminator='\n', extrasaction='ignore')
        w.writeheader()
        w.writerows(rows)
        _write_text(self.path(kind), buf.getvalue())
        self._memo.clear()

    def upload(self, body):
        kind = str(body.get('kind', '')).strip()
        if kind not in UPLOADS:
            raise ApiError('Неизвестный вид файла «%s». Можно: %s.' % (kind, ', '.join(UPLOADS)))
        text, rows = parse_csv_text(kind, body.get('csv'))
        with self.lock:
            _write_text(self.path(kind), text)
            self._memo.clear()
            if kind in ('stock', 'orders'):
                self._sync_cutting()
        res = {'ok': True, 'kind': kind, 'rows': len(rows)}
        if kind in ('stock', 'orders'):
            res['cutting_ready'] = self.has_cutting()
            if not res['cutting_ready']:
                self.start_background()
        return res

    def reset(self):
        with self.lock:
            copied = self.init(force=True)
            self._sync_cutting()
        ready = self.has_cutting()
        if not ready:
            self.start_background()
        return {'ok': True, 'files': copied, 'cutting_ready': ready}

    def closed_run(self, body, out=CLOSED):
        """Закрытый прогон: пять CSV -> пять файлов для жюри в closed_run/."""
        texts = {}
        for kind in UPLOADS:
            if not body.get(kind):
                raise ApiError('Для закрытого прогона нужен файл «%s» (поле %s).' % (TITLES[kind], kind))
            texts[kind] = parse_csv_text(kind, body[kind])[0]
        if body.get('materials'):
            texts['materials'] = parse_csv_text('materials', body['materials'])[0]
        kb_text = None
        if body.get('kb'):
            try:
                json.loads(body['kb'])
            except ValueError:
                raise ApiError('База знаний должна быть файлом JSON.')
            kb_text = body['kb']
        names = ('solution.csv', 'sale_cards.csv', 'answers.csv', 'picks.csv', 'verdicts.csv')
        with self.heavy:
            self.busy = 'закрытый прогон'
            try:
                inp = os.path.join(out, 'input')
                os.makedirs(inp, exist_ok=True)
                for n in names:
                    if os.path.exists(os.path.join(out, n)):
                        os.remove(os.path.join(out, n))
                paths = {}
                for kind, text in texts.items():
                    paths[kind] = os.path.join(inp, kind + '.csv')
                    _write_text(paths[kind], text)
                if 'materials' not in paths:
                    paths['materials'] = os.path.join(inp, 'materials.csv')
                    shutil.copyfile(self.path('materials'), paths['materials'])
                paths['kb'] = os.path.join(inp, 'kb.json')
                if kb_text is not None:
                    _write_text(paths['kb'], kb_text)
                else:
                    shutil.copyfile(self.path('kb'), paths['kb'])
                t0 = time.time()
                run_all.main(['--stock', paths['stock'], '--orders', paths['orders'], '--materials', paths['materials'],
                              '--kb', paths['kb'], '--questions', paths['questions'],
                              '--applications', paths['applications'], '--dialogs', paths['dialogs'],
                              '--train', TRAIN, '--buyers', BUYERS, '--out', out, '--no-check'])
                seconds = time.time() - t0
            finally:
                self.busy = None
        files, missing = {}, []
        for n in names:
            p = os.path.join(out, n)
            if os.path.exists(p):
                with open(p, encoding='utf-8') as f:
                    files[n] = f.read()
            else:
                missing.append(n)
        count = lambda n: max(0, files[n].count('\n') - 1) if n in files else 0
        errors, coverage, _ = (None, None, '')
        if 'solution.csv' in files:
            errors, coverage, _ = run_validate(paths['stock'], paths['orders'], os.path.join(out, 'solution.csv'),
                                               paths['materials'])
        det = _read_json(os.path.join(out, 'details', 'summary.json')) or {}
        cut = det.get('cutting', {})
        summary = {'coverage': coverage if coverage is not None else cut.get('share'),
                   'errors': errors, 'answers': count('answers.csv'), 'picks': count('picks.csv'),
                   'verdicts': count('verdicts.csv'), 'sale_cards': count('sale_cards.csv'),
                   'money': int(round(cut['money'])) if cut.get('money') is not None else None,
                   'bound': cut.get('bound_share'), 'seconds': round(seconds, 1)}
        res = {'ok': not missing, 'dir': os.path.relpath(out, ROOT), 'files': files, 'summary': summary}
        if missing:
            raise ApiError('Не записаны: %s. Подробности в окне сервера.' % ', '.join(missing), res)
        return res

    def health(self):
        return {'ok': True, 'busy': self.busy, 'cutting_ready': self.has_cutting()}
