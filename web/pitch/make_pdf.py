#!/usr/bin/env python3
"""Собирает PDF презентации и шпаргалку для защиты. Только стандартная библиотека Python и Chrome (или Edge).

    python3 web/pitch/make_pdf.py              оба PDF и текст питча в docs/team/pitch.md из текущих чисел
    python3 web/pitch/make_pdf.py --closed     сначала вписать числа закрытого прогона из
                                               closed_run/details/summary.json в web/pitch/closed.js
                                               (--errors N, если validate.py нашёл не 0 ошибок)
    python3 web/pitch/make_pdf.py --png        ещё снимки слайдов в mockups/pitch-N.png
    python3 web/pitch/make_pdf.py --time       ещё замер текста питча голосом Milena (только macOS)

Что получается:
    web/pitch/naskvoz-pitch.pdf    6 страниц 16:9 — запасной вариант на флешку
    web/pitch/naskvoz-otvety.pdf   шпаргалка ответов жюри, одна страница A4 (из docs/team/pitch.md)
    web/pitch/naskvoz-scenariy.pdf питч на двоих: кто что говорит (из docs/team/script.md)
    web/pitch/naskvoz-o-proekte.pdf всё о проекте для команды (из docs/team/brief.md)

Числа закрытого прогона живут в одном месте — web/pitch/closed.js. Отсюда их берут слайд 3, текст питча,
окно докладчика и шпаргалка (метки в квадратных скобках в docs/team/pitch.md).
"""
import argparse
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CLOSED_JS = os.path.join(HERE, 'closed.js')
DECK = os.path.join(HERE, 'index.html')
MD = os.path.join(ROOT, 'docs', 'team', 'pitch.md')
SUMMARY = os.path.join(ROOT, 'closed_run', 'details', 'summary.json')
PDF_DECK = os.path.join(HERE, 'naskvoz-pitch.pdf')
PDF_ANSWERS = os.path.join(HERE, 'naskvoz-otvety.pdf')

OPEN = {'cut_share': 59.14, 'cut_bound': 59.96, 'cut_errors': 0, 'parts_from': 202, 'parts_total': 298,
        'questions': 18, 'to_manager': 3, 'date': ''}
KEYS = ['date', 'cut_share', 'cut_bound', 'cut_errors', 'parts_from', 'parts_total', 'questions', 'to_manager']


def say(*a):
    print(*a, flush=True)


# ---------------------------------------------------------------- closed.js

def read_closed():
    text = open(CLOSED_JS, encoding='utf-8').read()
    m = re.search(r'window\.CLOSED\s*=\s*(\{.*?\});', text, re.S)
    if not m:
        sys.exit('СТОП: в closed.js не найден блок window.CLOSED = {...};')
    try:
        return json.loads(m.group(1))
    except ValueError as e:
        sys.exit('СТОП: closed.js испорчен (%s). Числа без кавычек, дробь через точку, null — пусто.' % e)


def write_closed(values):
    text = open(CLOSED_JS, encoding='utf-8').read()
    body = '{\n' + ',\n'.join('  %s: %s' % (json.dumps(k), json.dumps(values.get(k), ensure_ascii=False)) for k in KEYS) + '\n}'
    text = re.sub(r'window\.CLOSED\s*=\s*\{.*?\};', 'window.CLOSED = ' + body + ';', text, flags=re.S)
    open(CLOSED_JS, 'w', encoding='utf-8').write(text)


def fill_from_summary(force=False, validate_errors=0):
    if not os.path.exists(SUMMARY):
        sys.exit('СТОП: нет %s — закрытый прогон ещё не сделан.' % os.path.relpath(SUMMARY, ROOT))
    s = json.load(open(SUMMARY, encoding='utf-8'))
    # открытый набор кейса: 298 деталей, 18 вопросов, 700 заявок, 8 диалогов — если всё совпало, это не закрытый прогон
    shape = (s.get('cutting', {}).get('parts'), s.get('assistant', {}).get('questions'),
             s.get('crm', {}).get('applications'), s.get('dialogs', {}).get('dialogs'))
    if shape == (298, 18, 700, 8) and not force:
        sys.exit('СТОП: в closed_run/ сейчас похоже ОТКРЫТЫЕ данные (298 деталей, 18 вопросов, 700 заявок, 8 диалогов).\n'
                 'Сначала закрытый прогон (tools/closed.py), потом эта команда. Если уверены — добавьте --force.')
    c, a = s.get('cutting', {}), s.get('assistant', {})
    errors = len(s.get('errors') or [])
    import datetime
    mtime = datetime.datetime.fromtimestamp(os.path.getmtime(SUMMARY))
    values = {
        'date': mtime.strftime('%d.%m, %H:%M'),
        'cut_share': round(c['share'] * 100, 2) if c.get('share') is not None else None,
        'cut_bound': round(c['bound_share'] * 100, 2) if c.get('bound_share') is not None else None,
        'cut_errors': validate_errors,                # ошибок validate.py: из вывода tools/closed.py (--errors N)
        'parts_from': c.get('from_remnants'),
        'parts_total': c.get('parts'),
        'questions': a.get('questions'),
        'to_manager': (a.get('types') or {}).get('unknown'),
    }
    write_closed(values)
    say('closed.js: вписаны числа закрытого прогона —', ', '.join('%s=%s' % (k, values[k]) for k in KEYS))
    if errors:
        say('ВНИМАНИЕ: в summary.json есть ошибки частей прогона:', s.get('errors'))
    say('ошибок validate.py записано: %d — сверьте со строкой «validate.py:» в выводе tools/closed.py '
        '(другое число — запустите с --errors N)' % validate_errors)


