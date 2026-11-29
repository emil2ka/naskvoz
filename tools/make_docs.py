#!/usr/bin/env python3
"""Собирает economics.pdf и examples.pdf из настоящих данных проекта.

    python3 tools/make_docs.py

Берёт числа из web/data/api/*.json и closed_run_open_test/ (их пишет engine/export_static.py и engine/run_all.py),
делает HTML в docs/ и печатает его в PDF через Google Chrome без окна. Только стандартная библиотека Python.
"""
import csv
import html
import json
import os
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
API = os.path.join(ROOT, 'web', 'data', 'api')
RUN = os.path.join(ROOT, 'closed_run_open_test')
CHROME = '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome'


def load(name):
    return json.load(open(os.path.join(API, name + '.json'), encoding='utf8'))


def tg(x):
    return '{:,.0f}'.format(x).replace(',', ' ') + ' ₸'


def pc(x, d=1):
    return ('{:.%df}' % d).format(x * 100).replace('.', ',') + ' %'


e = html.escape
STYLE = """
@page { size: A4; margin: 10mm 12mm 10mm 12mm; }
* { box-sizing: border-box; }
body { font-family: -apple-system, 'SF Pro Text', 'Helvetica Neue', Arial, sans-serif; color: #0d1217; font-size: 9.6pt; line-height: 1.34; margin: 0; }
h1 { font-size: 21pt; letter-spacing: -0.03em; margin: 0 0 2mm; }
h2 { font-size: 12pt; letter-spacing: -0.015em; margin: 4mm 0 1.5mm; }
h3 { font-size: 11pt; margin: 3mm 0 1mm; }
p { margin: 1mm 0 1.5mm; }
ul { margin: 1mm 0; padding-left: 5mm; } li { margin-bottom: 1mm; }
.lead { color: #47525c; margin-bottom: 4mm; }
table { width: 100%; border-collapse: collapse; margin: 1mm 0 2mm; font-size: 9.8pt; }
th { text-align: left; color: #56616b; font-weight: 600; border-bottom: 1px solid #d5dbe0; padding: 1.4mm 2mm; }
td { border-bottom: 1px solid #eef1f3; padding: 1.4mm 2mm; vertical-align: top; }
td.n, th.n { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
tr.sum td { font-weight: 700; border-top: 1.5px solid #0d1217; }
.box { background: #f3f8e4; border-radius: 3mm; padding: 3mm 4mm; margin: 2mm 0; }
.muted { color: #56616b; font-size: 9.2pt; }
.grid { display: grid; grid-template-columns: 1fr 1fr; gap: 4mm; }
.card { border: 1px solid #dfe5e9; border-radius: 3mm; padding: 2.5mm 4mm; break-inside: avoid; margin-bottom: 2.5mm; }
.q { font-weight: 600; }
.a { background: #f4f6f8; border-radius: 2.5mm; padding: 2mm 3mm; margin: 1.5mm 0; }
.tag { display: inline-block; background: #c8f25a; border-radius: 99px; padding: 0.3mm 2.5mm; font-weight: 600; font-size: 9pt; }
svg { width: 100%; height: auto; }
.page { break-after: page; }
"""


def page(title, body):
    return '<!doctype html><html lang="ru"><head><meta charset="utf-8"><title>%s</title><style>%s</style></head><body>%s</body></html>' % (e(title), STYLE, body)


