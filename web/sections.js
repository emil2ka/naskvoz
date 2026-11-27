// Разделы экрана менеджера: склад, раскрой, клиенты, менеджеры и закрытый прогон.
// Открываются стеклянным листом поверх цеха; переключатель вкладок — стеклянная капля, как в iOS.
// Внутри листа минимум слов: главная цифра, значки с иконками, пояснения спрятаны за кнопку «i».
// Лист листается, поэтому кнопкам внутри не нужен data-glass: там только CSS-стекло (sections.css).
import { getJSON, post, download } from './api.js';
import { money, reduced, spring } from './stage.js';

const $ = (id) => document.getElementById(id);
function h(tag, attrs, ...kids) {
  const n = document.createElement(tag);
  if (attrs) for (const [k, v] of Object.entries(attrs)) {
    if (v == null || v === false) continue;
    if (k === 'class') n.className = v;
    else if (k.startsWith('on') && typeof v === 'function') n.addEventListener(k.slice(2), v);
    else n.setAttribute(k, v === true ? '' : v);
  }
  for (const c of kids.flat(Infinity)) if (c != null && c !== false) n.append(c instanceof Node ? c : String(c));
  return n;
}
const pct = (x, d = 1) => (x == null || isNaN(x) ? '—' : (x * 100).toFixed(d).replace('.', ',') + ' %');
const num = (x, d = 0) => (x == null || isNaN(x) ? '—' : Number(x).toFixed(d).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, ' '));
const plural = (n, one, few, many) => { const a = Math.abs(n) % 100, b = a % 10; return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many; };
const SVG = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v); return n; };
const FILL = { 'clear-4': '#e3f7ef', 'clear-6': '#d6f3e8', 'clear-8': '#c8eee0', 'grey-8': '#c3c9cf', 'bronze-8': '#e6cfae', 'mirror-4': '#e9eef1', 'temp-4': '#e1ebfb', 'temp-6': '#d6e4fa' };

/* ---------- мелкие детали разметки ---------- */
// иконка из спрайта icons.js
function ic(name, cls) {
  const s = svg('svg', { class: 'ic' + (cls ? ' ' + cls : ''), 'aria-hidden': 'true' });
  s.append(svg('use', { href: '#i-' + name }));
  return s;
}
// кнопка: иконка и одно-два слова
const btn = (icon, label, cls = 'ghost', attrs) => h('button', { type: 'button', class: 'btn sx ' + cls, ...attrs }, ic(icon), label != null ? h('span', null, label) : null);
const setLabel = (b, text) => { const s = b.querySelector('span'); if (s) s.textContent = text; };
const setIcon = (b, name) => { const u = b.querySelector('use'); if (u) u.setAttribute('href', '#i-' + name); };
// круглая кнопка-иконка: подпись только для экранного диктора и во всплывающей подсказке
const ibtn = (icon, label, cls, attrs) => h('button', { type: 'button', class: 'ibtn' + (cls ? ' ' + cls : ''), 'aria-label': label, title: label, ...attrs }, ic(icon));
// значок: иконка и короткое значение
const badge = (icon, text, cls, title) => h('span', { class: 'badge' + (cls ? ' ' + cls : ''), title }, icon ? ic(icon) : null, h('span', null, text));
const swatch = (mat) => h('i', { class: 'sw', style: 'background:' + (FILL[mat] || '#eef'), 'aria-hidden': 'true' });

// пояснение за кнопкой «i»: возвращает [кнопка, раскрывающийся текст]
let infoSeq = 0;
function info(text, label = 'Пояснение') {
  const id = 'sx-info-' + (++infoSeq);
  const pop = h('div', { class: 'info-pop', id, hidden: true }, text);
  const b = ibtn('info', label, 'info', { 'aria-expanded': 'false', 'aria-controls': id });
  b.addEventListener('click', () => {
    const open = pop.hidden;
    pop.hidden = !open; b.setAttribute('aria-expanded', String(open));
    if (open) { pop.classList.remove('page-in'); void pop.offsetWidth; pop.classList.add('page-in'); }
  });
  return [b, pop];
}

async function copyText(text, b) {
  let ok = false;
  try { await navigator.clipboard.writeText(text); ok = true; } catch {
    // запасной путь для старых браузеров и страниц без разрешения на буфер обмена
    const t = h('textarea', { class: 'sr', readonly: true }); t.value = text; document.body.append(t); t.select();
    try { ok = document.execCommand('copy'); } catch { ok = false; }
    t.remove();
  }
  const label = b.getAttribute('aria-label');
  b.replaceChildren(ic(ok ? 'check' : 'circle-x')); b.classList.toggle('done', ok);
  b.setAttribute('aria-label', ok ? 'Скопировано' : 'Не удалось скопировать');
  setTimeout(() => { b.replaceChildren(ic('copy')); b.classList.remove('done'); b.setAttribute('aria-label', label); }, 1500);
  return ok;
}
function readFile(file) { return new Promise((ok, fail) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = fail; r.readAsText(file, 'utf-8'); }); }
function noServer(what) {
  return h('div', { class: 'empty' }, ic('circle-alert', 'big'), h('b', null, 'Нет данных: ' + what), h('span', null, 'Запустите python3 run.py'));
}

