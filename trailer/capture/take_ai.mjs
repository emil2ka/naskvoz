// Дубль «AI-менеджер»: всплывашка «Доброе утро!» → «Собрать» → живые шаги, карточки, куски горят на стеллажах,
// текст печатается, «N чисел из данных». Живой ключ Claude Haiku 5.5; поток ответа приходит с настоящими задержками
// (paceStreams в vtime.js), поэтому скорость на видео — как в жизни.
import { launch, stage } from './rig.mjs';

const name = process.argv[2] || 'ai';
const b = await launch();
const M = await stage(b, { url: 'index.html', w: 1440, h: 810, dpr: 2, cfg: { seed: 11, paceStreams: true } });
await M.skip(2600);
await M.waitFor(() => !document.getElementById('pick').hidden && !document.getElementById('take').disabled);
await M.page.evaluate(() => document.getElementById('pick-close').click());
await M.waitFor(() => { const p = document.querySelector('.cp-peek'); return p && !p.hidden; }, { maxMs: 4000 });
await M.skip(900);

await M.start(name);
await M.wait(500);
M.mouse = { x: 900, y: 560 };
M.showCursor(true);
M.mark('collect');
await M.clickSel('.cp-peek .cp-b.lime', 900);
await M.moveTo(1060, 640, 800);
M.showCursor(false);
await M.waitFor(() => document.querySelector('.cp-orb.busy'), { maxMs: 3000 });
M.mark('busy');
await M.waitFor(() => !document.querySelector('.cp-orb.busy'), { maxMs: 30000 });
M.mark('done');
await M.wait(2600);
// продолжение разговора: вопрос печатается в строке помощника
const follow = process.argv[3];
if (follow) {
  M.showCursor(true);
  await M.clickSel('#cp .cp-field', 800);
  M.mark('type');
  await M.type(follow, 55);
  await M.wait(250);
  M.mark('send2');
  await M.key('Enter');
  await M.moveTo(1180, 620, 700);
  M.showCursor(false);
  await M.waitFor(() => document.querySelector('.cp-orb.busy'), { maxMs: 3000 });
  await M.waitFor(() => !document.querySelector('.cp-orb.busy'), { maxMs: 30000 });
  M.mark('done2');
  await M.wait(2600);
}
M.mark('end');
const info = await M.page.evaluate(() => ({ text: document.querySelector('#cp')?.innerText.slice(0, 1500), streams: window.__vtStreams }));
await M.stop();
console.log(JSON.stringify(info, null, 1));
console.log(M.logs.slice(0, 6).join('\n'));
await b.close();
