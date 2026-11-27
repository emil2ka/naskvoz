// AI-менеджер «Насквозь»: разговор с помощником на Claude Haiku поверх цеха (договор — docs/COPILOT.md, разделы 2 и 4).
// Менеджер пишет как человеку. Помощник работает инструментами — шаги видны вживую, куски загораются на стеллажах,
// ответ приходит карточками с кнопками и коротким текстом, который печатается по мере прихода.
//
// Адрес: ?mock — записанные потоки вместо модели (для вопросов по прайсу нужен сервер), ?brief — «Утро менеджера»
// сразу после вступления, ?ask=текст — этот вопрос сразу после вступления.
//
// Стекло по правилам договора: панель, шар и строка ввода — неподвижное WebGL-стекло (data-glass), лента разговора
// листается, внутри неё только CSS. Лента прижата к низу (column-reverse): шаги, карточки и текст дописываются снизу
// без прокрутки, значит без событий scroll — и стекло не переключается на CSS посреди ответа.
import { money, reduced, clamp } from './stage.js';
import { getJSON, post } from './api.js';

const $ = (id) => document.getElementById(id);
const SVG = 'http://www.w3.org/2000/svg';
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
function s(tag, attrs) { const n = document.createElementNS(SVG, tag); for (const [k, v] of Object.entries(attrs || {})) n.setAttribute(k, v); return n; }
function ic(name, cls) { const n = s('svg', { class: 'ic' + (cls ? ' ' + cls : ''), 'aria-hidden': 'true' }); n.append(s('use', { href: '#i-' + name })); return n; }