export function initSections({ st, app }) {
  const sheet = $('sheet'), nav = $('tabs'), lens = $('tab-lens');
  const tabs = [...nav.querySelectorAll('[data-view]')];
  const cache = {};
  const data = async (name, fresh) => { if (fresh || !(name in cache)) cache[name] = await getJSON(name); return cache[name]; };
  let view = 'request', renderId = 0, lensTween = null;

  /* ---------- стеклянная капля под активной вкладкой ---------- */
  const placeLens = (x, w) => { lens.style.left = x.toFixed(1) + 'px'; lens.style.width = w.toFixed(1) + 'px'; };
  function moveLens(btn, instant) {
    if (!btn) return;
    const nr = nav.getBoundingClientRect(), br = btn.getBoundingClientRect();
    const tx = br.left - nr.left, tw = br.width;
    const fx = parseFloat(lens.style.left), fw = parseFloat(lens.style.width);
    if (lensTween) { const i = st.tweens.indexOf(lensTween); if (i >= 0) st.tweens.splice(i, 1); lensTween = null; }
    if (instant || reduced || isNaN(fx)) { placeLens(tx, tw); lens.dataset.glass = 'accent'; st.invalidateGlass(); return; }
    const dist = Math.abs(tx - fx);
    lens.dataset.glass = 'clear';                       // пока капля летит, она прозрачная линза
    setTimeout(() => { if (lensTween) lens.dataset.glass = 'accent'; }, 330);
    lensTween = st.tweenGlass(0.7, (k) => {
      const bulge = Math.max(0, Math.sin(Math.min(k, 1) * Math.PI)) * Math.min(40, dist * 0.25);
      placeLens(fx + (tx - fx) * k - bulge / 2, fw + (tw - fw) * k + bulge);
    }, () => { placeLens(tx, tw); lens.dataset.glass = 'accent'; lensTween = null; }, spring);
  }
  new ResizeObserver(() => moveLens(tabs.find((t) => t.dataset.view === view), true)).observe(nav);

  /* ---------- лист раздела ---------- */
  // Старое содержимое уходит сразу, новое проявляется прозрачностью. Данные из кэша отдаются в том же кадре;
  // скелет показывается, только если настоящая загрузка длится дольше 150 мс.
  function render(fresh, animate = true) {
    const id = ++renderId;
    let done = false;
    if (animate) sheet.replaceChildren();
    const skeleton = setTimeout(() => {
      if (done || id !== renderId) return;
      sheet.replaceChildren(h('div', { class: 'skeleton page-in', 'aria-label': 'Загружаю' }, h('i'), h('i'), h('i'), h('i')));
    }, 150);
    const put = (node) => {
      done = true; clearTimeout(skeleton);
      if (id !== renderId) return;
      if (animate) node.classList.add('page-in');
      sheet.replaceChildren(node); st.invalidateGlass();
    };
    VIEWS[view](fresh).then(put).catch((e) => put(h('div', { class: 'empty' }, ic('circle-alert', 'big'), h('b', null, 'Ошибка'), h('span', null, e.message))));
  }
  function show(name) {
    if (name === view && (name === 'request' || !sheet.hidden)) return;
    view = name;
    tabs.forEach((t) => { const on = t.dataset.view === name; t.classList.toggle('on', on); if (on) t.setAttribute('aria-current', 'page'); else t.removeAttribute('aria-current'); });
    const btn = tabs.find((t) => t.dataset.view === name);
    // на телефоне вкладки листаются вбок: активная всегда видна целиком
    if (btn && nav.scrollWidth > nav.clientWidth) {
      const l = btn.offsetLeft - 8, r = btn.offsetLeft + btn.offsetWidth + 8;
      if (l < nav.scrollLeft) nav.scrollLeft = l; else if (r > nav.scrollLeft + nav.clientWidth) nav.scrollLeft = r - nav.clientWidth;
    }
    moveLens(btn);
    app.setRequestVisible(name === 'request');
    if (name === 'request') { sheet.hidden = true; renderId++; return; }
    const appearing = sheet.hidden;
    sheet.hidden = false; sheet.scrollTop = 0;
    if (appearing) st.fadeIn(sheet);
    render(false);
  }
  tabs.forEach((t) => t.addEventListener('click', () => show(t.dataset.view)));

  // загрузка CSV: проверяется сервером по заголовкам
  function uploadButton(kind, label, title, after) {
    const input = h('input', { type: 'file', accept: '.csv,text/csv', class: 'sr', tabindex: '-1', 'aria-hidden': 'true' });
    const b = btn('upload', label, 'ghost', { title, 'aria-label': title });
    b.addEventListener('click', () => input.click());
    input.addEventListener('change', async () => {
      const f = input.files[0]; if (!f) return;
      b.disabled = true; setLabel(b, '…');
      try { const r = await post('upload', { kind, csv: await readFile(f) }); app.toast('Загружено строк: ' + r.rows); if (after) await after(); }
      catch (e) { app.toast(e.message); }
      b.disabled = false; setLabel(b, label); input.value = '';
    });
    return h('span', { class: 'up' }, b, input);
  }
  // шапка раздела: заголовок, значки с главными цифрами, «i»; справа кнопки. Пояснение раскрывается под шапкой.
  function head(title, badges, note, ...actions) {
    const [ib, pop] = note ? info(note) : [null, null];
    return [h('div', { class: 'sx-head' },
      h('div', { class: 'sx-title' }, h('h1', null, title), ib, badges),
      actions.length ? h('div', { class: 'sx-actions' }, actions) : null), pop];
  }
  const h2 = (icon, title, count, note) => {
    const [ib, pop] = note ? info(note) : [null, null];
    return [h('h2', { class: 'sx-h2' }, ic(icon), h('span', null, title), count == null ? null : count instanceof Node ? count : h('span', { class: 'count' }, count), ib), pop];
  };

  /* ---------- Склад ---------- */
  const stockState = { filter: 'all', query: '' };   // фильтр и поиск переживают перерисовку после «Добавить»/«Убрать»
  async function viewStock() {
    const M = app.materials, S = app.short, rows = app.stock();
    const total = rows.reduce((s, r) => s + r[2] * r[3] / 1e6 * M[r[1]].price, 0);
    const field = (label, input, unit) => h('label', { class: 'fld' }, h('span', null, label), h('span', { class: 'fld-in' }, input, unit ? h('i', null, unit) : null));
    const form = h('form', { class: 'add-row', hidden: true, 'aria-label': 'Новый остаток' },
      field('Материал', h('select', { name: 'material' }, Object.keys(M).map((k) => h('option', { value: k }, S[k] || M[k].name)))),
      field('Длина', h('input', { name: 'L', type: 'number', min: '50', max: '3210', value: '600', required: true, inputmode: 'numeric' }), 'мм'),
      field('Ширина', h('input', { name: 'W', type: 'number', min: '50', max: '2250', value: '400', required: true, inputmode: 'numeric' }), 'мм'),
      h('label', { class: 'tog' }, h('input', { name: 'defect', type: 'checkbox' }), ic('triangle-alert'), h('span', null, 'Скол')),
      h('button', { type: 'submit', class: 'btn sx lime' }, ic('check'), h('span', null, 'Положить')));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = new FormData(form), L = +f.get('L'), W = +f.get('W');
      try {
        const r = await post('stock/add', { material: f.get('material'), L: Math.max(L, W), W: Math.min(L, W), defect: f.get('defect') ? 1 : 0 });
        const x = r.remnant;
        app.addRemnant([x.id, x.material, x.L, x.W, x.defect, x.rack, x.cell, x.age || 0]);
        app.toast(x.id + ' → стеллаж ' + x.rack + ', ячейка ' + x.cell);
        delete cache.vitrina; render(true, false);
      } catch (err) { app.toast(err.message); }
    });
    const addBtn = btn('plus', 'Добавить', 'lime', { 'aria-expanded': 'false' });
    addBtn.addEventListener('click', () => { form.hidden = !form.hidden; addBtn.setAttribute('aria-expanded', String(!form.hidden)); if (!form.hidden) form.querySelector('select').focus(); });

    const search = h('input', { type: 'search', placeholder: 'R017, 600×400, C', 'aria-label': 'Поиск по складу', value: stockState.query });
    const body = h('tbody');
    function fill() {
      const q = stockState.query.toLowerCase().replace(/[xх*]/g, '×').trim();
      const list = rows.filter((r) => (stockState.filter === 'all' || r[1] === stockState.filter)
        && (!q || (r[0] + ' ' + r[2] + '×' + r[3] + ' ' + r[5] + ' стеллаж ' + r[5] + ' ' + (S[r[1]] || '')).toLowerCase().includes(q)));
      body.replaceChildren(...list.map((r) => {
        const look = ibtn('eye', 'Показать ' + r[0] + ' в цехе');
        look.addEventListener('click', () => app.focusRemnant(r[0]));
        const del = ibtn('trash', 'Убрать ' + r[0] + ' со склада', 'danger');
        del.addEventListener('click', async () => {
          del.disabled = true;
          try { await post('stock/remove', { id: r[0] }); app.removeRemnant(r[0]); app.toast(r[0] + ' убран'); delete cache.vitrina; render(true, false); }
          catch (err) { app.toast(err.message); del.disabled = false; }
        });
        return h('tr', null,
          h('td', { class: 'mono' }, r[0]),
          h('td', null, swatch(r[1]), S[r[1]] || r[1]),
          h('td', { class: 'num' }, r[2] + '×' + r[3]),
          h('td', null, r[5] + ' · ' + r[6]),
          h('td', { class: 'num' }, r[7]),
          h('td', { class: 'flag' }, r[4] ? h('span', { class: 'chip-ic warn', title: 'Скол или трещина', role: 'img', 'aria-label': 'Скол' }, ic('triangle-alert')) : null),
          h('td', { class: 'acts' }, look, del));
      }));
      if (!list.length) body.append(h('tr', null, h('td', { colspan: 7, class: 'none' }, ic('search'), ' Ничего')));
    }
    const chips = h('div', { class: 'seg', role: 'group', 'aria-label': 'Материал' }, ['all', ...Object.keys(M)].map((k) => {
      const on = k === stockState.filter;
      const b = h('button', { type: 'button', class: 'seg-b' + (on ? ' on' : ''), 'aria-pressed': String(on) }, k === 'all' ? null : swatch(k), k === 'all' ? 'Все' : S[k] || k);
      b.addEventListener('click', () => {
        stockState.filter = k;
        chips.querySelectorAll('.seg-b').forEach((x) => { const v = x === b; x.classList.toggle('on', v); x.setAttribute('aria-pressed', String(v)); });
        fill();
      });
      return b;
    }));
    search.addEventListener('input', () => { stockState.query = search.value; fill(); });
    fill();
    const th = (icon, text, cls) => h('th', { class: cls, title: text || 'Скол' }, icon ? ic(icon) : null, icon && !text ? h('span', { class: 'sr' }, 'Скол') : text);
    return h('div', null,
      head('Склад', [badge('boxes', String(rows.length), null, 'Остатков на складе'), badge('banknote', money(total), 'main', 'Стоимость остатков на полках')],
        null, addBtn, uploadButton('stock', 'CSV', 'Загрузить склад из CSV', async () => location.reload())),
      form,
      h('div', { class: 'sx-tools' }, h('label', { class: 'find' }, ic('search'), search), chips),
      h('div', { class: 'tbl card' }, h('table', { class: 'stock' },
        h('thead', null, h('tr', null, th(null, 'ID'), th(null, 'Материал'), th('ruler', 'мм', 'num'), th('map-pin', 'Место'), th('clock', 'Дней', 'num'), th('triangle-alert', '', 'flag'), h('th', null, h('span', { class: 'sr' }, 'Действия')))),
        body)));
  }

  /* ---------- Раскрой ---------- */
  function scheme(r) {
    const s = svg('svg', { viewBox: `-20 -20 ${r.L + 40} ${r.W + 40}`, role: 'img', 'aria-label': `Схема раскроя ${r.id}` });
    s.append(svg('rect', { x: 0, y: 0, width: r.L, height: r.W, rx: 6, fill: FILL[r.material] || '#eef', stroke: '#33424d', 'stroke-width': Math.max(3, r.L / 300) }));
    s.append(svg('rect', { x: 5, y: 5, width: r.L - 10, height: r.W - 10, fill: 'none', stroke: '#7c8a93', 'stroke-width': Math.max(2, r.L / 500), 'stroke-dasharray': '14 10' }));
    const fs = Math.max(40, Math.min(110, r.L * 0.05));
    for (const p of r.parts) {
      s.append(svg('rect', { x: p.x, y: p.y, width: p.w, height: p.h, fill: '#c8f25a', 'fill-opacity': 0.88, stroke: '#3c5700', 'stroke-width': Math.max(3, r.L / 400) }));
      if (p.w > fs * 3.4 && p.h > fs * 1.5) {
        const t = svg('text', { x: p.x + p.w / 2, y: p.y + p.h / 2, 'font-size': fs, 'text-anchor': 'middle', 'dominant-baseline': 'central', fill: '#1b2a00', 'font-weight': 600 });
        t.textContent = (p.rot ? p.h + '×' + p.w : p.w + '×' + p.h); s.append(t);
      }
    }
    return s;
  }
  function solutionCsv(c) {
    const lines = ['part_id,remnant_id,x_mm,y_mm,rot'];
    for (const r of c.remnants) for (const p of r.parts) lines.push([p.id, r.id, p.x, p.y, p.rot ? 1 : 0].join(','));
    for (const p of c.new_parts || []) lines.push([p.id, 'NEW', '', '', ''].join(','));
    return lines.join('\n') + '\n';
  }
  const place = (r) => (r.rack ? r.rack + ' · ' + r.cell : String(r.place || '').replace(/Стеллаж\s*/, '').replace(/,\s*ячейка\s*/, ' · '));
  async function viewCutting(fresh) {
    const c = await data('cutting', fresh);
    if (!c || !c.remnants) return noServer('раскрой');
    const runBtn = btn('refresh-cw', 'Пересчитать', 'lime');
    runBtn.addEventListener('click', async () => {
      runBtn.disabled = true; runBtn.classList.add('spin'); setLabel(runBtn, 'Считаю… до 30 с');
      try { cache.cutting = await post('cutting/run', { seconds: 30 }); delete cache.vitrina; render(false, false); app.toast('Раскрой пересчитан'); }
      catch (e) { app.toast(e.message); runBtn.disabled = false; runBtn.classList.remove('spin'); setLabel(runBtn, 'Пересчитать'); }
    });
    const csvBtn = btn('download', 'solution.csv', 'ghost', { title: 'Скачать solution.csv' });
    // весь раскрой месяца в цехе за 30 секунд
    const monthBtn = btn('play', 'Месяц в цехе', 'lime', { title: 'Показать в цехе, как месяц заказов режется из остатков' });
    monthBtn.addEventListener('click', () => app.playMonth && app.playMonth(c));
    runBtn.className = runBtn.className.replace('lime', 'ghost');
    csvBtn.addEventListener('click', () => download('solution.csv', solutionCsv(c)));
    const used = c.remnants.filter((r) => r.parts && r.parts.length).sort((a, b) => b.parts.length - a.parts.length || b.L * b.W - a.L * a.W);
    const grid = h('div', { class: 'cut-grid' });
    let shown = 0;
    const more = btn('plus', '', 'ghost wide');
    function addMore(n) {
      const next = used.slice(shown, shown + n); shown += next.length;
      grid.append(...next.map((r) => {
        const area = r.used_share ?? r.parts.reduce((s, p) => s + p.w * p.h, 0) / (r.L * r.W);
        return h('figure', { class: 'scheme-card' }, scheme(r),
          h('figcaption', null,
            h('div', { class: 'cut-name' }, h('b', null, r.id), swatch(r.material), h('span', null, app.short[r.material] || r.name || r.material),
              badge('gauge', pct(area, 0), 'lime', 'Занято деталями')),
            h('div', { class: 'badges' },
              badge('ruler', r.L + '×' + r.W, null, 'Размер, мм'), badge('map-pin', place(r), null, r.place || 'Место'),
              badge('puzzle', String(r.parts.length), null, 'Деталей'))));
      }));
      more.hidden = shown >= used.length;
      setLabel(more, 'Ещё ' + Math.min(36, used.length - shown) + ' из ' + (used.length - shown));
    }
    more.addEventListener('click', () => addMore(36));
    addMore(24);
    const fromStock = c.parts_from_stock, total = c.parts_total;
    const newCount = c.new_parts ? c.new_parts.length : total - fromStock;
    const kpi = (icon, val, cap, cls, title) => h('div', { class: 'kpi card' + (cls ? ' ' + cls : ''), title }, h('span', { class: 'kpi-ic' }, ic(icon)), h('b', null, val), h('span', { class: 'cap' }, cap));
    const note = 'Детали заказов разложены по остаткам склада: отступ 5 мм от края, зазор 3 мм, калёное стекло только в размер. '
      + 'Экономия — по ценам за м² из прайса. Проверка — как в validate.py.'
      + (c.bound ? ' Потолок для этих данных — ' + pct(c.bound, 2) + '.' : '')
      + ' Из новых листов: ' + newCount + ' ' + plural(newCount, 'деталь', 'детали', 'деталей') + '.';
    return h('div', null,
      head('Раскрой', c.stale ? badge('triangle-alert', 'склад изменён', 'warn', 'Склад меняли после расчёта — пересчитайте') : null, note,
        monthBtn, runBtn, uploadButton('orders', 'CSV', 'Загрузить заказы из CSV', async () => { delete cache.cutting; render(true); }), csvBtn),
      h('div', { class: 'kpis' },
        kpi('layers', pct(c.coverage, 2), c.bound ? 'остатками · потолок ' + pct(c.bound, 2) : 'остатками', 'main', 'Доля площади деталей, закрытая остатками'),
        kpi('banknote', money(c.money), 'сэкономлено', null, 'Не пришлось резать нового стекла'),
        kpi('scissors', fromStock + '/' + total, 'деталей', null, 'Деталей из остатков из всех'),
        kpi('circle-check', String(c.errors ?? 0), 'ошибок', (c.errors ? 'bad' : 'ok'), 'Ошибок по правилам validate.py')),
      h2('scissors-line-dashed', 'Схемы', used.length),
      grid, more);
  }

  // длинный список: сначала first строк, дальше кнопка «Ещё»
  function paged(items, first, step, make) {
    const ul = h('ul', { class: 'rows' }), more = btn('plus', '', 'ghost wide');
    let shown = 0;
    const add = (n) => {
      const next = items.slice(shown, shown + n); shown += next.length;
      ul.append(...next.map(make));
      more.hidden = shown >= items.length;
      setLabel(more, 'Ещё ' + Math.min(step, items.length - shown) + ' из ' + (items.length - shown));
    };
    more.addEventListener('click', () => add(step));
    add(first);
    return [ul, more];
  }

  /* ---------- Клиенты ---------- */
  const CAT_IC = { 'мебельная фабрика': 'sofa', 'магазин': 'store', 'дизайн-студия': 'palette', 'кафе или ресторан': 'utensils-crossed', 'окна и двери': 'door-open', 'салон': 'sparkles', 'строительная компания': 'building-2', 'торговый центр': 'building-2' };
  // материал и размер карточки продажи: по складу, а если кусок уже ушёл — из заголовка карточки
  function saleWhat(c) {
    const r = app.stock().find((x) => x[0] === c.remnant_id);
    if (r) return { mat: r[1], name: app.short[r[1]] || r[1], size: r[2] + '×' + r[3] };
    const t = String(c.title || ''), m = t.match(/(\d+)\s*[×x]\s*(\d+)/);
    return { mat: null, name: t.split(/,\s*остаток|\s—\s/)[0], size: m ? m[1] + '×' + m[2] : '' };
  }
  async function viewClients() {
    const [cl, sale] = await Promise.all([data('clients'), data('sale')]);
    const picks = (cl && cl.picks) || [], cards = (sale && sale.cards) || [], buyers = (sale && sale.buyers) || [];
    if (!picks.length && !cards.length) return noServer('клиенты');

    const [plist, pmore] = paged(picks, 10, 15, (c) => {
      const cp = c.message ? ibtn('copy', 'Скопировать сообщение для ' + c.client_id) : null;
      if (cp) cp.addEventListener('click', async () => { if (!(await copyText(c.message, cp))) app.toast('Не удалось скопировать'); });
      const days = c.days != null ? Math.round(c.days) : null;
      return h('li', { class: 'row card', title: c.reason || null },
        h('div', { class: 'row-top' }, h('b', { class: 'mono' }, c.client_id), h('span', { class: 'muted' }, c.type || ''),
          c.score != null ? badge('trending-up', pct(c.score, 0), 'lime', 'Вероятность возврата') : null, cp),
        h('div', { class: 'badges' },
            c.past != null ? badge('package', c.past + ' ' + plural(c.past, 'заявка', 'заявки', 'заявок')) : null,
            c.complaint != null ? (c.complaint ? badge('triangle-alert', 'жалоба', 'warn') : badge('thumbs-up', 'без жалоб')) : null,
            days != null ? badge('clock', days + ' дн.', null, 'С последнего контакта') : null,
            /скидк/i.test(c.reason || '') ? badge('badge-percent', 'скидка', null, 'Получал скидку') : null));
    });
    const col1 = h('section', { class: 'col' },
      h2('bell-ring', 'Напомнить', picks.length, 'Клиенты, которые скорее всего вернутся за 60 дней.'
        + (cl && cl.base_rate != null ? ' В среднем возвращается ' + pct(cl.base_rate, 0) + '.' : '') + ' Процент — вероятность возврата, кнопка справа копирует готовое сообщение.'),
      plist, pmore);

    const col2 = h('section', { class: 'col' },
      h2('tag', 'Продажа', cards.length, 'Куски, которые не пошли в раскрой: цена от 30 до 70 % нового стекла. Под «i» у карточки — расчёт цены.'),
      h('ul', { class: 'rows' }, cards.map((c) => {
        const w = saleWhat(c), [ib, pop] = info(c.description || c.target_buyer || '', 'Расчёт цены ' + (c.remnant_id || ''));
        return h('li', { class: 'row card sale' },
          h('div', { class: 'row-top' }, w.mat ? swatch(w.mat) : ic('layers'), h('span', { class: 'what' }, h('b', null, w.name), h('span', { class: 'muted' }, w.size)),
            h('b', { class: 'cost' }, money(c.price_tg)), ib),
          h('div', { class: 'badges' }, String(c.top3_buyers || '').split(';').map((n) => n.trim()).filter(Boolean).map((n) => badge('building-2', n, 'buyer'))),
          pop);
      })));

    const [blist, bmore] = paged(buyers, 10, 20, (b) => {
      const [ib, pop] = b.why ? info(b.why, 'Зачем стекло: ' + b.name) : [null, null];
      return h('li', { class: 'row card org' },
        h('div', { class: 'row-top' },
          b.url ? h('a', { href: b.url, target: '_blank', rel: 'noopener' }, b.name, ic('arrow-up-right', 'ext')) : h('b', null, b.name),
          h('span', { class: 'score', title: 'Оценка' }, ic('star'), String(b.score ?? '—')), ib),
        h('div', { class: 'badges' }, badge(CAT_IC[b.category] || 'tag', b.category || 'другое'), b.city ? badge('map-pin', b.city) : null),
        pop);
    });
    const col3 = h('section', { class: 'col' },
      h2('building-2', 'Покупатели', buyers.length, 'Организации из открытых источников (2ГИС). Мы им не пишем и не звоним. Под «i» у строки — зачем им стекло.'),
      blist, bmore);
    const forSale = cards.reduce((s, c) => s + (c.price_tg || 0), 0);
    return h('div', null, head('Клиенты', cards.length ? badge('tag', money(forSale), 'main', 'Остатки на продажу: сумма карточек') : null, null),
      h('div', { class: 'cols3' }, col1, col2, col3));
  }

  /* ---------- Менеджеры ---------- */
  async function viewManagers() {
    const m = await data('managers');
    if (!m || !m.managers) return noServer('менеджеры');
    const L = m.managers, T = m.total;
    const worst = L.reduce((a, b) => (b.reply_min > a.reply_min ? b : a), L[0]);
    const bestReply = L.reduce((a, b) => (b.reply_min < a.reply_min ? b : a), L[0]);
    const bestConv = L.reduce((a, b) => (b.conversion > a.conversion ? b : a), L[0]);
    const dot = (on) => (on ? h('i', { class: 'best', title: 'лучший', 'aria-label': 'лучший' }) : null);
    const hasAll = L.some((r) => r.avg_check_all != null);
    const th = (t, title) => h('th', { class: 'num', title }, t);
    const row = (r, cls) => h('tr', { class: cls },
      h('td', null, h('b', null, r.id || 'Отдел')), h('td', { class: 'num' }, num(r.n)),
      h('td', { class: 'num' }, dot(r === bestReply), r === worst ? h('b', null, num(r.reply_min, 1)) : num(r.reply_min, 1)),
      h('td', { class: 'num' }, dot(r === bestConv), pct(r.conversion)),
      h('td', { class: 'num' }, r === worst ? h('b', null, pct(r.returned)) : pct(r.returned)),
      h('td', { class: 'num' }, money(r.avg_check)),
      hasAll ? h('td', { class: 'num' }, r.avg_check_all != null ? money(r.avg_check_all) : '—') : null,
      h('td', { class: 'num' }, pct(r.complaints)), h('td', { class: 'num' }, pct(r.discounts)));
    const table = h('table', { class: 'mgr' },
      h('thead', null, h('tr', null, h('th', null, ''), th('Заявок'), th('Ответ, мин', 'Среднее время ответа'), th('Продажи', 'Доля заявок, ставших продажей'),
        th('Вернулись', 'Доля клиентов, вернувшихся снова'), th('Чек', 'Средний чек по проданным'), hasAll ? th('Чек, все', 'Средний чек по всем заявкам') : null,
        th('Жалобы'), th('Скидки'))),
      h('tbody', null, L.map((r) => row(r, r === worst ? 'bad' : null)), T ? row({ ...T, id: 'Отдел' }, 'sum-row') : null));
    const dialogs = m.dialogs || [];
    const isBad = (d) => String(d.verdict).toUpperCase() === 'ERROR';
    const errors = dialogs.filter(isBad).length;
    const totalN = L.reduce((s, r) => s + r.n, 0);
    // вывод одной строкой, полный текст — за «i»
    const [ib, pop] = m.insight ? info(m.insight, 'Вывод полностью') : [null, null];
    const line = h('div', { class: 'insight' }, ic('hourglass'), h('span', null,
      h('b', null, worst.id), ' отвечает ' + num(worst.reply_min, 0) + ' мин — вернулись ' + pct(worst.returned, 0) + (T && T.returned != null ? ' при ' + pct(T.returned, 0) + ' по отделу' : '')), ib);
    const dtable = h('table', { class: 'dlg' }, h('tbody', null, dialogs.map((d) => {
      const bad = isBad(d);
      return h('tr', { class: bad ? 'bad' : null, title: ['Клиент: ' + (d.client || ''), 'Менеджер: ' + (d.manager || ''), d.why].filter(Boolean).join('\n') },
        h('td', { class: 'st' }, h('span', { class: 'chip-ic ' + (bad ? 'warn' : 'ok'), role: 'img', 'aria-label': bad ? 'ошибка' : 'верно' }, ic(bad ? 'circle-x' : 'circle-check'))),
        h('td', { class: 'mono muted did' }, d.id),
        h('td', { class: 'item' }, d.item || ''),
        h('td', { class: 'num prices' },
          h('span', { class: 'said', title: 'Назвал менеджер' }, ic('message-circle'), d.said != null ? money(d.said) : '—'),
          bad ? h('span', { class: 'fix', title: 'Верная цена' }, ic('arrow-right'), money(d.correct)) : null));
    })));
    return h('div', null,
      head('Менеджеры', [badge('file-spreadsheet', num(totalN) + ' ' + plural(totalN, 'заявка', 'заявки', 'заявок'), 'main', 'Заявок в файле')],
        'Точка — лучший по столбцу, оранжевая строка — кто отвечает дольше всех. «Чек» — средний по проданным, «Чек, все» — по всем заявкам.'),
      h('div', { class: 'tbl card' }, table),
      line, pop,
      dialogs.length ? h2('message-square-text', 'Диалоги', badge(errors ? 'circle-x' : 'circle-check', errors + ' / ' + dialogs.length, errors ? 'warn' : 'lime', 'Ошибок в цене из всех диалогов')) : null,
      dialogs.length ? h('div', { class: 'tbl card' }, dtable) : null);
  }

  /* ---------- Закрытый прогон ---------- */
  const SLOTS = [
    ['stock', 'Склад', 'stock_closed_A.csv', 'warehouse'], ['orders', 'Заказы', 'orders_closed_A.csv', 'scissors'], ['questions', 'Вопросы', 'questions_closed.csv', 'message-circle'],
    ['applications', 'Заявки', 'applications_closed.csv', 'file-spreadsheet'], ['dialogs', 'Диалоги', 'dialogs_closed.csv', 'message-square-text']];
  const runFiles = {};
  function detect(text) {
    const head = text.replace(/^﻿/, '').split(/\r?\n/, 1)[0].toLowerCase();
    if (head.includes('remnant_id')) return 'stock';
    if (head.includes('part_id')) return 'orders';
    if (head.includes('app_id')) return 'applications';
    if (head.includes('question')) return 'questions';
    if (head.includes('manager') && head.includes('client')) return 'dialogs';
    return null;
  }
  async function viewRun() {
    const list = h('ul', { class: 'slots' });
    const go = btn('play', 'Запустить', 'lime wide');
    const out = h('div', { class: 'run-out', 'aria-live': 'polite' });
    const input = h('input', { type: 'file', multiple: true, accept: '.csv,text/csv', class: 'sr', tabindex: '-1', 'aria-hidden': 'true' });
    const drop = h('button', { type: 'button', class: 'drop', 'aria-label': 'Выбрать пять CSV-файлов' },
      ic('file-up', 'big'), h('b', null, '5 CSV сюда'), h('span', null, 'или нажмите'));
    function paint() {
      list.replaceChildren(...SLOTS.map(([k, title, name, icon]) => {
        const f = runFiles[k];
        return h('li', { class: f ? 'ready' : null, title: f ? f.name : 'ждём ' + name },
          h('span', { class: 'tick', role: 'img', 'aria-label': f ? 'есть' : 'нет' }, ic(f ? 'check' : icon)),
          h('b', null, title), h('span', { class: 'fn' }, f ? f.name : name), f ? h('span', { class: 'n' }, num(f.rows)) : null);
      }));
      go.disabled = SLOTS.some(([k]) => !runFiles[k]);
    }
    async function take(files) {
      for (const f of files) {
        const text = await readFile(f), kind = detect(text);
        if (!kind) { app.toast('Не понял файл: ' + f.name); continue; }
        runFiles[kind] = { name: f.name, text, rows: Math.max(0, text.trim().split(/\r?\n/).length - 1) };
      }
      paint();
    }
    drop.addEventListener('click', () => input.click());
    input.addEventListener('change', () => { take(input.files); });
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); take(e.dataTransfer.files); });
    go.addEventListener('click', async () => {
      go.disabled = true; setIcon(go, 'hourglass');
      const t0 = performance.now();
      setLabel(go, 'Считаю…');
      const timer = setInterval(() => { setLabel(go, 'Считаю… ' + Math.round((performance.now() - t0) / 1000) + ' с'); }, 500);
      try {
        const body = {}; for (const [k] of SLOTS) body[k] = runFiles[k].text;
        const r = await post('closed-run', body);
        const s = r.summary || {};
        const tile = (icon, val, cap, cls) => h('div', { class: 'kpi card' + (cls ? ' ' + cls : '') }, h('span', { class: 'kpi-ic' }, ic(icon)), h('b', null, val), h('span', { class: 'cap' }, cap));
        out.replaceChildren(h('div', { class: 'page-in' },
          h('div', { class: 'done-line' }, ic('circle-check'), h('b', null, 'Готово'), badge('clock', Math.round((performance.now() - t0) / 1000) + ' с'), badge('folder-open', r.dir || 'closed_run', null, 'Папка с файлами')),
          h('div', { class: 'kpis' },
            tile('layers', pct(s.coverage, 2), 'раскрой · ошибок ' + (s.errors ?? 0), 'main'),
            tile('message-circle', String(s.answers ?? '—'), 'ответов'),
            tile('bell-ring', String(s.picks ?? '—'), 'напомнить'),
            tile('message-square-text', String(s.verdicts ?? '—'), 'диалогов')),
          h('div', { class: 'downloads' }, Object.entries(r.files || {}).map(([name, text]) => {
            const b = btn('download', name, 'ghost', { title: 'Скачать ' + name });
            b.addEventListener('click', () => download(name, text));
            return b;
          }))));
        for (const k of Object.keys(cache)) delete cache[k];
      } catch (e) { out.replaceChildren(h('div', { class: 'empty' }, ic('circle-x', 'big'), h('b', null, 'Прогон не прошёл'), h('span', null, e.message))); }
      clearInterval(timer); setIcon(go, 'play'); setLabel(go, 'Запустить'); paint();
    });
    paint();
    return h('div', null,
      head('Прогон', [badge('calendar', 'вс 10:00 → 11:00', null, 'Файлы публикуют в 10:00, результат — до 11:00')],
        'В воскресенье в 10:00 организаторы публикуют пять файлов. До 11:00 нужно положить результат в папку closed_run на Google Диске. Перетащите файлы все сразу: программа сама поймёт, где какой.'),
      h('div', { class: 'run' }, h('div', { class: 'run-in' }, drop, input, list, go), out));
  }

  const VIEWS = { stock: viewStock, cutting: viewCutting, clients: viewClients, managers: viewManagers, run: viewRun };
  requestAnimationFrame(() => moveLens(tabs[0], true));
  // данные разделов подгружаются заранее, чтобы вкладки открывались сразу
  setTimeout(() => { for (const n of ['managers', 'clients', 'sale', 'cutting']) data(n).catch(() => {}); }, 1200);
  return {
    show,
    get view() { return view; },
    // склад изменился (например, кусок взяли в подборе): следующее открытие раздела возьмёт свежие данные
    forget() { for (const k of Object.keys(cache)) delete cache[k]; },
  };
}
