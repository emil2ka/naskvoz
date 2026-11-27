#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Раскрой: какие детали заказов вырезать из остатков, а какие из нового листа.

Запуск отдельно:
    python3 engine/cutting.py --stock stock.csv --orders orders.csv --materials materials.csv --out solution.csv

Правила (раздел 3 кейса): материал совпадает точно; отступ 5 мм от края остатка;
зазор 3 мм между деталями; деталь можно повернуть на 90°; калёное стекло не режем
(размеры совпадают ±2 мм, одна деталь в остаток); премиум-деталь нельзя класть
в остаток с дефектом. Цель: закрыть остатками как можно большую долю ПЛОЩАДИ деталей.

Как считаем. Материалы независимы. Внутри материала каждому остатку подбирается
набор деталей, который в него укладывается сквозными резами (от края до края, как
режут стекло на столе). Проверка укладки точная: для набора деталей строится
список наименьших габаритов, в которые его можно сложить такими резами. Наборы
подбираются поиском: берём несколько остатков, освобождаем их и заново набиваем
лучшими наборами из свободных деталей; улучшение оставляем. Поиск запускается
несколько раз с разных стартов (в параллельных процессах), берётся лучший.
Число шагов задано заранее, поэтому результат повторяется от запуска к запуску.

Верхняя граница (потолок). Каждой детали назначается «цена спроса»: чем больше
остатков на неё претендует, тем цена выше. Потом каждый остаток отдельно берёт
самый выгодный для себя набор с учётом этих цен. Сумма таких наборов плюс сумма
цен — число, больше которого закрыть нельзя ни при каком распределении деталей
(двойственная оценка Лагранжа). Цены подбираются так, чтобы оценка была как
можно ниже. Считаем две границы: для сквозных резов и для любых раскладок.