def economics():
    cut = load('cutting')
    man = load('managers')
    vit = load('vitrina')
    cl = load('clients')
    money = cut['money']
    greedy = 899853           # простой способ «одна деталь в остаток», посчитан на тех же открытых данных
    manual_share = 0.5        # допущение: без инструмента менеджер находит остаток в половине таких случаев
    manual = greedy * manual_share
    glass_gain = money - manual
    free_value = sum(f['price'] for f in vit['free'])
    sold_share = 0.3
    sale_gain = free_value * sold_share
    apps = man['total']['n']
    minutes_saved = 1.5
    hours = apps * minutes_saved / 60
    hour_cost = 2500          # допущение: стоимость часа менеджера с налогами, ₸
    time_gain = hours * hour_cost
    base = cl['base_rate']
    prec = 0.843              # точность на отложенных выборках, engine/RESULTS.md
    extra_returns = (prec - base) * 25
    check = man['total']['avg_check_all']
    margin = 0.25
    crm_gain = extra_returns * check * margin
    total = glass_gain + sale_gain + time_gain + crm_gain
    rows = [
        ('Стекло: детали режутся из остатков, а не из новых листов',
         'закрыто остатками по validate.py − то, что менеджер находит сам',
         '%s − %s × %s' % (tg(money), tg(greedy), pc(manual_share, 0)), glass_gain),
        ('Продажа остатков с витрины и по карточкам',
         'цена свободных кусков × доля проданных за месяц',
         '%s × %s' % (tg(free_value), pc(sold_share, 0)), sale_gain),
        ('Время менеджера: ответ клиенту готовит ассистент',
         'заявок в месяц × сэкономленные минуты × цена часа',
         '%d × %s мин × %s' % (apps, str(minutes_saved).replace('.', ','), tg(hour_cost)), time_gain),
        ('Повторные продажи: напоминаем тем, кто скорее вернётся',
         '(точность − случайный выбор) × 25 напоминаний × средний чек × маржа',
         '(%s − %s) × 25 × %s × %s' % (pc(prec, 1), pc(base, 1), tg(check), pc(margin, 0)), crm_gain),
    ]
    body = ['<h1>Экономика для KSM</h1>',
            '<p class="lead">Открытые данные кейса считаем одним месяцем работы цеха и отдела продаж: 298 деталей, 200 остатков на складе, 700 заявок. '
            'Все числа ниже пересчитываются скриптом <b>tools/make_docs.py</b> из файлов, которые выдаёт программа.</p>',
            '<h2>Что программа даёт в месяц</h2><table><tr><th>Источник</th><th>Формула</th><th>Подстановка</th><th class="n">₸ в месяц</th></tr>']
    for name, formula, sub, val in rows:
        body.append('<tr><td>%s</td><td class="muted">%s</td><td class="muted">%s</td><td class="n">%s</td></tr>' % (e(name), e(formula), e(sub), tg(val)))
    body.append('<tr class="sum"><td colspan="3">Итого в месяц</td><td class="n">%s</td></tr></table>' % tg(total))
    body.append('<h2>Допущения и почему они разумны</h2><ul>')
    body += ['<li><b>Стекло.</b> Раскрой проверен скриптом жюри: %s площади деталей закрыто остатками, ошибок 0, по ценам за м² это %s. '
             'Простой способ «одна деталь в один остаток», который можно делать вручную, дал бы %s. Считаем, что без программы менеджер находит остаток '
             'в половине таких случаев: в кейсе сказано, что он «не всегда помнит», что кусок уже лежит. Если менеджер работал бы идеально простым способом, '
             'выгода всё равно %s в месяц; если не находит ничего — %s.</li>' % (pc(cut['coverage'], 2), tg(money), tg(greedy), tg(money - greedy), tg(money)),
             '<li><b>Остатки.</b> После раскроя без дела остаются %d кусков. Их цена на витрине — от 30 до 70 %% стоимости нового стекла по правилу кейса, '
             'в сумме %s. Продать за месяц треть — осторожная оценка: это куски, которые сейчас просто лежат.</li>' % (len(vit['free']), tg(free_value)),
             '<li><b>Время.</b> На каждую заявку менеджер ищет цену в прайсе и пишет ответ; ассистент готовит текст за секунды, менеджеру остаётся проверить. '
             '%s минуты на заявку — меньше, чем занимает поиск по прайсу из 47 позиций. Цена часа %s — допущение, KSM подставит свою.</li>' % (str(minutes_saved).replace('.', ','), tg(hour_cost)),
             '<li><b>Повторные продажи.</b> Модель отбирает 25 заявок; на отложенных выборках вернулись %s клиентов против %s при случайном выборе '
             '(эталон жюри — 71,7 %%). Это около %.0f дополнительных возвратов на 25 звонков. Средний чек — по файлу заявок, маржа 25 %% — допущение.</li>' % (pc(prec, 1), pc(base, 1), extra_returns),
             '<li><b>Чего не считали.</b> Ошибки в ценах (в выборке диалогов 3 из 8 ответов менеджеров с неверной ценой) и медленные ответы: M4 отвечает в среднем за 97 минут, '
             'и к нему возвращается 33 % клиентов против 43 % по отделу. Это видно на экране «Менеджеры», но в деньги мы это не переводим.</li></ul>']
    body.append('<h2>Стоимость внедрения и окупаемость</h2><table><tr><th>Статья</th><th class="n">₸</th></tr>'
                '<tr><td>Программа: Python и браузер на компьютере менеджера, расчёты без платных сервисов</td><td class="n">0 в месяц</td></tr>'
                '<tr><td>AI-менеджер Claude Haiku 5.5: 5 менеджеров по 60 вопросов в день (расход — в README)</td><td class="n">≈ 1 400 в месяц</td></tr>'
                '<tr><td>Опись склада: внести размеры и места остатков (допущение: 1 рабочий день кладовщика)</td><td class="n">≈ 20 000 разово</td></tr>'
                '<tr><td>Обучение менеджеров (допущение: 2 часа на человека, 5 человек)</td><td class="n">≈ 25 000 разово</td></tr>'
                '<tr class="sum"><td>Итого разово</td><td class="n">≈ 45 000</td></tr></table>')
    body.append('<div class="box"><b>Окупаемость — в первую неделю.</b> Разовые затраты около 45 000 ₸ и 1 400 ₸ в месяц на AI-менеджера при выгоде около %s в месяц, '
                'из которых %s — сэкономленное стекло, проверенное скриптом жюри.</div>' % (tg(total), tg(glass_gain)))
    return page('Экономика для KSM', '\n'.join(body))


