// Виртуальное время для съёмки кадр за кадром. Подключается до скриптов страницы (evaluateOnNewDocument).
// Страница живёт только тогда, когда съёмка говорит __vt.advance(мс): таймеры, requestAnimationFrame,
// performance.now, Date, CSS-анимации и переходы идут по виртуальным часам. Поэтому каждый кадр ровно через
// 1/60 с, как бы долго ни снимался. Звуки программы (WebAudio) пишутся в OfflineAudioContext по тем же часам
// и в конце отдаются в WAV — щелчки резки совпадают с картинкой до сэмпла.
(() => {
  if (window.__vt) return;
  const cfg = window.__VT_CFG__ || {};
  const R = {
    setTimeout: window.setTimeout.bind(window),
    now: performance.now.bind(performance),
    Date: window.Date,
  };
  const VT0 = 1000;                       // не ноль: в коде страницы 0 значит «ещё не было»
  let vt = VT0, seq = 1;
  const BASE = cfg.date || R.Date.UTC(2026, 10, 30, 4, 12, 0);   // 30.11.2026 09:12 по Алматы

  /* ---------- часы ---------- */
  Object.defineProperty(performance, 'now', { configurable: true, value: () => vt });
  const RealDate = R.Date;
  class VDate extends RealDate {
    constructor(...a) { if (a.length === 0) super(BASE + (vt - VT0)); else super(...a); }
    static now() { return BASE + (vt - VT0); }
  }
  window.Date = VDate;

  // повторяемые дубли: Math.random с семенем
  let seed = cfg.seed || 12345;
  Math.random = () => { seed |= 0; seed = (seed + 0x6d2b79f5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };

  // вкладка всегда «на виду»: иначе фоновая страница опрашивает заявки раз в 5 с вместо 2 с
  Object.defineProperty(Document.prototype, 'hidden', { configurable: true, get: () => false });
  Object.defineProperty(Document.prototype, 'visibilityState', { configurable: true, get: () => 'visible' });

  /* ---------- таймеры и кадры ---------- */
  const timers = new Map();
  window.setTimeout = (fn, ms = 0, ...args) => { const id = seq++; timers.set(id, { due: vt + Math.max(0, +ms || 0), fn, args, iv: 0, order: id }); return id; };
  window.setInterval = (fn, ms = 0, ...args) => { const id = seq++; const iv = Math.max(1, +ms || 0); timers.set(id, { due: vt + iv, fn, args, iv, order: id }); return id; };
  window.clearTimeout = window.clearInterval = (id) => { timers.delete(id); };
  const rafs = new Map();
  window.requestAnimationFrame = (cb) => { const id = seq++; rafs.set(id, cb); return id; };
  window.cancelAnimationFrame = (id) => { rafs.delete(id); };
  // дать отработать промисам и сети; через MessageChannel, а не setTimeout: таймеры фоновой вкладки Chrome тормозит до 1 с
  const chan = new MessageChannel(), waiting = [];
  chan.port1.onmessage = () => { const r = waiting.shift(); if (r) r(); };
  const yieldReal = () => new Promise((r) => { waiting.push(r); chan.port2.postMessage(0); });

  /* ---------- CSS-анимации ---------- */
  const born = new WeakMap();
  function syncAnimations() {
    for (const a of document.getAnimations()) {
      let s = born.get(a);
      if (s === undefined) { s = vt; born.set(a, s); try { a.pause(); } catch { /* */ } }
      try { a.currentTime = vt - s; } catch { /* */ }
    }
  }

  /* ---------- сеть: поток AI-менеджера приходит с настоящими задержками, но по виртуальным часам ---------- */
  // Иначе ответ модели (2–4 с) за время медленной съёмки успевал бы прийти «мгновенно».
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input, init) => {
    const url = typeof input === 'string' ? input : input.url;
    if (!cfg.paceStreams || !/\/api\/copilot/.test(url)) return realFetch(input, init);
    const t0r = R.now(), t0v = vt;
    const res = await realFetch(input, init);
    const chunks = []; let ended = false, failed = null;
    (async () => {
      try { const rd = res.body.getReader(); for (;;) { const { value, done } = await rd.read(); if (done) break; chunks.push({ at: R.now() - t0r, value }); } }
      catch (e) { failed = e; } finally { ended = true; }
    })();
    const head = R.now() - t0r;
    // заголовки тоже отдаём не раньше, чем пришли бы в реальном времени
    await new Promise((ok) => { const w = () => (vt - t0v >= head ? ok() : window.setTimeout(w, 16)); w(); });
    let i = 0;
    const body = new ReadableStream({
      pull(ctrl) {
        return new Promise((ok) => {
          const w = () => {
            if (i < chunks.length && vt - t0v >= chunks[i].at) { ctrl.enqueue(chunks[i++].value); ok(); return; }
            if (ended && i >= chunks.length) { if (failed) ctrl.error(failed); else ctrl.close(); ok(); return; }
            window.setTimeout(w, 16);
          };
          w();
        });
      },
    });
    window.__vtStreams = (window.__vtStreams || []).concat([{ url, t0v, head }]);
    return new Response(body, { status: res.status, statusText: res.statusText, headers: res.headers });
  };

  /* ---------- звук ---------- */
  const SR = 48000, LEN = (cfg.audioSeconds || 150) * SR;
  let off = null;
  function ctx() { if (!off) off = new OfflineAudioContext(1, LEN, SR); return off; }
  // Журнал звуков: что и когда запустила программа (для монтажа с замедлением звук собирается заново по журналу).
  const sfx = window.__sfx = [];
  let lastFilter = null;
  const secToVt = (s) => VT0 + s * 1000;
  function logged(node, info) {
    const start = node.start.bind(node), stop = node.stop.bind(node);
    node.start = (t = 0, ...r) => { info.t0 = secToVt(t || (vt - VT0) / 1000); if (info.kind === 'noise' && lastFilter) { info.ftype = lastFilter.type; info.freq = lastFilter.frequency.value; } if (info.kind === 'osc') { info.otype = node.type; info.freq = node.frequency.value; } sfx.push(info); return start(t, ...r); };
    node.stop = (t = 0, ...r) => { info.t1 = secToVt(t || (vt - VT0) / 1000); return stop(t, ...r); };
    return node;
  }
  function FakeAC() {
    const o = ctx();
    return new Proxy(o, {
      get(t, k) {
        if (k === 'currentTime') return (vt - VT0) / 1000;
        if (k === 'state') return 'running';
        if (k === 'resume' || k === 'suspend' || k === 'close') return () => Promise.resolve();
        if (k === 'createBufferSource') return () => logged(t.createBufferSource(), { kind: 'noise' });
        if (k === 'createOscillator') return () => logged(t.createOscillator(), { kind: 'osc' });
        if (k === 'createBiquadFilter') return () => (lastFilter = t.createBiquadFilter());
        const v = Reflect.get(t, k, t);
        return typeof v === 'function' ? v.bind(t) : v;
      },
    });
  }
  window.AudioContext = window.webkitAudioContext = FakeAC;

  /* ---------- курсор (рисуется в кадре, вне #stage, поэтому стекло его не видит) ---------- */
  let cur = null;
  function cursor() {
    if (cur) return cur;
    cur = document.createElement('div');
    cur.id = '__vt-cursor';
    if (cfg.touch) {
      // палец на телефоне: мягкий круг, как в записи экрана iPhone
      cur.innerHTML = '<div style="width:46px;height:46px;border-radius:50%;background:rgba(255,255,255,0.42);border:2px solid rgba(13,18,23,0.28);box-shadow:0 4px 14px rgba(13,18,23,0.25);backdrop-filter:blur(2px)"></div>';
      Object.assign(cur.style, { position: 'fixed', left: '0', top: '0', width: '46px', height: '46px', zIndex: 2147483647, pointerEvents: 'none', transformOrigin: '23px 23px', opacity: '0' });
      cur.dataset.touch = '1';
    } else {
      cur.innerHTML = '<svg width="30" height="38" viewBox="0 0 30 38"><defs><filter id="__cs" x="-50%" y="-50%" width="200%" height="200%"><feDropShadow dx="0" dy="2.2" stdDeviation="2.4" flood-color="#0d1217" flood-opacity="0.38"/></filter></defs>' +
        '<path filter="url(#__cs)" d="M3 2.5 L3 29.5 L9.6 23.6 L14 33.6 L19 31.4 L14.6 21.6 L23.4 21.4 Z" fill="#0d1217" stroke="#fff" stroke-width="2.3" stroke-linejoin="round"/></svg>';
      Object.assign(cur.style, { position: 'fixed', left: '0', top: '0', width: '30px', height: '38px', zIndex: 2147483647, pointerEvents: 'none', transformOrigin: '3px 2.5px', opacity: '0', willChange: 'transform' });
    }
    document.documentElement.appendChild(cur);
    return cur;
  }

  window.__vt = {
    get now() { return vt; },
    VT0,
    async advance(dt) {
      const target = vt + dt;
      for (let guard = 0; guard < 3000; guard++) {
        let best = null, bid = 0;
        for (const [id, t] of timers) if (t.due <= target && (!best || t.due < best.due || (t.due === best.due && t.order < best.order))) { best = t; bid = id; }
        if (!best) break;
        vt = Math.max(vt, best.due);
        if (best.iv) { best.due += best.iv; best.order = seq++; } else timers.delete(bid);
        try { if (typeof best.fn === 'function') best.fn(...best.args); } catch (e) { console.error('vt timer', e); }
        await yieldReal();
      }
      vt = target;
      const list = [...rafs.values()]; rafs.clear();
      for (const cb of list) { try { cb(vt); } catch (e) { console.error('vt raf', e); } }
      await yieldReal();
      syncAnimations();
      return vt;
    },
    pending() { return { timers: timers.size, rafs: rafs.size }; },
    cursor(x, y, { show = true, press = 0, alpha = 1 } = {}) {
      const c = cursor();
      c.style.opacity = show ? String(alpha) : '0';
      if (c.dataset.touch) c.style.transform = `translate(${(x - 23).toFixed(2)}px, ${(y - 23).toFixed(2)}px) scale(${(1 - 0.22 * press).toFixed(3)})`;
      else c.style.transform = `translate(${(x - 3).toFixed(2)}px, ${(y - 2.5).toFixed(2)}px) scale(${(1 - 0.14 * press).toFixed(3)})`;
    },
    async audio(fromMs, toMs) {
      if (!off) return null;
      const buf = await off.startRendering();
      const d = buf.getChannelData(0);
      const a = Math.max(0, Math.round((fromMs - VT0) / 1000 * SR)), b = Math.min(d.length, Math.round((toMs - VT0) / 1000 * SR));
      const n = Math.max(0, b - a), pcm = new Int16Array(n);
      for (let i = 0; i < n; i++) pcm[i] = Math.max(-32768, Math.min(32767, Math.round(d[a + i] * 32767)));
      const bytes = new Uint8Array(pcm.buffer);
      let s = '';
      for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
      return { rate: SR, b64: btoa(s) };
    },
  };
})();
