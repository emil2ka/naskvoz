// Дубль «резка»: бронза 600×300. Лента кусков, «Взять», портал режет, лист ломается, обрезки отъезжают,
// «Готово» — кусок уходит со стеллажа, обрезки ложатся на склад.
import { launch, stage } from './rig.mjs';

const b = await launch();
const S = await stage(b, { url: 'index.html', w: 1440, h: 810, dpr: 2 });
const P = S.page;
await P.evaluate(() => { const i = document.getElementById('q'); i.value = 'бронза 8 мм, 600×300'; i.dispatchEvent(new Event('input')); });
// вступление и открытие подбора — без записи; всплывашку «Доброе утро» закрываем до съёмки
await S.skip(2600);
await S.waitFor(() => !document.getElementById('pick').hidden && !document.getElementById('take').disabled);
await S.waitFor(() => { const p = document.querySelector('.cp-peek'); return p && !p.hidden; }, { maxMs: 4000 });
await P.evaluate(() => document.querySelector('.cp-peek .ibtn').click());
await S.skip(800);

const step = await P.evaluate(() => { const c = document.getElementById('cards').children; return c[1].offsetLeft - c[0].offsetLeft; });
await S.start('cut');
await S.wait(500);
S.mouse = { x: 1180, y: 700 };
S.showCursor(true);
await S.moveTo(840, 660, 800);
S.mark('ribbon');
await P.evaluate(() => { document.getElementById('cards').style.scrollSnapType = 'none'; });
await S.scrollEl('#cards', step * 2, 1500);
await S.wait(350);
await S.scrollEl('#cards', 0, 1100);
await P.evaluate(() => { document.getElementById('cards').style.scrollSnapType = ''; });
await S.wait(250);
S.mark('take');
await S.clickSel('#take', 650);
S.mark('cut');
await S.moveTo(1010, 760, 900);
S.showCursor(false);
await S.waitFor(() => !document.getElementById('pick-result').hidden, { maxMs: 9000 });
S.mark('result');
await S.wait(400);
S.showCursor(true);
await S.wait(500);
await S.clickSel('#pick-done', 800);
S.mark('done');
await S.moveTo(1150, 640, 700);
S.showCursor(false);
await S.wait(2600);
S.mark('end');
await S.stop();
console.log(S.logs.slice(0, 8).join('\n'));
await b.close();
