// Презентация «Насквозь»: листание, масштаб, числа закрытого прогона, окно докладчика с таймером,
// живая программа поверх слайда 5 и QR витрины на слайде 6. Без библиотек и интернета.
(() => {
  'use strict';
  const Q = new URLSearchParams(location.search);
  const MODE = Q.has('presenter') ? 'presenter' : Q.has('preview') ? 'preview' : Q.has('print') ? 'print' : 'audience';
  const SERVED = /^https?:$/.test(location.protocol);           // через python3 run.py, а не файлом с флешки
  const $ = (id) => document.getElementById(id);
  const slides = [...document.querySelectorAll('.slide')];
  const N = slides.length, LIMIT = 180, WARN = 150, SOFT_END = 170;
  let cur = 0;

  /* ---------------- числа закрытого прогона: одно место — closed.js ---------------- */
  const OPEN = { cut_share: 59.14, cut_bound: 59.96, cut_errors: 0, parts_from: 202, parts_total: 298, questions: 18, to_manager: 3, date: '' };
  const C = window.CLOSED || {};
  const isClosed = C.cut_share != null;
  const val = (k) => (C[k] != null ? C[k] : OPEN[k]);
  const num = (v, d) => {
    if (typeof v !== 'number') return String(v);
    let s = v.toFixed(d);
    if (d && /\.0+$/.test(s)) s = String(Math.round(v));
    return s.replace('.', ',').replace(/\B(?=(\d{3})+(?!\d))/g, ' ');
  };
  function fillNumbers(root) {
    root.querySelectorAll('[data-c]').forEach((el) => {
      const k = el.dataset.c, v = val(k);
      const share = k === 'cut_share' || k === 'cut_bound';
      el.textContent = share ? num(v, el.hasAttribute('data-say') ? 1 : 2) : num(v, 0);
    });
    root.querySelectorAll('[data-gauge]').forEach((el) => {
      const v = Math.max(0, Math.min(100, Number(val(el.dataset.gauge)) || 0));
      if (el.classList.contains('fill')) el.style.width = v + '%'; else el.style.left = v + '%';
    });
  }
  document.body.classList.toggle('closed', isClosed);
  fillNumbers(document);

  /* ---------------- общий канал между окнами (зал и докладчик) ---------------- */
  const seen = new Set();
  let bc = null;
  try { bc = new BroadcastChannel('naskvoz-pitch'); } catch { /* старый браузер */ }
  function send(msg) {
    msg.id = Math.random().toString(36).slice(2); msg.from = MODE; seen.add(msg.id);
    try { bc && bc.postMessage(msg); } catch { /* нет канала */ }
    try { localStorage.setItem('naskvoz:pitch-msg', JSON.stringify(msg)); } catch { /* файл без хранилища */ }
  }
  function onMsg(msg) {
    if (!msg || !msg.id || seen.has(msg.id) || MODE === 'preview' || MODE === 'print') return;
    seen.add(msg.id);
    if (msg.t === 'go') go(msg.i, false);
    else if (msg.t === 'timer') { timer = msg.timer; saveTimer(); renderTime(); }
    else if (msg.t === 'hello' && MODE === 'audience') send({ t: 'state', i: cur, timer, status });
    else if (msg.t === 'state' && MODE === 'presenter') { go(msg.i, false); if (msg.timer) timer = msg.timer; status = msg.status || status; renderTime(); renderStatus(); }
    else if (msg.t === 'status' && MODE === 'presenter') { status = msg.status; renderStatus(); }
    else if (msg.t === 'cmd' && MODE === 'audience') command(msg.cmd);
  }
  if (bc) bc.onmessage = (e) => onMsg(e.data);
  addEventListener('storage', (e) => { if (e.key === 'naskvoz:pitch-msg' && e.newValue) { try { onMsg(JSON.parse(e.newValue)); } catch { /* мусор */ } } });

  /* ---------------- таймер 3:00 ---------------- */
  let timer = { run: false, base: 0, since: 0 };
  try { const t = JSON.parse(localStorage.getItem('naskvoz:pitch-timer') || 'null'); if (t && typeof t.base === 'number') timer = t; } catch { /* нет хранилища */ }
  function saveTimer() { try { localStorage.setItem('naskvoz:pitch-timer', JSON.stringify(timer)); } catch { /* нет хранилища */ } }
  const elapsed = () => (timer.run ? timer.base + (Date.now() - timer.since) : timer.base) / 1000;
  const mmss = (s) => { s = Math.max(0, Math.floor(s)); return Math.floor(s / 60) + ':' + String(s % 60).padStart(2, '0'); };
  function setTimer(t, share = true) { timer = t; saveTimer(); renderTime(); if (share) send({ t: 'timer', timer }); }
  function toggleTimer() {
    if (timer.run) setTimer({ run: false, base: timer.base + (Date.now() - timer.since), since: 0 });
    else setTimer({ run: true, base: timer.base, since: Date.now() });
  }
  const resetTimer = () => setTimer({ run: false, base: 0, since: 0 });
  const plan = (i) => ({ start: +slides[i].dataset.start, end: +slides[i].dataset.end });
  function pace(i) {
    const s = elapsed(), p = plan(i);
    if (!timer.run && !timer.base) return 'таймер стоит — T или «Старт»';
    if (s > p.end + 2) return 'отстаём на ' + Math.round(s - p.end) + ' с';
    if (s < p.start - 2) return 'опережаем на ' + Math.round(p.start - s) + ' с';
    return 'в графике';
  }

  /* ---------------- листание ---------------- */
  function go(i, share = true) {
    i = Math.max(0, Math.min(N - 1, i));
    const prev = cur;
    if (i === cur && slides[i].classList.contains('on')) return;
    // забыли включить таймер: стартуем его с плана, как только ушли с первого слайда
    if (share && MODE !== 'preview' && prev === 0 && i === 1 && !timer.run && !timer.base) setTimer({ run: true, base: plan(1).start * 1000, since: Date.now() });
    slides[prev].classList.remove('on');
    slides[i].classList.add('on');
    cur = i;
    if (MODE === 'audience' || MODE === 'presenter') { try { history.replaceState(null, '', location.pathname + location.search + '#' + (i + 1)); } catch { /* file: */ } }
    if (share) send({ t: 'go', i });
    if (MODE === 'audience') liveOnSlide(prev, i);
    if (MODE === 'presenter') renderPresenter();
    renderRehearse();
  }
  const next = () => go(cur + 1), back = () => go(cur - 1);

  function scale() {
    if (MODE === 'presenter' || MODE === 'print') return;
    document.documentElement.style.setProperty('--scale', Math.min(innerWidth / 1920, innerHeight / 1080));
  }
  addEventListener('resize', scale);

  const editable = (t) => t && (t.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(t.tagName));
  function key(e) {
    if (editable(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    if (['ArrowRight', 'ArrowDown', 'PageDown', ' ', 'Enter'].includes(k)) { e.preventDefault(); next(); }
    else if (['ArrowLeft', 'ArrowUp', 'PageUp', 'Backspace'].includes(k)) { e.preventDefault(); back(); }
    else if (k === 'Home') go(0);
    else if (k === 'End') go(N - 1);
    else if (/^[1-6]$/.test(k)) go(+k - 1);
    else if (k === 't' || k === 'T' || k === 'е' || k === 'Е') toggleTimer();
    else if (k === 'r' || k === 'R' || k === 'к' || k === 'К') resetTimer();
    else if (k === 'n' || k === 'N' || k === 'т' || k === 'Т') { if (MODE === 'audience') toggleRehearse(); }
    else if (k === 's' || k === 'S' || k === 'ы' || k === 'Ы') openPresenter();
    else if (k === 'f' || k === 'F' || k === 'а' || k === 'А') fullscreen();
    else if (k === 'p' || k === 'P' || k === 'з' || k === 'З') command('program');
    else if (k === 'm' || k === 'M' || k === 'ь' || k === 'Ь') command('month');
    else if (k === 'q' || k === 'Q' || k === 'й' || k === 'Й') command('qr');
    else if (k === 'o' || k === 'O' || k === 'щ' || k === 'Щ') { if (MODE === 'audience' && SERVED) location.href = '../'; }
  }
  if (MODE === 'audience' || MODE === 'presenter') addEventListener('keydown', key);

  function fullscreen() {
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen().catch(() => {});
  }
  function openPresenter() {
    if (MODE !== 'audience') return;
    window.open(location.pathname + '?presenter#' + (cur + 1), 'naskvoz-presenter', 'width=1280,height=800');
  }

  // команды из окна докладчика выполняются в окне зала, где живут программа и QR
  function command(cmd) {
    if (MODE === 'presenter') { send({ t: 'cmd', cmd }); return; }
    if (MODE !== 'audience') return;
    if (cmd === 'program') toggleProgram();
    else if (cmd === 'month') { if (cur !== monthSlide) go(monthSlide); else showMonth(true); }
    else if (cmd === 'qr') { if (cur !== qrSlide) go(qrSlide); startQR(); }
  }

  /* ---------------- текст и таймер в этом же окне (N) ---------------- */
  const notesOf = (i) => { const n = slides[i].querySelector('.notes'); return n ? n : null; };
  function toggleRehearse() { $('rehearse').hidden = !$('rehearse').hidden; renderRehearse(); }
  function renderRehearse() {
    const box = $('rehearse'); if (!box || box.hidden) return;
    const n = notesOf(cur), p = plan(cur);
    $('r-text').innerHTML = (n && n.dataset.who ? '<p class="r-who">' + n.dataset.who + '</p>' : '') + (n ? n.innerHTML : '') + (n && n.dataset.hint ? '<p style="color:#aeb8c0">' + n.dataset.hint + '</p>' : '');
    $('r-plan').textContent = 'слайд ' + (cur + 1) + ' · план ' + mmss(p.start) + '–' + mmss(p.end) + ' · ' + pace(cur);
    renderTime();
  }
  function renderTime() {
    const s = elapsed(), t = mmss(s);
    const cls = s >= SOFT_END ? 'over' : s >= WARN ? 'warn' : '';
    const r = $('rehearse');
    if (r && !r.hidden) { $('r-clock').textContent = t; r.classList.toggle('warn', cls === 'warn'); r.classList.toggle('over', cls === 'over'); }
    if (MODE === 'presenter') renderClock(s, cls);
  }
  setInterval(() => { if (timer.run) renderTime(); if (MODE === 'presenter' || !$('rehearse').hidden) { const r = $('r-plan'); if (r && !$('rehearse').hidden) r.textContent = 'слайд ' + (cur + 1) + ' · план ' + mmss(plan(cur).start) + '–' + mmss(plan(cur).end) + ' · ' + pace(cur); } }, 250);

  /* ---------------- живая программа поверх слайдов ---------------- */
  const monthSlide = slides.findIndex((s) => s.dataset.live === 'month');
  const qrSlide = slides.findIndex((s) => s.dataset.live === 'qr');
  let status = { live: SERVED ? 'off' : 'none', qr: '', phones: 0 };
  let frame = null, manual = false, loadedAt = 0;
  const live = $('live');
  const doc = () => { try { return frame && frame.contentDocument && frame.contentDocument.getElementById('tabs') ? frame.contentDocument : null; } catch { return null; } };
  function setStatus(p) { Object.assign(status, p); send({ t: 'status', status }); }

  async function ensureLive() {
    if (MODE !== 'audience' || !SERVED || frame) return;
    setStatus({ live: 'loading' });
    const ok = await fetch('../api/health', { cache: 'no-store' }).then((r) => r.ok).catch(() => false);
    if (!ok) { setStatus({ live: 'none' }); return; }
    frame = document.createElement('iframe');
    frame.src = '../';
    frame.title = 'Насквозь — живая программа';
    frame.setAttribute('allow', 'autoplay; fullscreen');
    frame.addEventListener('load', () => {
      loadedAt = Date.now();
      try { frame.contentWindow.addEventListener('keydown', frameKey, true); } catch { /* другой адрес */ }
      waitFor(() => doc(), 15000).then((d) => {
        setStatus({ live: d ? 'ready' : 'none' });
        if (d && cur === monthSlide) showMonth();
      });
    });
    live.appendChild(frame);
  }
  function frameKey(e) {
    if (editable(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key;
    const nav = ['PageDown', 'PageUp'].includes(k) || ((cur === monthSlide && !manual) && ['ArrowRight', 'ArrowLeft', ' '].includes(k));
    if (nav) {
      e.preventDefault(); e.stopPropagation();
      if (manual) toggleProgram(false);
      (k === 'PageUp' || k === 'ArrowLeft') ? back() : next();
      focusDeck();
    } else if (['p', 'P', 'з', 'З'].includes(k)) { e.preventDefault(); e.stopPropagation(); toggleProgram(false); focusDeck(); }
  }
  function showLayer(on) {
    live.classList.toggle('on', on);
    $('live-back').hidden = !(on && manual);
  }
  let progReq = 0;
  async function toggleProgram(on) {
    if (!SERVED) { hint('Программа открывается только через python3 run.py'); return; }
    if (on === undefined) on = !live.classList.contains('on');
    const want = ++progReq;
    if (!on) { manual = false; showLayer(false); return; }
    manual = cur !== monthSlide;
    if (!frame) { hint('Программа загружается…'); await ensureLive(); }
    const d = await waitFor(() => doc(), 15000);
    if (want !== progReq) return;
    if (!d) { hint('Программа не открылась: показываем слайды'); return; }
    showLayer(true);
  }
  $('live-back').addEventListener('click', () => { toggleProgram(false); focusDeck(); });
  function focusDeck() { try { frame && frame.blur(); } catch { /* нет */ } window.focus(); $('deck').focus({ preventScroll: true }); }

  const monthBtn = (d) => [...d.querySelectorAll('button')].find((b) => /Месяц в цехе/.test(b.textContent));
  async function startMonth(restart) {
    const d = doc(); if (!d) { hint(SERVED ? 'Программа ещё грузится' : 'Нет программы: показываем кадр'); return false; }
    const m = d.getElementById('month'), end = d.getElementById('month-end');
    if (m && !m.hidden) {
      if (restart) { const again = d.getElementById('me-again'); if (end && !end.hidden && again) again.click(); else { d.getElementById('month-stop')?.click(); await sleep(120); monthBtn(d)?.click(); } }
      return true;
    }
    // ждём конца вступления программы (оно само открывает подбор), иначе подбор откроется поверх месяца
    await waitFor(() => (d.getElementById('loader')?.classList.contains('off') && (d.getElementById('pick') && !d.getElementById('pick').hidden)) || Date.now() - loadedAt > 9000, 9000);
    d.querySelector('.cp-peek:not([hidden]) button[aria-label="Не сейчас"]')?.click();   // «Добрый день!» помощника — не поверх счётчика
    let b = monthBtn(d);
    if (!b) { d.querySelector('#tabs .tab[data-view="cutting"]')?.click(); b = await waitFor(() => monthBtn(d), 10000); }
    if (!b) { hint('Не нашёл «Месяц в цехе»: в программе Раскрой → Месяц в цехе'); return false; }
    b.click();
    return !!(await waitFor(() => (m && !m.hidden ? m : null), 6000));
  }
  function stopMonth() {
    const d = doc(); if (!d) return;
    const m = d.getElementById('month');
    if (m && !m.hidden) (d.getElementById('month-stop') || d.getElementById('me-done'))?.click();
  }
  async function showMonth(restart) {
    if (cur !== monthSlide) return;
    const started = await startMonth(!!restart);
    if (cur === monthSlide && started) { manual = false; showLayer(true); }
  }
  function liveOnSlide(prev, i) {
    if (!SERVED) return;
    if (i >= monthSlide - 2) ensureLive();                      // грузим программу заранее, со слайда 3
    if (i === monthSlide) { if (status.live === 'ready') showMonth(); }
    else if (prev === monthSlide || live.classList.contains('on')) {
      manual = false; showLayer(false);
      if (prev === monthSlide) setTimeout(() => { if (cur !== monthSlide) stopMonth(); }, 450);
    }
    if (i === qrSlide) refreshQR();
  }

  /* ---------------- QR витрины и заявки с телефонов (слайд 6) ---------------- */
  let qrPoll = 0;
  function renderQR(s) {
    const box = $('qr-box'), url = $('qr-url'), note = $('qr-note');
    if (s && s.qr && s.url) {
      if (box.dataset.url !== s.url) { box.innerHTML = s.qr; box.dataset.url = s.url; }
      url.textContent = s.url.replace(/^https?:\/\//, '');
      note.textContent = s.reachable === false ? 'Ссылка открывается, подождите секунду' : 'Заявка прилетит на этот экран';
      setStatus({ qr: s.reachable === false ? 'ждём ссылку' : 'готов' });
      return;
    }
    delete box.dataset.url;
    const err = s && s.state === 'error';
    const busy = s && (s.state === 'starting' || s.state === 'running');
    box.innerHTML = '<div class="qr-wait"><svg class="ic"><use href="#i-qr-code"/></svg><span>' +
      (err ? (s.error || 'Ссылку открыть не получилось') + '<br>Кнопка QR — в программе' : busy ? 'Открываю ссылку для телефонов…<br>до 20 секунд' : 'QR откроет программа') + '</span>' +
      (SERVED && !busy ? '<button type="button" id="qr-start">Показать QR</button>' : '') + '</div>';
    const b = $('qr-start'); if (b) b.addEventListener('click', startQR);
    url.textContent = '';
    setStatus({ qr: err ? 'ошибка' : busy ? 'открываю' : 'не открыт' });
  }
  async function refreshQR() {
    if (!SERVED || MODE !== 'audience') return;
    const s = await fetch('../api/public', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
    if (s) { renderQR(s); if (s.state === 'starting' || (s.url && s.reachable === null)) pollQR(); }
  }
  async function startQR() {
    if (!SERVED) { hint('QR даёт программа: нужен python3 run.py'); return; }
    renderQR({ state: 'starting' });
    let s; try { s = await fetch('../api/public/start', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{}' }).then((r) => r.json()); } catch (e) { s = { state: 'error', error: e.message }; }
    renderQR(s); pollQR();
  }
  function pollQR() {
    clearInterval(qrPoll);
    const t0 = Date.now();
    qrPoll = setInterval(async () => {
      const s = await fetch('../api/public', { cache: 'no-store' }).then((r) => (r.ok ? r.json() : null)).catch(() => null);
      if (!s) return;
      renderQR(s);
      if (s.state === 'error' || (s.url && s.reachable !== null) || Date.now() - t0 > 45000) clearInterval(qrPoll);
    }, 1500);
  }
  let reqAfter = null;
  async function pollRequests() {
    const r = await fetch('../api/requests?after=' + (reqAfter || 0), { cache: 'no-store' }).then((x) => (x.ok ? x.json() : null)).catch(() => null);
    if (r && r.items) {
      if (reqAfter === null) reqAfter = r.last;
      else for (const it of r.items) {
        reqAfter = Math.max(reqAfter, it.seq);
        if (it.phone) { status.phones++; const c = $('qr-count'); c.hidden = false; c.querySelector('b').textContent = status.phones; setStatus({}); }
        if (!live.classList.contains('on')) toast('store', (it.phone ? 'Заявка с телефона: ' : 'Заявка с витрины: ') + String(it.product || 'стекло').toLowerCase() + ' ' + it.w + '×' + it.h + (it.total ? ' · ' + it.total : ''));
      }
    }
    setTimeout(pollRequests, document.hidden ? 5000 : 2000);
  }

  /* ---------------- мелочи ---------------- */
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  async function waitFor(fn, ms) { const t0 = Date.now(); for (;;) { const v = fn(); if (v) return v; if (Date.now() - t0 > ms) return null; await sleep(120); } }
  function toast(icon, text) {
    const el = document.createElement('div');
    el.className = 'toast glass';
    el.innerHTML = '<svg class="ic"><use href="#i-' + icon + '"/></svg>';
    el.appendChild(document.createTextNode(text));
    $('toasts').appendChild(el);
    setTimeout(() => el.remove(), 9000);
    while ($('toasts').children.length > 3) $('toasts').firstChild.remove();
  }
  let hintT = 0;
  function hint(text) { const h = $('hint'); h.textContent = text; h.hidden = false; clearTimeout(hintT); hintT = setTimeout(() => { h.hidden = true; }, 3500); }

  /* ---------------- окно докладчика ---------------- */
  let P = null;
  function buildPresenter() {
    document.body.classList.add('presenter');
    const html = `
      <div class="p-top">
        <div class="p-slide" id="p-slide"></div>
        <div class="p-clock"><b id="p-clock">0:00</b><span>/ 3:00</span></div>
        <div class="p-pace" id="p-pace"></div>
        <div class="p-btns">
          <button type="button" id="p-run">Старт</button>
          <button type="button" id="p-reset" class="ghost">Сброс</button>
        </div>
      </div>
      <div class="p-bar"><i id="p-bar"></i>${slides.map((s, i) => `<span class="p-mark" style="left:${(+s.dataset.start / LIMIT) * 100}%">${i + 1}</span>`).join('')}</div>
      <div class="p-main">
        <div class="p-views">
          <div class="p-view"><iframe id="p-now" title="Сейчас на экране" tabindex="-1"></iframe></div>
          <div class="p-next-cap">Дальше: <b id="p-next-title"></b></div>
          <div class="p-view small"><iframe id="p-next" title="Следующий слайд" tabindex="-1"></iframe></div>
        </div>
        <div class="p-notes"><div id="p-text"></div><div class="p-hint" id="p-hint"></div></div>
      </div>
      <div class="p-foot">
        <button type="button" id="p-back" class="ghost">← Назад</button>
        <button type="button" id="p-fwd">Дальше →</button>
        <span class="p-sep"></span>
        <button type="button" id="p-prog" class="ghost">P — программа</button>
        <button type="button" id="p-month" class="ghost">M — месяц</button>
        <button type="button" id="p-qr" class="ghost">Q — QR</button>
        <span class="p-status" id="p-status"></span>
      </div>`;
    const wrap = document.createElement('div');
    wrap.className = 'p-wrap';
    wrap.innerHTML = html;
    document.body.appendChild(wrap);
    const src = location.pathname + '?preview';
    $('p-now').src = src + '#1'; $('p-next').src = src + '#2';
    $('p-run').onclick = toggleTimer; $('p-reset').onclick = resetTimer;
    $('p-back').onclick = back; $('p-fwd').onclick = next;
    $('p-prog').onclick = () => command('program'); $('p-month').onclick = () => command('month'); $('p-qr').onclick = () => command('qr');
    ['p-now', 'p-next'].forEach((id) => $(id).addEventListener('load', renderPresenter));
    P = true;
    send({ t: 'hello' });
    renderPresenter();
  }
  function renderPresenter() {
    if (!P) return;
    const s = slides[cur], p = plan(cur), n = notesOf(cur);
    $('p-slide').innerHTML = '<b>' + (cur + 1) + ' / ' + N + '</b> ' + s.dataset.title + ' <span>план ' + mmss(p.start) + '–' + mmss(p.end) + '</span>' +
      (n && n.dataset.who ? '<i class="p-who">говорит ' + n.dataset.who + '</i>' : '');
    $('p-text').innerHTML = n ? n.innerHTML : '';
    $('p-hint').textContent = n && n.dataset.hint ? n.dataset.hint : '';
    const nn = cur + 1 < N ? notesOf(cur + 1) : null;
    $('p-next-title').textContent = cur + 1 < N ? (cur + 2) + '. ' + slides[cur + 1].dataset.title + (nn && nn.dataset.who ? ' · ' + nn.dataset.who : '') : 'конец — вопросы жюри';
    try { $('p-now').contentWindow.postMessage({ pitchGo: cur }, '*'); $('p-next').contentWindow.postMessage({ pitchGo: Math.min(cur + 1, N - 1), blank: cur + 1 >= N }, '*'); } catch { /* ещё грузится */ }
    renderTime(); renderStatus();
  }
  function renderClock(s, cls) {
    $('p-clock').textContent = mmss(s);
    document.body.classList.toggle('warn', cls === 'warn');
    document.body.classList.toggle('over', cls === 'over');
    $('p-bar').style.width = Math.min(100, (s / LIMIT) * 100) + '%';
    $('p-pace').textContent = s >= LIMIT ? 'СТОП — 3:00' : pace(cur);
    $('p-run').textContent = timer.run ? 'Пауза' : (timer.base ? 'Дальше' : 'Старт');
  }
  function renderStatus() {
    if (!P) return;
    const live = { off: 'загрузится со слайда 3', loading: 'загружается…', ready: 'готова', none: 'нет — покажем кадр' }[status.live] || status.live;
    $('p-status').textContent = 'Программа: ' + live + (status.qr ? ' · QR: ' + status.qr : '') + (status.phones ? ' · с телефонов: ' + status.phones : '');
  }

  // предпросмотр в окне докладчика слушает только «покажи слайд N»
  if (MODE === 'preview') {
    document.body.classList.add('preview');
    addEventListener('message', (e) => {
      if (!e.data || typeof e.data.pitchGo !== 'number') return;
      document.body.style.visibility = e.data.blank ? 'hidden' : '';
      go(e.data.pitchGo, false);
    });
  }

  /* ---------------- старт ---------------- */
  const fromHash = parseInt(location.hash.slice(1), 10);
  if (MODE === 'print') { slides.forEach((s) => s.classList.add('on')); return; }
  scale();
  slides[0].classList.add('on');
  if (fromHash >= 1 && fromHash <= N) go(fromHash - 1, false);
  if (MODE === 'presenter') buildPresenter();
  if (MODE === 'audience') {
    send({ t: 'go', i: cur });
    if (SERVED) { refreshQR(); pollRequests(); if (cur >= monthSlide - 2) ensureLive(); }
  }
  addEventListener('hashchange', () => { const h = parseInt(location.hash.slice(1), 10); if (h >= 1 && h <= N && h - 1 !== cur) go(h - 1); });
})();
