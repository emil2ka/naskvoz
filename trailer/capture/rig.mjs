// Съёмочная площадка: Chrome без окна, страница программы на виртуальных часах (vtime.js),
// каждый кадр — шаг часов на 1/FPS × скорость и снимок экрана прямо в ffmpeg. Курсор, мышь и ввод текста —
// по кадрам, поэтому дубль повторяется один в один. Две страницы можно снимать вместе (partner): телефон и экран менеджера.
import puppeteer from 'puppeteer-core';
import { spawn } from 'node:child_process';
import { readFileSync, mkdirSync, writeFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const HERE = dirname(fileURLToPath(import.meta.url));
export const OUT = join(HERE, '..', 'out');
export const TAKES = join(OUT, 'public', 'takes');
export const BASE = process.env.NASKVOZ_URL || 'http://127.0.0.1:8774';
const CHROME = process.env.CHROME || '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome';
const SHIM = readFileSync(join(HERE, 'vtime.js'), 'utf8');
// Ввод мыши в фоновую вкладку не доходит (Chrome ждёт кадра, которого фоновая вкладка не рисует), а bringToFront
// ломает эмуляцию экрана соседней вкладки. Поэтому две страницы сразу — это два отдельных браузера.
const front = async () => {};

export const ease = {
  linear: (k) => k,
  inOut: (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2),
  out: (k) => 1 - Math.pow(1 - k, 3),
  sine: (k) => 0.5 - 0.5 * Math.cos(Math.PI * k),
};

export async function launch() {
  return puppeteer.launch({
    executablePath: CHROME,
    headless: true,
    args: ['--enable-gpu', '--ignore-gpu-blocklist', '--use-angle=metal', '--hide-scrollbars', '--force-color-profile=srgb', '--autoplay-policy=no-user-gesture-required', '--disable-background-timer-throttling', '--disable-renderer-backgrounding', '--disable-backgrounding-occluded-windows'],
    defaultViewport: null,
    protocolTimeout: 600000,
  });
}

// Страница на виртуальных часах. opts: { url, w, h, dpr, fps, mobile, cfg }
export async function stage(browser, opts) {
  const { url, w = 1440, h = 810, dpr = 2, fps = 60, mobile = false, cfg = {} } = opts;
  const page = await browser.newPage();
  const cdp = await page.createCDPSession();
  await page.setViewport({ width: w, height: h, deviceScaleFactor: dpr, isMobile: mobile, hasTouch: mobile });
  await page.emulateTimezone('Asia/Almaty');
  if (mobile) await page.setUserAgent('Mozilla/5.0 (iPhone; CPU iPhone OS 19_1 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/19.1 Mobile/15E148 Safari/604.1');
  await page.evaluateOnNewDocument(`window.__VT_CFG__ = ${JSON.stringify({ touch: mobile, ...cfg })};\n${SHIM}`);
  const logs = [];
  page.on('console', (m) => { const t = m.text(); if (m.type() === 'error' || m.type() === 'warn') logs.push(m.type() + ': ' + t); });
  page.on('pageerror', (e) => logs.push('pageerror: ' + e.message));
  const full = /^https?:/.test(url) ? url : BASE + '/' + url;
  await page.goto(full, { waitUntil: 'networkidle0', timeout: 120000 });

  const S = {
    page, cdp, w, h, dpr, fps, logs,
    dt: 1000 / fps, speed: 1, partner: null,
    rec: null, frames: 0, mouse: { x: w * 0.62, y: h * 0.72 }, cursorOn: false, cursorAlpha: 0, press: 0,
    // один кадр этой страницы (без партнёра)
    async step1() {
      await page.evaluate((dt) => window.__vt.advance(dt), S.dt * S.speed);
      const want = S.cursorOn ? 1 : 0;
      S.cursorAlpha += Math.sign(want - S.cursorAlpha) * Math.min(Math.abs(want - S.cursorAlpha), 0.16);
      if (S.cursorAlpha > 0 || S._cursorWasOn) await page.evaluate((x, y, a, p) => window.__vt.cursor(x, y, { show: a > 0, alpha: a, press: p }), S.mouse.x, S.mouse.y, S.cursorAlpha, S.press);
      S._cursorWasOn = S.cursorAlpha > 0;
      if (S.rec) await S.grab();
    },
    async tick(n = 1) {
      for (let i = 0; i < n; i++) { await S.step1(); if (S.partner) await S.partner.step1(); }
    },
    // прокрутить без съёмки (подготовка кадра)
    async skip(ms) {
      const n = Math.round(ms / S.dt), a = S.rec, b = S.partner && S.partner.rec;
      S.rec = null; if (S.partner) S.partner.rec = null;
      await S.tick(n);
      S.rec = a; if (S.partner) S.partner.rec = b;
    },
    async wait(ms) { await S.tick(Math.max(1, Math.round(ms / S.dt))); },
    async waitFor(fn, { maxMs = 8000, arg } = {}) {
      const n = Math.round(maxMs / S.dt);
      for (let i = 0; i < n; i++) { if (await page.evaluate(fn, arg)) return true; await S.tick(1); }
      console.warn('  waitFor: не дождался', String(fn).slice(0, 90));
      return false;
    },
    async grab() {
      // clip.scale обязателен: без него Chrome отдаёт снимок в CSS-пикселях, а не в настоящих
      const r = await cdp.send('Page.captureScreenshot', { format: 'jpeg', quality: 95, clip: { x: 0, y: 0, width: w, height: h, scale: dpr } });
      const buf = Buffer.from(r.data, 'base64');
      if (!S.rec.proc.stdin.write(buf)) await new Promise((ok) => S.rec.proc.stdin.once('drain', ok));
      S.rec.vts.push(await page.evaluate(() => window.__vt.now));
      S.frames++;
    },
    // запись дубля в mp4 (H.264, почти без потерь)
    async start(name) {
      mkdirSync(TAKES, { recursive: true });
      const file = join(TAKES, name + '.mp4');
      const proc = spawn('ffmpeg', ['-y', '-loglevel', 'error', '-f', 'image2pipe', '-framerate', String(fps), '-c:v', 'mjpeg', '-i', '-',
        // снимки JPEG — матрица BT.601 и полный диапазон; в видео — честный BT.709 и ограниченный диапазон
        '-vf', 'scale=in_range=full:in_color_matrix=bt601,format=gbrp,scale=out_range=tv:out_color_matrix=bt709,format=yuv420p', '-c:v', 'libx264', '-preset', 'medium', '-crf', '12', '-color_range', 'tv', '-color_primaries', 'bt709', '-color_trc', 'bt709', '-colorspace', 'bt709', '-movflags', '+faststart', file], { stdio: ['pipe', 'inherit', 'inherit'] });
      S.rec = { name, file, proc, vts: [], marks: [], clicks: [], sfx0: await page.evaluate(() => window.__sfx.length) };
      S.frames = 0;
      await S.grab();             // кадр 0 — текущее состояние
    },
    mark(label) { if (S.rec) S.rec.marks.push({ label, frame: S.frames }); console.log(`  [${S.rec ? S.frames : '-'}] ${label}`); },
    async stop() {
      const r = S.rec; S.rec = null;
      r.proc.stdin.end();
      await new Promise((ok) => r.proc.on('close', ok));
      const sfx = (await page.evaluate(() => window.__sfx)).slice(r.sfx0).filter((e) => e.t0 >= r.vts[0] - 50);
      const meta = { name: r.name, fps, frames: S.frames, seconds: S.frames / fps, w: w * dpr, h: h * dpr, marks: r.marks, clicks: r.clicks, vts: r.vts, sfx };
      writeFileSync(join(TAKES, r.name + '.json'), JSON.stringify(meta));
      console.log(`  дубль ${r.name}: ${S.frames} кадров, ${(S.frames / fps).toFixed(2)} с, звуков ${sfx.length}`);
      return meta;
    },

    /* ---------- руки ---------- */
    showCursor(on = true) { S.cursorOn = on; },
    async moveTo(x, y, ms = 700, e = ease.inOut) {
      await front(page);
      const n = Math.max(1, Math.round(ms / S.dt)), x0 = S.mouse.x, y0 = S.mouse.y;
      const bend = Math.min(50, Math.hypot(x - x0, y - y0) * 0.1);          // лёгкая дуга, как у руки
      const nx = -(y - y0), ny = x - x0, nl = Math.hypot(nx, ny) || 1;
      for (let i = 1; i <= n; i++) {
        const k = e(i / n), arc = Math.sin(Math.PI * k) * bend;
        S.mouse.x = x0 + (x - x0) * k + (nx / nl) * arc; S.mouse.y = y0 + (y - y0) * k + (ny / nl) * arc;
        await page.mouse.move(S.mouse.x, S.mouse.y);
        await S.tick(1);
      }
    },
    async click({ holdMs = 100 } = {}) {
      await front(page);
      if (S.rec) S.rec.clicks.push(S.frames); S.press = 1; await page.mouse.down(); await S.tick(Math.max(1, Math.round(holdMs / S.dt)));
      await page.mouse.up();
      for (const p of [0.7, 0.4, 0.15]) { S.press = p; await S.tick(1); }
      S.press = 0;
    },
    async clickAt(x, y, ms = 700, pause = 140) { await S.moveTo(x, y, ms); await S.wait(pause); await S.click(); },
    async rect(sel) {
      const r = await page.evaluate((s) => { const e = document.querySelector(s); if (!e) return null; const b = e.getBoundingClientRect(); return { x: b.left + b.width / 2, y: b.top + b.height / 2, l: b.left, t: b.top, w: b.width, h: b.height }; }, sel);
      if (!r) throw new Error('нет элемента ' + sel);
      return r;
    },
    async clickSel(sel, ms = 700, dx = 0, dy = 0, pause = 140) { const c = await S.rect(sel); await S.clickAt(c.x + dx, c.y + dy, ms, pause); },
    async type(text, perCharMs = 60) {
      await front(page);
      for (const ch of text) { await page.keyboard.type(ch); await S.tick(Math.max(1, Math.round((perCharMs * (0.75 + Math.random() * 0.5)) / S.dt))); }
    },
    async key(k) { await front(page); await page.keyboard.press(k); await S.tick(1); },
    // плавная прокрутка элемента по кадрам (без smooth-scroll браузера, он идёт по настоящим часам)
    async scrollEl(sel, to, ms = 900, e = ease.inOut) {
      const from = await page.evaluate((s) => document.querySelector(s).scrollLeft, sel);
      const n = Math.max(1, Math.round(ms / S.dt));
      for (let i = 1; i <= n; i++) { await page.evaluate((s, v) => { document.querySelector(s).scrollLeft = v; }, sel, from + (to - from) * e(i / n)); await S.tick(1); }
    },
  };
  return S;
}

export async function post(path, body = {}) {
  const r = await fetch(BASE + '/api/' + path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  return r.json().catch(() => ({}));
}