def values_now():
    c = read_closed()
    closed = c.get('cut_share') is not None
    v = {k: (c.get(k) if c.get(k) is not None else OPEN[k]) for k in KEYS}
    return v, closed


def num(v, d=0):
    if not isinstance(v, (int, float)):
        return str(v)
    s = ('%.' + str(d) + 'f') % v
    if d and re.search(r'\.0+$', s):
        s = str(int(round(v)))
    s = s.replace('.', ',')
    head, _, tail = s.partition(',')
    head = re.sub(r'\B(?=(\d{3})+(?!\d))', '\u00a0', head)
    return head + (',' + tail if tail else '')


def tokens(v, closed):
    return {
        '[доля раскроя]': num(v['cut_share'], 2) + '\u00a0%',
        '[потолок]': num(v['cut_bound'], 2) + '\u00a0%',
        '[ошибок]': num(v['cut_errors']),
        '[деталей]': '%s из %s' % (num(v['parts_from']), num(v['parts_total'])),
        '[вопросов]': num(v['questions']),
        '[к менеджеру]': num(v['to_manager']),
        '[данные прогона]': ('закрытый прогон, ' + v['date']) if closed else 'открытые данные (закрытый прогон — в 11:00)',
    }


# ---------------------------------------------------------------- текст питча из index.html

def speech(v, closed):
    deck = open(DECK, encoding='utf-8').read()
    out = []
    for m in re.finditer(r'<section class="slide[^"]*"([^>]*)>(.*?)</section>', deck, re.S):
        attrs, body = m.group(1), m.group(2)
        a = dict(re.findall(r'data-(\w+)="([^"]*)"', attrs))
        nm = re.search(r'<aside class="notes"([^>]*)>(.*?)</aside>', body, re.S)
        if not nm:
            continue
        hint = re.search(r'data-hint="([^"]*)"', nm.group(1))
        who = re.search(r'data-who="([^"]*)"', nm.group(1))
        inner = nm.group(2)
        inner = re.sub(r'<span data-closed-only>(.*?)</span>', (lambda x: x.group(1)) if closed else '', inner, flags=re.S)
        inner = re.sub(r'<span data-open-only>(.*?)</span>', '' if closed else (lambda x: x.group(1)), inner, flags=re.S)

        def val(x):
            k, say_ = x.group(1), 'data-say' in x.group(2)
            d = (1 if say_ else 2) if k in ('cut_share', 'cut_bound') else 0
            return '**' + num(v[k], d) + '**'
        inner = re.sub(r'<b data-c="(\w+)"([^>]*)>.*?</b>', val, inner, flags=re.S)
        paras = [re.sub(r'\s+', ' ', html.unescape(re.sub(r'<[^>]+>', '', p))).strip()
                 for p in re.findall(r'<p>(.*?)</p>', inner, re.S)]
        paras = [p.replace('(пауза, смотрим)', '*(пауза, смотрим)*') for p in paras if p]
        out.append({'title': a.get('title', ''), 'start': int(a.get('start', 0)), 'end': int(a.get('end', 0)),
                    'text': paras, 'hint': html.unescape(hint.group(1)) if hint else '',
                    'who': who.group(1) if who else ''})
    return out


