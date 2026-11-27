// Разделы экрана менеджера: склад, раскрой, клиенты, менеджеры и закрытый прогон.
// Открываются стеклянным листом поверх цеха; переключатель вкладок — стеклянная капля, как в iOS.
import { getJSON, post, download } from './api.js';
import { money, reduced, spring, easeOut } from './stage.js';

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
const pct = (x, d = 1) => (x == null || isNaN(x) ? '—' : (x * 100).toFixed(d).replace('.', ',') + ' %');
const num = (x, d = 0) => (x == null || isNaN(x) ? '—' : Number(x).toFixed(d).replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, ' '));
const SVG = 'http://www.w3.org/2000/svg';
const svg = (tag, attrs) => { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v); return n; };
const FILL = { 'clear-4': '#e3f7ef', 'clear-6': '#d6f3e8', 'clear-8': '#c8eee0', 'grey-8': '#c3c9cf', 'bronze-8': '#e6cfae', 'mirror-4': '#e9eef1', 'temp-4': '#e1ebfb', 'temp-6': '#d6e4fa' };

async function copyText(text, btn, label) {
  try { await navigator.clipboard.writeText(text); btn.textContent = 'Скопировано'; } catch { btn.textContent = 'Не удалось, выделите вручную'; }
  setTimeout(() => { btn.textContent = label; }, 1500);
}
function readFile(file) { return new Promise((ok, fail) => { const r = new FileReader(); r.onload = () => ok(String(r.result)); r.onerror = fail; r.readAsText(file, 'utf-8'); }); }
function noServer(what) {
  return h('div', { class: 'empty' }, h('b', null, 'Нет данных: ' + what), h('span', null, 'Откройте программу через python3 run.py — тогда раздел заполнится.'));
}