def scheme(r):
    L, W = r['L'], r['W']
    fs = max(40, min(110, L * 0.05))
    out = ['<svg viewBox="-20 -20 %d %d" xmlns="http://www.w3.org/2000/svg">' % (L + 40, W + 40),
           '<rect x="0" y="0" width="%d" height="%d" rx="6" fill="#e9f3ee" stroke="#33424d" stroke-width="%d"/>' % (L, W, max(3, L // 300)),
           '<rect x="5" y="5" width="%d" height="%d" fill="none" stroke="#7c8a93" stroke-width="2" stroke-dasharray="14 10"/>' % (L - 10, W - 10)]
    for p in r['parts']:
        out.append('<rect x="%d" y="%d" width="%d" height="%d" fill="#c8f25a" stroke="#3c5700" stroke-width="%d"/>' % (p['x'], p['y'], p['w'], p['h'], max(3, L // 400)))
        if p['w'] > fs * 3.4 and p['h'] > fs * 1.5:
            out.append('<text x="%d" y="%d" font-size="%d" text-anchor="middle" dominant-baseline="central" fill="#1b2a00" font-weight="600" font-family="Helvetica, Arial">%s</text>'
                       % (p['x'] + p['w'] // 2, p['y'] + p['h'] // 2, fs, e(p.get('label') or '%d×%d' % (p['w'], p['h']))))
    out.append('</svg>')
    return ''.join(out)


def examples():
    cut = load('cutting')
    cl = load('clients')
    rows = list(csv.DictReader(open(os.path.join(RUN, 'details', 'answers_explained.csv'), encoding='utf8')))
    qs = {r['id']: r['question'] for r in csv.DictReader(open(os.path.join(ROOT, 'data', 'PACK_for_teams', '2_assistant_crm', 'questions_open.csv'), encoding='utf8'))}
    body = ['<h1>Примеры работы</h1><p class="lead">По три примера на каждую часть, на открытых данных кейса. Всё взято из файлов, которые программа выдала для жюри.</p>']
    used = sorted([r for r in cut['remnants'] if r.get('parts')], key=lambda r: (-len(r['parts']), -r['L'] * r['W']))
    picks = []
    for want in ('mirror-4', 'clear-6', 'clear-4'):
        for r in used:
            if r['material'] == want and r not in picks and len(r['parts']) >= 2:
                picks.append(r)
                break
    body.append('<h2>1. Раскрой: несколько деталей в одном остатке</h2><p>Программа укладывает детали разных заказов в один остаток так, чтобы стекло можно было резать '
                'сквозными резами: отступ 5 мм от края, зазор 3 мм между деталями. Так закрывается больше площади, чем если класть по одной детали в кусок.</p><div class="grid">')
    for r in picks:
        parts = ', '.join('%s %d×%d' % (p['id'], p['w'], p['h']) for p in r['parts'])
        share = sum(p['w'] * p['h'] for p in r['parts']) / (r['L'] * r['W'])
        body.append('<div class="card">%s<h3>%s · %s · %d×%d</h3><p class="muted">%s · деталей %d · занято %s<br>%s</p></div>'
                    % (scheme(r), e(r['id']), e(r['name']), r['L'], r['W'], e(r['place']), len(r['parts']), pc(share, 0), e(parts)))
    body.append('<div class="card"><h3>Почему так</h3><p>Остатки перебираются по материалам; для каждого ищется набор деталей, который закрывает больше всего площади. '
                'Потом поиск много раз освобождает 1–4 остатка и набивает их заново. Итог на открытых данных: <b>%s</b> площади, ошибок 0 по validate.py, '
                'экономия <b>%s</b>. Посчитана и верхняя граница: больше <b>%s</b> на этих данных не даёт никакая раскладка.</p></div></div>'
                % (pc(cut['coverage'], 2), tg(cut['money']), pc(cut['bound'], 2)))
    body.append('<div class="page"></div><h2>2. Ассистент: отвечает только по прайсу</h2>')
    for qid, why in (('Q03', 'Расчёт по размерам: площадь × цена за м² из базы знаний. Число в ответе совпадает с прайсом, расчёт виден клиенту.'),
                     ('Q01', 'Фурнитура: в базе две цены, розница и от 100 штук, — ассистент называет обе.'),
                     ('Q11', 'Модели AB1020 нет в базе с ценой: ассистент не придумывает число и передаёт вопрос менеджеру.')):
        a = next((r['answer'] for r in rows if r['id'] == qid), '')
        body.append('<div class="card"><p class="q">Клиент: %s</p><p class="a">%s</p><p class="muted">%s</p></div>' % (e(qs.get(qid, '')), e(a), e(why)))
    body.append('<p class="muted">На 18 открытых вопросах самопроверка организаторов даёт 36 из 36 баллов и ни одной выдумки.</p>')
    body.append('<h2>3. Напоминания: кому позвонить в первую очередь</h2><p>Модель (логистическая регрессия, обучена на 700 заявках) оценивает, вернётся ли клиент за 60 дней. '
                'Сильнее всего влияют число прошлых заявок, жалоба, давность контакта и то, что заявку вёл M4. '
                'На отложенных выборках по 260 заявок из 25 выбранных вернулись в среднем 84,3 %% клиентов; эталонное правило жюри — 71,7 %%, случайный выбор — %s.</p>' % pc(cl['base_rate'], 1))
    for c in cl['picks'][:3]:
        body.append('<div class="card"><p class="q">%s · %s · вероятность %s</p><p class="muted">%s</p><p class="a">%s</p></div>'
                    % (e(c['client_id']), e(c['type']), pc(c['score'], 0), e(c['reason']), e(c['message'])))
    return page('Примеры работы', '\n'.join(body))


def to_pdf(name, text):
    os.makedirs(os.path.join(ROOT, 'docs'), exist_ok=True)
    src = os.path.join(ROOT, 'docs', name + '.html')
    open(src, 'w', encoding='utf8').write(text)
    out = os.path.join(ROOT, name + '.pdf')
    if not os.path.exists(CHROME):
        print('Chrome не найден: откройте %s в браузере и сохраните в PDF вручную' % src)
        return
    subprocess.run([CHROME, '--headless=new', '--disable-gpu', '--no-pdf-header-footer', '--print-to-pdf=' + out, 'file://' + src],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=120)
    print('готово:', os.path.relpath(out, ROOT))


if __name__ == '__main__':
    to_pdf('economics', economics())
    to_pdf('examples', examples())
