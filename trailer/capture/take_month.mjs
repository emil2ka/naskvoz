// Дубль «Месяц в цехе»: вкладка «Раскрой» → «Месяц в цехе» → 30 секунд раскроя, счётчик до итога.
// Снимается в настоящей скорости; ускорение с размытием движения делает retime.py.
import { launch, stage } from './rig.mjs';

const b = await launch();
const M = await stage(b, { url: 'index.html', w: 1440, h: 810, dpr: 2, cfg: { seed: 5 } });
await M.skip(2600);
await M.waitFor(() => !document.getElementById('pick').hidden && !document.getElementById('take').disabled);
await M.page.evaluate(() => document.getElementById('pick-close').click());
await M.waitFor(() => { const p = document.querySelector('.cp-peek'); return p && !p.hidden; }, { maxMs: 4000 });
await M.page.evaluate(() => document.querySelector('.cp-peek .ibtn').click());
await M.skip(1000);

await M.start('month');
await M.wait(300);
M.mouse = { x: 980, y: 300 };
M.showCursor(true);
M.mark('tab');
await M.clickSel('.tab[data-view="cutting"]', 800);
await M.waitFor(() => [...document.querySelectorAll('#sheet button')].some((x) => /Месяц в цехе/.test(x.textContent) && x.offsetParent), { maxMs: 6000 });
M.mark('sheet');
await M.wait(900);
const sel = await M.page.evaluate(() => { const bt = [...document.querySelectorAll('#sheet button')].find((x) => /Месяц в цехе/.test(x.textContent)); bt.id = bt.id || '__month'; return '#' + bt.id; });
await M.clickSel(sel, 900);
M.mark('start');
await M.moveTo(1300, 760, 700);
M.showCursor(false);
await M.waitFor(() => !document.getElementById('month-end').hidden, { maxMs: 34000 });
M.mark('end-card');
await M.wait(3500);
M.mark('end');
const fin = await M.page.evaluate(() => [document.getElementById('me-money').textContent, document.getElementById('me-parts').textContent, document.getElementById('me-rem').textContent, document.getElementById('me-cov').textContent]);
await M.stop();
console.log(fin.join(' | '));
console.log(M.logs.slice(0, 6).join('\n'));
await b.close();