def mmss(s):
    return '%d:%02d' % (s // 60, s % 60)


def update_md(slides):
    if not os.path.exists(MD):
        say('нет docs/team/pitch.md — текст питча не обновлён')
        return
    md = open(MD, encoding='utf-8').read()
    a, b = '<!-- текст питча: собирает make_pdf.py из web/pitch/index.html, руками не править -->', '<!-- /текст питча -->'
    if a not in md or b not in md:
        say('в docs/team/pitch.md нет меток текста питча — пропускаю')
        return
    parts = []
    for i, s in enumerate(slides, 1):
        parts.append('**%d. %s** · %s–%s%s\n' % (i, s['title'], mmss(s['start']), mmss(s['end']),
                                                   (' · говорит **%s**' % s['who']) if s['who'] else ''))
        parts.extend('> ' + p + '\n>' for p in s['text'])
        if parts[-1].endswith('\n>'):
            parts[-1] = parts[-1][:-2]
        if s['hint']:
            parts.append('\n*Подсказка:* ' + s['hint'])
        parts.append('')
    block = a + '\n\n' + '\n'.join(parts).rstrip() + '\n\n' + b
    md = md[:md.index(a)] + block + md[md.index(b) + len(b):]
    open(MD, 'w', encoding='utf-8').write(md)
    say('docs/team/pitch.md: текст питча обновлён из index.html')


def time_speech(slides):
    if not shutil.which('say'):
        say('замер голосом: нет команды say (только macOS)')
        return
    total, tmp = 0.0, tempfile.mkdtemp()
    for i, s in enumerate(slides, 1):
        text = re.sub(r'\*\(пауза, смотрим\)\*', '', ' '.join(s['text'])).replace('**', '')
        path = os.path.join(tmp, '%d.aiff' % i)
        subprocess.run(['say', '-v', 'Milena', '-o', path, text], check=False)
        out = subprocess.run(['afinfo', path], capture_output=True, text=True).stdout
        m = re.search(r'estimated duration:\s*([\d.]+)', out)
        d = float(m.group(1)) if m else 0.0
        live = 'live' in s['title'].lower() or s['title'].startswith('Месяц')
        slot = max(d, 30.0) if live else d
        total += slot
        say('  слайд %d %-20s текст %4.1f с%s' % (i, s['title'], d, ' → слайд %.0f с (месяц идёт 30 с)' % slot if live else ''))
    say('  всего ≈ %s без переходов (Milena, спокойный темп). Цель — не дольше 2:50.' % mmss(int(round(total))))
    shutil.rmtree(tmp, ignore_errors=True)


# ---------------------------------------------------------------- шпаргалка из docs/team/pitch.md

def inline(t):
    t = re.sub(r'(?<=\d) (?=\d{3}(?!\d))', '\u00a0', t)           # 790 780 — одной строкой
    t = re.sub(r'(?<=\d) (?=[%₸])', '\u00a0', t).replace('≈ ', '≈\u00a0').replace('$ ', '$\u00a0')
    t = re.sub(r'\[([^\]]+)\]\([^)]+\)', r'\1', t)
    t = html.escape(t, quote=False)
    t = re.sub(r'`([^`]+)`', r'<code>\1</code>', t)
    t = re.sub(r'\*\*(.+?)\*\*', r'<b>\1</b>', t)
    t = re.sub(r'(?<!\*)\*(?!\*)(.+?)(?<!\*)\*(?!\*)', r'<i>\1</i>', t)
    return t


def md_to_html(md):
    out, lines, i = [], md.split('\n'), 0
    while i < len(lines):
        ln = lines[i].rstrip()
        if not ln.strip():
            i += 1
            continue
        if ln.startswith('|'):
            rows = []
            while i < len(lines) and lines[i].startswith('|'):
                cells = [c.strip() for c in lines[i].strip().strip('|').split('|')]
                if not all(re.fullmatch(r':?-{2,}:?', c) for c in cells):
                    rows.append(cells)
                i += 1
            head, body = rows[0], rows[1:]
            out.append('<table><tr>' + ''.join('<th>%s</th>' % inline(c) for c in head) + '</tr>' +
                       ''.join('<tr>' + ''.join('<td>%s</td>' % inline(c) for c in r) + '</tr>' for r in body) + '</table>')
            continue
        if ln.startswith('>'):
            quote = []
            while i < len(lines) and lines[i].startswith('>'):
                quote.append(lines[i][1:].strip())
                i += 1
            paras = ' '.join(x if x else '\n' for x in quote).split('\n')
            out.append('<blockquote>%s</blockquote>' % ''.join('<p>%s</p>' % inline(x.strip()) for x in paras if x.strip()))
            continue
        if ln.startswith('```'):
            i += 1
            code = []
            while i < len(lines) and not lines[i].startswith('```'):
                code.append(lines[i])
                i += 1
            i += 1
            out.append('<pre>%s</pre>' % html.escape('\n'.join(code)))
            continue
        m = re.match(r'(#{1,4})\s+(.*)', ln)
        if m:
            n = len(m.group(1))
            out.append('<h%d>%s</h%d>' % (n, inline(m.group(2)), n))
            i += 1
            continue
        if re.match(r'(\d+\.|-)\s', ln):
            tag = 'ol' if ln[0].isdigit() else 'ul'
            items = []
            while i < len(lines) and re.match(r'(\d+\.|-)\s', lines[i]):
                items.append(re.sub(r'^(\d+\.|-)\s+', '', lines[i]))
                i += 1
            out.append('<%s>%s</%s>' % (tag, ''.join('<li>%s</li>' % inline(x) for x in items), tag))
            continue
        para = []
        while i < len(lines) and lines[i].strip() and not re.match(r'(#{1,4}\s|\||\d+\.\s|-\s|>|```)', lines[i]):
            para.append(lines[i].strip())
            i += 1
        out.append('<p>%s</p>' % inline(' '.join(para)))
    return '\n'.join(out)


ANSWERS_CSS = '''
@page { size: A4; margin: 9mm 10mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, "SF Pro Text", "Segoe UI", Roboto, Arial, sans-serif; color: #0d1217; font-size: 8.7pt; line-height: 1.32; margin: 0; }
h2 { font-size: 15pt; letter-spacing: -0.02em; margin: 0 0 1.2mm; }
h2 + p { color: #4d5862; margin: 0 0 2mm; }
h3 { font-size: 10pt; margin: 2.6mm 0 1mm; padding: 0.5mm 2.6mm; background: #c8f25a; border-radius: 99px; display: inline-block; }
p { margin: 0.8mm 0; }
table { width: 100%; border-collapse: collapse; margin: 0.8mm 0 1.6mm; }
th { text-align: left; font-weight: 650; color: #4d5862; border-bottom: 1px solid #cfd6db; padding: 0.9mm 1.6mm; }
td { vertical-align: top; border-bottom: 1px solid #e7ecef; padding: 0.9mm 1.6mm; }
td:first-child { font-weight: 650; width: 28%; }
ul, ol { margin: 0.6mm 0 1.2mm; padding-left: 4.5mm; }
li { margin-bottom: 0.5mm; }
code { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 8pt; background: #eef1f3; padding: 0 1mm; border-radius: 1mm; }
'''


def answers_html(v, closed):
    md = open(MD, encoding='utf-8').read()
    a, b = '<!-- шпаргалка -->', '<!-- /шпаргалка -->'
    if a not in md or b not in md:
        sys.exit('СТОП: в docs/team/pitch.md нет меток <!-- шпаргалка --> … <!-- /шпаргалка -->')
    part = md[md.index(a) + len(a):md.index(b)]
    for k, t in tokens(v, closed).items():
        part = part.replace(k, t)
    left = re.findall(r'\[[а-яё ]+\]', part)
    if left:
        say('ВНИМАНИЕ: в шпаргалке остались незнакомые метки:', ', '.join(sorted(set(left))))
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>Насквозь — шпаргалка</title><style>' +
            ANSWERS_CSS + '</style></head><body>' + md_to_html(part) + '</body></html>')


