#!/usr/bin/env python3
"""Собирает web/icons.js — спрайт иконок Lucide (лицензия ISC) из пакета lucide-react.

    python3 tools/make_icons.py [путь к lucide-react/dist/esm/icons]

Список иконок — NAMES ниже. Использование в разметке: <svg class="ic"><use href="#i-имя"/></svg>
"""
import json, os, re, sys
SRC = sys.argv[1] if len(sys.argv) > 1 else '/Users/emil2ka/Desktop/projects/AxiomPitch/node_modules/lucide-react/dist/esm/icons/'
NAMES = '''scan-search warehouse scissors users chart-column play store map-pin ruler clock triangle-alert recycle banknote copy
bell-ring message-circle send check x chevron-left chevron-right arrow-right info plus upload download refresh-cw layers sparkles
user badge-percent hand-grab rotate-3d move-horizontal trash circle-check package file-spreadsheet trending-down
search filter eye arrow-up-right external-link calendar percent star thumbs-up circle-x circle-alert file-up hourglass gauge
trending-up zap tag hash list grid-2x2 maximize-2 minus square-dashed frame rows-3 table-2 panel-top app-window door-open square
columns-2 lamp-wall-down sofa ruler-dimension-line move scaling sliders-horizontal phone-call message-square-text building-2
factory palette utensils-crossed scissors-line-dashed boxes
folder-open circle puzzle
move-vertical move-diagonal droplet pin bolt wrench
calculator shield-check book-open file-text message-circle-question badge-check receipt
sunrise arrow-up rotate-ccw chevron-down chevron-up eye-off loader-circle list-checks square-pen lock
qr-code smartphone'''.split()
syms = []
for n in NAMES:
    s = open(os.path.join(SRC, n + '.mjs'), encoding='utf8').read()
    m = re.search(r"export \{ default \} from '\./([\w-]+)\.mjs'", s)
    if m:
        s = open(os.path.join(SRC, m.group(1) + '.mjs'), encoding='utf8').read()
    body = s[s.find('__iconData'):]
    parts = ['<%s %s/>' % (tag, ' '.join('%s="%s"' % (k, v) for k, v in re.findall(r'(\w+):\s*"([^"]*)"', attrs) if k != 'key'))
             for tag, attrs in re.findall(r'\[\s*"(path|circle|rect|line|polyline|polygon|ellipse)",\s*\{(.*?)\}\s*\]', body, flags=re.S)]
    assert parts, n
    syms.append('<symbol id="i-%s" viewBox="0 0 24 24">%s</symbol>' % (n, ''.join(parts)))
sprite = '<svg xmlns="http://www.w3.org/2000/svg" style="display:none" aria-hidden="true">' + ''.join(syms) + '</svg>'
out = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'web', 'icons.js')
open(out, 'w', encoding='utf8').write(
    '// Иконки Lucide 1.48 (лицензия ISC, web/vendor/lucide/LICENSE), собраны tools/make_icons.py.\n'
    '// Спрайт вставляется в страницу до первого кадра. Использование: <svg class="ic"><use href="#i-warehouse"/></svg>\n'
    '// Есть: ' + ' '.join(NAMES) + '\n'
    '(function () {\n  var s = %s;\n  document.body.insertAdjacentHTML("afterbegin", s);\n})();\n' % json.dumps(sprite, ensure_ascii=False))
print(len(syms), 'иконок ->', out)
