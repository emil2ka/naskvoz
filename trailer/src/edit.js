// Монтажный лист трейлера — один источник для картинки (Remotion) и звука (tools/audio_events.mjs → audio/mix.py).
// Время — в кадрах при 60 к/с. Музыка 100 уд/мин: доля = 36 кадров, такт = 144.
// Кадры дублей берутся по меткам съёмки (src/takes.gen.js), поэтому пересъёмка не ломает монтаж.
import { TAKES } from './takes.gen.js';

export const FPS = 60, BEAT = 36, BAR = 144;
const mk = (take, label, off = 0) => {
  const t = TAKES[take];
  if (!t) throw new Error('нет дубля ' + take);
  if (!(label in t.marks)) throw new Error(`нет метки ${label} в ${take}`);
  return t.marks[label] + off;
};
const click = (take, after, n = 0) => (TAKES[take].clicks || []).filter((c) => c >= mk(take, after))[n];

// Сборка по порядку: каждый клип встаёт после предыдущего (с нахлёстом overlap кадров).
function build() {
  const L = [], cues = [];
  let t = 0;
  const shot = (o) => { const at = o.at ?? t - (o.overlap || 0); L.push({ type: 'shot', ...o, at }); t = at + o.dur; return at; };
  const put = (o) => { L.push(o); return o.at; };
  const cue = (at, kind, opt = {}) => cues.push({ at, kind, ...opt });
  const sections = {};

  /* ---------- 1. Цех: стекло встаёт на стеллажи ---------- */
  sections.open = 0;
  const hallEnd = mk('hall', 'pick') + 14;
  shot({ take: 'hall', from: 0, dur: hallEnd, fadeIn: 50, cam: [{ f: 0, x: 1020, y: 800, z: 1.62 }, { f: 210, x: 1120, y: 810, z: 1.32, e: 'soft' }, { f: hallEnd, x: 1440, y: 810, z: 1.0, e: 'inOut' }] });
  put({ type: 'caption', at: 46, dur: 150, text: 'На складе —\n*200* кусков стекла', side: 'left', y: 'top' });
  put({ type: 'caption', at: 196, dur: 128, text: 'Каждый — это *деньги*', side: 'left', y: 'top' });
  cue(0, 'swell'); cue(46, 'ting'); cue(196, 'ting', { pitch: 1.5 });
  // стол резки наплывом (как в программе)
  shot({ take: 'hall', from: hallEnd, dur: 46, cam: [{ f: 0, x: 1440, y: 810, z: 1.0 }] });

  /* ---------- 2. Подбор и резка ---------- */
  sections.cut = t;
  const c0 = 40;
  shot({ take: 'cut', from: c0, dur: mk('cut', 'take') - c0 + 24, sfx: true, cam: [{ f: 0, x: 1440, y: 810, z: 1.0 }, { f: 120, x: 1640, y: 1010, z: 1.22, e: 'inOut' }, { f: mk('cut', 'take') - c0 + 24, x: 1560, y: 1040, z: 1.3, e: 'soft' }] });
  put({ type: 'caption', at: t - 196, dur: 186, text: 'Нужный кусок —\n*уже* на складе', side: 'left', y: 'top' });
  cue(t - 196, 'ting');
  const takeClick = click('cut', 'take');
  shot({ take: 'cut', from: mk('cut', 'take') + 24, dur: takeClick - mk('cut', 'take') - 24 + 26, sfx: true, cam: [{ f: 0, x: 1450, y: 1470, z: 2.0 }, { f: 60, x: 1440, y: 1490, z: 2.15, e: 'linear' }] });
  const cutFrom = takeClick + 26, cutTo = mk('cut', 'result') + 6;
  shot({ take: 'cut', from: cutFrom, dur: cutTo - cutFrom, sfx: true, cam: [
    { f: 0, x: 1470, y: 770, z: 1.55 },
    { f: Math.round((cutTo - cutFrom) * 0.62), x: 1460, y: 770, z: 2.05, e: 'soft' },
    { f: cutTo - cutFrom, x: 1490, y: 820, z: 1.6, e: 'inOut' },
  ] });
  put({ type: 'pill', at: t - (cutTo - cutFrom) + 40, dur: cutTo - cutFrom - 50, text: 'Режем из остатка, *не* из нового листа', side: 'left', y: 'bottom' });
  shot({ take: 'cut', from: cutTo, dur: 92, sfx: true, cam: [{ f: 0, x: 1440, y: 1230, z: 1.62 }, { f: 92, x: 1440, y: 1250, z: 1.72, e: 'linear' }] });
  const doneFrom = mk('cut', 'done') - 2;
  shot({ take: 'cut', from: doneFrom, dur: TAKES.cut.frames - doneFrom - 2, sfx: true, cam: [{ f: 0, x: 1300, y: 860, z: 1.0 }, { f: 190, x: 980, y: 780, z: 1.42, e: 'soft' }] });
  put({ type: 'caption', at: t - 170, dur: 166, text: 'Обрезки —\n*обратно* на склад', side: 'left', y: 'top' });
  cue(t - 170, 'ting', { pitch: 1.25 });

  /* ---------- 3. Клиент: QR → телефон → заявка в цехе ---------- */
  sections.client = t;
  const qrShown = mk('client_mgr', 'qr-shown');
  put({ type: 'card', at: t, dur: 100, text: 'Клиент заказывает *сам*', bg: { take: 'client_mgr', from: 20 } }); cue(t, 'whoosh'); cue(t + 10, 'ting');
  t += 100;
  shot({ take: 'client_mgr', from: 28, dur: qrShown - 28 + 80, sfx: true, cam: [{ f: 0, x: 1440, y: 810, z: 1.0 }, { f: qrShown - 28 + 20, x: 1440, y: 790, z: 1.45, e: 'inOut' }, { f: qrShown - 28 + 80, x: 1440, y: 790, z: 1.55, e: 'linear' }] });
  // телефон: витрина в рамке поверх размытого экрана с QR
  const ph = (l, o = 0) => mk('client_phone', l, o);
  const sendClick = click('client_phone', 'send');
  const segs = [
    [ph('phone', 36), ph('snapped', 24)],
    [ph('scroll', 34), ph('send', -12)],
    [ph('send', -12), sendClick + 54],
  ];
  const lens = segs.map(([a, b]) => b - a);
  const sendRel = 40 + lens[0] + lens[1] + (sendClick - segs[2][0]);
  const phoneDur = 40 + lens[0] + lens[1] + lens[2];
  const lines = [
    { at: 44, dur: lens[0] - 4, text: 'Размер сам встаёт\nв *готовый кусок*', sub: 'со склада — дешевле нового стекла' },
    { at: 40 + lens[0] + 6, dur: lens[1] + lens[2] - 6, text: 'Одна кнопка —\nи заявка *в цехе*' },
  ];
  put({ type: 'phone', at: t, dur: phoneDur, segs, sendAt: sendRel, lines, bg: { take: 'client_mgr', from: qrShown + 60 }, sfx: true });
  cue(t, 'whoosh', { gain: 0.6 }); cue(t + 44, 'ting'); cue(t + 40 + lens[0] + 6, 'ting', { pitch: 1.25 });
  cue(t + sendRel, 'send');
  t += phoneDur;
  const arr = mk('client_mgr', 'arrived');
  shot({ take: 'client_mgr', from: arr - 24, dur: 230, sfx: true, cam: [{ f: 0, x: 1440, y: 810, z: 1.0 }, { f: 70, x: 1340, y: 780, z: 1.28, e: 'inOut' }, { f: 230, x: 1280, y: 800, z: 1.5, e: 'soft' }] });
  put({ type: 'caption', at: t - 196, dur: 192, text: 'Заявка — *сразу* в цехе', side: 'left', y: 'top' });
  cue(t - 196, 'ting', { pitch: 1.5 });

  /* ---------- 4. AI-менеджер ---------- */
  sections.ai = t;
  put({ type: 'card', at: t, dur: 96, text: 'AI-менеджер', sub: 'Claude Haiku 5.5 · утро — одной кнопкой', bg: { take: 'ai', from: 10 } }); cue(t, 'whoosh'); cue(t + 10, 'ting');
  t += 96;
  const col = click('ai', 'collect');
  shot({ take: 'ai', from: col - 44, dur: 70, sfx: true, cam: [{ f: 0, x: 1500, y: 280, z: 2.25 }, { f: 70, x: 1530, y: 270, z: 2.4, e: 'linear' }] });
  shot({ take: 'ai', from: col + 26, dur: 176, sfx: true, cam: [{ f: 0, x: 2440, y: 640, z: 1.75 }, { f: 176, x: 2440, y: 760, z: 1.9, e: 'soft' }] });
  const done = mk('ai', 'done');
  const chip = shot({ take: 'ai', from: done - 30, dur: 150, cam: [{ f: 0, x: 2440, y: 1000, z: 1.7 }, { f: 120, x: 2170, y: 1340, z: 2.3, e: 'inOut' }, { f: 150, x: 2160, y: 1350, z: 2.36, e: 'linear' }] });
  put({ type: 'caption', at: chip + 60, dur: 90, text: 'Каждое число —\n*из данных*', side: 'left', y: 'top' });
  cue(chip + 60, 'ting', { pitch: 1.33 });
  if (TAKES.ai.marks.type != null) {
    const ty = mk('ai', 'type'), s2 = mk('ai', 'send2');
    shot({ take: 'ai', from: ty - 6, dur: s2 - ty + 26, sfx: true, cam: [{ f: 0, x: 2420, y: 1440, z: 2.1 }, { f: s2 - ty + 26, x: 2450, y: 1440, z: 2.2, e: 'linear' }] });
    // 40 зеркал горят на стеллажах с кадра ≈ send2+105 до ≈ send2+190 (замерено по кадрам дубля)
    const glowAt = s2 + 84;
    const g = shot({ take: 'ai', from: glowAt, dur: 106, sfx: true, cam: [{ f: 0, x: 1000, y: 760, z: 1.38 }, { f: 106, x: 960, y: 760, z: 1.55, e: 'soft' }] });
    put({ type: 'caption', at: g + 22, dur: 84, text: 'Зеркала *горят*\nна стеллажах', side: 'left', y: 'top' });
    cue(g + 22, 'ting', { pitch: 1.5 });
  }

  /* ---------- 5. Месяц в цехе ---------- */
  sections.month = t;
  put({ type: 'card', at: t, dur: 110, text: 'Месяц заказов —\n*за 30 секунд*', bg: { take: 'month_fast', from: 10 }, dark: false });
  const riserAt = t;
  t += 110;
  const mStart = mk('month_fast', 'start');
  shot({ take: 'month_fast', from: mk('month_fast', 'tab') + 20, dur: mStart - mk('month_fast', 'tab') - 20 + 6, sfx: true, cam: [{ f: 0, x: 1440, y: 810, z: 1.0 }, { f: 80, x: 1440, y: 700, z: 1.12, e: 'soft' }, { f: mStart - mk('month_fast', 'tab') - 14, x: 2050, y: 140, z: 1.6, e: 'inOut' }] });
  const endCard = mk('month_fast', 'end-card');
  const runDur = endCard - mStart - 8 + 150;
  sections.monthRun = t;
  cue(riserAt, 'riser', { dur: t - riserAt });
  shot({ take: 'month_fast', from: mStart + 8, dur: runDur, sfx: true, cam: [
    { f: 0, x: 1440, y: 810, z: 1.0 },
    { f: Math.round(runDur * 0.45), x: 1180, y: 720, z: 1.18, e: 'soft' },
    { f: endCard - mStart - 8 - 30, x: 1000, y: 640, z: 1.22, e: 'soft' },
    { f: endCard - mStart - 8 + 40, x: 1440, y: 1300, z: 1.55, e: 'inOut' },
    { f: runDur, x: 1440, y: 1320, z: 1.62, e: 'linear' },
  ] });
  sections.monthEnd = t - 150;
  cue(t - 150, 'impact');
  put({ type: 'bignum', at: t, dur: 170, value: 1020407, unit: '₸', text: 'не потрачено на новое стекло', sub: 'месяц заказов · открытые данные кейса', bg: { take: 'month_fast', from: TAKES.month_fast.frames - 2 } });
  t += 170;

  /* ---------- 6. Цифры ---------- */
  sections.numbers = t;
  const sheet = mk('month', 'sheet');
  shot({ take: 'month', from: sheet + 20, dur: 120, cam: [{ f: 0, x: 560, y: 260, z: 2.0 }, { f: 120, x: 600, y: 270, z: 2.25, e: 'linear' }] });
  put({ type: 'stat', at: t, dur: 150, value: '59,14 %', text: 'площади деталей — из остатков', sub: 'потолок на этих данных — 59,96 %', bg: { take: 'month', from: sheet + 140 } }); cue(t, 'hit');
  t += 150;
  put({ type: 'stat', at: t, dur: 130, value: '0 ошибок', text: 'проверка скриптом организаторов', bg: { take: 'cut', from: mk('cut', 'result') + 30 } }); cue(t, 'hit', { pitch: 1.25 });
  t += 130;
  put({ type: 'stat', at: t, dur: 160, value: '≈ 790 тыс. ₸', text: 'в месяц — выгода для KSM', sub: 'стекло, остатки, время, повторные продажи', bg: { take: 'hall', from: mk('hall', 'pick') - 6 } }); cue(t, 'hit', { pitch: 1.5 });
  t += 160;

  /* ---------- 7. Финал ---------- */
  sections.final = t;
  put({ type: 'final', at: t, dur: 300, bg: { take: 'hall', from: mk('hall', 'pick') } }); cue(t, 'final');
  t += 300;
  sections.end = t;
  return { layers: L, cues, frames: t, sections };
}

export const EDIT = build();