DOC_CSS = '''
@page { size: A4; margin: 12mm 13mm 13mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, "SF Pro Text", "Segoe UI", Roboto, Arial, sans-serif; color: #0d1217; font-size: 9.6pt; line-height: 1.42; margin: 0; }
h1 { font-size: 19pt; letter-spacing: -0.02em; margin: 0 0 3mm; }
h2 { font-size: 13pt; margin: 6mm 0 2mm; padding-bottom: 1mm; border-bottom: 2px solid #c8f25a; break-after: avoid; }
h3 { font-size: 11pt; margin: 4mm 0 1.5mm; break-after: avoid; }
p { margin: 1.2mm 0 2mm; }
table { width: 100%; border-collapse: collapse; margin: 1.5mm 0 3mm; font-size: 9pt; }
tr { break-inside: avoid; }
th { text-align: left; font-weight: 650; color: #4d5862; border-bottom: 1px solid #cfd6db; padding: 1.2mm 1.8mm; }
td { vertical-align: top; border-bottom: 1px solid #e7ecef; padding: 1.2mm 1.8mm; }
ul, ol { margin: 1mm 0 2.5mm; padding-left: 5mm; } li { margin-bottom: 1mm; }
blockquote { margin: 2mm 0 2.5mm; padding: 2.5mm 4mm; background: #f3f8e4; border-left: 3px solid #a9dc2e; border-radius: 2mm; font-size: 11pt; line-height: 1.5; break-inside: avoid; }
blockquote p { margin: 0 0 1.5mm; } blockquote p:last-child { margin: 0; }
code, pre { font-family: ui-monospace, Menlo, Consolas, monospace; font-size: 8.4pt; background: #eef1f3; border-radius: 1mm; }
code { padding: 0 1mm; } pre { padding: 2mm 3mm; white-space: pre-wrap; }
'''
DOCS = [('script.md', 'naskvoz-scenariy.pdf', 'Насквозь — питч на двоих'),
        ('brief.md', 'naskvoz-o-proekte.pdf', 'Насквозь — всё о проекте')]


