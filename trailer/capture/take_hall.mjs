// Дубль «цех»: вступление программы — стекло встаёт на стеллажи волной (снято в замедлении ×0,3),
// потом в настоящей скорости открывается стол резки для бронзы 600×300 (продолжение — дубль «резка»).
import { launch, stage } from './rig.mjs';

const b = await launch();
const M = await stage(b, { url: 'index.html', w: 1440, h: 810, dpr: 2, cfg: { seed: 3 } });
await M.page.evaluate(() => { const i = document.getElementById('q'); i.value = 'бронза 8 мм, 600×300'; i.dispatchEvent(new Event('input')); });
// первый кадр: пустой цех (листы ещё не появились)
await M.page.evaluate(() => window.__vt.advance(1));
await M.start('hall');
M.speed = 0.3;
M.mark('rise');
await M.waitFor(() => !document.getElementById('pick').hidden, { maxMs: 12000 });
M.mark('pick');
M.speed = 1;
await M.wait(1400);
M.mark('end');
await M.stop();
console.log(M.logs.slice(0, 6).join('\n'));
await b.close();