const fmt = (n, d = 0) => { const [a, b] = Math.abs(+n).toFixed(d).split('.'); return (n < 0 ? '−' : '') + a.replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0') + (b && +b ? ',' + b : ''); };
const pct = (x) => Math.round(x * 100) + '\u00a0%';
const plural = (n, one, few, many) => { const a = Math.abs(n) % 100, b = a % 10; return a > 10 && a < 20 ? many : b === 1 ? one : b >= 2 && b <= 4 ? few : many; };
const sleep = (ms, signal) => new Promise((ok) => {
  if (signal && signal.aborted) return ok();
  const t = setTimeout(ok, ms);
  if (signal) signal.addEventListener('abort', () => { clearTimeout(t); ok(); }, { once: true });
});
// числа в тексте: «1 458 940», «2,16», «88» — но не цифры внутри номеров R046, C028, M4
const NUM = /(?<![\p{L}\d.,])(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:,\d+)?/gu;
const toNum = (x) => (typeof x === 'number' ? x : parseFloat(String(x).replace(/[ \u00a0\u202f]/g, '').replace(',', '.')));
// разряды и единицы не отрываются от числа при переносе строки: «11 700 ₸», «88 %», «97 мин»
const glue = (t) => t.replace(/(\d) (?=\d{3}(?!\d))/g, '$1\u00a0').replace(/(\d) (?=%|₸|м²|мм|мин|дн|шт|п\. п\.)/g, '$1\u00a0');

const FILL = { 'clear-4': '#e3f7ef', 'clear-6': '#d6f3e8', 'clear-8': '#c8eee0', 'grey-8': '#aeb6be', 'bronze-8': '#dcbf98', 'mirror-4': '#e4ebef', 'temp-4': '#dfe9fb', 'temp-6': '#d2e1fa' };
const EDGE = { 'clear-4': '#2fae8c', 'clear-6': '#2aa684', 'clear-8': '#239c7b', 'grey-8': '#3a444d', 'bronze-8': '#8a5a26', 'mirror-4': '#93a3ae', 'temp-4': '#4d8bff', 'temp-6': '#3f7fe0' };
const TOOL_IC = { clients: 'users', remind: 'bell-ring', reminders: 'bell-ring', find: 'scan-search', find_piece: 'scan-search', stock_view: 'warehouse', stock: 'warehouse', cutting: 'scissors', sale: 'tag', buyers: 'building-2', managers: 'chart-column', check_dialogs: 'message-square-text', dialogs: 'message-square-text', ask: 'receipt', price: 'receipt', show: 'eye' };
const TRY = [['bell-ring', 'Кому сегодня написать?'], ['scan-search', 'Полка 600×300 из бронзы'], ['chart-column', 'Почему M4 теряет клиентов?']];

// «серое 8 мм, 500×500» -> { mat, w, h } (как parse в app.js)
function parseReq(text) {
  const t = String(text || '').toLowerCase().replace(/ё/g, 'е');
  const m = t.match(/(\d{2,4})\s*(?:[xх×*]|на)\s*(\d{2,4})/);
  if (!m) return null;
  const a = +m[1], b = +m[2];
  const th = t.replace(m[0], ' ').match(/(\d+)\s*мм/);
  const k = th ? +th[1] : 0;
  let mat = null;
  if (/зеркал/.test(t)) mat = 'mirror-4';
  else if (/кален|закал/.test(t)) mat = k === 6 ? 'temp-6' : 'temp-4';
  else if (/сер/.test(t)) mat = 'grey-8';
  else if (/бронз/.test(t)) mat = 'bronze-8';
  else if (/стекл|прозрач/.test(t) || k) mat = k === 8 ? 'clear-8' : k === 6 ? 'clear-6' : 'clear-4';
  return { mat, w: Math.max(a, b), h: Math.min(a, b) };
}
const greeting = () => { const hr = new Date().getHours(); return hr >= 5 && hr < 12 ? 'Доброе утро' : hr >= 12 && hr < 17 ? 'Добрый день' : hr >= 17 && hr < 23 ? 'Добрый вечер' : 'Доброй ночи'; };

async function copyText(text) {
  try { await navigator.clipboard.writeText(text); return true; } catch {
    const t = h('textarea', { class: 'sr', readonly: true }); t.value = text; document.body.append(t); t.select();
    let ok = false; try { ok = document.execCommand('copy'); } catch { ok = false; }
    t.remove(); return ok;
  }
}

export function initCopilot({ st, app }) {
  const stage = $('stage'), bar = document.querySelector('.bar');
  const params = new URLSearchParams(location.search);
  const MOCK = params.has('mock');
  const phone = matchMedia('(max-width: 980px)');
  const canHover = matchMedia('(hover: hover)');
  const short = (mat) => (app.short && app.short[mat]) || mat;
  const rowOf = (id) => app.stock().find((r) => r[0] === id);

  /* ------------------------------------------------------------------ разметка */

  const orb = h('button', { type: 'button', class: 'cp-orb', 'data-glass': 'accent', 'data-tint': 'lime', 'aria-label': 'Помощник', title: 'Помощник', 'aria-expanded': 'false', 'aria-controls': 'cp' },
    h('span', { class: 'cp-orb-ring', 'aria-hidden': 'true' }), ic('sparkles'), h('span', { class: 'cp-orb-dot', 'aria-hidden': 'true' }));
  bar.append(orb);

  const input = h('input', { type: 'text', class: 'cp-field', placeholder: 'Спросите помощника', 'aria-label': 'Вопрос помощнику', autocomplete: 'off', enterkeyhint: 'send' });
  const send = h('button', { type: 'submit', class: 'cp-send', 'data-glass': 'solid', 'data-tint': 'lime', 'aria-label': 'Отправить' }, ic('arrow-up'));
  const form = h('form', { class: 'cp-compose', 'data-glass': 'ghost', autocomplete: 'off' }, input, send);
  const log = h('div', { class: 'cp-log' });
  const feed = h('div', { class: 'cp-feed', 'data-scroll': '' }, log);
  let idleState = MOCK ? 'запись, без модели' : 'Claude Haiku 5.5';
  const stateText = document.createTextNode(idleState);
  const state = h('span', { class: 'cp-state' }, stateText);
  const live = h('div', { class: 'sr', 'aria-live': 'polite' });
  const grab = h('button', { type: 'button', class: 'cp-grab', 'aria-label': 'Развернуть', 'aria-expanded': 'false' }, h('i'));
  const newBtn = h('button', { type: 'button', class: 'ibtn cp-new', 'aria-label': 'Новый разговор', title: 'Новый разговор', hidden: true }, ic('square-pen'));
  const closeBtn = h('button', { type: 'button', class: 'ibtn', 'aria-label': 'Закрыть помощника', title: 'Закрыть' }, ic('x'));
  const panel = h('aside', { class: 'cp glass', id: 'cp', 'data-glass': 'pane', hidden: true, 'aria-label': 'Помощник' },
    grab,
    h('header', { class: 'cp-head' },
      h('span', { class: 'cp-ava', 'aria-hidden': 'true' }, ic('sparkles')),
      h('div', { class: 'cp-title' }, h('b', null, 'Помощник'), state),
      newBtn, closeBtn),
    feed, form, live);
  stage.insertBefore(panel, $('toast'));

  const peekText = h('span', null, 'Собрать дела на сегодня?');
  const peek = h('div', { class: 'cp-peek glass', 'data-glass': 'pane', role: 'status', hidden: true },
    h('span', { class: 'cp-peek-ic', 'aria-hidden': 'true' }, ic('sunrise')),
    h('div', { class: 'cp-peek-t' }, h('b', null, greeting() + '!'), peekText),
    h('button', { type: 'button', class: 'cp-b lime', 'aria-label': 'Собрать дела на сегодня', onclick: () => brief() }, ic('list-checks'), h('span', null, 'Собрать')),
    h('button', { type: 'button', class: 'ibtn', 'aria-label': 'Не сейчас', title: 'Не сейчас', onclick: () => hidePeek() }, ic('x')));
  stage.insertBefore(peek, $('toast'));

  /* ------------------------------------------------------------------ открыть, закрыть, уступить место */

  let isOpen = false, busy = null, turns = [], history = [], scene = null, peekTimer = 0;
  const shown = (id) => { const el = $(id); return !!el && !el.hidden; };
  const covered = () => shown('pick') || shown('sheet') || shown('month');

  function syncOrb() {
    orb.setAttribute('aria-expanded', String(isOpen));
    orb.classList.toggle('on', isOpen);
    orb.classList.toggle('busy', !!busy);
  }
  function setNews(on) { orb.classList.toggle('news', on); }

  function open() {
    hidePeek();
    if (!isOpen) {
      if (shown('month')) { const stop = $('month-stop'); if (stop) stop.click(); }
      if (shown('pick') || shown('sheet')) app.showSection('request');
      app.setRequestVisible(false);
      panel.hidden = false; st.fadeIn(panel);
      isOpen = true;
      if (!turns.length) showEmpty();
    }
    setNews(false); syncOrb();
    applyScene(scene);
  }
  function close() {
    if (!isOpen) return;
    isOpen = false; panel.hidden = true; syncOrb();
    app.markMaterial(null);
    if (!covered()) app.setRequestVisible(true);
  }
  // подбор, месяц или раздел открылись поверх: панель уходит, разговор остаётся, шар покажет точку, когда ответ готов
  function away() {
    if (!isOpen) return;
    isOpen = false; panel.hidden = true; syncOrb();
  }
  const watch = new MutationObserver(() => { if (isOpen && (covered() || shown('panel'))) away(); });
  for (const id of ['pick', 'sheet', 'month', 'panel']) if ($(id)) watch.observe($(id), { attributes: true, attributeFilter: ['hidden'] });
  // вкладка «Запрос» при открытом помощнике возвращает панель запроса
  $('tabs').addEventListener('click', (e) => { if (isOpen && e.target.closest('[data-view="request"]')) close(); }, true);

  orb.addEventListener('click', () => { if (isOpen) close(); else open(); });
  closeBtn.addEventListener('click', close);
  newBtn.addEventListener('click', () => { stop(); turns = []; history = []; setScene(null, null); log.replaceChildren(); showEmpty(); input.focus({ preventScroll: true }); });
  grab.addEventListener('click', () => { const on = panel.classList.toggle('tall'); grab.setAttribute('aria-expanded', String(on)); grab.setAttribute('aria-label', on ? 'Свернуть' : 'Развернуть'); });
  addEventListener('keydown', (e) => { if (e.key === 'Escape' && isOpen && !covered()) close(); });
  form.addEventListener('submit', (e) => {
    e.preventDefault();
    if (busy) { stop(); return; }
    const q = input.value.trim(); if (!q) return;
    input.value = ''; ask(q);
  });

  // сервер без ключа или без пакета: /api/health говорит, что помощник не готов, — пустой разговор объясняет это сразу
  let offline = null;
  if (!MOCK) getJSON('health').then((hl) => {
    if (!hl) return;
    if (!hl.copilot) offline = 'На сервере нет помощника: перезапустите python3 run.py';
    else if (hl.copilot.ready === false) offline = hl.copilot.error || 'Помощник не подключён';
    if (!offline) return;
    idleState = 'не подключён';
    if (!busy) setState(idleState);
    const empty = log.querySelector('.cp-empty');
    if (empty && !empty.querySelector('.cp-off')) empty.append(offlineNote());
  });
  const offlineNote = () => h('div', { class: 'cp-off' }, ic('circle-alert'), h('span', null, offline + '. Без модели: откройте страницу с ?mock'));

  /* ------------------------------------------------------------------ подсветка в цехе */

  // scene: { ids: [...] } — эти куски горят; { mat } — горит весь материал; null — ничего
  function applyScene(sc) {
    if (!sc) app.markMaterial(null);
    else if (sc.mat) app.markMaterial(sc.mat);
    else app.highlight(sc.ids || []);
  }
  function setScene(T, sc) {
    scene = sc; applyScene(sc);
    if (T) { T.scene = sc; sceneChip(T); }
  }
  function sceneText(sc) {
    if (sc.mat) { const n = app.stock().filter((r) => r[1] === sc.mat).length; return [short(sc.mat), n + ' ' + plural(n, 'кусок горит', 'куска горят', 'кусков горят')]; }
    const ids = sc.ids || [], n = ids.length;
    if (n === 1) { const r = rowOf(ids[0]); return [ids[0], r ? 'горит · ' + r[5] + '·' + r[6] : 'горит на стеллаже']; }
    return [n + ' ' + plural(n, 'кусок', 'куска', 'кусков'), 'горят на стеллажах'];
  }
  function sceneChip(T) {
    const sc = T.scene;
    if (!sc || (!sc.mat && !(sc.ids || []).length)) { T.chip.hidden = true; return; }
    const [a, b] = sceneText(sc);
    T.chip.replaceChildren(h('span', { class: 'cp-pulse', 'aria-hidden': 'true' }), ic('warehouse'), h('b', null, a), h('span', null, b));
    T.chip.title = 'Подсветить снова';
    T.chip.hidden = false;
    T.chip.classList.remove('cp-pop'); void T.chip.offsetWidth; T.chip.classList.add('cp-pop');
  }
  // наведение на карточку куска: горит только он; ушли — снова то, что показал помощник
  let hoverId = null;
  feed.addEventListener('pointerover', (e) => {
    if (!canHover.matches) return;
    const c = e.target.closest('[data-rid]');
    const id = c ? c.dataset.rid : null;
    if (id === hoverId) return;
    hoverId = id;
    if (id) app.highlight([id]); else applyScene(scene);
  });
  feed.addEventListener('pointerleave', () => { if (hoverId) { hoverId = null; applyScene(scene); } });

  /* ------------------------------------------------------------------ пустой разговор и «Утро» */

  function showEmpty() {
    if (log.querySelector('.cp-empty')) return;
    feed.classList.add('is-empty'); newBtn.hidden = true;
    log.replaceChildren(h('div', { class: 'cp-empty' },
      h('div', { class: 'cp-blob', 'aria-hidden': 'true' }, h('i'), h('i'), ic('sparkles')),
      h('b', { class: 'cp-hi' }, 'Чем помочь?'),
      h('button', { type: 'button', class: 'cp-morning', onclick: () => brief() }, ic('sunrise'), h('span', null, 'Утро менеджера')),
      h('div', { class: 'cp-try' }, TRY.map(([icon, q], i) => h('button', { type: 'button', class: 'cp-try-b', style: '--i:' + i, onclick: () => ask(q) }, ic(icon), h('span', null, q)))),
      offline ? offlineNote() : null));
  }
  function hidePeek() { clearTimeout(peekTimer); peek.hidden = true; orb.classList.remove('wake'); }
  // на компьютере всплывашка уходит от шара вправо (слева под шапкой чип склада и подбора), на телефоне — под шаром
  function placePeek() {
    if (peek.hidden) return;
    const o = orb.getBoundingClientRect(), S = stage.getBoundingClientRect();
    const w = Math.min(390, S.width - 24);
    const x = phone.matches ? o.right - S.left - w : o.left - S.left - 26;
    peek.style.width = w + 'px';
    peek.style.left = Math.round(clamp(x, 12, S.width - w - 12)) + 'px';
    peek.style.top = Math.round(o.bottom - S.top + 12) + 'px';
  }
  function showPeek() {
    if (isOpen || turns.length) return;
    peek.hidden = false; placePeek(); st.fadeIn(peek);
    orb.classList.remove('wake'); void orb.offsetWidth; orb.classList.add('wake');
    peekTimer = setTimeout(hidePeek, 20000);
  }
  addEventListener('resize', placePeek);

  // Вступление в app.js кончается открытием подбора: ждём его (или 4,5 с), потом ещё паузу.
  function afterIntro(cb, extra) {
    let fired = false;
    const go = () => { if (fired) return; fired = true; mo.disconnect(); setTimeout(cb, reduced ? 0 : extra); };
    const mo = new MutationObserver(() => { if (shown('pick')) go(); });
    if ($('pick')) mo.observe($('pick'), { attributes: true, attributeFilter: ['hidden'] });
    if (shown('pick')) go();
    setTimeout(go, 4500);
  }
  if (params.has('brief')) afterIntro(() => brief(), 700);
  else if (params.get('ask')) afterIntro(() => ask(params.get('ask')), 700);
  else afterIntro(showPeek, 1100);

  /* ------------------------------------------------------------------ ход разговора */

  function sizeFromTalk(text) {
    const a = parseReq(text); if (a) return a;
    for (let i = history.length - 1; i >= 0; i--) if (history[i].role === 'user') { const r = parseReq(history[i].content); if (r) return r; }
    return null;
  }

  function startTurn(text, isBrief) {
    hidePeek();
    if (busy) stop();
    if (log.querySelector('.cp-empty')) { log.replaceChildren(); feed.classList.remove('is-empty'); }
    newBtn.hidden = false;
    const T = { text, isBrief, q: [], pumping: false, lastCard: 0, steps: new Map(), stepAt: new Map(), typed: '', cards: [], scene: null, t0: performance.now(), size: sizeFromTalk(text), ctrl: new AbortController() };
    T.el = h('section', { class: 'cp-turn' + (isBrief ? ' brief' : '') });
    if (isBrief) {
      const day = new Date().toLocaleDateString('ru-RU', { weekday: 'long', day: 'numeric', month: 'long' });
      T.el.append(h('div', { class: 'cp-hero' }, h('span', { class: 'cp-sun', 'aria-hidden': 'true' }, ic('sunrise')), h('div', null, h('b', null, greeting()), h('span', null, day))));
    } else {
      T.el.append(h('div', { class: 'cp-q' }, h('span', null, text)));
    }
    T.think = h('div', { class: 'cp-think' }, h('span', { class: 'cp-dots', 'aria-hidden': 'true' }, h('i'), h('i'), h('i')), h('span', { class: 'cp-shim' }, isBrief ? 'Собираю дела на сегодня' : 'Думаю'));
    T.chip = h('button', { type: 'button', class: 'cp-scene', hidden: true, onclick: () => { if (T.scene) { scene = T.scene; applyScene(scene); } } });
    T.foot = h('div', { class: 'cp-foot', hidden: true });
    T.ps = [];
    T.el.append(T.think, T.chip, T.foot);
    segment(T, true);
    log.append(T.el);
    if (feed.scrollTop !== 0) feed.scrollTop = 0;          // к самому низу (в column-reverse это 0)
    turns.push(T);
    busy = T; syncOrb(); setBusyUI(true); setState('думает…', true);
    return T;
  }

  // Отрезок ответа: шаги → карточки → текст. Если после текста пришли ещё шаги или карточки (модель снова позвала инструмент),
  // ниже начинается новый отрезок — всё видно в том порядке, в каком пришло.
  function segment(T, first) {
    T.stepsEl = h('ol', { class: 'cp-steps', hidden: true });
    T.cardsEl = h('div', { class: 'cp-cards' });
    T.caret = h('span', { class: 'cp-caret', 'aria-hidden': 'true' });
    T.p = h('p', { class: 'cp-text' }, T.caret);
    T.ans = h('div', { class: 'cp-a', hidden: true }, T.p);
    T.ps.push(T.p);
    if (first) { T.chip.before(T.stepsEl); T.foot.before(T.cardsEl, T.ans); } else T.foot.before(T.stepsEl, T.cardsEl, T.ans);
    T.typer = typer(T);
  }
  async function afterText(T) {
    if (T.ans.hidden) return;
    await T.typer.idle();
    if (T.dead) return;
    T.caret.remove(); T.typed += '\n';
    segment(T, false);
  }

  function setBusyUI(on) {
    send.dataset.tint = on ? 'ink' : 'lime';
    send.replaceChildren(ic(on ? 'square' : 'arrow-up'));
    send.setAttribute('aria-label', on ? 'Остановить' : 'Отправить');
    send.classList.toggle('stop', on);
    input.placeholder = on ? 'Помощник отвечает…' : turns.length ? 'Уточнить' : 'Спросите помощника';
  }
  let stateTimer = 0;
  function setState(text, shimmer) {
    clearTimeout(stateTimer);
    stateText.nodeValue = text; state.classList.toggle('cp-shim', !!shimmer);
  }

  function ask(text) {
    text = String(text || '').trim(); if (!text) return;
    open();
    const T = startTurn(text, false);
    const messages = [...history, { role: 'user', content: text }];
    run(T, MOCK ? mockStream(T, T.ctrl.signal) : liveStream({ messages, brief: false }, T.ctrl.signal));
  }
  function brief() {
    open();
    const T = startTurn('Что у меня сегодня?', true);
    const messages = [...history, { role: 'user', content: T.text }];
    run(T, MOCK ? mockStream(T, T.ctrl.signal) : liveStream({ messages, brief: true }, T.ctrl.signal));
  }
  function stop() {
    const T = busy; if (!T) return;
    T.dead = true; T.ctrl.abort(); T.typer.flush();
    if (T.think) { T.think.remove(); T.think = null; }
    T.caret.remove();
    for (const [, row] of T.steps) if (row.classList.contains('run')) { row.classList.remove('run'); row.classList.add('off'); }
    T.foot.replaceChildren(badge('circle-x', 'остановлено', 'muted'));
    T.foot.hidden = false;
    setState(idleState);
    endTurn(T);
  }
  function endTurn(T) {
    if (busy === T) { busy = null; syncOrb(); setBusyUI(false); }
    if (!isOpen) setNews(true);
  }

  async function run(T, source) {
    try {
      for await (const ev of source) { if (T.dead) return; T.q.push(ev); pump(T); }
    } catch {
      if (!T.dead) { T.q.push({ type: 'error', message: 'Связь с сервером оборвалась' }); pump(T); }
    }
    if (!T.dead) { T.q.push({ type: '_end' }); pump(T); }
  }
  async function pump(T) {
    if (T.pumping) return;
    T.pumping = true;
    while (T.q.length && !T.dead && !T.over) {
      const ev = T.q.shift();
      try { await handle(T, ev); } catch (e) { console.error('Помощник: событие не показалось', ev, e); }
    }
    T.pumping = false;
  }
  function unthink(T) { if (T.think) { T.think.remove(); T.think = null; } }

  async function handle(T, ev) {
    switch (ev && ev.type) {
      case 'step': await afterText(T); return onStep(T, ev);
      case 'action': unthink(T); return onAction(T, ev);
      case 'card': {
        unthink(T);
        await afterText(T);
        const wait = T.lastCard + 260 - performance.now();
        if (wait > 0 && !reduced) await sleep(wait);
        if (T.dead) return;
        addCard(T, ev.card || {});
        T.lastCard = performance.now();
        return;
      }
      case 'text': {
        unthink(T);
        if (T.ans.hidden) { T.ans.hidden = false; setState('отвечает…', true); }
        T.typer.add(String(ev.delta || ''));
        return;
      }
      case 'done': await T.typer.idle(); return finish(T, ev);
      case 'error': await T.typer.idle(); return fail(T, ev.message);
      case '_end':
        await T.typer.idle();
        if (!T.over) { if (T.typed || T.cards.length) finish(T, {}); else fail(T, 'Помощник ничего не ответил'); }
        return;
      default:   // сервер ответил обычным JSON с ошибкой вместо потока
        if (ev && (ev.error || ev.ok === false)) { await T.typer.idle(); return fail(T, ev.error || ev.message); }
    }
  }

  function onStep(T, ev) {
    unthink(T);
    let row = T.steps.get(ev.id);
    const done = ev.status === 'done' || ev.status === 'error' || (!ev.status && ev.summary);
    if (!row) {
      row = h('li', { class: 'cp-step run' },
        h('span', { class: 'cp-step-ic', 'aria-hidden': 'true' }, ic(TOOL_IC[ev.tool] || 'sparkles')),
        h('span', { class: 'cp-step-l' }, ev.label || 'Работаю'),
        h('span', { class: 'cp-step-s', hidden: true }));
      T.steps.set(ev.id, row); T.stepAt.set(ev.id, performance.now());
      T.stepsEl.append(row); T.stepsEl.hidden = false;
      if (!done) return;
    }
    if (ev.label) row.querySelector('.cp-step-l').textContent = ev.label;
    if (!done) return;
    // шаг виден в работе хотя бы полсекунды, даже если инструмент ответил мгновенно
    const wait = (T.stepAt.get(ev.id) || 0) + 520 - performance.now();
    const finishStep = () => {
      row.classList.remove('run'); row.classList.add(ev.status === 'error' ? 'bad' : 'ok');
      row.querySelector('.cp-step-ic').replaceChildren(ic(ev.status === 'error' ? 'triangle-alert' : 'check'));
      if (ev.summary) { const sm = row.querySelector('.cp-step-s'); sm.textContent = ev.summary; sm.hidden = false; }
    };
    if (wait > 0 && !reduced) return sleep(wait).then(() => { if (!T.dead) finishStep(); });
    finishStep();
  }

  function norm(req) { const w = +req.w || 0, hh = +req.h || 0; return { mat: req.mat, w: Math.max(w, hh), h: Math.min(w, hh), id: req.id }; }
  function onAction(T, a) {
    switch (a.do) {
      case 'highlight_remnants': setScene(T, { ids: a.ids || [] }); break;
      case 'mark_material': setScene(T, a.mat ? { mat: a.mat } : null); break;
      case 'clear': setScene(T, null); break;
      case 'focus_remnant': if (a.id) { if (!isOpen) open(); app.focusRemnant(a.id); } break;
      case 'open_picker': if (a.mat && a.w && a.h) app.openPicker(norm(a)); break;
      case 'open_section': if (a.name === 'request') close(); else if (a.name) app.showSection(a.name); break;
    }
  }

  /* ------------------------------------------------------------------ печать текста */

  // Текст печатается по буквам, **жирное** — сразу жирным. Буквы дописываются в один текстовый узел
  // (characterData), поэтому наблюдатель стекла в stage.js не перерисовывает стекло на каждую букву.
  function typer(T) {
    const p = T.p, caret = T.caret;
    let pending = '', cur = null, bold = false, star = false, raf = 0, last = 0, acc = 0, waiters = [], any = false;
    const seg = () => {
      const t = document.createTextNode('');
      if (bold) { const b = document.createElement('b'); b.append(t); p.insertBefore(b, caret); } else p.insertBefore(t, caret);
      cur = t;
    };
    function put(chunk) {
      let buf = '';
      const flushBuf = () => { if (!buf) return; if (!cur) seg(); cur.nodeValue += buf; buf = ''; };
      for (const ch of chunk) {
        if (ch === '*') { if (star) { star = false; flushBuf(); bold = !bold; seg(); } else star = true; continue; }
        if (star) { buf += '*'; star = false; }
        buf += ch;
      }
      flushBuf();
      T.typed += chunk; any = true;
    }
    const settle = () => { if (!pending) { const w = waiters; waiters = []; w.forEach((f) => f()); } };
    function frame(now) {
      raf = 0;
      if (!pending) return settle();
      const dt = last ? Math.min(0.05, (now - last) / 1000) : 0.016; last = now;
      acc += dt * (55 + pending.length * 5);            // быстрее, когда текст пришёл большим куском
      const n = Math.min(pending.length, Math.max(1, Math.floor(acc)));
      acc -= n;
      put(pending.slice(0, n)); pending = pending.slice(n);
      if (pending) raf = requestAnimationFrame(frame); else { last = 0; settle(); }
    }
    function flush() { if (raf) cancelAnimationFrame(raf); raf = 0; last = 0; if (pending) { put(pending); pending = ''; } settle(); }
    document.addEventListener('visibilitychange', () => { if (document.hidden) flush(); });
    return {
      add(text) {
        if (!any && !pending) text = text.replace(/^\s+/, '');
        if (!text) return;
        const prev = T.typed.slice(-1) || ' ';
        pending = glue(prev + pending + text).slice(1);
        if (reduced || document.hidden) return flush();
        if (!raf) raf = requestAnimationFrame(frame);
      },
      idle: () => new Promise((ok) => { if (!pending) ok(); else waiters.push(ok); }),
      flush,
    };
  }

  // Проверка чисел после ответа: каждое число в тексте подчёркивается лаймом по очереди, непроверенные — оранжевым.
  function markNumbers(p, bad) {
    const walker = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
    const nodes = []; for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
    let i = 0, ok = 0, ko = 0, lineStart = true;
    for (const node of nodes) {
      const text = node.nodeValue; let last = 0; const parts = [];
      const startsLine = lineStart;
      lineStart = /\n\s*$/.test(text) || (lineStart && !text.trim());
      for (const m of text.matchAll(NUM)) {
        // «1)» и «2.» в начале строки — номера пунктов, а не числа
        const before = text.slice(0, m.index), after = text.slice(m.index + m[0].length);
        if (/^[.)]\s/.test(after) && (/\n\s*$/.test(before) || (startsLine && !before.trim()))) continue;
        const v = toNum(m[0]), isBad = bad.some((u) => Math.abs(u - v) < 1e-6);
        parts.push(text.slice(last, m.index));
        const sp = h('span', { class: 'cp-n ' + (isBad ? 'bad' : 'ok'), style: '--i:' + i++, title: isBad ? 'Этого числа нет в данных — помощник назвал его сам' : 'Есть в данных' }, m[0]);
        parts.push(sp); if (isBad) ko++; else ok++;
        last = m.index + m[0].length;
      }
      if (!parts.length) continue;
      parts.push(text.slice(last));
      node.replaceWith(...parts.filter((x) => x !== ''));
    }
    return { ok, ko };
  }

  function finish(T, done) {
    if (T.over) return;
    T.over = true;
    unthink(T); T.caret.remove();
    for (const [, row] of T.steps) if (row.classList.contains('run')) { row.classList.remove('run'); row.classList.add('ok'); row.querySelector('.cp-step-ic').replaceChildren(ic('check')); }
    const ver = done.verified || null;
    const bad = ver && Array.isArray(ver.unverified) ? ver.unverified.map(toNum).filter((x) => isFinite(x)) : [];
    const marks = { ok: 0, ko: 0 };
    for (const p of T.ps) {
      const w = document.createTreeWalker(p, NodeFilter.SHOW_TEXT);
      for (let n = w.nextNode(); n; n = w.nextNode()) { const g = glue(n.nodeValue); if (g !== n.nodeValue) n.nodeValue = g; }
      const m = markNumbers(p, bad); marks.ok += m.ok; marks.ko += m.ko;
    }
    const secs = (done.ms || performance.now() - T.t0) / 1000;
    const chips = [];
    const nOk = ver && ver.numbers != null ? +ver.numbers : marks.ok;
    if (ver && nOk > 0) chips.push(badge('badge-check', nOk + ' ' + plural(nOk, 'число', 'числа', 'чисел') + ' из данных', 'lime', 'Каждое такое число есть в данных инструментов или в вашем вопросе'));
    if (bad.length) chips.push(badge('triangle-alert', bad.map((v) => fmt(v, v % 1 ? 2 : 0)).join(', ') + ' — нет в данных', 'warn', 'Это число помощник назвал сам: проверьте перед тем, как отправлять клиенту'));
    chips.push(badge('clock', fmt(secs, 1) + ' с', 'muted', done.usage ? 'Токены: ' + fmt(done.usage.input || 0) + ' → ' + fmt(done.usage.output || 0) : null));
    if (T.typed) chips.push(h('button', { type: 'button', class: 'ibtn cp-copy', 'aria-label': 'Скопировать ответ', title: 'Скопировать ответ', onclick: (e) => copyFlash(e.currentTarget, () => T.ps.map((p) => p.textContent.trim()).filter(Boolean).join('\n\n')) }, ic('copy')));
    T.foot.replaceChildren(...chips); T.foot.hidden = false;
    if (T.steps.size >= 3 && T.ps.length === 1) foldSteps(T, secs);
    // история для уточнений — только текст; без текста — коротко, что показали карточки
    const said = T.typed.replace(/\*\*/g, '').trim() || cardsSummary(T.cards);
    if (said) history.push({ role: 'user', content: T.text }, { role: 'assistant', content: said });
    live.textContent = said;
    setState('готово · ' + fmt(secs, 1) + ' с');
    stateTimer = setTimeout(() => setState(idleState), 5000);
    endTurn(T);
  }
  function fail(T, message) {
    if (T.over) return;
    T.over = true;
    unthink(T); T.caret.remove();
    for (const [, row] of T.steps) if (row.classList.contains('run')) { row.classList.remove('run'); row.classList.add('off'); }
    T.el.append(h('div', { class: 'cp-err' }, ic('circle-alert'), h('span', null, message || 'Помощник не ответил'),
      h('button', { type: 'button', class: 'cp-b', onclick: () => (T.isBrief ? brief() : ask(T.text)) }, ic('rotate-ccw'), h('span', null, 'Ещё раз'))));
    setState(idleState);
    endTurn(T);
  }
  function foldSteps(T, secs) {
    const n = T.steps.size;
    const sum = h('button', { type: 'button', class: 'cp-steps-sum', 'aria-expanded': 'false' }, ic('list-checks'), h('b', null, n + ' ' + plural(n, 'шаг', 'шага', 'шагов')), h('span', null, fmt(secs, 1) + ' с'), ic('chevron-down', 'chev'));
    sum.addEventListener('click', () => { const on = T.stepsEl.classList.toggle('open'); sum.setAttribute('aria-expanded', String(on)); });
    T.stepsEl.classList.add('fold');
    T.stepsEl.before(sum);
  }
  function cardsSummary(cards) {
    if (!cards.length) return '';
    return 'Показал карточки: ' + cards.map((c) => c.kind + ' ' + (c.client_id || c.id || c.remnant_id || c.name || c.label || '')).join(', ');
  }

  /* ------------------------------------------------------------------ карточки */

  const badge = (icon, text, cls, title) => h('span', { class: 'cp-badge' + (cls ? ' ' + cls : ''), title: title || null }, icon ? ic(icon) : null, h('span', null, text));
  function copyFlash(b, get) {
    copyText(get()).then((ok) => {
      const label = b.querySelector('span');
      const was = label ? label.textContent : null;
      b.classList.toggle('done', ok);
      b.querySelector('use').setAttribute('href', '#i-' + (ok ? 'check' : 'circle-x'));
      if (label) label.textContent = ok ? 'Готово' : 'Не вышло';
      setTimeout(() => { b.classList.remove('done'); b.querySelector('use').setAttribute('href', '#i-copy'); if (label) label.textContent = was; }, 1500);
    });
  }
  const btn = (icon, label, onclick, cls) => h('button', { type: 'button', class: 'cp-b' + (cls ? ' ' + cls : ''), onclick }, ic(icon), h('span', null, label));
  const copyBtn = (label, get, cls) => h('button', { type: 'button', class: 'cp-b' + (cls ? ' ' + cls : ''), onclick: (e) => copyFlash(e.currentTarget, get) }, ic('copy'), h('span', null, label));
  function toggleBtn(icon, label, target) {
    const b = h('button', { type: 'button', class: 'cp-b', 'aria-expanded': 'false' }, ic(icon), h('span', null, label));
    b.addEventListener('click', () => { target.hidden = !target.hidden; b.setAttribute('aria-expanded', String(!target.hidden)); b.classList.toggle('on', !target.hidden); if (!target.hidden) { target.classList.remove('cp-rise'); void target.offsetWidth; target.classList.add('cp-rise'); } });
    return b;
  }
  // число растёт от нуля, когда карточка появилась (в фоне вкладки — сразу итог)
  function countUp(node, to, show, dur = 900) {
    node.nodeValue = show(to);
    if (reduced || document.hidden || !isFinite(to)) return;
    const t0 = performance.now();
    const step = (now) => { const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 3); node.nodeValue = show(to * e); if (k < 1) requestAnimationFrame(step); };
    node.nodeValue = show(0); requestAnimationFrame(step);
  }
  function ring(v) {
    const R = 20, C = 2 * Math.PI * R;
    const fg = s('circle', { cx: 24, cy: 24, r: R, class: 'fg', transform: 'rotate(-90 24 24)' });
    fg.style.setProperty('--c', C.toFixed(1)); fg.style.setProperty('--off', (C * (1 - v)).toFixed(1));
    const svg = s('svg', { viewBox: '0 0 48 48', 'aria-hidden': 'true' }); svg.append(s('circle', { cx: 24, cy: 24, r: R, class: 'bg' }), fg);
    const num = document.createTextNode(String(Math.round(v * 100)));
    const el = h('span', { class: 'cp-ring' + (v >= 0.6 ? ' hi' : v < 0.35 ? ' lo' : '') }, svg, h('b', null, num, h('small', null, '%')));
    return { el, show: () => countUp(num, Math.round(v * 100), (x) => String(Math.round(x)), 1000) };
  }
  // кусок в масштабе, лаймом — деталь из разговора, если она в него входит (отступ 5 мм)
  function thumb(mat, L, W, part) {
    const S = 56, k = (S - 4) / Math.max(L, W, 1), w = L * k, hh = W * k, x = (S - w) / 2, y = (S - hh) / 2;
    const svg = s('svg', { viewBox: `0 0 ${S} ${S}`, class: 'cp-thumb', 'aria-hidden': 'true' });
    svg.append(s('rect', { x, y, width: w, height: hh, rx: 2, fill: FILL[mat] || '#eef2f4', stroke: EDGE[mat] || '#9aa', 'stroke-width': 1.2 }));
    if (part) {
      const fits = part.w <= L - 10 && part.h <= W - 10, turned = !fits && part.h <= L - 10 && part.w <= W - 10;
      if (fits || turned) {
        const pw = (fits ? part.w : part.h) * k, ph = (fits ? part.h : part.w) * k;
        svg.append(s('rect', { x: x + 5 * k, y: y + 5 * k, width: pw, height: ph, rx: 1.5, class: 'cut' }));
      }
    }
    return svg;
  }

  function cardClient(c) {
    const r = ring(clamp(+c.chance || 0, 0, 1));
    const more = h('div', { class: 'cp-more', hidden: true },
      c.reason ? h('p', { class: 'cp-why' }, c.reason) : null,
      c.message ? h('p', { class: 'cp-msg' }, c.message) : null);
    const el = h('article', null,
      h('div', { class: 'cp-top' },
        h('span', { class: 'cp-av', 'aria-hidden': 'true' }, String(c.type || '?')[0].toUpperCase()),
        h('div', { class: 'cp-name' }, h('b', null, c.client_id || 'Клиент'), h('span', null, [c.type, c.manager].filter(Boolean).join(' · '))),
        r.el),
      h('div', { class: 'cp-badges' },
        c.past != null ? badge('file-spreadsheet', c.past + ' ' + plural(+c.past, 'заявка', 'заявки', 'заявок')) : null,
        c.days != null ? badge('clock', c.days + ' дн.') : null,
        c.complaint != null ? (+c.complaint ? badge('triangle-alert', 'жалоба', 'warn') : badge('check', 'без жалоб', 'lime')) : null),
      more,
      h('div', { class: 'cp-btns' },
        c.message ? copyBtn('Сообщение', () => c.message, 'lime') : null,
        (c.message || c.reason) ? toggleBtn('eye', 'Текст', more) : null));
    return { el, show: r.show };
  }

  function cardRemnant(c, T) {
    const r = rowOf(c.id) || [];
    const mat = c.mat || r[1], L = +(c.L ?? r[2]), W = +(c.W ?? r[3]);
    const rack = c.rack ?? r[5], cell = c.cell ?? r[6], age = c.age ?? r[7], defect = +(c.defect ?? r[4] ?? 0);
    const M = (app.materials || {})[mat] || {};
    // размер из разговора: сервер присылает его в want, иначе ищем в вопросах менеджера
    const want = c.want && +c.want.w && +c.want.h ? norm(c.want) : null;
    const part = want && (!c.want.mat || c.want.mat === mat) ? want : T.size && (!T.size.mat || T.size.mat === mat) ? T.size : null;
    const priceNode = document.createTextNode('');
    const el = h('article', { 'data-rid': c.id },
      h('div', { class: 'cp-top' },
        thumb(mat, L, W, part),
        h('div', { class: 'cp-name' }, h('b', null, c.id, h('span', { class: 'cp-mat' }, ' · ' + short(mat))), h('span', { class: 'cp-size' }, L + '×' + W)),
        c.price != null ? h('div', { class: 'cp-price' }, h('b', null, priceNode), c.new_price ? h('s', { title: 'новое стекло такого размера' }, money(c.new_price)) : null) : null),
      h('div', { class: 'cp-badges' },
        rack ? badge('map-pin', rack + '·' + cell) : null,
        age != null ? badge('hourglass', age + ' дн.', age > 90 ? 'warn' : null) : null,
        defect ? badge('triangle-alert', 'дефект', 'warn') : badge('check', 'без дефектов', 'lime'),
        c.reserved_for && c.reserved_for.length ? badge('lock', 'занят · ' + [].concat(c.reserved_for).join(', '), 'warn', c.note || 'Кусок уже обещан заказу в раскрое') : null),
      h('div', { class: 'cp-btns' },
        btn('eye', 'Показать', () => { if (phone.matches) close(); app.focusRemnant(c.id); }, 'lime'),
        // резать: размер из разговора, а если его нет — весь кусок за вычетом кромки
        M.temp ? null : btn('scissors', 'Резать', () => {
          const req = part || { w: L - 10, h: W - 10 };
          app.openPicker(norm({ mat, w: req.w, h: req.h, id: c.id }));
        })));
    return { el, show: () => { if (c.price != null) countUp(priceNode, +c.price, money, 800); } };
  }

  function cardBuyer(c) {
    const score = c.score != null ? h('span', { class: 'cp-score', title: 'оценка' }, String(Math.round(c.score))) : null;
    const el = h('article', null,
      h('div', { class: 'cp-top' },
        h('span', { class: 'cp-av sq', 'aria-hidden': 'true' }, ic('building-2')),
        h('div', { class: 'cp-name' }, h('b', null, c.name || 'Покупатель'), h('span', null, [c.city, c.category].filter(Boolean).join(' · '))),
        score),
      c.why ? h('p', { class: 'cp-why clamp' }, c.why) : null,
      c.url ? h('div', { class: 'cp-btns' }, h('a', { class: 'cp-b', href: c.url, target: '_blank', rel: 'noopener' }, ic('external-link'), h('span', null, 'Открыть'))) : null);
    return { el };
  }

  function cardSale(c) {
    const title = String(c.title || '').replace(/\s+[—–-]\s+[\d \u00a0]+₸\s*$/, '');
    const buyers = Array.isArray(c.top3_buyers) ? c.top3_buyers : String(c.top3_buyers || '').split(/;\s*/).filter((x) => x && !/^нет|пометк/i.test(x));
    const priceNode = document.createTextNode('');
    const el = h('article', c.remnant_id ? { 'data-rid': c.remnant_id } : null,
      h('div', { class: 'cp-top' },
        h('span', { class: 'cp-av sq lime', 'aria-hidden': 'true' }, ic('tag')),
        h('div', { class: 'cp-name' }, h('b', null, c.remnant_id || 'Продажа'), h('span', null, title)),
        c.price_tg != null ? h('div', { class: 'cp-price' }, h('b', null, priceNode), c.new ? h('s', { title: 'новое стекло такого размера' }, money(c.new)) : null) : null),
      (buyers.length || c.pct != null) ? h('div', { class: 'cp-badges' },
        c.pct != null ? badge('percent', Math.round(c.pct * 100) + '\u00a0% от нового', 'lime') : null,
        buyers.slice(0, 3).map((b) => badge('building-2', b))) : null,
      h('div', { class: 'cp-btns' },
        copyBtn('Карточка', () => [c.title, c.description].filter(Boolean).join('\n\n'), 'lime'),
        c.remnant_id && rowOf(c.remnant_id) ? btn('eye', 'Показать', () => { if (phone.matches) close(); app.focusRemnant(c.remnant_id); }) : null));
    return { el, show: () => { if (c.price_tg != null) countUp(priceNode, +c.price_tg, money, 800); } };
  }

  function cardManager(c) {
    const tile = (icon, value, label, bad) => h('div', { class: 'cp-tile' + (bad ? ' bad' : '') }, ic(icon), h('b', null, value), h('span', null, label));
    const flag = String(c.flag || '').toLowerCase();
    const el = h('article', { title: [c.complaints != null ? 'жалобы ' + pct(c.complaints) : '', c.discounts != null ? 'скидки ' + pct(c.discounts) : ''].filter(Boolean).join(' · ') || null },
      h('div', { class: 'cp-top' },
        h('span', { class: 'cp-av ink', 'aria-hidden': 'true' }, String(c.id || 'M')),
        h('div', { class: 'cp-name' }, h('b', null, 'Менеджер ' + (c.id || '')), h('span', null, c.n != null ? c.n + ' ' + plural(+c.n, 'заявка', 'заявки', 'заявок') : ''))),
      c.flag ? h('div', { class: 'cp-flag' }, ic('triangle-alert'), h('span', null, c.flag)) : null,
      h('div', { class: 'cp-tiles' },
        c.reply_min != null ? tile('clock', Math.round(c.reply_min) + ' мин', 'ответ', /отвеч|ответ|долг|скорост/.test(flag)) : null,
        c.conversion != null ? tile('percent', pct(c.conversion), 'продажи', /продаж|конверс/.test(flag)) : null,
        c.returned != null ? tile('rotate-ccw', pct(c.returned), 'вернулись', /верн|теря/.test(flag)) : null,
        c.avg_check != null ? tile('banknote', money(c.avg_check), 'чек', /чек/.test(flag)) : null),
      h('div', { class: 'cp-btns' }, btn('chart-column', 'Отдел', () => app.showSection('managers'))));
    return { el };
  }

  function cardDialog(c) {
    const ok = String(c.verdict || '').toUpperCase() === 'OK';
    const isId = (x) => /^[A-ZА-Я]\d+$/i.test(String(x || ''));
    const el = h('article', { title: c.why || null },
      h('div', { class: 'cp-top' },
        h('span', { class: 'cp-av sq', 'aria-hidden': 'true' }, ic('message-square-text')),
        h('div', { class: 'cp-name' }, h('b', null, c.item || 'Диалог'), h('span', null, [c.id, isId(c.manager) ? c.manager : '', isId(c.client) ? c.client : ''].filter(Boolean).join(' · '))),
        ok ? badge('check', 'верно', 'lime') : badge('triangle-alert', 'ошибка', 'warn')),
      c.said != null || c.correct != null ? h('div', { class: 'cp-vs' },
        c.said != null ? h('span', { class: ok ? 'said' : 'said bad', title: 'назвал менеджер' }, ic('user'), money(c.said)) : null,
        !ok && c.correct != null ? ic('arrow-right', 'arr') : null,
        !ok && c.correct != null ? h('span', { class: 'right', title: 'по прайсу' }, ic('receipt'), money(c.correct)) : null) : null,
      c.client && !isId(c.client) ? h('p', { class: 'cp-why clamp1' }, '«' + c.client + '»') : null);
    return { el };
  }

  // Ответ по прайсу, как в панели «Запрос»: числа из прайса залиты лаймом (нажмёшь — мигнёт строка прайса), посчитанные подчёркнуты.
  function cardPrice(c) {
    const base = [];
    for (const src of c.sources || []) for (const p of src.prices || []) base.push(+p.value);
    const near = (list, v) => list.some((x) => Math.abs(x - v) < 0.51);
    const answer = String(c.answer || '').replace(/(\d) (?=\d{3}(?!\d))/g, '$1\u00a0').replace(/ ₸/g, '\u00a0₸');
    const para = h('p', { class: 'cp-ans' });
    let last = 0, fromBase = 0, counted = 0;
    for (const m of answer.matchAll(/\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d+(?:,\d+)?/g)) {
      const v = toNum(m[0]);
      const kind = near(base, v) ? 'n-base' : near(c.numbers || [], v) ? 'n-calc' : '';
      if (!kind) continue;
      para.append(answer.slice(last, m.index));
      const mk = h('mark', { class: kind, 'data-v': v, title: kind === 'n-base' ? 'из прайса' : 'посчитано по прайсу' }, m[0]);
      para.append(mk); if (kind === 'n-base') fromBase++; else counted++;
      last = m.index + m[0].length;
    }
    para.append(answer.slice(last));
    const chips = [];
    if (fromBase) chips.push(badge('badge-check', fromBase + ' из прайса', 'lime'));
    if (counted) chips.push(badge('calculator', counted + ' посчитано'));
    if (c.type === 'unknown' || c.type === 'rule') chips.push(badge('shield-check', 'без цен и сроков от себя', 'lime'));
    if (c.type === 'unknown') chips.push(badge('user', 'ответит менеджер'));
    const srcs = (c.sources || []).map((src) => h('div', { class: 'cp-src-row' }, h('b', null, src.name), (src.prices || []).map((p) => h('span', { class: 'cp-src-p' + (near(c.numbers || [], +p.value) ? ' on' : ''), 'data-v': p.value }, fmt(p.value) + '\u00a0₸ ' + (p.label || '')))));
    const el = h('article', null,
      h('div', { class: 'cp-cap', title: c.question ? 'Вопрос ассистенту: ' + c.question : null }, ic('receipt'), h('span', null, c.base ? String(c.base).split(',')[0] : 'прайс')),
      para,
      chips.length ? h('div', { class: 'cp-badges' }, chips) : null,
      srcs.length ? h('div', { class: 'cp-src' }, srcs) : null,
      c.rule && c.rule.text && c.type !== 'compute' && c.type !== 'price' ? h('div', { class: 'cp-rule' }, ic('book-open'), h('span', null, (c.rule.id ? c.rule.id + ': ' : '') + c.rule.text)) : null,
      answer ? h('div', { class: 'cp-btns' }, copyBtn('Ответ', () => para.textContent)) : null);
    para.addEventListener('click', (e) => {
      const m = e.target.closest('mark.n-base'); if (!m) return;
      for (const p of el.querySelectorAll('.cp-src-p')) if (Math.abs(+p.dataset.v - +m.dataset.v) < 0.51) { p.classList.remove('flash'); void p.offsetWidth; p.classList.add('flash'); }
    });
    return { el };
  }

  function cardMetric(c) {
    const label = String(c.label || ''), unit = String(c.unit || '');
    const icon = /₸|деньг|сумм|стоим/i.test(label + unit) ? 'banknote' : /стар|дн|залеж|лежит/i.test(label) ? 'hourglass' : /эконом|раскро/i.test(label) ? 'recycle' : /куск|шт/i.test(label + unit) ? 'layers' : 'gauge';
    const v = toNum(c.value), isNum = typeof c.value === 'number' || (isFinite(v) && /^[\d\s\u00a0,.]+$/.test(String(c.value)));
    const show = (x) => (unit === '₸' ? money(x) : unit === '%' ? Math.round(x) + '\u00a0%' : fmt(x, Number.isInteger(v) ? 0 : 1) + (unit ? '\u00a0' + unit : ''));
    const node = document.createTextNode(isNum ? show(v) : String(c.value ?? '—') + (unit ? '\u00a0' + unit : ''));
    const el = h('article', null,
      h('div', { class: 'cp-cap' }, ic(icon), h('span', null, label)),
      h('b', { class: 'cp-big' }, node),
      c.note ? h('span', { class: 'cp-note' }, c.note) : null);
    return { el, show: () => { if (isNum) countUp(node, v, show, 1000); } };
  }

  const KIND = { client: cardClient, remnant: cardRemnant, buyer: cardBuyer, sale: cardSale, manager: cardManager, dialog: cardDialog, price: cardPrice, metric: cardMetric };
  function addCard(T, c) {
    const make = KIND[c.kind]; if (!make) return;
    const { el, show } = make(c, T);
    el.classList.add('cp-card', 'k-' + c.kind);
    const wrap = h('div', { class: 'cp-in' + (c.kind === 'metric' ? ' half' : '') }, h('div', { class: 'cp-clip' }, el));
    T.cardsEl.append(wrap);
    // пары метрик стоят рядом, лишняя — во всю ширину
    let run = [];
    const runs = [];
    for (const w of T.cardsEl.children) { if (w.classList.contains('half')) run.push(w); else { if (run.length) runs.push(run); run = []; } }
    if (run.length) runs.push(run);
    for (const r of runs) r.forEach((w, i) => w.classList.toggle('full', r.length % 2 === 1 && i === r.length - 1));
    T.cards.push(c);
    if (show) show();
    setTimeout(() => wrap.classList.add('settled'), reduced ? 0 : 700);
  }

  /* ------------------------------------------------------------------ поток с сервера */

  async function* liveStream(body, signal) {
    let res;
    try {
      res = await fetch('/api/copilot', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), signal });
    } catch {
      if (signal.aborted) return;
      yield { type: 'error', message: 'Сервер не отвечает. Запустите python3 run.py' };
      return;
    }
    if (!res.ok || !res.body) {
      let msg = 'Сервер вернул ошибку ' + res.status;
      try { const j = await res.json(); msg = j.error || j.message || msg; } catch { /* не JSON */ }
      if (res.status === 404) msg = 'Помощник ещё не подключён на сервере. Без модели: откройте страницу с ?mock';
      yield { type: 'error', message: msg };
      return;
    }
    const reader = res.body.getReader(), dec = new TextDecoder();
    signal.addEventListener('abort', () => { reader.cancel().catch(() => {}); }, { once: true });
    let buf = '';
    const parse = function* (chunk) {
      buf += chunk;
      let i;
      while ((i = buf.indexOf('\n')) >= 0) {
        const line = buf.slice(0, i).trim(); buf = buf.slice(i + 1);
        if (!line) continue;
        try { yield JSON.parse(line); } catch { /* неполная или битая строка */ }
      }
    };
    while (true) {
      let r;
      try { r = await reader.read(); } catch { if (!signal.aborted) yield { type: 'error', message: 'Связь с сервером оборвалась' }; return; }
      if (r.done) break;
      yield* parse(dec.decode(r.value, { stream: true }));
    }
    yield* parse(dec.decode() + '\n');
  }

  /* ------------------------------------------------------------------ записанные потоки (?mock) */

  let mockCache = null;
  const mockData = () => (mockCache = mockCache || Promise.all(['clients', 'sale', 'managers', 'vitrina'].map((n) => getJSON(n))).then(([clients, sale, managers, vitrina]) => ({ clients, sale, managers, vitrina })));

  async function* mockStream(T, signal) {
    const D = await mockData();
    let plan;
    try { plan = await scenario(T.text, T.isBrief, D); } catch (e) { plan = [[300, { type: 'error', message: e.message || 'Запись не проигралась' }]]; }
    let ms = 0;
    for (const [d, ev] of plan) {
      await sleep(d, signal); if (signal.aborted) return;
      ms += d;
      if (ev.type === 'done') ev.ms = Math.round(ms + 240);
      yield ev;
    }
  }

  // Сценарии собираются из настоящих данных (склад сцены, /api/clients, /api/sale, /api/managers), поэтому номера кусков
  // в карточках совпадают с тем, что горит на стеллажах.
  async function scenario(text, isBrief, D) {
    const P = [];
    const at = (d, ev) => P.push([d, ev]);
    const stepStart = (id, tool, label) => at(320 + Math.random() * 160, { type: 'step', id, tool, label, status: 'start' });
    const stepDone = (id, summary, d = 900) => at(d + Math.random() * 300, { type: 'step', id, status: 'done', summary });
    const card = (c, d = 240) => at(d, { type: 'card', card: c });
    const act = (a, d = 120) => at(d, { type: 'action', ...a });
    const say = (txt, unverified = []) => {
      const words = txt.match(/\S+\s*/g) || [];
      for (let i = 0; i < words.length; i += 2) at(i ? 40 + Math.random() * 50 : 300, { type: 'text', delta: words.slice(i, i + 2).join('') });
      const plain = txt.replace(/\*\*/g, '');
      const all = [...plain.matchAll(NUM)].map((m) => toNum(m[0]));
      const bad = unverified.map(toNum);
      at(160, { type: 'done', verified: { numbers: all.filter((v) => !bad.includes(v)).length, unverified }, usage: { input: 4200 + Math.round(Math.random() * 2400), output: Math.round(plain.length / 2.6) } });
    };
    const stock = app.stock(), M = app.materials || {};
    const value = (r) => r[2] * r[3] / 1e6 * ((M[r[1]] || {}).price || 0);
    const vitr = new Map(((D.vitrina && D.vitrina.free) || []).map((f) => [f.id, f]));
    const remnant = (r) => { const f = vitr.get(r[0]); const nw = Math.round(value(r)); return { kind: 'remnant', id: r[0], mat: r[1], name: (M[r[1]] || {}).name, L: r[2], W: r[3], rack: r[5], cell: r[6], age: r[7], defect: r[4], new_price: nw, price: f ? f.price : Math.round(nw * 0.6 / 100) * 100 }; };
    const picks = (D.clients && D.clients.picks) || [];
    const client = (p) => ({ kind: 'client', client_id: p.client_id, type: p.type, past: p.past, days: p.days, complaint: p.complaint, manager: p.manager, chance: p.score, reason: p.reason, message: p.message });
    const sales = (D.sale && D.sale.cards) || [], buyers = (D.sale && D.sale.buyers) || [];
    const sale = (c) => ({ kind: 'sale', remnant_id: c.remnant_id, title: c.title, price_tg: c.price_tg, description: c.description, top3_buyers: c.top3_buyers });
    const buyer = (b) => ({ kind: 'buyer', name: b.name, city: b.city, category: b.category, url: b.url, why: b.why, score: b.score });
    const mgrs = (D.managers && D.managers.managers) || [], dialogs = (D.managers && D.managers.dialogs) || [];
    const dialog = (d) => ({ kind: 'dialog', id: d.id, manager: d.manager, client: d.client, item: d.item, said: d.said, correct: d.correct, verdict: d.verdict });
    const old = stock.filter((r) => r[7] > 90).sort((a, b) => b[7] - a[7]);
    const total = stock.reduce((a, r) => a + value(r), 0);
    const t = String(text).toLowerCase().replace(/ё/g, 'е');
    const req = parseReq(text);
    const want = (re) => re.test(t);

    if (isBrief) {
      const p0 = picks[0], c0 = sales[0];
      const errs = dialogs.filter((d) => d.verdict === 'ERROR'), d0 = errs.find((d) => /стекл|зеркал/i.test(d.item)) || errs[0];
      stepStart('s1', 'clients', 'Смотрю, кому напомнить');
      if (p0) stepDone('s1', picks.length + ' ' + plural(picks.length, 'клиент', 'клиента', 'клиентов') + ', первый — ' + p0.client_id + ', шанс ' + Math.round(p0.score * 100) + ' %');
      stepStart('s2', 'stock_view', 'Смотрю, что залежалось на складе');
      act({ do: 'highlight_remnants', ids: old.slice(0, 14).map((r) => r[0]) }, 500);
      stepDone('s2', old.length + ' ' + plural(old.length, 'кусок лежит', 'куска лежат', 'кусков лежат') + ' дольше 90 дней', 500);
      stepStart('s3', 'sale', 'Выбираю, что продать');
      if (c0) stepDone('s3', sales.length + ' ' + plural(sales.length, 'карточка', 'карточки', 'карточек') + ' продажи, дороже всех ' + c0.remnant_id, 800);
      stepStart('s4', 'check_dialogs', 'Проверяю цены в диалогах');
      stepDone('s4', errs.length + ' из ' + dialogs.length + ' — с ошибкой в цене', 900);
      card({ kind: 'metric', label: 'Деньги на складе', value: Math.round(total), unit: '₸', note: stock.length + ' ' + plural(stock.length, 'кусок', 'куска', 'кусков') + ' по цене нового стекла' }, 300);
      card({ kind: 'metric', label: 'Старше 90 дней', value: old.length, unit: 'шт.', note: 'на ' + money(old.reduce((a, r) => a + value(r), 0)) });
      if (p0) card(client(p0));
      if (c0) card(sale(c0));
      if (d0) card(dialog(d0));
      say(greeting() + '! На сегодня четыре дела: написать **' + (p0 ? p0.client_id : '') + '** — шанс вернуться ' + (p0 ? Math.round(p0.score * 100) : '') + ' %, выставить на продажу **' + (c0 ? c0.remnant_id : '') + '** за ' + (c0 ? money(c0.price_tg) : '') +
        ', поправить цену в диалоге ' + (d0 ? d0.id : '') + ' и разобрать ' + old.length + ' ' + plural(old.length, 'кусок', 'куска', 'кусков') + ', которые лежат дольше 90 дней.');
      return P;
    }

    if (want(/кому|напомн|написать|позвон|вернутся/)) {
      const top = picks.slice(0, 3);
      stepStart('s1', 'clients', 'Смотрю, кому напомнить');
      stepDone('s1', picks.length + ' ' + plural(picks.length, 'клиент', 'клиента', 'клиентов') + ', беру ' + (top.length === 3 ? 'троих' : top.length) + ' с самым высоким шансом', 1100);
      top.forEach((p, i) => card(client(p), i ? 260 : 220));
      const past = top.map((p) => p.past), lo = Math.min(...past), hi = Math.max(...past);
      say('Сегодня стоит написать ' + (top.length === 3 ? 'трём клиентам' : 'им') + ': ' + top.map((p) => '**' + p.client_id + '**').join(', ').replace(/, ([^,]*)$/, ' и $1') +
        '. Это постоянные клиенты — по ' + (lo === hi ? lo : lo + '–' + hi) + ' ' + plural(hi, 'заявке', 'заявки', 'заявок') + (top.every((p) => !p.complaint) ? ', жалоб не было' : '') +
        ', шанс вернуться — до ' + Math.round(top[0].score * 100) + ' %. Тексты готовы: скопируйте и отправьте.');
      return P;
    }

    if (want(/предлож|что им|продать им/)) {
      const two = sales.filter((c) => rowOf(c.remnant_id)).slice(0, 2);
      stepStart('s1', 'sale', 'Выбираю, что предложить со склада');
      act({ do: 'highlight_remnants', ids: two.map((c) => c.remnant_id) }, 600);
      stepDone('s1', sales.length + ' ' + plural(sales.length, 'карточка', 'карточки', 'карточек') + ' продажи, беру две самые выгодные', 500);
      two.forEach((c) => card(sale(c)));
      if (two.length === 2) say('Предложите готовые куски со склада: **' + two[0].remnant_id + '** за ' + money(two[0].price_tg) + ' и **' + two[1].remnant_id + '** за ' + money(two[1].price_tg) + '. Это ' + Math.round((two[0].pct || 0) * 100) + ' % и ' + Math.round((two[1].pct || 0) * 100) + ' % от цены нового стекла.');
      else say('Сейчас на складе нет готовых кусков для продажи.');
      return P;
    }

    if (want(/\bm\d|менеджер|теря/)) {
      const id = (t.match(/\bm(\d)/) || [])[1];
      const worst = mgrs.find((m) => m.id === 'M' + id) || [...mgrs].sort((a, b) => a.returned - b.returned)[0];
      const fast = [...mgrs].sort((a, b) => a.reply_min - b.reply_min)[0];
      const allN = mgrs.reduce((a, m) => a + m.n, 0), avgRet = mgrs.reduce((a, m) => a + m.returned * m.n, 0) / (allN || 1);
      const errs = dialogs.filter((d) => d.verdict === 'ERROR');
      if (!worst || !fast) { say('Нет данных о менеджерах: нужен сервер.'); return P; }
      stepStart('s1', 'managers', 'Сравниваю менеджеров');
      stepDone('s1', mgrs.length + ' менеджеров, ' + allN + ' заявок', 1100);
      stepStart('s2', 'check_dialogs', 'Проверяю цены в диалогах');
      stepDone('s2', errs.length + ' из ' + dialogs.length + ' — с ошибкой в цене', 800);
      card({ kind: 'manager', ...worst, flag: 'Отвечает дольше всех: ' + Math.round(worst.reply_min) + ' мин' });
      card({ kind: 'manager', ...fast, flag: null });
      if (want(/открой|покаж/)) act({ do: 'open_section', name: 'managers' }, 400);
      say(worst.id + ' отвечает в среднем за **' + Math.round(worst.reply_min) + ' мин** — дольше всех, у ' + fast.id + ' ' + Math.round(fast.reply_min) + ' мин. Вернулись к нему ' + Math.round(worst.returned * 100) + ' % клиентов против ' + Math.round(avgRet * 100) +
        ' % по отделу. Начать стоит со скорости ответа: цель — до 30 минут.', [30]);
      return P;
    }

    const priceQ = want(/сколько|стоит|цен[аыу]|почем|прайс|фацет|доставк/);
    if (req && !priceQ) {
      const mat = req.mat || 'clear-4', m = M[mat] || {};
      const fit = stock.filter((r) => r[1] === mat && (m.temp ? Math.abs(req.w - r[2]) <= 2 && Math.abs(req.h - r[3]) <= 2 : (req.w <= r[2] - 10 && req.h <= r[3] - 10) || (req.h <= r[2] - 10 && req.w <= r[3] - 10))).sort((a, b) => a[2] * a[3] - b[2] * b[3]);
      const best = fit[0];
      const area = req.w * req.h / 1e6, cost = Math.round(area * (m.price || 0));
      stepStart('s1', 'find', 'Ищу кусок ' + short(mat) + ' под ' + req.w + '×' + req.h);
      act({ do: 'mark_material', mat }, 300);
      stepDone('s1', best ? fit.length + ' ' + plural(fit.length, 'кусок подходит', 'куска подходят', 'кусков подходят') + ', лучший — ' + best[0] : 'подходящих кусков нет — режем новый лист', 900);
      if (best) act({ do: 'highlight_remnants', ids: [best[0]] }, 450);
      stepStart('s2', 'ask', 'Считаю цену по прайсу');
      stepDone('s2', fmt(area, 2) + ' м² × ' + fmt(m.price || 0) + ' ₸', 700);
      if (best) card(remnant(best));
      card({ kind: 'price', answer: (m.name || short(mat)) + ', ' + req.w + '×' + req.h + ' мм: ' + fmt(area, 2) + ' м² × ' + fmt(m.price || 0) + ' ₸ = ' + fmt(cost) + ' ₸. Расчёт предварительный, итог подтвердит менеджер.',
        type: 'compute', numbers: [m.price, cost], sources: [{ id: mat, name: m.name || short(mat), prices: [{ label: 'за м²', value: m.price }] }], rule: null, base: 'прайс-лист KSM от 27.10.2026' });
      if (best && want(/отреж|отрез|режь|резат|вырез/)) act({ do: 'open_picker', mat, w: req.w, h: req.h }, 500);
      else if (best && want(/покаж/)) act({ do: 'focus_remnant', id: best[0] }, 500);
      const what = /полк/.test(t) ? 'Полку' : 'Деталь';
      say(best ? what + ' ' + req.w + '×' + req.h + ' можно вырезать из куска **' + best[0] + '** — стеллаж ' + best[5] + ', ячейка ' + best[6] + ', новый лист не нужен. По прайсу — **' + money(cost) + '**.' + (best[4] ? ' У куска есть дефект: режьте с целого края.' : '')
        : 'Подходящего куска на складе нет — режем новый лист. По прайсу — **' + money(cost) + '**.');
      return P;
    }

    if (want(/зеркал|стар|залеж|лежит|что делать|склад|денег/) && !priceQ) {
      const mat = want(/зеркал/) ? 'mirror-4' : null;
      const all = mat ? stock.filter((r) => r[1] === mat) : stock;
      const olds = all.filter((r) => r[7] > 90).sort((a, b) => b[7] - a[7]);
      const sc = sales.find((c) => !mat || (rowOf(c.remnant_id) || [])[1] === mat) || sales[0];
      const two = buyers.slice(0, 2);
      stepStart('s1', 'stock_view', mat ? 'Смотрю зеркала на складе' : 'Смотрю, что залежалось на складе');
      if (mat) act({ do: 'mark_material', mat }, 300);
      stepDone('s1', all.length + ' ' + plural(all.length, 'кусок', 'куска', 'кусков') + ', ' + olds.length + ' лежат дольше 90 дней', 900);
      act({ do: 'highlight_remnants', ids: olds.slice(0, 12).map((r) => r[0]) }, 400);
      if (sc) { stepStart('s2', 'sale', 'Считаю цену продажи'); stepDone('s2', sc.remnant_id + ' — ' + money(sc.price_tg), 800); }
      if (two.length) { stepStart('s3', 'buyers', 'Ищу, кому предложить'); stepDone('s3', buyers.length + ' компаний, беру двух с лучшей оценкой', 800); }
      card({ kind: 'metric', label: 'Старше 90 дней', value: olds.length, unit: 'шт.', note: mat ? 'из ' + all.length + ' зеркал' : 'из ' + all.length + ' кусков' }, 300);
      card({ kind: 'metric', label: 'Деньги в них', value: Math.round(olds.reduce((a, r) => a + value(r), 0)), unit: '₸', note: 'по цене нового стекла' });
      if (sc) card(sale(sc));
      two.forEach((b) => card(buyer(b)));
      say('Старые ' + (mat ? 'зеркала' : 'куски') + ' лучше продать целиком: например, **' + (sc ? sc.remnant_id : '') + '** — за ' + (sc ? money(sc.price_tg) : '') + '.' + (two.length ? ' Предложите их мебельщикам: ' + two.map((b) => b.name).join(' и ') + ' берут стекло и зеркала для шкафов.' : ''));
      return P;
    }

    // остальное — вопрос по прайсу: ответ настоящего ассистента (/api/assistant), поэтому нужен сервер
    stepStart('s1', 'ask', 'Смотрю прайс и базу знаний');
    let a;
    try { a = await post('assistant', { question: text }); } catch (e) { at(600, { type: 'error', message: e.message }); return P; }
    const src = (a.sources || [])[0];
    stepDone('s1', src && src.prices && src.prices[0] ? src.name + ' — ' + fmt(src.prices[0].value) + ' ₸ ' + src.prices[0].label : a.type === 'unknown' ? 'в базе этого нет' : 'правило базы знаний', 700);
    const same = (name, n) => name === n || name.startsWith(n + ' ') || name.startsWith(n + ',');
    const mat = Object.keys(M).find((k) => (a.sources || []).some((x) => same(x.name, M[k].name)));
    if (mat && stock.some((r) => r[1] === mat)) act({ do: 'mark_material', mat }, 200);
    card({ kind: 'price', ...a });
    const nums = a.numbers || [];
    say(a.type === 'unknown' ? 'В базе этого нет. Цены и сроки от себя не называю — ответит менеджер.'
      : a.type === 'rule' ? 'Ответ по правилу базы знаний — в карточке.'
      : 'Посчитал по прайсу: **' + money(nums[nums.length - 1] || 0) + '**. Нажмите на число в карточке — мигнёт строка прайса, откуда оно.');
    return P;
  }

  return {
    ask, brief, open, close,
    get isOpen() { return isOpen; },
  };
}
