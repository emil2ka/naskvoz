#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""База знаний KSM: загрузка и поиск товара по тексту.

Главное правило поиска: берём САМОЕ ТОЧНОЕ совпадение. «Стекло серое»,
«Стекло серое 8 мм», «Стекло серое комфорт» и «Калёное стекло серое» — четыре
разных товара с разными ценами. Товар считается найденным, только если в тексте
есть все его отличительные слова; из таких выбирается самый подробный.

Только стандартная библиотека Python 3.
"""
import json
import re

# окончания, которые срезаем, чтобы «серого стекла» совпало со «Стекло серое»
_ENDINGS = ('иями', 'ями', 'ами', 'ого', 'его', 'ому', 'ему', 'ыми', 'ими', 'ых', 'их', 'ым', 'им',
            'ой', 'ей', 'ая', 'яя', 'ое', 'ее', 'ые', 'ие', 'ый', 'ий', 'ую', 'юю', 'ом', 'ем',
            'ах', 'ях', 'ов', 'ев', 'ам', 'ям', 'а', 'я', 'о', 'е', 'ы', 'и', 'у', 'ю', 'ь')

# разные написания одного и того же (после срезания окончания)
_SAME = {
    'бронзов': 'бронз', 'закаленн': 'кален', 'закален': 'кален', 'каленн': 'кален',
    'уголк': 'уголок', 'зеркальн': 'зеркал', 'рифленн': 'рифлен', 'стекол': 'стекл',
    'блютуз': 'bluetooth', 'блютус': 'bluetooth', 'колонк': 'динамик',
    'петел': 'петл', 'наружн': 'внешн', 'мал': 'маленьк', 'одиночн': 'одинарн',
    'сенсор': 'сенсорн', 'выключател': 'переключател', 'увеличительн': 'увеличивающ',
    'двойн': 'двойн', 'сдвоенн': 'двойн',
}

# слова названия, которые клиент может не написать: без них товар всё равно узнаётся
OPTIONAL = {'мм', 'вт', 'для', 'с', 'и', 'лист', 'd', 'чашк', 'петл'}
# слова, по которым одним товар не определить
GENERIC = {'стекл', 'зеркал', 'лист', 'мм', 'для', 'с', 'и'}

_TOKEN = re.compile(r'[a-zа-я]+|\d+(?:[.,]\d+)?')


def norm(text):
    t = (text or '').lower().replace('ё', 'е').replace('\xa0', ' ').replace(' ', ' ')
    # «м²», «м2», «кв. м» -> одно слово «квм», чтобы двойка не считалась отдельным числом
    t = t.replace('м²', ' квм ').replace('м^2', ' квм ')
    t = re.sub(r'\bм\s?2\b', ' квм ', t)
    t = re.sub(r'\bкв\.?\s*м\b\.?', ' квм ', t)
    return t


def stem(w):
    if not w or w[0].isdigit() or 'a' <= w[0] <= 'z':
        return w
    if len(w) >= 4:
        for e in _ENDINGS:
            if w.endswith(e) and len(w) - len(e) >= 3:
                w = w[:-len(e)]
                break
    return _SAME.get(w, w)


def tokens(text):
    return [stem(w) for w in _TOKEN.findall(norm(text))]


class Product:
    def __init__(self, raw):
        self.raw = raw
        self.id = raw.get('id', '')
        self.name = raw.get('название', '')
        self.kind = raw.get('вид', '')            # material | hardware
        self.price_m2 = raw.get('цена_за_м2_тг')
        self.price_sheet = raw.get('цена_листа_тг')
        self.price_retail = raw.get('цена_розница_тг')
        self.price_bulk = raw.get('цена_от_100_шт_тг')
        toks = tokens(self.name)
        self.tokens = set(toks)
        self.required = {t for t in self.tokens if t not in OPTIONAL}
        self.head = toks[0] if toks else ''
        # семейство: одно название, разные листы («Зеркало 4 мм, лист 2750 × 1605»)
        m = re.match(r'^(.*?),\s*лист\s+(\d+)\s*[×xх]\s*(\d+)\s*$', self.name)
        self.family = m.group(1).strip() if m else None
        self.sheet = (int(m.group(2)), int(m.group(3))) if m else None
        self.family_required = {t for t in tokens(self.family) if t not in OPTIONAL} if m else None

    def main_price(self):
        """Цена «по умолчанию»: за м² у материала, розничная у фурнитуры."""
        return self.price_m2 if self.kind == 'material' else self.price_retail


class Match:
    def __init__(self, kind='none', products=(), matched=()):
        self.kind = kind                  # exact | family | options | none
        self.products = list(products)
        self.matched = set(matched)       # слова вопроса, объяснённые названием

    def __bool__(self):
        return self.kind != 'none'


class KnowledgeBase:
    def __init__(self, data):
        self.data = data
        self.products = [Product(p) for p in data.get('товары', [])]
        self.rules = {r.get('id'): r.get('правило', '') for r in data.get('правила', [])}
        self.vocab = set()
        for p in self.products:
            self.vocab |= p.tokens
        self.by_id = {p.id: p for p in self.products}
        self.sheets = sorted({p.sheet for p in self.products if p.sheet})

    @classmethod
    def load(cls, path):
        with open(path, encoding='utf-8-sig') as f:
            return cls(json.load(f))

    def find(self, text):
        """Ищет товар в тексте. Результат — Match:
        exact   — один товар;
        family  — одно название с разными листами, лист в тексте не назван;
        options — названо неполно, подходят 2–4 товара (их можно перечислить);
        none    — товар не найден."""
        q = set(tokens(text))
        full = [p for p in self.products if p.required and p.required <= q]
        if full:
            # самый подробный: его слова не входят строго в слова другого найденного
            best = [p for p in full if not any(p.required < o.required for o in full)]
            if len(best) == 1:
                return Match('exact', best, best[0].tokens & q)
            return Match('none')          # в вопросе смешаны признаки двух разных товаров
        fams = {}
        for p in self.products:
            if p.family_required and p.family_required <= q:
                fams.setdefault(p.family, []).append(p)
        if len(fams) == 1:
            ps = list(fams.values())[0]
            return Match('family', ps, self._explained(ps, q))
        # неполное название: какие товары содержат все «говорящие» слова вопроса
        qv = {t for t in q if t in self.vocab and t not in OPTIONAL and t not in GENERIC}
        if qv:
            # одних цифр мало («стекло 6 мм»): тогда название должно начинаться со слова из вопроса
            strong = any(t.isalpha() and len(t) >= 3 for t in qv)
            cand = [p for p in self.products if qv <= p.tokens and (strong or p.head in q)]
            if len(cand) == 1:
                return Match('exact', cand, cand[0].tokens & q)
            if 2 <= len(cand) <= 4:
                if len({p.family for p in cand}) == 1 and cand[0].family:
                    return Match('family', cand, self._explained(cand, q))
                return Match('options', cand, self._explained(cand, q))
            return Match('none')
        # одно общее слово («зеркало»): если так начинается ровно одно семейство
        heads = {}
        for p in self.products:
            if p.family and p.head in q:
                heads.setdefault(p.family, []).append(p)
        if len(heads) == 1:
            ps = list(heads.values())[0]
            return Match('family', ps, self._explained(ps, q))
        return Match('none')

    @staticmethod
    def _explained(ps, q):
        common = set(ps[0].tokens)
        for p in ps[1:]:
            common &= p.tokens
        return common & q


def fmt_money(v):
    """17280 -> '17 280'"""
    return format(int(round(v)), ',').replace(',', ' ')


def fmt_num(v, digits=3):
    """2.16 -> '2,16'"""
    return ('%.*f' % (digits, v)).rstrip('0').rstrip('.').replace('.', ',')