def doc_html(md_path, title):
    md = open(md_path, encoding='utf-8').read()
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>%s</title><style>%s</style></head><body>%s</body></html>'
            % (html.escape(title), DOC_CSS, md_to_html(md)))


# ---------------------------------------------------------------- Chrome

def chrome():
    for p in ('/Applications/Google Chrome.app/Contents/MacOS/Google Chrome',
              '/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge',
              '/Applications/Chromium.app/Contents/MacOS/Chromium',
              r'C:\Program Files\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Google\Chrome\Application\chrome.exe',
              r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe'):
        if os.path.exists(p):
            return p
    for n in ('google-chrome', 'google-chrome-stable', 'chromium', 'chromium-browser', 'microsoft-edge'):
        if shutil.which(n):
            return shutil.which(n)
    sys.exit('СТОП: не нашёл Chrome или Edge — PDF печатается ими.')


def file_url(path, query=''):
    from urllib.request import pathname2url
    return 'file:' + pathname2url(os.path.abspath(path)) + query


def run_chrome(args, profile):
    cmd = [chrome(), '--headless=new', '--disable-gpu', '--hide-scrollbars', '--no-first-run', '--no-default-browser-check',
           '--user-data-dir=' + profile, '--force-device-scale-factor=1', '--virtual-time-budget=6000'] + args
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return r


def print_pdf(url, out, profile):
    if os.path.exists(out):
        os.remove(out)
    run_chrome(['--no-pdf-header-footer', '--print-to-pdf-no-header', '--print-to-pdf=' + out, url], profile)
    if not os.path.exists(out) or os.path.getsize(out) < 1000:
        sys.exit('СТОП: Chrome не напечатал %s' % out)
    say('готово:', os.path.relpath(out, ROOT), '(%.1f МБ)' % (os.path.getsize(out) / 1e6))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--closed', action='store_true', help='вписать числа из closed_run/details/summary.json')
    ap.add_argument('--force', action='store_true', help='с --closed: не проверять, что это не открытые данные')
    ap.add_argument('--errors', type=int, default=0, help='с --closed: сколько ошибок нашёл validate.py (обычно 0)')
    ap.add_argument('--png', action='store_true', help='снимки слайдов в mockups/pitch-N.png')
    ap.add_argument('--time', action='store_true', help='замер текста питча голосом (macOS)')
    a = ap.parse_args()

    if a.closed:
        fill_from_summary(a.force, a.errors)
    v, closed = values_now()
    say('числа:', 'закрытый прогон' if closed else 'ОТКРЫТЫЕ данные (closed.js пуст)',
        '· раскрой %s %%, потолок %s %%' % (num(v['cut_share'], 2), num(v['cut_bound'], 2)))

    slides = speech(v, closed)
    update_md(slides)
    if a.time:
        time_speech(slides)

    profile = tempfile.mkdtemp(prefix='naskvoz-chrome-')
    try:
        print_pdf(file_url(DECK, '?print'), PDF_DECK, profile)
        tmp = os.path.join(profile, 'answers.html')
        open(tmp, 'w', encoding='utf-8').write(answers_html(v, closed))
        print_pdf(file_url(tmp), PDF_ANSWERS, profile)
        for name, pdf, title in DOCS:
            src = os.path.join(ROOT, 'docs', 'team', name)
            if os.path.exists(src):
                tmp = os.path.join(profile, name + '.html')
                open(tmp, 'w', encoding='utf-8').write(doc_html(src, title))
                print_pdf(file_url(tmp), os.path.join(HERE, pdf), profile)
        if a.png:
            for i in range(1, len(slides) + 1):
                out = os.path.join(ROOT, 'mockups', 'pitch-%d.png' % i)
                run_chrome(['--window-size=1920,1080', '--screenshot=' + out, file_url(DECK, '?preview#%d' % i)], profile)
                say('снимок:', os.path.relpath(out, ROOT))
    finally:
        shutil.rmtree(profile, ignore_errors=True)


if __name__ == '__main__':
    main()