export function initSections({ st, app }) {
  const sheet = $('sheet'), nav = $('tabs'), lens = $('tab-lens');
  const tabs = [...nav.querySelectorAll('[data-view]')];
  const cache = {};
  const data = async (name, fresh) => { if (fresh || !(name in cache)) cache[name] = await getJSON(name); return cache[name]; };
  let view = 'request', renderId = 0, lensTween = null, sheetTween = null;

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
  function popSheet() {
    if (sheetTween) { const i = st.tweens.indexOf(sheetTween); if (i >= 0) st.tweens.splice(i, 1); }
    if (reduced) { sheet.style.transform = ''; return; }
    sheetTween = st.tweenGlass(0.5, (k) => { sheet.style.transform = `translateY(${((1 - k) * 22).toFixed(1)}px) scale(${(0.97 + 0.03 * k).toFixed(4)})`; }, () => { sheet.style.transform = ''; sheetTween = null; }, easeOut);
  }
  function render(fresh) {
    const id = ++renderId;
    const WAIT = { cutting: 'Загружаю раскрой. Если он ещё не посчитан, это займёт до 30 секунд', clients: 'Загружаю клиентов и покупателей…' };
    sheet.replaceChildren(h('div', { class: 'empty' }, h('span', null, WAIT[view] || 'Загружаю…')));
    VIEWS[view](fresh)
      .then((node) => { if (id === renderId) { sheet.replaceChildren(node); st.invalidateGlass(); } })
      .catch((e) => { if (id === renderId) sheet.replaceChildren(h('div', { class: 'empty' }, h('b', null, 'Ошибка'), h('span', null, e.message))); });
  }
  function show(name) {
    const was = view;
    view = name;
    tabs.forEach((t) => { const on = t.dataset.view === name; t.classList.toggle('on', on); if (on) t.setAttribute('aria-current', 'page'); else t.removeAttribute('aria-current'); });
    moveLens(tabs.find((t) => t.dataset.view === name));
    app.setRequestVisible(name === 'request');
    if (name === 'request') { sheet.hidden = true; renderId++; return; }
    if (sheet.hidden || was !== name) { sheet.hidden = false; sheet.scrollTop = 0; popSheet(); }
    render(false);
  }
  tabs.forEach((t) => t.addEventListener('click', () => show(t.dataset.view)));

  // загрузка CSV: проверяется сервером по заголовкам
  function uploadButton(kind, label, after) {
    const input = h('input', { type: 'file', accept: '.csv,text/csv', class: 'sr', tabindex: '-1' });
    const btn = h('button', { type: 'button', class: 'btn ghost', 'data-glass': 'ghost' }, label);
    btn.addEventListener('click', () => input.click());
    input.addEventListener('change', async () => {
      const f = input.files[0]; if (!f) return;
      btn.textContent = 'Загружаю…';
      try { const r = await post('upload', { kind, csv: await readFile(f) }); app.toast('Загружено строк: ' + r.rows); if (after) await after(); }
      catch (e) { app.toast(e.message); }
      btn.textContent = label; input.value = '';
    });
    return h('span', null, btn, input);
  }
  const head = (title, meta, ...actions) => h('div', { class: 'sheet-head' },
    h('div', null, h('h1', null, title), meta ? h('p', { class: 'meta' }, meta) : null),
    h('div', { class: 'actions' }, actions));

  /* ---------- Склад ---------- */
  async function viewStock() {
    const M = app.materials, S = app.short, rows = app.stock();
    let filter = 'all', query = '';
    const total = rows.reduce((s, r) => s + r[2] * r[3] / 1e6 * M[r[1]].price, 0);
    const form = h('form', { class: 'add-form card', hidden: true },
      h('label', null, 'Материал', h('select', { name: 'material' }, Object.keys(M).map((k) => h('option', { value: k }, S[k] || M[k].name)))),
      h('label', null, 'Длина, мм', h('input', { name: 'L', type: 'number', min: '50', max: '3210', value: '600', required: true })),
      h('label', null, 'Ширина, мм', h('input', { name: 'W', type: 'number', min: '50', max: '2250', value: '400', required: true })),
      h('label', { class: 'check' }, h('input', { name: 'defect', type: 'checkbox' }), 'Скол или трещина'),
      h('button', { type: 'submit', class: 'btn lime' }, 'Положить на склад'));
    form.addEventListener('submit', async (e) => {
      e.preventDefault();
      const f = new FormData(form), L = +f.get('L'), W = +f.get('W');
      try {
        const r = await post('stock/add', { material: f.get('material'), L: Math.max(L, W), W: Math.min(L, W), defect: f.get('defect') ? 1 : 0 });
        const x = r.remnant;
        app.addRemnant([x.id, x.material, x.L, x.W, x.defect, x.rack, x.cell, x.age || 0]);
        app.toast(x.id + ' положен: стеллаж ' + x.rack + ', ячейка ' + x.cell);
        delete cache.vitrina; render(true);
      } catch (err) { app.toast(err.message); }
    });
    const addBtn = h('button', { type: 'button', class: 'btn lime', 'data-glass': 'accent', 'data-tint': 'lime' }, 'Добавить остаток');
    addBtn.addEventListener('click', () => { form.hidden = !form.hidden; });
    const search = h('input', { type: 'search', class: 'search', placeholder: 'Поиск: R017, 600×400, стеллаж C', 'aria-label': 'Поиск по складу' });
    const chips = h('div', { class: 'chips' });
    const body = h('tbody');
    function fill() {
      const q = query.toLowerCase().replace(/[xх*]/g, '×').trim();
      const list = rows.filter((r) => (filter === 'all' || r[1] === filter) && (!q || (r[0] + ' ' + r[2] + '×' + r[3] + ' стеллаж ' + r[5] + ' ' + (S[r[1]] || '')).toLowerCase().includes(q)));
      body.replaceChildren(...list.map((r) => {
        const show = h('button', { type: 'button', class: 'mini' }, 'Показать');
        show.addEventListener('click', () => app.focusRemnant(r[0]));
        const del = h('button', { type: 'button', class: 'mini' }, 'Убрать');
        del.addEventListener('click', async () => {
          try { await post('stock/remove', { id: r[0] }); app.removeRemnant(r[0]); app.toast(r[0] + ' убран со склада'); delete cache.vitrina; render(true); }
          catch (err) { app.toast(err.message); }
        });
        return h('tr', null, h('td', { class: 'mono' }, r[0]), h('td', null, h('i', { class: 'swatch', style: 'background:' + FILL[r[1]] }), S[r[1]] || r[1]),
          h('td', { class: 'num' }, r[2] + '×' + r[3]), h('td', null, 'Стеллаж ' + r[5] + ' · ' + r[6]), h('td', { class: 'num' }, r[7] + ' дн.'),
          h('td', null, r[4] ? h('span', { class: 'pill warn' }, 'скол') : 'целый'), h('td', { class: 'row-actions' }, show, del));
      }));
    }
    const mats = ['all', ...Object.keys(M)];
    chips.replaceChildren(...mats.map((k) => {
      const b = h('button', { type: 'button', class: 'pick' + (k === 'all' ? ' on' : ''), 'aria-pressed': String(k === 'all') }, k === 'all' ? 'Все' : S[k] || k);
      b.addEventListener('click', () => { filter = k; chips.querySelectorAll('.pick').forEach((x) => { const on = x === b; x.classList.toggle('on', on); x.setAttribute('aria-pressed', String(on)); }); fill(); });
      return b;
    }));
    search.addEventListener('input', () => { query = search.value; fill(); });
    fill();
    return h('div', null,
      head('Склад', rows.length + ' остатков на 5 стеллажах · на полках ' + money(total), addBtn, uploadButton('stock', 'Загрузить склад CSV', async () => location.reload())),
      form,
      h('div', { class: 'toolbar' }, search, chips),
      h('div', { class: 'table-box card' }, h('table', null,
        h('thead', null, h('tr', null, ['Остаток', 'Материал', 'Размер, мм', 'Где лежит', 'Лежит', 'Состояние', ''].map((t) => h('th', null, t)))), body)));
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
  async function viewCutting(fresh) {
    const c = await data('cutting', fresh);
    if (!c || !c.remnants) return noServer('раскрой ещё не посчитан');
    const runBtn = h('button', { type: 'button', class: 'btn lime', 'data-glass': 'accent', 'data-tint': 'lime' }, 'Пересчитать');
    runBtn.addEventListener('click', async () => {
      runBtn.disabled = true; runBtn.textContent = 'Считаю, до 30 секунд…';
      try { cache.cutting = await post('cutting/run', { seconds: 30 }); delete cache.vitrina; render(false); app.toast('Раскрой пересчитан'); }
      catch (e) { app.toast(e.message); runBtn.disabled = false; runBtn.textContent = 'Пересчитать'; }
    });
    const csvBtn = h('button', { type: 'button', class: 'btn ghost', 'data-glass': 'ghost' }, 'Скачать solution.csv');
    csvBtn.addEventListener('click', () => download('solution.csv', solutionCsv(c)));
    const used = c.remnants.filter((r) => r.parts && r.parts.length).sort((a, b) => b.parts.length - a.parts.length || b.L * b.W - a.L * a.W);
    const grid = h('div', { class: 'cuts' });
    let shown = 0;
    const more = h('button', { type: 'button', class: 'btn ghost wide' });
    function addMore(n) {
      const next = used.slice(shown, shown + n); shown += next.length;
      grid.append(...next.map((r) => {
        const area = r.parts.reduce((s, p) => s + p.w * p.h, 0) / (r.L * r.W);
        return h('figure', { class: 'cut card' }, scheme(r),
          h('figcaption', null, h('b', null, r.id + ' · ' + (app.short[r.material] || r.material) + ' · ' + r.L + '×' + r.W),
            h('span', null, (r.place || '') + ' · деталей ' + r.parts.length + ' · занято ' + pct(area, 0))));
      }));
      more.hidden = shown >= used.length;
      more.textContent = 'Показать ещё ' + Math.min(36, used.length - shown) + ' из ' + (used.length - shown);
    }
    more.addEventListener('click', () => addMore(36));
    addMore(24);
    const tile = (cap, val, sub) => h('div', { class: 'tile card' }, h('span', { class: 'cap' }, cap), h('b', null, val), sub ? h('span', { class: 'sub' }, sub) : null);
    return h('div', null,
      head('Раскрой', 'Детали заказов разложены по остаткам склада: отступ 5 мм от края, зазор 3 мм, калёное стекло только в размер', runBtn, uploadButton('orders', 'Загрузить заказы CSV', async () => { delete cache.cutting; render(true); }), csvBtn),
      h('div', { class: 'tiles' },
        tile('Закрыто остатками', pct(c.coverage, 2), c.bound ? 'потолок для этих данных ' + pct(c.bound, 2) : null),
        tile('Не пришлось резать нового стекла', money(c.money), 'по ценам за м² из прайса'),
        tile('Деталей из остатков', c.parts_from_stock + ' из ' + c.parts_total, (c.new_parts ? c.new_parts.length : c.parts_total - c.parts_from_stock) + ' режем из новых листов'),
        tile('Ошибок по правилам', String(c.errors ?? 0), 'проверено как в validate.py')),
      h('h2', { class: 'h2' }, 'Схемы использованных остатков · ' + used.length),
      grid, more);
  }

  /* ---------- Клиенты ---------- */
  async function viewClients() {
    const [cl, sale] = await Promise.all([data('clients'), data('sale')]);
    const picks = (cl && cl.picks) || [], cards = (sale && sale.cards) || [], buyers = (sale && sale.buyers) || [];
    if (!picks.length && !cards.length) return noServer('список клиентов');
    const col1 = h('section', { class: 'col' },
      h('h2', { class: 'h2' }, 'Кому напомнить · ' + picks.length),
      h('p', { class: 'meta' }, 'Клиенты, которые скорее всего вернутся за 60 дней' + (cl && cl.base_rate != null ? '. В среднем возвращается ' + pct(cl.base_rate, 0) + ' клиентов' : '')),
      h('ul', { class: 'list' }, picks.map((c) => {
        const b = h('button', { type: 'button', class: 'mini' }, 'Скопировать сообщение');
        b.addEventListener('click', () => copyText(c.message || '', b, 'Скопировать сообщение'));
        return h('li', { class: 'card' }, h('div', { class: 'li-top' }, h('b', null, c.client_id + ' · ' + c.type), c.score != null ? h('span', { class: 'pill' }, pct(c.score, 0)) : null),
          h('span', { class: 'sub' }, c.reason || ''), c.message ? b : null);
      })));
    const col2 = h('section', { class: 'col' },
      h('h2', { class: 'h2' }, 'Продажа остатков · ' + cards.length),
      h('p', { class: 'meta' }, 'Куски, которые не пошли в раскрой: цена от 30 до 70 % нового стекла'),
      h('ul', { class: 'list' }, cards.map((c) => h('li', { class: 'card sale' },
        h('div', { class: 'li-top' }, h('b', null, c.title), h('span', { class: 'price-s' }, money(c.price_tg))),
        h('span', { class: 'sub' }, c.description),
        h('span', { class: 'sub' }, h('b', null, 'Кому: '), c.target_buyer),
        h('div', { class: 'tags' }, String(c.top3_buyers || '').split(';').filter(Boolean).map((n) => h('span', { class: 'pill' }, n.trim())))))));
    const col3 = h('section', { class: 'col' },
      h('h2', { class: 'h2' }, 'Покупатели · ' + buyers.length),
      h('p', { class: 'meta' }, 'Организации из открытых источников (2ГИС). Мы им не пишем и не звоним'),
      h('ul', { class: 'list' }, buyers.map((b) => h('li', { class: 'card' },
        h('div', { class: 'li-top' }, h('a', { href: b.url, target: '_blank', rel: 'noopener' }, b.name), h('span', { class: 'pill' }, b.score)),
        h('span', { class: 'sub' }, b.category + ' · ' + b.city),
        h('span', { class: 'sub' }, b.why)))));
    return h('div', null, head('Клиенты', 'Напоминания, продажа остатков и покупатели'), h('div', { class: 'cols' }, col1, col2, col3));
  }

  /* ---------- Менеджеры ---------- */
  async function viewManagers() {
    const m = await data('managers');
    if (!m || !m.managers) return noServer('таблица менеджеров');
    const L = m.managers;
    const worst = L.reduce((a, b) => (b.reply_min > a.reply_min ? b : a), L[0]);
    const bestReply = L.reduce((a, b) => (b.reply_min < a.reply_min ? b : a), L[0]);
    const bestConv = L.reduce((a, b) => (b.conversion > a.conversion ? b : a), L[0]);
    const dot = (on) => (on ? h('i', { class: 'dot', 'aria-label': 'лучший' }) : null);
    const table = h('table', { class: 'managers' },
      h('thead', null, h('tr', null, ['Менеджер', 'Заявок', 'Ответ, мин', 'Продажи', 'Вернулись', 'Средний чек', 'Жалобы', 'Скидки'].map((t) => h('th', null, t)))),
      h('tbody', null, L.map((r) => h('tr', { class: r === worst ? 'bad' : null },
        h('td', null, h('b', null, r.id)), h('td', { class: 'num' }, num(r.n)),
        h('td', { class: 'num' }, dot(r === bestReply), r === worst ? h('b', null, num(r.reply_min, 1)) : num(r.reply_min, 1)),
        h('td', { class: 'num' }, dot(r === bestConv), pct(r.conversion)),
        h('td', { class: 'num' }, r === worst ? h('b', null, pct(r.returned)) : pct(r.returned)),
        h('td', { class: 'num' }, money(r.avg_check)), h('td', { class: 'num' }, pct(r.complaints)), h('td', { class: 'num' }, pct(r.discounts))))));
    const dialogs = m.dialogs || [];
    const errors = dialogs.filter((d) => String(d.verdict).toUpperCase() === 'ERROR').length;
    return h('div', null,
      head('Как работают менеджеры', 'По файлу заявок: ' + L.reduce((s, r) => s + r.n, 0) + ' заявок'),
      h('div', { class: 'table-box card' }, table),
      m.insight ? h('p', { class: 'insight' }, m.insight) : null,
      dialogs.length ? h('h2', { class: 'h2' }, 'Проверка диалогов · ошибок в цене: ' + errors + ' из ' + dialogs.length) : null,
      h('ul', { class: 'list dialogs' }, dialogs.map((d) => {
        const bad = String(d.verdict).toUpperCase() === 'ERROR';
        return h('li', { class: 'card' + (bad ? ' bad' : '') },
          h('div', { class: 'li-top' }, h('b', null, d.id + ' · ' + (d.item || '')), h('span', { class: 'pill' + (bad ? ' warn' : ' ok') }, bad ? 'ошибка' : 'верно')),
          h('span', { class: 'sub' }, 'Клиент: ' + d.client), h('span', { class: 'sub' }, 'Менеджер: ' + d.manager),
          bad ? h('span', { class: 'fix' }, 'Верная цена: ' + money(d.correct)) : null);
      })));
  }

  /* ---------- Закрытый прогон ---------- */
  const SLOTS = [
    ['stock', 'Склад остатков', 'stock_closed_A.csv'], ['orders', 'Заказы', 'orders_closed_A.csv'], ['questions', 'Вопросы клиентов', 'questions_closed.csv'],
    ['applications', 'Заявки', 'applications_closed.csv'], ['dialogs', 'Диалоги', 'dialogs_closed.csv']];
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
    const go = h('button', { type: 'button', class: 'btn lime wide', 'data-glass': 'accent', 'data-tint': 'lime' }, 'Запустить прогон');
    const out = h('div', { class: 'run-out' });
    const input = h('input', { type: 'file', multiple: true, accept: '.csv,text/csv', class: 'sr', tabindex: '-1' });
    const drop = h('button', { type: 'button', class: 'drop card' }, h('b', null, 'Перетащите сюда пять файлов организаторов'), h('span', null, 'или нажмите, чтобы выбрать. Программа сама поймёт, где какой файл'));
    function paint() {
      list.replaceChildren(...SLOTS.map(([k, title, name]) => {
        const f = runFiles[k];
        return h('li', { class: 'card' + (f ? ' ready' : '') }, h('i', { class: 'tick', 'aria-hidden': 'true' }, f ? '✓' : ''),
          h('div', null, h('b', null, title), h('span', { class: 'sub' }, f ? f.name + ' · строк ' + f.rows : 'ждём ' + name)));
      }));
      go.disabled = SLOTS.some(([k]) => !runFiles[k]);
    }
    async function take(files) {
      for (const f of files) {
        const text = await readFile(f), kind = detect(text);
        if (!kind) { app.toast('Не понял, что за файл: ' + f.name); continue; }
        runFiles[kind] = { name: f.name, text, rows: Math.max(0, text.trim().split(/\r?\n/).length - 1) };
      }
      paint();
    }
    drop.addEventListener('click', () => input.click());
    input.addEventListener('change', () => take(input.files));
    drop.addEventListener('dragover', (e) => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', (e) => { e.preventDefault(); drop.classList.remove('over'); take(e.dataTransfer.files); });
    go.addEventListener('click', async () => {
      go.disabled = true;
      const t0 = performance.now();
      const timer = setInterval(() => { go.textContent = 'Считаю… ' + Math.round((performance.now() - t0) / 1000) + ' с'; }, 500);
      try {
        const body = {}; for (const [k] of SLOTS) body[k] = runFiles[k].text;
        const r = await post('closed-run', body);
        const s = r.summary || {};
        out.replaceChildren(
          h('h2', { class: 'h2' }, 'Готово за ' + Math.round((performance.now() - t0) / 1000) + ' с · файлы лежат в папке ' + (r.dir || 'closed_run')),
          h('div', { class: 'tiles' },
            h('div', { class: 'tile card' }, h('span', { class: 'cap' }, 'Раскрой'), h('b', null, pct(s.coverage, 2)), h('span', { class: 'sub' }, 'ошибок ' + (s.errors ?? 0))),
            h('div', { class: 'tile card' }, h('span', { class: 'cap' }, 'Ответов ассистента'), h('b', null, String(s.answers ?? '—'))),
            h('div', { class: 'tile card' }, h('span', { class: 'cap' }, 'Заявок к напоминанию'), h('b', null, String(s.picks ?? '—'))),
            h('div', { class: 'tile card' }, h('span', { class: 'cap' }, 'Диалогов проверено'), h('b', null, String(s.verdicts ?? '—')))),
          h('div', { class: 'downloads' }, Object.entries(r.files || {}).map(([name, text]) => {
            const b = h('button', { type: 'button', class: 'btn ghost' }, 'Скачать ' + name);
            b.addEventListener('click', () => download(name, text));
            return b;
          })));
        for (const k of Object.keys(cache)) delete cache[k];
      } catch (e) { out.replaceChildren(h('div', { class: 'empty' }, h('b', null, 'Прогон не прошёл'), h('span', null, e.message))); }
      clearInterval(timer); go.textContent = 'Запустить прогон'; paint();
    });
    paint();
    return h('div', null,
      head('Закрытый прогон', 'В воскресенье в 10:00 организаторы публикуют пять файлов. До 11:00 нужно положить результат в папку closed_run на Google Диске'),
      h('div', { class: 'run' }, h('div', null, drop, input, list, go), out));
  }

  const VIEWS = { stock: viewStock, cutting: viewCutting, clients: viewClients, managers: viewManagers, run: viewRun };
  requestAnimationFrame(() => moveLens(tabs[0], true));
  return { show, get view() { return view; } };
}
