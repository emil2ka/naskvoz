// Дубль «клиент»: экран менеджера и телефон снимаются вместе, кадр в кадр.
// Менеджер открывает QR → телефон открывает витрину по публичной ссылке (cloudflared) → зеркало, размер,
// «Отправить» → заявка идёт через сервер → на экране менеджера QR закрывается, кусок горит и летит на стол.
// Перед съёмкой: POST /api/public/start и дождаться reachable; после — POST /api/public/stop.
import { launch, stage, BASE, ease } from './rig.mjs';

const pub = await fetch(BASE + '/api/public').then((r) => r.json());
if (!pub.url || !pub.reachable) throw new Error('Публичная ссылка не готова: ' + JSON.stringify({ state: pub.state, url: pub.url, reachable: pub.reachable }));
const b = await launch();
const M = await stage(b, { url: 'index.html', w: 1440, h: 810, dpr: 2, cfg: { seed: 7 } });
await M.skip(2600);
await M.waitFor(() => !document.getElementById('pick').hidden && !document.getElementById('take').disabled);
await M.page.evaluate(() => document.getElementById('pick-close').click());
await M.waitFor(() => { const p = document.querySelector('.cp-peek'); return p && !p.hidden; }, { maxMs: 4000 });
await M.page.evaluate(() => document.querySelector('.cp-peek .ibtn').click());
await M.skip(1200);

const b2 = await launch();
const P = await stage(b2, { url: pub.url, w: 390, h: 844, dpr: 3, mobile: true, cfg: { seed: 9 } });
await P.skip(1500);
M.partner = P; P.partner = M;

// ползунок витрины: значение по кадрам, палец над бегунком
async function slide(id, to, ms) {
  const r = await P.page.evaluate((id) => { const e = document.getElementById(id); const b = e.getBoundingClientRect(); return { min: +e.min, max: +e.max, v: +e.value, l: b.left, w: b.width, y: b.top + b.height / 2 }; }, id);
  const x = (v) => r.l + 14 + (r.w - 28) * (v - r.min) / (r.max - r.min);
  const n = Math.round(ms / P.dt);
  for (let i = 1; i <= n; i++) {
    const v = Math.round((r.v + (to - r.v) * ease.inOut(i / n)) / 10) * 10;
    await P.page.evaluate((id, v) => { const e = document.getElementById(id); if (+e.value !== v) { e.value = v; e.dispatchEvent(new Event('input', { bubbles: true })); } }, id, v);
    P.mouse = { x: x(v), y: r.y };
    await P.tick(1);
  }
  return { x, r };
}
async function thumb(id) {
  return P.page.evaluate((id) => { const e = document.getElementById(id); const b = e.getBoundingClientRect(); return { x: b.left + 14 + (b.width - 28) * (e.value - e.min) / (e.max - e.min), y: b.top + b.height / 2 }; }, id);
}

await M.start('client_mgr');
await P.start('client_phone');
await M.wait(400);
M.mouse = { x: 980, y: 420 };
M.showCursor(true);
M.mark('qr');
await M.clickSel('#qr-open', 800);
await M.moveTo(1010, 300, 700);
M.showCursor(false);
await M.waitFor(() => !!document.querySelector('#qr-box svg'), { maxMs: 4000 });
M.mark('qr-shown');
await M.wait(1400);

// телефон: прокрутить лист витрины к ползункам размера
P.mark('phone');
async function scrollPanel(to, ms) {
  const from = await P.page.evaluate(() => document.querySelector('.panel.left').scrollTop);
  const n = Math.round(ms / P.dt);
  for (let i = 1; i <= n; i++) { await P.page.evaluate((v) => { document.querySelector('.panel.left').scrollTop = v; }, from + (to - from) * ease.inOut(i / n)); await P.tick(1); }
}
await P.wait(300);
const toSliders = await P.page.evaluate(() => { const p = document.querySelector('.panel.left'); const w = document.getElementById('w').getBoundingClientRect(); return Math.min(p.scrollHeight - p.clientHeight, p.scrollTop + w.top - 600); });
await scrollPanel(toSliders, 700);
await P.wait(250);
const t0 = await thumb('w');
P.mouse = { x: t0.x + 40, y: t0.y + 60 };
P.showCursor(true);
await P.moveTo(t0.x, t0.y, 500);
P.press = 1; await P.wait(120);
P.mark('slide');
await slide('w', 650, 1100);
await P.wait(250);
await slide('w', 500, 900);
await P.page.evaluate(() => document.getElementById('w').dispatchEvent(new Event('change', { bubbles: true })));
P.press = 0;
P.mark('snapped');
await P.wait(500);
P.showCursor(false);
await P.wait(300);
// прокрутить лист к предложениям
const sc = await P.page.evaluate(() => { const p = document.querySelector('.panel.left'); const o = document.getElementById('offers').getBoundingClientRect(); const pr = p.getBoundingClientRect(); return { from: p.scrollTop, to: Math.min(p.scrollHeight - p.clientHeight, p.scrollTop + o.top - pr.top - 12) }; });
P.mark('scroll');
await scrollPanel(sc.to, 800);
await P.wait(500);
P.showCursor(true);
const on = await P.rect('.offer.on');
P.mouse = { x: on.x + 30, y: on.y + 70 };
await P.clickAt(on.x + 20, on.y, 450);
await P.wait(500);
P.mark('send');
await P.clickSel('#send', 600);
P.mark('sent');
await P.wait(400);
P.showCursor(false);
// менеджер получает заявку
await M.waitFor(() => { const t = document.getElementById('toast'); return !t.hidden && /витрины/.test(t.textContent); }, { maxMs: 9000 });
M.mark('arrived');
await M.wait(3600);
M.mark('end');
await M.stop();
await P.stop();
console.log('M', M.logs.slice(0, 6).join('\n'));
console.log('P', P.logs.slice(0, 6).join('\n'));
await b.close();
await b2.close();