Только стандартная библиотека Python 3.
"""
import argparse
import csv
import math
import os
import random
import sys
import time
from collections import defaultdict
from itertools import combinations

TRIM = 5   # мм, отступ от края остатка
GAP = 3    # мм, ширина реза между деталями
TOL = 2    # мм, допуск для калёного стекла
NEW = 'NEW'

MAX_PARTS_IN_REMNANT = 9      # больше деталей в один остаток поиск не пробует
STEPS_PER_PART = 2500         # шагов поиска на одну деталь материала, не больше
SEARCH_WORK = 15000000        # и не больше такого объёма перебора на один запуск
SEARCH_RUNS = 30              # сколько запусков поиска всего (делятся между материалами)
SEARCH_DEPTH = 2500           # сколько вариантов набора перебирать для одного остатка за шаг
BOUND_ITERS = 300             # шагов подбора «цен спроса» для верхней границы


# ----------------------------------------------------------------- чтение данных

def read_csv(path):
    with open(path, encoding='utf-8-sig', newline='') as f:
        return [{(k or '').strip(): (v or '').strip() for k, v in row.items()} for row in csv.DictReader(f)]


def _int(v, default=0):
    try:
        return int(float(str(v).replace(',', '.').replace(' ', '')))
    except Exception:
        return default


def load_stock(rows):
    out = []
    for r in rows:
        out.append({
            'id': r.get('remnant_id', ''),
            'material': r.get('material_id', ''),
            'L': _int(r.get('длина_мм')),
            'W': _int(r.get('ширина_мм')),
            'age': _int(r.get('возраст_дней')),
            'defect': r.get('дефект', '0') == '1',
            'place': r.get('место', ''),
        })
    return out


def load_orders(rows):
    out = []
    for r in rows:
        out.append({
            'id': r.get('part_id', ''),
            'order': r.get('order_id', ''),
            'material': r.get('material_id', ''),
            'L': _int(r.get('длина_мм')),
            'W': _int(r.get('ширина_мм')),
            'premium': r.get('премиум', '0') == '1',
            'kind': r.get('тип_изделия', ''),
        })
    return out


def load_materials(rows):
    out = {}
    for r in rows:
        out[r.get('material_id', '')] = {
            'id': r.get('material_id', ''),
            'name': r.get('название', ''),
            'thickness': _int(r.get('толщина_мм')),
            'price_m2': _int(r.get('цена_нового_стекла_тг_за_м2')),
            'tempered': r.get('закалённое', '0') == '1',
        }
    return out


# ------------------------------------------------- точная гильотинная укладка

class Guillotine:
    """Отвечает на вопрос: помещается ли набор прямоугольников в остаток, если
    резать только сквозными резами. Размеры деталей передаются уже с припуском
    на рез (+3 мм), размер остатка уже без отступов (длина − 7, ширина − 7): тогда
    «не пересекаются» и «зазор 3 мм, отступ 5 мм» — одно и то же.

    Для каждого набора хранится граница: наименьшие пары (ширина, высота), в
    которые набор можно сложить. Набор из одной детали — это сама деталь в двух
    положениях; больший набор — два меньших, приставленных сбоку или снизу.
    """

    def __init__(self, dims, lim_w, lim_h):
        self.dims = dims      # номер размера -> (длина, ширина) с припуском
        self.lw = lim_w       # самый длинный остаток материала
        self.lh = lim_h       # самый широкий остаток материала
        self.memo = {}

    def frontier(self, key):
        f = self.memo.get(key)
        if f is not None:
            return f
        n = len(key)
        lw, lh = self.lw, self.lh
        if n == 1:
            w, h = self.dims[key[0]]
            pts = []
            if h <= lw and w <= lh:
                pts.append((h, w))
            if w != h and w <= lw and h <= lh:
                pts.append((w, h))
            pts.sort()
            if len(pts) == 2 and pts[1][1] >= pts[0][1]:
                pts.pop()
        else:
            cand = {}
            seen = set()
            dead = False
            first = key[0]
            for mask in range(1, 1 << (n - 1)):
                a = [first]
                b = []
                for i in range(1, n):
                    if (mask >> (i - 1)) & 1:
                        b.append(key[i])
                    else:
                        a.append(key[i])
                a = tuple(a)
                if a in seen:
                    continue
                seen.add(a)
                fa = self.frontier(a)
                if not fa:
                    dead = True
                    break
                fb = self.frontier(tuple(b))
                if not fb:
                    dead = True
                    break
                for wa, ha in fa:
                    for wb, hb in fb:
                        w = wa + wb
                        if w <= lw:
                            h = ha if ha > hb else hb
                            o = cand.get(w)
                            if o is None or o > h:
                                cand[w] = h
                        h = ha + hb
                        if h <= lh:
                            w = wa if wa > wb else wb
                            o = cand.get(w)
                            if o is None or o > h:
                                cand[w] = h
            pts = []
            if not dead:
                besth = 1 << 60
                for w in sorted(cand):
                    h = cand[w]
                    if h < besth:
                        pts.append((w, h))
                        besth = h
        self.memo[key] = pts
        return pts

    def fits(self, key, W, H):
        for w, h in self.frontier(key):
            if w > W:
                return False
            if h <= H:
                return True
        return False

    def layout(self, key, W, H):
        """Раскладка набора в остатке W×H: список (номер размера, x, y, w, h).
        Детали прижаты к левому верхнему углу так, чтобы рядом остался
        как можно больший целый кусок."""
        best = None
        for w, h in self.frontier(key):
            if w <= W and h <= H:
                free = max((W - w) * H, W * (H - h))
                if best is None or free > best[0]:
                    best = (free, w, h)
        if best is None:
            return None
        out = []
        self._place(key, best[1], best[2], 0, 0, out)
        return out

    def _place(self, key, W, H, x0, y0, out):
        n = len(key)
        if n == 1:
            w, h = self.dims[key[0]]
            if w <= W and h <= H:
                out.append((key[0], x0, y0, w, h))
            elif h <= W and w <= H:
                out.append((key[0], x0, y0, h, w))
            else:
                raise RuntimeError('раскладка не сошлась')
            return
        first = key[0]
        for mask in range(1, 1 << (n - 1)):
            a = [first]
            b = []
            for i in range(1, n):
                if (mask >> (i - 1)) & 1:
                    b.append(key[i])
                else:
                    a.append(key[i])
            a = tuple(a)
            b = tuple(b)
            fa = self.frontier(a)
            fb = self.frontier(b)
            for wa, ha in fa:
                if wa > W or ha > H:
                    continue
                for wb, hb in fb:
                    if wa + wb <= W and hb <= H:
                        self._place(a, wa, ha, x0, y0, out)
                        self._place(b, wb, hb, x0 + wa, y0, out)
                        return
                    if ha + hb <= H and wb <= W:
                        self._place(a, wa, ha, x0, y0, out)
                        self._place(b, wb, hb, x0, y0 + ha, out)
                        return
        raise RuntimeError('раскладка не сошлась')


# ------------------------------------------------------ один материал (не калёный)

class MaterialTask:
    """Остатки и детали одного материала. Одинаковые по размеру детали
    объединены в «виды», чтобы не перебирать одно и то же."""

    def __init__(self, material, bins, parts):
        self.material = material
        self.bins = bins
        self.parts = parts
        # вид детали: (большая сторона, меньшая сторона, премиум)
        gid_of = {}
        tid_of = {}
        self.g_dims = []          # номер размера -> (a+GAP, b+GAP)
        self.t_gid = []           # вид -> номер размера
        self.t_prem = []
        self.t_area = []          # настоящая площадь, мм²
        self.t_infl = []          # площадь с припуском на рез
        self.t_parts = []         # вид -> список деталей
        for p in parts:
            a, b = max(p['L'], p['W']), min(p['L'], p['W'])
            g = gid_of.get((a, b))
            if g is None:
                g = gid_of[(a, b)] = len(self.g_dims)
                self.g_dims.append((a + GAP, b + GAP))
            t = tid_of.get((g, p['premium']))
            if t is None:
                t = tid_of[(g, p['premium'])] = len(self.t_gid)
                self.t_gid.append(g)
                self.t_prem.append(p['premium'])
                self.t_area.append(a * b)
                self.t_infl.append((a + GAP) * (b + GAP))
                self.t_parts.append([])
            self.t_parts[t].append(p)
        self.t_count = [len(x) for x in self.t_parts]
        nt = len(self.t_gid)
        # остатки: полезное поле с учётом отступа и реза
        self.bw = [b['L'] - 2 * TRIM + GAP for b in bins]
        self.bh = [b['W'] - 2 * TRIM + GAP for b in bins]
        self.bcap = [w * h for w, h in zip(self.bw, self.bh)]
        lim_w = max(self.bw) if bins else 0
        lim_h = max(self.bh) if bins else 0
        self.pk = Guillotine(self.g_dims, lim_w, lim_h)
        # какие виды вообще подходят остатку (по одной детали)
        self.cands = []
        for j, b in enumerate(bins):
            W, H = self.bw[j], self.bh[j]
            lst = []
            for t in range(nt):
                if b['defect'] and self.t_prem[t]:
                    continue
                w, h = self.g_dims[self.t_gid[t]]
                if (w <= W and h <= H) or (h <= W and w <= H):
                    lst.append(t)
            # крупные вперёд; при равной площади сначала премиум (обычные пригодятся остаткам с дефектом)
            lst.sort(key=lambda t: (-self.t_area[t], not self.t_prem[t], t))
            self.cands.append(lst)
        self.usable = [j for j in range(len(bins)) if self.cands[j]]
        self.nodes = 0

    # лучший набор свободных деталей для остатка j
    def best_subset(self, j, avail, limit, skip=None):
        lst = [t for t in self.cands[j] if avail[t] > 0 and t != skip]
        if not lst:
            return 0, (), True
        n = len(lst)
        W, H, cap = self.bw[j], self.bh[j], self.bcap[j]
        area, infl, gid = self.t_area, self.t_infl, self.t_gid
        suffix = [0] * (n + 1)
        minin = [1 << 60] * (n + 1)
        for i in range(n - 1, -1, -1):
            t = lst[i]
            suffix[i] = suffix[i + 1] + area[t] * avail[t]
            minin[i] = infl[t] if infl[t] < minin[i + 1] else minin[i + 1]
        fits = self.pk.fits
        maxn = MAX_PARTS_IN_REMNANT
        best = [0, ()]
        nodes = [0]
        chosen = []

        def rec(i, gkey, used, cur):
            if cur > best[0]:
                best[0] = cur
                best[1] = tuple(chosen)
            if i >= n or len(chosen) >= maxn:
                return
            left = cap - used
            if left < minin[i]:
                return
            rest = suffix[i]
            if cur + (left if left < rest else rest) <= best[0]:
                return
            nodes[0] += 1
            if nodes[0] > limit:
                return
            t = lst[i]
            g = gid[t]
            a_in = infl[t]
            keys = [gkey]
            k = gkey
            u = used
            c = 0
            cmax = min(avail[t], maxn - len(chosen))
            while c < cmax and u + a_in <= cap:
                k2 = tuple(sorted(k + (g,)))
                if not fits(k2, W, H):
                    break
                keys.append(k2)
                k = k2
                u += a_in
                c += 1
            for cc in range(c, -1, -1):
                if cc:
                    chosen.extend([t] * cc)
                rec(i + 1, keys[cc], used + cc * a_in, cur + cc * area[t])
                if cc:
                    del chosen[-cc:]
                if nodes[0] > limit:
                    return

        rec(0, (), 0, 0)
        self.nodes += nodes[0]
        return best[0], best[1], nodes[0] <= limit

    def greedy(self, order=None, limit=4000):
        avail = self.t_count[:]
        pat = [()] * len(self.bins)
        total = 0
        if order is None:
            order = sorted(self.usable, key=lambda j: self.bcap[j])
        for j in order:
            a, s, _ = self.best_subset(j, avail, limit)
            pat[j] = s
            for t in s:
                avail[t] -= 1
            total += a
        return total, pat, avail

    def optimize(self, steps, seed, deadline, limit=SEARCH_DEPTH, work=None):
        """Поиск: освобождаем 1–4 остатка и заново набиваем лучшими наборами.
        Останавливается по числу шагов или по объёму перебора (work), смотря что
        наступит раньше. Оба счётчика не зависят от скорости компьютера, поэтому
        результат повторяется; deadline — только страховка по времени."""
        rng = random.Random(seed)
        total, pat, avail = self.greedy()
        best_total, best_pat = total, pat[:]
        usable = self.usable
        if len(usable) < 2 or not steps:
            return best_total, best_pat, 0
        if work is None:
            work = SEARCH_WORK
        area = self.t_area
        ks = [1, 2, 2, 2, 3, 3, 3, 4]
        temp0 = 0.02 * (sum(self.bcap[j] for j in usable) / len(usable))
        nodes0 = self.nodes
        it = 0
        while it < steps:
            spent = self.nodes - nodes0 + 60 * it
            if spent >= work:
                break
            if (it & 63) == 0 and time.time() > deadline:
                break
            frac = max(it / float(steps), spent / float(work))
            it += 1
            temp = temp0 * (1.0 - frac)
            k = min(rng.choice(ks), len(usable))
            js = rng.sample(usable, k)
            old = [pat[j] for j in js]
            old_a = 0
            pool = []
            for s in old:
                for t in s:
                    avail[t] += 1
                    old_a += area[t]
                    pool.append(t)
            # иногда запрещаем первому остатку одну из его прежних деталей: иначе
            # поиск снова и снова собирает тот же набор
            skip = None
            if pool and rng.random() < 0.3:
                skip = rng.choice(pool)
            new = []
            new_a = 0
            for idx, j in enumerate(js):
                a, s, _ = self.best_subset(j, avail, limit, skip if idx == 0 else None)
                new.append(s)
                new_a += a
                for t in s:
                    avail[t] -= 1
            d = new_a - old_a
            if d >= 0 or (temp > 0 and rng.random() < math.exp(d / temp)):
                for j, s in zip(js, new):
                    pat[j] = s
                total += d
                if total > best_total:
                    best_total, best_pat = total, pat[:]
            else:
                for s in new:
                    for t in s:
                        avail[t] += 1
                for s in old:
                    for t in s:
                        avail[t] -= 1
        return best_total, best_pat, it

    def polish(self, pat, limit=200000):
        """Напоследок: каждый остаток по очереди пересобираем полным перебором."""
        avail = self.t_count[:]
        for s in pat:
            for t in s:
                avail[t] -= 1
        changed = True
        rounds = 0
        while changed and rounds < 5:
            changed = False
            rounds += 1
            for j in self.usable:
                old = pat[j]
                old_a = sum(self.t_area[t] for t in old)
                for t in old:
                    avail[t] += 1
                a, s, _ = self.best_subset(j, avail, limit)
                if a > old_a:
                    pat[j] = s
                    changed = True
                else:
                    s = old
                for t in s:
                    avail[t] -= 1
        return pat

    def placements(self, pat):
        """Набор видов по остаткам -> конкретные детали с координатами."""
        pools = [list(x) for x in self.t_parts]
        out = {}
        for j, s in enumerate(pat):
            if not s:
                continue
            b = self.bins[j]
            key = tuple(sorted(self.t_gid[t] for t in s))
            lay = self.pk.layout(key, self.bw[j], self.bh[j])
            if lay is None:
                continue
            by_g = defaultdict(list)
            for g, x, y, w, h in lay:
                by_g[g].append((x, y, w, h))
            for t in s:
                p = pools[t].pop()
                x, y, w, h = by_g[self.t_gid[t]].pop()
                rot = 0 if (w - GAP == p['L'] and h - GAP == p['W']) else 1
                out[p['id']] = (b['id'], x + TRIM, y + TRIM, rot)
        return out

    # ---- верхняя граница для материала
    def price(self, j, prof, limit, any_layout=False, avail=None):
        """Самый выгодный набор для остатка j, если деталь вида t приносит prof[t]
        (площадь минус «цена спроса»). Возвращает (выгода, набор, перебор_полный,
        грубая_оценка). Грубая оценка — сколько дала бы «жидкая» укладка по площади;
        она верна всегда и подставляется, если перебор не уложился в лимит.

        any_layout=True: наборы из 4 и более деталей принимаются, даже если
        сквозными резами они не укладываются, лишь бы хватало площади и любые три
        детали набора помещались вместе. Так оценка верна для ЛЮБОЙ раскладки
        (три детали всегда можно разрезать сквозными резами, четыре — не всегда)."""
        W, H, cap = self.bw[j], self.bh[j], self.bcap[j]
        infl, gid = self.t_infl, self.t_gid
        cnt = self.t_count if avail is None else avail      # сколько деталей каждого вида свободно
        lst = [t for t in self.cands[j] if prof[t] > 1e-9 and cnt[t] > 0]
        if not lst:
            return 0.0, (), True, 0.0
        lst.sort(key=lambda t: -prof[t] / infl[t])
        n = len(lst)
        dens = [prof[t] / infl[t] for t in lst]
        suffix = [0.0] * (n + 1)
        minin = [1 << 60] * (n + 1)
        for i in range(n - 1, -1, -1):
            t = lst[i]
            suffix[i] = suffix[i + 1] + prof[t] * cnt[t]
            minin[i] = infl[t] if infl[t] < minin[i + 1] else minin[i + 1]
        left = cap
        rough = 0.0
        for i in range(n):
            t = lst[i]
            k = min(cnt[t], left / float(infl[t]))
            rough += k * prof[t]
            left -= k * infl[t]
            if left <= 0:
                break
        fits = self.pk.fits
        maxn = MAX_PARTS_IN_REMNANT
        best = [0.0, ()]
        nodes = [0]
        chosen = []

        def admit(k, g, k2):
            if len(k2) <= maxn and fits(k2, W, H):
                return True
            if len(k2) < 4 or not (any_layout or len(k2) > maxn):
                return False
            for a, b in combinations(k, 2):
                if not fits(tuple(sorted((a, b, g))), W, H):
                    return False
            return True

        def rec(i, gkey, used, cur):
            if cur > best[0]:
                best[0] = cur
                best[1] = tuple(chosen)
            if i >= n:
                return
            left = cap - used
            if left < minin[i]:
                return
            b = left * dens[i]
            r = suffix[i]
            if cur + (b if b < r else r) <= best[0] + 1e-9:
                return
            nodes[0] += 1
            if nodes[0] > limit:
                return
            t = lst[i]
            g = gid[t]
            a_in = infl[t]
            keys = [gkey]
            k = gkey
            u = used
            c = 0
            while c < cnt[t] and u + a_in <= cap:
                k2 = tuple(sorted(k + (g,)))
                if not admit(k, g, k2):
                    break
                keys.append(k2)
                k = k2
                u += a_in
                c += 1
            for cc in range(c, -1, -1):
                if cc:
                    chosen.extend([t] * cc)
                rec(i + 1, keys[cc], used + cc * a_in, cur + cc * prof[t])
                if cc:
                    del chosen[-cc:]
                if nodes[0] > limit:
                    return

        rec(0, (), 0, 0.0)
        return best[0], best[1], nodes[0] <= limit, rough

    def bound(self, target, deadline, any_layout=False, iters=BOUND_ITERS, limit=3000, final_limit=200000):
        """Верхняя граница закрытой площади для материала (мм²).
        target — уже найденное решение: к нему подтягиваем оценку."""
        nt = len(self.t_gid)
        fit = set()
        for j in self.usable:
            fit.update(self.cands[j])
        fit_area = sum(self.t_area[t] * self.t_count[t] for t in fit)
        lam = [0.0] * nt
        best_ub, best_lam = float('inf'), lam[:]
        theta, stall, done = 1.0, 0, 0
        for it in range(iters):
            if time.time() > deadline:
                break
            done = it + 1
            prof = [self.t_area[t] - lam[t] for t in range(nt)]
            total = sum(lam[t] * self.t_count[t] for t in fit)
            use = [0] * nt
            for j in self.usable:
                v, pat, exact, rough = self.price(j, prof, limit, any_layout)
                total += v if exact else rough
                for t in pat:
                    use[t] += 1
            if total < best_ub - 1e-6:
                best_ub, best_lam, stall = total, lam[:], 0
            else:
                stall += 1
                if stall >= 8:
                    theta *= 0.6
                    stall = 0
            g = [(self.t_count[t] - use[t]) if t in fit else 0 for t in range(nt)]
            gg = sum(x * x for x in g)
            if not gg or total <= target:
                break
            step = theta * (total - target) / gg
            lam = [max(0.0, lam[t] - step * g[t]) for t in range(nt)]
        # последняя оценка при лучших ценах: полный перебор по каждому остатку
        exact_all = False
        if time.time() < deadline and best_ub < float('inf'):
            prof = [self.t_area[t] - best_lam[t] for t in range(nt)]
            total = sum(best_lam[t] * self.t_count[t] for t in fit)
            exact_all = True
            for j in self.usable:
                v, pat, exact, rough = self.price(j, prof, final_limit, any_layout)
                if not exact:
                    exact_all = False
                total += v if exact else rough
            best_ub = min(best_ub, total)
        ub = min(fit_area, best_ub + len(self.usable))    # +1 мм² на остаток: запас на округление
        return {'ub': int(math.ceil(ub)), 'iters': done, 'exact': exact_all, 'fit_area': fit_area, 'lam': best_lam}


# ------------------------------------------------------------- калёное стекло

def solve_tempered(bins, parts):
    """Калёное не режем: деталь = остаток ±2 мм, одна деталь в остаток.
    Крупные детали пристраиваем первыми, остальные двигаем цепочками замен."""
    def ok(p, b):
        if p['premium'] and b['defect']:
            return False
        return ((abs(p['L'] - b['L']) <= TOL and abs(p['W'] - b['W']) <= TOL) or
                (abs(p['L'] - b['W']) <= TOL and abs(p['W'] - b['L']) <= TOL))

    order = sorted(range(len(parts)), key=lambda i: (-parts[i]['L'] * parts[i]['W'], parts[i]['id']))
    adj = {i: [j for j, b in enumerate(bins) if ok(parts[i], b)] for i in order}
    owner = {}

    def try_put(i, seen):
        for j in adj[i]:
            if j in seen:
                continue
            seen.add(j)
            if j not in owner or try_put(owner[j], seen):
                owner[j] = i
                return True
        return False

    for i in order:
        if adj[i]:
            try_put(i, set())
    out = {}
    for j, i in owner.items():
        p, b = parts[i], bins[j]
        rot = 0 if (abs(p['L'] - b['L']) <= TOL and abs(p['W'] - b['W']) <= TOL) else 1
        out[p['id']] = (b['id'], 0, 0, rot)
    fit_area = sum(parts[i]['L'] * parts[i]['W'] for i in order if adj[i])
    return out, fit_area


# ------------------------------------------------------------------- всё вместе

def _work_search(args):
    """Один материал, один запуск поиска. Выполняется в отдельном процессе."""
    material, bins, parts, steps, seed, deadline = args
    t0 = time.time()
    task = MaterialTask(material, bins, parts)
    total, pat, done = task.optimize(steps, seed, deadline)
    cut = time.time() > deadline
    pat = task.polish(pat, limit=2000 if cut else 200000)
    total = sum(task.t_area[t] for s in pat for t in s)
    return {'material': material, 'seed': seed, 'area': total, 'steps': done, 'cut': cut,
            'placements': task.placements(pat), 'seconds': time.time() - t0}


def _work_bound(args):
    """Верхняя граница для одного материала. Выполняется в отдельном процессе."""
    material, bins, parts, target, deadline, any_layout = args
    t0 = time.time()
    task = MaterialTask(material, bins, parts)
    res = task.bound(target, deadline, any_layout)
    res.update(material=material, any_layout=any_layout, seconds=time.time() - t0)
    return res


def solve(stock, orders, materials, time_limit=170.0, seed=1, workers=None, log=None, want_bound=True):
    """Главная функция. stock/orders — списки из load_stock/load_orders,
    materials — словарь из load_materials. Возвращает (rows, report):
    rows — строки solution.csv, report — сводка с долей и верхней границей."""
    t0 = time.time()
    deadline = t0 + time_limit
    by_mat = defaultdict(lambda: ([], []))
    for b in stock:
        by_mat[b['material']][0].append(b)
    for p in orders:
        by_mat[p['material']][1].append(p)

    placed = {}
    report = {'materials': {}, 'seconds': 0.0}
    cpu = os.cpu_count() or 2
    if workers is None:
        workers = max(1, min(cpu, 10))
    cut_mats = []
    for m in sorted(by_mat):
        bins, parts = by_mat[m]
        info = materials.get(m, {})
        part_area = sum(p['L'] * p['W'] for p in parts)
        rep = {'parts': len(parts), 'remnants': len(bins), 'part_area': part_area, 'covered': 0,
               'bound_cut': 0, 'bound_any': 0, 'tempered': bool(info.get('tempered')), 'runs': []}
        report['materials'][m] = rep
        if not bins or not parts:
            continue
        if info.get('tempered'):
            got, fit_area = solve_tempered(bins, parts)
            placed.update(got)
            # паросочетание точное: это и результат, и потолок
            rep['bound_cut'] = rep['bound_any'] = sum(p['L'] * p['W'] for p in parts if p['id'] in got)
            continue
        cut_mats.append(m)

    # ---- 1. поиск: несколько запусков на материал, больше — большим материалам
    runs = {m: 1 for m in cut_mats}
    spare = max(0, SEARCH_RUNS - len(cut_mats)) if workers > 1 else 0   # без процессов: один запуск на материал
    order = sorted(cut_mats, key=lambda m: -len(by_mat[m][1]))
    weight = {m: float(len(by_mat[m][1])) for m in cut_mats}
    while spare > 0 and order:
        m = max(order, key=lambda x: weight[x] / runs[x])
        runs[m] += 1
        spare -= 1
    jobs = []
    search_deadline = t0 + time_limit * (0.65 if want_bound else 0.95)
    for m in order:                      # самые большие материалы стартуют первыми
        bins, parts = by_mat[m]
        steps = STEPS_PER_PART * len(parts)
        for r in range(runs[m]):
            jobs.append((m, bins, parts, steps, seed + 1000 * r, search_deadline))
    best = {}
    cut_short = 0
    for res in _run_jobs(_work_search, jobs, workers, log, deadline_at=5):
        m = res['material']
        if m not in best or res['area'] > best[m]['area']:
            best[m] = res
        if res['cut']:
            cut_short += 1
        report['materials'][m]['runs'].append(
            {'seed': res['seed'], 'area': res['area'], 'steps': res['steps'], 'seconds': round(res['seconds'], 1)})
    for m, res in best.items():
        placed.update(res['placements'])
    report['search_seconds'] = time.time() - t0
    report['runs_cut_by_time'] = cut_short

    # ---- 2. верхняя граница: для сквозных резов и для любых раскладок
    report['bound_ready'] = False
    if want_bound and cut_mats:
        jobs = []
        for m in cut_mats:
            bins, parts = by_mat[m]
            target = best[m]['area'] if m in best else 0
            for any_layout in (False, True):
                jobs.append((m, bins, parts, target, deadline, any_layout))
        ok = True
        for res in _run_jobs(_work_bound, jobs, workers, log, deadline_at=4):
            rep = report['materials'][res['material']]
            rep['bound_any' if res['any_layout'] else 'bound_cut'] = res['ub']
            rep.setdefault('bound_info', []).append(
                {'any_layout': res['any_layout'], 'iters': res['iters'], 'exact': res['exact'],
                 'seconds': round(res['seconds'], 1)})
            if not res['iters']:
                ok = False
        for m in cut_mats:
            rep = report['materials'][m]
            # граница для любых раскладок верна и для сквозных резов
            rep['bound_cut'] = min(rep['bound_cut'], rep['bound_any'])
        report['bound_ready'] = ok

    rows = build_rows(stock, orders, materials, placed)
    part_by_id = {p['id']: p for p in orders}
    money = 0.0
    for r in rows:
        if r['remnant_id'] != NEW:
            p = part_by_id[r['part_id']]
            report['materials'][p['material']]['covered'] += p['L'] * p['W']
            money += p['L'] * p['W'] / 1e6 * materials.get(p['material'], {}).get('price_m2', 0)
    total = sum(p['L'] * p['W'] for p in orders)
    covered = sum(v['covered'] for v in report['materials'].values())
    report.update({
        'parts': len(orders), 'from_remnants': sum(1 for r in rows if r['remnant_id'] != NEW),
        'total_area': total, 'covered': covered,
        'share': covered / total if total else 0.0,
        'bound_cut': sum(v['bound_cut'] for v in report['materials'].values()),
        'bound_any': sum(v['bound_any'] for v in report['materials'].values()),
        'money': money, 'seconds': time.time() - t0,
        'used_remnants': sorted({r['remnant_id'] for r in rows if r['remnant_id'] != NEW}),
    })
    report['bound_share'] = report['bound_any'] / total if total and report['bound_ready'] else None
    report['bound_cut_share'] = report['bound_cut'] / total if total and report['bound_ready'] else None
    return rows, report


def _run_jobs(fn, jobs, workers, log=None, deadline_at=None):
    """Запускает задания в параллельных процессах. Если процессы недоступны,
    считает по очереди и делит оставшееся время между заданиями поровну
    (deadline_at — номер поля с предельным временем в задании)."""
    if not jobs:
        return []
    if workers > 1 and len(jobs) > 1:
        try:
            from concurrent.futures import ProcessPoolExecutor
            with ProcessPoolExecutor(max_workers=min(workers, len(jobs))) as ex:
                return list(ex.map(fn, jobs))
        except Exception as e:      # нет прав на процессы и т. п.
            if log:
                log('параллельный расчёт не запустился (%s), считаю по очереди' % e)
    out = []
    for i, job in enumerate(jobs):
        if deadline_at is not None:
            now = time.time()
            job = list(job)
            job[deadline_at] = now + max(0.0, job[deadline_at] - now) / (len(jobs) - i)
            job = tuple(job)
        out.append(fn(job))
    return out


def build_rows(stock, orders, materials, placed):
    """Строки solution.csv. Перед записью каждое размещение проверяется теми же
    правилами, что у жюри; всё сомнительное уходит в NEW (ошибка стоит −0,3 балла)."""
    good = verify(stock, orders, materials, placed)
    rows = []
    for p in orders:
        if p['id'] in good:
            rid, x, y, rot = placed[p['id']]
            rows.append({'part_id': p['id'], 'remnant_id': rid, 'x_mm': x, 'y_mm': y, 'rot': rot})
        else:
            rows.append({'part_id': p['id'], 'remnant_id': NEW, 'x_mm': '', 'y_mm': '', 'rot': ''})
    return rows


def verify(stock, orders, materials, placed):
    """Независимая проверка размещений по правилам раздела 3 (повторяет validate.py).
    Возвращает множество деталей, размещённых без ошибок."""
    S = {b['id']: b for b in stock}
    P = {p['id']: p for p in orders}
    per = defaultdict(list)
    bad = set()
    for pid, (rid, x, y, rot) in placed.items():
        p, b = P.get(pid), S.get(rid)
        if p is None or b is None or p['material'] != b['material'] or (p['premium'] and b['defect']):
            bad.add(pid)
            continue
        pw, ph = p['L'], p['W']
        W, H = b['L'], b['W']
        if materials.get(b['material'], {}).get('tempered'):
            if not ((abs(pw - W) <= TOL and abs(ph - H) <= TOL) or (abs(pw - H) <= TOL and abs(ph - W) <= TOL)):
                bad.add(pid)
                continue
            per[rid].append((pid, 0, 0, pw, ph, True))
            continue
        w, h = (ph, pw) if rot else (pw, ph)
        if x < TRIM or y < TRIM or x + w > W - TRIM or y + h > H - TRIM:
            bad.add(pid)
            continue
        per[rid].append((pid, x, y, w, h, False))
    for rid, L in per.items():
        if L[0][5] and len(L) > 1:
            for item in L[1:]:
                bad.add(item[0])
            L[:] = L[:1]
        for i in range(len(L)):
            for j in range(i + 1, len(L)):
                a, b = L[i], L[j]
                if a[1] < b[1] + b[3] + GAP and b[1] < a[1] + a[3] + GAP and a[2] < b[2] + b[4] + GAP and b[2] < a[2] + a[4] + GAP:
                    bad.add(a[0])
                    bad.add(b[0])
    return {pid for pid in placed if pid not in bad}


def write_solution(path, rows):
    with open(path, 'w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=['part_id', 'remnant_id', 'x_mm', 'y_mm', 'rot'], lineterminator='\n')
        w.writeheader()
        w.writerows(rows)


def report_lines(report, materials=None):
    out = []
    tot = report['total_area']
    out.append('Раскрой: деталей %d, из остатков %d; закрыто %.2f из %.2f м²; ДОЛЯ %.2f %%' % (
        report['parts'], report['from_remnants'], report['covered'] / 1e6, tot / 1e6, 100 * report['share']))
    if report.get('bound_ready'):
        out.append('  потолок: сквозными резами не больше %.2f %%, при любой раскладке не больше %.2f %% '
                   '(до потолка %.2f и %.2f п. п.)' % (
                       100 * report['bound_cut_share'], 100 * report['bound_share'],
                       100 * (report['bound_cut_share'] - report['share']),
                       100 * (report['bound_share'] - report['share'])))
    else:
        out.append('  потолок не посчитан (не хватило времени или расчёт отключён)')
    out.append('  экономия %s тг; время %.0f с (поиск %.0f с)%s' % (
        format(int(round(report['money'])), ',').replace(',', ' '), report['seconds'], report.get('search_seconds', 0),
        '; ВНИМАНИЕ: %d запусков поиска оборваны по времени, результат может не повториться' % report['runs_cut_by_time']
        if report.get('runs_cut_by_time') else ''))
    for m in sorted(report['materials']):
        v = report['materials'][m]
        if not v['parts']:
            continue
        line = '  %-9s деталей %3d, остатков %3d: закрыто %6.2f м² из %6.2f' % (
            m, v['parts'], v['remnants'], v['covered'] / 1e6, v['part_area'] / 1e6)
        if report.get('bound_ready'):
            line += ', потолок %6.2f / %6.2f' % (v['bound_cut'] / 1e6, v['bound_any'] / 1e6)
        out.append(line)
    return out


# ------------------------------------------------ для веб-сервера: один запрос

def best_remnant(stock, materials, material_id, length_mm, width_mm, premium=False, exclude=()):
    """Лучший остаток под одну деталь: подходящий по правилам и самый маленький
    по площади (чтобы не тратить большой кусок на маленькую деталь).
    stock — список из load_stock, materials — словарь из load_materials.
    Возвращает словарь или None, если резать придётся из нового листа."""
    info = materials.get(material_id, {})
    tempered = bool(info.get('tempered'))
    skip = set(exclude)
    best = None
    for b in stock:
        if b['material'] != material_id or b['id'] in skip:
            continue
        if premium and b['defect']:
            continue
        if tempered:
            if abs(length_mm - b['L']) <= TOL and abs(width_mm - b['W']) <= TOL:
                rot = 0
            elif abs(length_mm - b['W']) <= TOL and abs(width_mm - b['L']) <= TOL:
                rot = 1
            else:
                continue
            x = y = 0
        else:
            if length_mm <= b['L'] - 2 * TRIM and width_mm <= b['W'] - 2 * TRIM:
                rot = 0
            elif width_mm <= b['L'] - 2 * TRIM and length_mm <= b['W'] - 2 * TRIM:
                rot = 1
            else:
                continue
            x = y = TRIM
        key = (b['L'] * b['W'], -b['age'], b['id'])
        if best is None or key < best[0]:
            best = (key, b, x, y, rot)
    if best is None:
        return None
    _, b, x, y, rot = best
    part_area = length_mm * width_mm / 1e6
    price = info.get('price_m2', 0)
    return {
        'remnant_id': b['id'], 'material_id': material_id, 'place': b['place'],
        'remnant_length_mm': b['L'], 'remnant_width_mm': b['W'],
        'age_days': b['age'], 'defect': b['defect'],
        'x_mm': x, 'y_mm': y, 'rot': rot,
        'part_area_m2': round(part_area, 4),
        'waste_m2': round(b['L'] * b['W'] / 1e6 - part_area, 4),
        'saved_tg': int(round(part_area * price)),
    }


def main(argv=None):
    here = os.path.dirname(os.path.abspath(__file__))
    data = os.path.join(here, '..', 'data', 'PACK_for_teams', '1_ostatki')
    ap = argparse.ArgumentParser(description='Раскрой остатков под заказы')
    ap.add_argument('--stock', default=os.path.join(data, 'stock_open.csv'))
    ap.add_argument('--orders', default=os.path.join(data, 'orders_open.csv'))
    ap.add_argument('--materials', default=os.path.join(data, 'materials.csv'))
    ap.add_argument('--out', default='solution.csv')
    ap.add_argument('--time', type=float, default=170.0, help='предел времени, секунд')
    ap.add_argument('--seed', type=int, default=1)
    ap.add_argument('--workers', type=int, default=None)
    ap.add_argument('--no-bound', action='store_true', help='не считать верхнюю границу (быстрее)')
    a = ap.parse_args(argv)
    stock = load_stock(read_csv(a.stock))
    orders = load_orders(read_csv(a.orders))
    materials = load_materials(read_csv(a.materials))
    rows, report = solve(stock, orders, materials, a.time, a.seed, a.workers, log=print, want_bound=not a.no_bound)
    write_solution(a.out, rows)
    for line in report_lines(report, materials):
        print(line)
    print('записано:', a.out)


if __name__ == '__main__':
    main()
