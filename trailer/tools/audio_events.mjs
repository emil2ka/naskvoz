// Звуковой лист по монтажу: звуки программы из журналов дублей (время виртуальных часов → кадр монтажа),
// щелчки курсора, звуковые акценты монтажа и границы разделов для музыки → out/audio_events.json.
import { readFileSync, writeFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
import { EDIT, FPS } from '../src/edit.js';

const HERE = dirname(fileURLToPath(import.meta.url));
const TAKES = join(HERE, '..', 'out', 'public', 'takes');
const cache = {};
const take = (n) => (cache[n] ||= JSON.parse(readFileSync(join(TAKES, n + '.json'), 'utf8')));

// дробный кадр дубля, на котором виртуальные часы показывали t
function frameOf(vts, t) {
  if (t <= vts[0]) return 0;
  let lo = 0, hi = vts.length - 1;
  if (t >= vts[hi]) return hi;
  while (hi - lo > 1) { const m = (lo + hi) >> 1; if (vts[m] <= t) lo = m; else hi = m; }
  return lo + (t - vts[lo]) / Math.max(1e-6, vts[hi] - vts[lo]);
}

const events = [];
function fromTake(name, a, b, at, opt = {}) {
  const m = take(name);
  for (const e of m.sfx || []) {
    const fi = frameOf(m.vts, e.t0);
    if (fi < a || fi >= b) continue;
    const speed = m.vts[Math.min(m.vts.length - 1, Math.floor(fi) + 1)] - m.vts[Math.floor(fi)];
    events.push({ t: (at + fi - a) / FPS, kind: 'app', src: e.kind, ftype: e.ftype, otype: e.otype, freq: e.freq, dur: Math.max(0.02, ((e.t1 || e.t0 + 100) - e.t0) / 1000), slow: speed > 0 ? (1000 / FPS) / speed : 1, take: name });
  }
  for (const c of m.clicks || []) if (c >= a && c < b) events.push({ t: (at + c - a) / FPS, kind: opt.tap ? 'tap' : 'click' });
}

for (const l of EDIT.layers) {
  if (l.type === 'shot' && l.sfx) fromTake(l.take, l.from, l.from + l.dur, l.at);
  if (l.type === 'phone') {
    let acc = 40;
    l.segs.forEach(([a, b], i) => { fromTake('client_phone', a, b, l.at + (i === 0 ? 40 : acc), { tap: true }); acc = (i === 0 ? 40 : acc) + (b - a); });
  }
}
for (const c of EDIT.cues) events.push({ t: c.at / FPS, kind: c.kind, ...c, at: undefined });
events.sort((x, y) => x.t - y.t);
const sections = Object.fromEntries(Object.entries(EDIT.sections).map(([k, v]) => [k, v / FPS]));
writeFileSync(join(HERE, '..', 'out', 'audio_events.json'), JSON.stringify({ seconds: EDIT.frames / FPS, sections, events }, null, 1));
console.log(`звуков: ${events.length}, длина ${(EDIT.frames / FPS).toFixed(2)} с, разделы:`, sections);
