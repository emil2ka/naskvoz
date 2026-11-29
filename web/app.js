// Насквозь, экран менеджера.
// «Запрос»: менеджер пишет, что просит клиент, — подходящий кусок со склада слетает со стеллажа на стол резки.
// Остальные разделы (склад, раскрой, клиенты, менеджеры, прогон) — в sections.js, поверх той же сцены.
import { createStage, money, clamp, easeInOut, easeOut, reduced } from './stage.js';
import { getJSON, post } from './api.js';
import { createPicker } from './picker.js';
import { initSections } from './sections.js';
import { initCopilot } from './copilot.js';

const $ = (id) => document.getElementById(id);
const LIME = 0xc8f25a;

/* ------------------------------------------------------------------ данные */

// строка склада: [id, материал, длина, ширина, дефект, стеллаж, ячейка, возраст]
const toRow = (r) => [r.id, r.material, r.L, r.W, r.defect, r.rack, r.cell, r.age];
async function loadStock() {
  const api = await getJSON('stock');
  if (api && api.stock) return { materials: api.materials, stock: api.stock.map(toRow) };
  const legacy = await fetch('data/stock.json').then((r) => r.json());
  return legacy;
}
const [DATA, CLIENTS] = await Promise.all([loadStock(), getJSON('clients')]);
const STOCK = DATA.stock, MATS = DATA.materials;

const money0 = money;
const SHORT = { 'clear-4': 'прозрачное 4 мм', 'clear-6': 'прозрачное 6 мм', 'clear-8': 'прозрачное 8 мм', 'grey-8': 'серое 8 мм', 'bronze-8': 'бронза 8 мм', 'mirror-4': 'зеркало 4 мм', 'temp-4': 'калёное 4 мм', 'temp-6': 'калёное 6 мм' };
const groupOf = (mat) => (mat === 'mirror-4' ? 'зеркала' : mat.startsWith('temp') ? 'калёное' : 'стекло');

function remindFor(mat) {
  const g = groupOf(mat);
  if (CLIENTS && CLIENTS.picks && CLIENTS.picks.length) {
    const same = CLIENTS.picks.filter((c) => c.group === g), rest = CLIENTS.picks.filter((c) => c.group !== g);
    return [...same, ...rest].slice(0, 3).map((c) => ({ id: c.client_id, type: c.type, past: c.past, days: c.days, complaint: c.complaint, reason: c.reason }));
  }
  return (DATA.remind && DATA.remind[g]) || [];
}

/* ------------------------------------------------------------------ запрос */

function parse(text) {
  const s = String(text).toLowerCase().replace(/ё/g, 'е');
  const m = s.match(/(\d{2,4})\s*(?:[xх×*]|на)\s*(\d{2,4})/);
  if (!m) return null;
  const a = +m[1], b = +m[2];
  const th = s.replace(m[0], ' ').match(/(\d+)\s*мм/);
  const t = th ? +th[1] : 0;
  let mat;
  if (/зеркал/.test(s)) mat = 'mirror-4';
  else if (/кален|закал/.test(s)) mat = t === 6 ? 'temp-6' : 'temp-4';
  else if (/сер/.test(s)) mat = 'grey-8';
  else if (/бронз/.test(s)) mat = 'bronze-8';
  else mat = t === 8 ? 'clear-8' : t === 6 ? 'clear-6' : 'clear-4';
  return { mat, w: Math.max(a, b), h: Math.min(a, b) };
}

// Вопрос клиента, а не «материал и размер»: знак вопроса, вопросительное слово или текст, в котором нет размера.
function isQuestion(text) {
  const s = String(text).trim().toLowerCase().replace(/ё/g, 'е');
  if (!s) return false;
  if (/\?\s*$/.test(s)) return true;
  if (/^(сколько|почем|какая|какой|какие|каков|можно|есть ли|а |вы |сделайте|как |где |когда|что |подскажите|скажите|у вас)/.test(s)) return true;
  return !parse(s);
}

// Самый маленький остаток, в который деталь входит по правилам раскроя (отступ 5 мм с каждой стороны).
function findRemnant(req) {
  let best = null, bestArea = Infinity;
  for (const r of STOCK) {
    if (r[1] !== req.mat || !panes.has(r[0])) continue;
    const L = r[2], W = r[3];
    const ok = MATS[req.mat].temp
      ? Math.abs(req.w - L) <= 2 && Math.abs(req.h - W) <= 2
      : (req.w <= L - 10 && req.h <= W - 10) || (req.h <= L - 10 && req.w <= W - 10);
    if (ok && L * W < bestArea) { best = r; bestArea = L * W; }
  }
  return best;
}

/* ------------------------------------------------------------------ сцена */

const st = await createStage({
  canvas: $('gl'), stage: $('stage'), sceneUrl: 'assets/scene.json',
  focus: { x: 0.36, y: 0.57 },
  place: (W) => (W > 980 ? { ax: (W - 430) / 2 / W, ay: 0.56 } : { ax: 0.5, ay: 0.34 }),
});
const { THREE, S, scene, renderer, tween, tweens, invalidate } = st;

st.aimSun(new THREE.Vector3(-2, 0, -2), 13);
const tablePos = new THREE.Vector3().fromArray(S.table.pos);
const TOP = S.table.top;
const floorCatch = st.catcher(70, 70); floorCatch.rotation.x = -Math.PI / 2; floorCatch.position.set(0, 0.002, -10);
const tableCatch = st.catcher(S.table.w - 0.12, S.table.d - 0.12); tableCatch.rotation.x = -Math.PI / 2; tableCatch.position.set(tablePos.x, TOP + 0.002, tablePos.z);

const UNIT = new THREE.BoxGeometry(1, 1, 1);          // группы граней: ±x, ±y — торцы, ±z — лицо листа
const UNIT_EDGES = new THREE.EdgesGeometry(UNIT);
const face = (hex) => new THREE.MeshPhysicalMaterial({ color: hex, roughness: 0.03, metalness: 0, transmission: 1, thickness: 0.012, ior: 1.52, clearcoat: 1, clearcoatRoughness: 0.02 });
const rim = (hex, glow) => new THREE.MeshStandardMaterial({ color: hex, roughness: 0.25, emissive: glow, emissiveIntensity: 0.4 });
const BASE = {
  'clear-4': [face(0xf0fff9), rim(0x9fe8cf, 0x39b592)],
  'clear-6': [face(0xe6fff5), rim(0x8fe3c4, 0x33ad8a)],
  'clear-8': [face(0xdcfff0), rim(0x7fdcb9, 0x2ca683)],
  'grey-8': [face(0x6f7a85), rim(0x49545e, 0x161a1e)],
  'bronze-8': [face(0xc0935f), rim(0x9a6c38, 0x3a2410)],
  'mirror-4': [new THREE.MeshStandardMaterial({ color: 0xf4f7f8, metalness: 1, roughness: 0.02 }), rim(0xc9d3da, 0x39434a)],
  'temp-4': [face(0xe9f2ff), rim(0xa9ccff, 0x3f7fe0)],
  'temp-6': [face(0xdfecff), rim(0x9cc4ff, 0x3a78d8)],
};
const mats6 = (f, r) => [r, r, r, r, f, f];
// Тонкий контур каждого листа: кромка стекла, по которой листы читаются издалека.
const line = (hex, opacity = 0.85) => new THREE.LineBasicMaterial({ color: hex, transparent: true, opacity });
const LINES = { 'clear-4': line(0x2fae8c), 'clear-6': line(0x2aa684), 'clear-8': line(0x239c7b), 'grey-8': line(0x232b32), 'bronze-8': line(0x74491c), 'mirror-4': line(0xaab8c2), 'temp-4': line(0x4d8bff), 'temp-6': line(0x3f7fe0) };
const pickedLine = line(LIME, 1);
// Стопка стекла темнеет и зеленеет: за передним листом видны все, что стоят за ним.
const DEEPEN = { 'clear-4': 0.42, 'clear-6': 0.42, 'clear-8': 0.42, 'grey-8': 0.12, 'bronze-8': 0.12, 'temp-4': 0.36, 'temp-6': 0.36, 'mirror-4': 0 };
const stackCache = new Map();
function stackMats(mat, behind) {
  const level = Math.min(6, Math.round(behind / 3));
  const key = mat + '|' + level;
  if (!stackCache.has(key)) {
    const f = BASE[mat][0].clone();
    if (DEEPEN[mat]) { const e = 1 + DEEPEN[mat] * level; f.color.setRGB(Math.pow(f.color.r, e), Math.pow(f.color.g, e), Math.pow(f.color.b, e)); }
    stackCache.set(key, mats6(f, BASE[mat][1]));
  }
  return stackCache.get(key);
}
const pickedRim = new THREE.MeshBasicMaterial({ color: LIME });
const PICKED = {};
for (const k in BASE) {
  const f = BASE[k][0].clone();
  f.emissive = new THREE.Color(LIME); f.emissiveIntensity = k === 'mirror-4' ? 0.05 : 0.16;
  PICKED[k] = mats6(f, pickedRim);
}

const LEAN = S.lean, PAD_Y = 0.227;
const racks = {};
for (const r of S.racks) {
  const g = new THREE.Group();
  g.position.fromArray(r.pos); g.rotation.y = r.rot;
  scene.add(g);
  racks[r.id] = { group: g, next: { 1: 0.15, '-1': 0.15 }, count: { 1: 0, '-1': 0 } };
}

const panes = new Map();       // id остатка -> лист в сцене
// Стеллажи A–E заполнены, и сервер кладёт новые обрезки на F. В цехе F нет — такой лист встаёт на самый свободный стеллаж.
const roomiest = () => Object.values(racks).reduce((a, b) => (a.count[1] + a.count[-1] <= b.count[1] + b.count[-1] ? a : b));
function addPane(r) {
  const rack = racks[r[5]] || roomiest();
  const mat = r[1], f = r[6] <= 20 ? 1 : -1;                    // f = 1: сторона, обращённая к камере
  const T = MATS[mat].thick / 1000 * 2, L = r[2] / 1000, W = r[3] / 1000;
  const off = rack.next[f]; rack.next[f] = off + T + 0.004;
  const behind = rack.count[f]++;
  const pivot = new THREE.Group();
  pivot.position.set(-1.1 + L / 2, PAD_Y, f * off);
  pivot.rotation.x = -f * LEAN;                                 // верх листа наклонён к хребту стеллажа
  rack.group.add(pivot);
  const skin = stackMats(mat, behind);
  const mesh = new THREE.Mesh(UNIT, skin);
  mesh.scale.set(L, W, T);
  mesh.position.set(0, W / 2, f * T / 2);
  const outline = new THREE.LineSegments(UNIT_EDGES, LINES[mat]);
  mesh.add(outline);
  pivot.add(mesh);
  const p = { mesh, outline, skin, pivot, home: mesh.position.clone(), mat, f, rec: r, L, W, T };
  panes.set(r[0], p);
  return p;
}
STOCK.forEach(addPane);

// След выбранного куска на стеллаже, деталь на столе, линии реза, дорожка на полу.
const ghost = new THREE.Group();
ghost.add(new THREE.LineSegments(UNIT_EDGES, new THREE.LineBasicMaterial({ color: LIME })));
ghost.add(new THREE.Mesh(UNIT, new THREE.MeshBasicMaterial({ color: LIME, transparent: true, opacity: 0.2, depthWrite: false })));
ghost.visible = false; scene.add(ghost);

const part = new THREE.Mesh(UNIT, new THREE.MeshBasicMaterial({ color: LIME, transparent: true, opacity: 0.62, depthWrite: false }));
part.add(new THREE.LineSegments(UNIT_EDGES, new THREE.LineBasicMaterial({ color: 0x1b2400 })));
part.visible = false; scene.add(part);
const cutMat = new THREE.MeshBasicMaterial({ color: 0xf6ffd6 });
const cutA = new THREE.Mesh(UNIT, cutMat), cutB = new THREE.Mesh(UNIT, cutMat);
cutA.visible = cutB.visible = false; scene.add(cutA, cutB);

const dashCanvas = document.createElement('canvas'); dashCanvas.width = 64; dashCanvas.height = 4;
const dc = dashCanvas.getContext('2d'); dc.fillStyle = '#000'; dc.fillRect(0, 0, 64, 4); dc.fillStyle = '#fff'; dc.fillRect(6, 0, 30, 4);
const dashTex = new THREE.CanvasTexture(dashCanvas); dashTex.wrapS = THREE.RepeatWrapping;
const route = new THREE.Mesh(new THREE.BufferGeometry(), new THREE.MeshBasicMaterial({ color: LIME, alphaMap: dashTex, transparent: true, depthWrite: false, polygonOffset: true, polygonOffsetFactor: -3, polygonOffsetUnits: -8, side: THREE.DoubleSide }));
route.visible = false; route.frustumCulled = false; scene.add(route);

function buildRoute(a, b) {
  const mid = a.clone().lerp(b, 0.5); mid.x += 1.3;
  const curve = new THREE.QuadraticBezierCurve3(a, mid, b);
  const n = 48, pts = curve.getSpacedPoints(n), pos = [], uv = [], idx = [];
  const len = curve.getLength(), side = new THREE.Vector3(), up = new THREE.Vector3(0, 1, 0);
  for (let i = 0; i <= n; i++) {
    const t = curve.getTangentAt(i / n); side.crossVectors(t, up).normalize().multiplyScalar(0.035);
    const p = pts[i];
    pos.push(p.x - side.x, p.y, p.z - side.z, p.x + side.x, p.y, p.z + side.z);
    uv.push((i / n) * len / 0.42, 0, (i / n) * len / 0.42, 1);
    if (i < n) idx.push(i * 2, i * 2 + 1, i * 2 + 2, i * 2 + 1, i * 2 + 3, i * 2 + 2);
  }
  route.geometry.dispose();
  const g = new THREE.BufferGeometry();
  g.setAttribute('position', new THREE.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new THREE.Float32BufferAttribute(uv, 2));
  g.setIndex(idx);
  route.geometry = g;
}

/* ------------------------------------------------------------------ движение куска */

const QFLAT = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(new THREE.Vector3(1, 0, 0), new THREE.Vector3(0, 0, -1), new THREE.Vector3(0, 1, 0)));
let current = null, runId = 0;
const slotTop = new THREE.Vector3(), tmp = new THREE.Vector3();
const callout = $('callout'), partTag = $('part-tag');
let requestVisible = true;
// стекло на столе, к которому относится подпись partTag: центр, половины сторон, высота (м)
let tagGlass = null;

function stopFlight() { for (let i = tweens.length - 1; i >= 0; i--) if (tweens[i].flight) tweens.splice(i, 1); }
const flight = (...a) => { const t = tween(...a); t.flight = true; return t; };

function restore() {
  stopFlight();
  part.visible = cutA.visible = cutB.visible = ghost.visible = route.visible = false;
  callout.hidden = true; partTag.hidden = true; tagGlass = null;
  if (!current) return;
  const p = current; current = null;
  p.pivot.add(p.mesh);
  p.mesh.position.copy(p.home); p.mesh.quaternion.identity();
  p.mesh.material = p.skin; p.outline.material = LINES[p.mat]; p.mesh.castShadow = false;
}

function land(p, req) {
  if (req.whole) {                                               // кусок с витрины продаётся целиком, резать нечего
    part.position.set(tablePos.x, TOP + p.T + 0.006, tablePos.z);
    partTag.textContent = 'кусок целиком'; partTag.hidden = !requestVisible;
    tagGlass = { x: tablePos.x, z: tablePos.z, hw: p.L / 2, hd: p.W / 2, y: TOP + p.T };
    invalidate();
    return;
  }
  const turned = !(req.w <= p.rec[2] - 10 && req.h <= p.rec[3] - 10);
  const pw = (turned ? req.h : req.w) / 1000, ph = (turned ? req.w : req.h) / 1000;
  const x0 = tablePos.x - p.L / 2 + 0.005, z1 = tablePos.z + p.W / 2 - 0.005, y = TOP + p.T + 0.006;
  part.scale.set(pw, 0.004, ph); part.position.set(x0 + pw / 2, y, z1 - ph / 2); part.visible = true;
  cutA.position.set(x0 + pw + 0.0015, y, tablePos.z); cutA.visible = pw + 0.03 < p.L;
  cutB.position.set(x0 + pw / 2, y, z1 - ph - 0.0015); cutB.visible = ph + 0.03 < p.W;
  const grow = (k) => {                                          // резак проходит по линиям реза
    cutA.scale.set(0.007, 0.004, Math.max(p.W * k, 0.001)); cutA.position.z = tablePos.z + p.W / 2 - (p.W * k) / 2;
    cutB.scale.set(Math.max((pw + 0.008) * k, 0.001), 0.004, 0.007); cutB.position.x = x0 + ((pw + 0.008) * k) / 2;
    part.material.opacity = 0.2 + 0.42 * k;
  };
  partTag.textContent = req.w + '×' + req.h;
  partTag.hidden = !requestVisible;
  tagGlass = { x: x0 + pw / 2, z: z1 - ph / 2, hw: pw / 2, hd: ph / 2, y };
  if (reduced) grow(1); else flight(0.9, grow, null, easeOut);
  invalidate();
}

function select(rec, req, instant) {
  restore();
  const id = ++runId;
  invalidate();
  const p = rec && panes.get(rec[0]);
  if (!p) return;
  const mesh = p.mesh;
  current = p;
  p.pivot.updateWorldMatrix(true, true);

  ghost.position.copy(mesh.getWorldPosition(tmp)); mesh.getWorldQuaternion(ghost.quaternion); ghost.scale.copy(mesh.scale); ghost.visible = true;
  slotTop.set(0, p.W + 0.06, p.f * p.T / 2).applyMatrix4(p.pivot.matrixWorld);
  $('callout-place').textContent = 'Стеллаж ' + p.rec[5] + ' · ячейка ' + p.rec[6];
  $('callout-glass').textContent = SHORT[p.mat] + ' · ' + p.rec[2] + '×' + p.rec[3];
  callout.hidden = !requestVisible;

  const a = tmp.set(0, 0, p.f * 0.95).applyMatrix4(p.pivot.matrixWorld).clone(); a.y = 0.012;
  const b = new THREE.Vector3(tablePos.x + 0.4, 0.012, tablePos.z - S.table.d / 2 - 0.25);
  buildRoute(a, b); route.visible = true;

  mesh.material = PICKED[p.mat]; p.outline.material = pickedLine; mesh.castShadow = true;
  scene.attach(mesh);
  const from = mesh.position.clone(), q0 = mesh.quaternion.clone();
  const out = new THREE.Vector3(0, 0, p.f).transformDirection(p.pivot.matrixWorld);
  const up = from.clone().addScaledVector(out, 0.55); up.y += p.W * 0.5 + 0.75;
  if (p.f < 0) up.y = Math.max(up.y, 2.3 + p.W / 2);            // дальняя сторона: сначала подняться над стеллажом
  const end = new THREE.Vector3(tablePos.x, TOP + p.T / 2 + 0.003, tablePos.z);
  const above = end.clone(); above.y += 0.75;
  const mid = up.clone().lerp(above, 0.5); mid.y = Math.max(mid.y + 0.9, 3.0);   // пролёт выше остальных стеллажей

  if (instant || reduced) {
    mesh.position.copy(end); mesh.quaternion.copy(QFLAT);
    renderer.shadowMap.needsUpdate = true;
    land(p, req);
    return;
  }
  const path = new THREE.CatmullRomCurve3([from, up, mid, above, end], false, 'catmullrom', 0.35);
  flight(2.6, (k) => {
    path.getPoint(k, mesh.position);
    const r = clamp((k - 0.18) / 0.62, 0, 1);
    mesh.quaternion.copy(q0).slerp(QFLAT, easeInOut(r));
    dashTex.offset.x = -k * 6;
    renderer.shadowMap.needsUpdate = true;
  }, () => { if (id === runId) land(p, req); });
}

/* ------------------------------------------------------------------ месяц за 30 секунд */

// Весь раскрой месяца в цехе: по дням заказов куски слетают со стеллажей на стол, вспыхивают лаймом и уходят в дело.
// Один общий таймер на 30 с: положение каждого куска считается от времени, поэтому кадры можно прокручивать без окна.
const MONTH_S = 30, FLY = 1.15, GLOW = 0.4, GONE = 0.35;
let month = null;
const mEl = (id) => document.getElementById(id);
let tickCtx = null;
function tick(loud) {
  try {
    tickCtx = tickCtx || new (window.AudioContext || window.webkitAudioContext)();
    const t = tickCtx.currentTime, o = tickCtx.createOscillator(), g = tickCtx.createGain();
    o.frequency.value = loud ? 1320 : 2200 + Math.random() * 500;
    g.gain.setValueAtTime(loud ? 0.08 : 0.018, t); g.gain.exponentialRampToValueAtTime(0.0004, t + (loud ? 0.6 : 0.07));
    o.connect(g).connect(tickCtx.destination); o.start(t); o.stop(t + (loud ? 0.62 : 0.08));
  } catch { /* без звука */ }
}

const hidePeek = () => { const p = document.querySelector('.cp-peek'); if (p) p.hidden = true; };
async function playMonth(cut) {
  if (month) return;
  hidePeek();
  cut = cut && cut.remnants ? cut : await getJSON('cutting');
  if (!cut || !cut.remnants) { toast('Нет раскроя: нужен сервер (python3 run.py)', 4000); return; }
  picker.close(); sections.show('request'); restore(); markMaterial(null);
  app.setRequestVisible(false);
  // дни месяца: заказы по номеру делятся на 30 дней; кусок уходит в день своего первого заказа
  const orders = [...new Set([...cut.remnants.flatMap((r) => r.parts.map((p) => p.order)), ...(cut.new_parts || []).map((p) => p.order)])].sort();
  const dayOf = new Map(orders.map((o, i) => [o, Math.floor((i * 30) / orders.length) + 1]));
  const jobs = cut.remnants.filter((r) => r.parts && r.parts.length).map((r) => {
    const price = (MATS[r.material] || {}).price || 0;
    return { r, day: dayOf.get(r.parts.map((p) => p.order).sort()[0]) || 1, parts: r.parts.length,
      money: r.parts.reduce((s, p) => s + (p.w * p.h) / 1e6 * price, 0), p: panes.get(r.id), phase: 0 };
  }).sort((a, b) => a.day - b.day || (a.r.id < b.r.id ? -1 : 1));
  const span = MONTH_S - 4.5;                                  // последние секунды — итог
  const perDay = new Map();
  jobs.forEach((j) => perDay.set(j.day, (perDay.get(j.day) || 0) + 1));
  const seen = new Map();
  jobs.forEach((j, i) => {
    const n = seen.get(j.day) || 0; seen.set(j.day, n + 1);
    j.t0 = ((j.day - 1) + n / perDay.get(j.day)) / 30 * span;
    j.land = new THREE.Vector3(tablePos.x + (((i * 0.618) % 1) - 0.5) * 1.6, 0, tablePos.z + (((i * 0.382) % 1) - 0.5) * 1.0);
    j.lift = (i % 6) * 0.003;
  });
  const total = { money: jobs.reduce((s, j) => s + j.money, 0), parts: cut.parts_from_stock, all: cut.parts_total, rem: jobs.length };
  month = { jobs, total, shown: 0, money: 0, parts: 0, rem: 0, tw: null, cut };
  mEl('m-total').textContent = '\u00a0из ' + total.all + ' деталей';
  mEl('month-end').hidden = true; mEl('month-hud').hidden = false; mEl('month').hidden = false; st.fadeIn(mEl('month-hud'));
  runMonth();
}

function runMonth() {
  const m = month;
  m.money = m.parts = m.rem = 0; m.shown = 0; plusT = -1;
  const tmpQ = new THREE.Quaternion();
  m.tw = tween(MONTH_S, (k) => {
    const t = k * MONTH_S;
    const day = Math.min(30, Math.floor((t / (MONTH_S - 4.5)) * 30) + 1);
    mEl('m-day').textContent = 'День ' + day;
    mEl('m-bar').style.width = Math.min(100, (t / (MONTH_S - 4.5)) * 100).toFixed(1) + '%';
    for (const j of m.jobs) {
      const q = t - j.t0;
      if (q < 0) continue;
      const p = j.p;
      if (j.phase === 0) {                                         // взлёт со стеллажа
        j.phase = 1;
        if (p) {
          p.pivot.updateWorldMatrix(true, true);
          p.mesh.material = PICKED[p.mat]; p.outline.material = pickedLine; p.mesh.castShadow = true;
          scene.attach(p.mesh);
          const from = p.mesh.position.clone();
          const out = new THREE.Vector3(0, 0, p.f).transformDirection(p.pivot.matrixWorld);
          const up = from.clone().addScaledVector(out, 0.45); up.y += p.W * 0.5 + 0.6;
          if (p.f < 0) up.y = Math.max(up.y, 2.3 + p.W / 2);
          const end = j.land.clone(); end.y = TOP + p.T / 2 + 0.003 + j.lift;
          const above = end.clone(); above.y += 0.9;
          const mid = up.clone().lerp(above, 0.5); mid.y = Math.max(mid.y + 0.8, 3.0);
          j.path = new THREE.CatmullRomCurve3([from, up, mid, above, end], false, 'catmullrom', 0.35);
          j.q0 = p.mesh.quaternion.clone();
        }
      }
      if (q < FLY) {
        if (p) { const e = easeInOut(q / FLY); j.path.getPoint(e, p.mesh.position); p.mesh.quaternion.copy(tmpQ.copy(j.q0).slerp(QFLAT, clamp((e - 0.15) / 0.6, 0, 1))); }
        continue;
      }
      if (j.phase === 1) {                                         // лёг на стол: в дело
        j.phase = 2;
        m.money += j.money; m.parts += j.parts; m.rem += 1;
        if (p) p.mesh.position.copy(j.path.getPoint(1));
        plus(j.money, j.land, t);
        if (m.rem % 2) tick(false);
      }
      if (q < FLY + GLOW) continue;
      if (q < FLY + GLOW + GONE) {                                 // режется и уходит со стола
        if (p) { const e = (q - FLY - GLOW) / GONE; p.mesh.scale.set(p.L * (1 - e * 0.85), p.W * (1 - e * 0.85), p.T); p.mesh.position.y = TOP + p.T / 2 + j.lift - e * 0.02; }
        continue;
      }
      if (j.phase === 2) { j.phase = 3; if (p) p.mesh.visible = false; }
    }
    m.shown += (m.money - m.shown) * 0.22;
    mEl('m-money').textContent = money(m.shown);
    mEl('m-parts').textContent = String(m.parts);
    mEl('m-rem').textContent = String(m.rem);
    renderer.shadowMap.needsUpdate = true;
  }, endMonth, (k) => k);
}

// всплывающая сумма над столом
// (не чаще раза в 0,35 с и только заметные суммы, иначе пузыри налезают друг на друга)
let plusAt = 0, plusT = -1;
function plus(v, at, t) {
  if (reduced || v < 3000 || t - plusT < 0.35) return;
  plusT = t;
  const el = document.querySelectorAll('.month-plus')[plusAt++ % 6];
  const s = st.project(new THREE.Vector3(at.x, TOP + 0.25, at.z));
  el.textContent = '+' + money(v);
  el.style.left = s.x.toFixed(0) + 'px'; el.style.top = s.y.toFixed(0) + 'px';
  el.classList.remove('go'); void el.offsetWidth; el.classList.add('go');
}

function endMonth() {
  const m = month; if (!m) return;
  mEl('m-money').textContent = money(m.money);
  mEl('m-day').textContent = 'День 30';
  mEl('m-bar').style.width = '100%';
  tick(true);
  mEl('me-money').textContent = money(m.money);
  mEl('me-parts').textContent = m.total.parts + ' из ' + m.total.all + ' деталей';
  mEl('me-rem').textContent = m.rem + ' кусков в дело';
  mEl('me-cov').textContent = (Math.round(m.cut.coverage * 1000) / 10).toString().replace('.', ',') + ' % площади';
  mEl('month-hud').hidden = true;                              // итог вместо счётчика, сумма одна
  document.querySelectorAll('.month-plus').forEach((el) => el.classList.remove('go'));
  mEl('month-end').hidden = false; st.fadeIn(mEl('month-end'));
}

// все куски обратно на стеллажи
function resetMonth() {
  const m = month; if (!m) return;
  if (m.tw) { const i = tweens.indexOf(m.tw); if (i >= 0) tweens.splice(i, 1); m.tw = null; }
  for (const j of m.jobs) {
    j.phase = 0;
    const p = j.p; if (!p) continue;
    p.pivot.add(p.mesh);
    p.mesh.position.copy(p.home); p.mesh.quaternion.identity(); p.mesh.scale.set(p.L, p.W, p.T);
    p.mesh.material = p.skin; p.outline.material = LINES[p.mat]; p.mesh.castShadow = false; p.mesh.visible = true;
  }
  renderer.shadowMap.needsUpdate = true; invalidate();
}
function closeMonth() {
  if (!month) return;
  resetMonth(); month = null;
  mEl('month').hidden = true;
  app.setRequestVisible(true);
}
mEl('me-again').addEventListener('click', () => { resetMonth(); mEl('month-end').hidden = true; mEl('month-hud').hidden = false; st.fadeIn(mEl('month-hud')); runMonth(); });
mEl('me-done').addEventListener('click', closeMonth);
mEl('month-stop').addEventListener('click', closeMonth);
addEventListener('keydown', (e) => { if (e.key === 'Escape' && month) closeMonth(); });

/* ------------------------------------------------------------------ панель «Запрос» */

const elPrice = $('price'), elSaving = $('saving'), elReply = $('reply');
const ic = (n) => `<svg class="ic" aria-hidden="true"><use href="#i-${n}"/></svg>`;
const chip = (icon, text, cls = '') => `<span class="chip-s ${cls}">${ic(icon)}${text}</span>`;
let shownPrice = 0, priceTween = null;
function countTo(el, to) {
  const from = shownPrice; shownPrice = to;
  if (priceTween) { const i = tweens.indexOf(priceTween); if (i >= 0) tweens.splice(i, 1); }
  if (reduced) { el.textContent = money(to); return; }
  priceTween = st.tweenGlass(0.7, (k) => { el.textContent = money(from + (to - from) * k); }, () => { priceTween = null; });
}

// Итог подбора: цена, откуда кусок, что ушло на склад, ответ клиенту, кому напомнить.
function describe(req, { rec = null, keep = [] } = {}) {
  $('empty-req').hidden = true; $('ask-result').hidden = true; $('req-result').hidden = false;
  const m = MATS[req.mat], price = req.w * req.h / 1e6 * m.price;
  countTo(elPrice, price);
  elSaving.innerHTML = rec ? ic('recycle') + 'экономия ' + money(price) : ic('package') + 'режем новый лист';
  $('facts').innerHTML = [
    chip('layers', SHORT[req.mat] + ' · ' + req.w + '×' + req.h),
    rec ? chip('map-pin', rec[0] + ' · ' + rec[5] + '·' + rec[6]) : '',
    ...keep.map((k) => chip('warehouse', k[2] + '×' + k[3] + ' → ' + k[5] + '·' + k[6], 'good')),
  ].join('');
  elReply.replaceChildren('Здравствуйте! ' + m.name + ', ' + req.w + '×' + req.h + ' мм: предварительно ', Object.assign(document.createElement('b'), { textContent: money(price) }), '. Окончательную стоимость подтвердит менеджер.');
  const people = remindFor(req.mat);
  $('remind-title').textContent = 'Напомнить · ' + people.length;
  $('avatars').replaceChildren(...people.map((c) => Object.assign(document.createElement('i'), { textContent: (c.type || '?')[0].toUpperCase() })));
  $('remind-list').innerHTML = people.map((c) => `<li><b>${c.id} · ${c.type}</b><div class="facts">${chip('file-spreadsheet', c.past + ' заявок')}${c.complaint ? chip('triangle-alert', 'жалоба') : chip('check', 'без жалоб')}${chip('clock', c.days + ' дн.')}</div></li>`).join('');
}

// Запрос из раздела «Склад» или с витрины: кусок известен, он летит со стеллажа на стол (без подбора).
// Все остатки одного материала светятся лаймом на стеллажах: это то, что можно предложить вместо нового листа.
// Подсветка для помощника: нужные куски выезжают из стопки вверх и светятся, контуры остальных гаснут.
// Иначе кусок в глубине стопки не виден за передними листами.
const LIT = {};
for (const k in BASE) {
  const f = BASE[k][0].clone();
  f.emissive = new THREE.Color(LIME); f.emissiveIntensity = k === 'mirror-4' ? 0.2 : 0.45;
  LIT[k] = mats6(f, pickedRim);
}
const LIFT = 0.26;
let glowTw = null;
function glow(test) {
  const lit = new Set();
  for (const p of panes.values()) {
    if (p === current) continue;
    const on = test(p);
    if (on) lit.add(p);
    p.outline.material = on ? pickedLine : LINES[p.mat];
    p.mesh.material = on ? LIT[p.mat] : p.skin;
  }
  for (const k in LINES) LINES[k].opacity = lit.size ? 0.3 : 0.85;
  const moving = [...panes.values()].filter((p) => p !== current && p.mesh.parent === p.pivot);
  const from = moving.map((p) => p.mesh.position.y - p.home.y), to = moving.map((p) => (lit.has(p) ? LIFT : 0));
  if (glowTw) { const i = tweens.indexOf(glowTw); if (i >= 0) tweens.splice(i, 1); }
  glowTw = tween(reduced ? 0.01 : 0.4, (k) => {
    moving.forEach((p, i) => { p.mesh.position.y = p.home.y + from[i] + (to[i] - from[i]) * k; });
    renderer.shadowMap.needsUpdate = true;
  }, () => { glowTw = null; }, easeOut);
  invalidate();
}
function markMaterial(mat) { glow((p) => p.mat === mat); }
// отдельные куски по номерам (для AI-менеджера)
function highlight(ids) { const set = new Set(ids || []); glow((p) => set.has(p.rec[0])); }

function run(text, instant, forceId) {
  const req = parse(text);
  if (!req) return;
  let rec = findRemnant(req);
  if (forceId) { const r = STOCK.find((x) => x[0] === forceId); if (r) { rec = r; req.whole = true; } }
  markMaterial(null);
  select(rec, req, instant);
  describe(req, { rec });
}

/* ------------------------------------------------------------------ ассистент */

const fmt = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0');
let askId = 0;
async function askBase(text) {
  const id = ++askId;
  picker.close(); sections.show('request'); restore();
  let a;
  try { a = await post('assistant', { question: text }); }
  catch (e) { toast(e.message, 5000); return; }
  if (id !== askId) return;
  showAnswer(text, a);
}

// Ответ ассистента: числа из прайса подсвечены (нажмёшь — видно строку прайса), посчитанные подчёркнуты.
function showAnswer(text, a) {
  $('empty-req').hidden = true; $('req-result').hidden = true;
  const box = $('ask-result'); box.hidden = false; st.fadeIn(box);
  $('qa-q').textContent = text;
  const base = [];
  for (const s of a.sources || []) for (const p of s.prices) base.push(p.value);
  const near = (list, v) => list.some((x) => Math.abs(x - v) < 0.51);
  const el = $('qa-a'); el.replaceChildren();
  // разряды и знак тенге не отрываются от числа при переносе строки
  a.answer = a.answer.replace(/(\d) (?=\d{3}(?!\d))/g, '$1\u00a0').replace(/ ₸/g, '\u00a0₸');
  let fromBase = 0, counted = 0, last = 0;
  const re = /\d{1,3}(?:[ \u00a0\u202f]\d{3})+(?:,\d+)?|\d+(?:,\d+)?/g;
  for (const m of a.answer.matchAll(re)) {
    const v = parseFloat(m[0].replace(/[ \u00a0\u202f]/g, '').replace(',', '.'));
    const kind = near(base, v) ? 'n-base' : near(a.numbers || [], v) ? 'n-calc' : '';
    if (!kind) continue;
    el.append(a.answer.slice(last, m.index));
    const mk = Object.assign(document.createElement('mark'), { className: kind, textContent: m[0] });
    mk.dataset.v = v;
    if (kind === 'n-base') { fromBase++; mk.title = 'из прайса'; } else { counted++; mk.title = 'посчитано по прайсу'; }
    el.append(mk);
    last = m.index + m[0].length;
  }
  el.append(a.answer.slice(last));

  const chips = [];
  if (fromBase) chips.push(chip('badge-check', fromBase + ' из прайса', 'good'));
  if (counted) chips.push(chip('calculator', counted + ' посчитано'));
  if (a.type === 'unknown' || a.type === 'rule') chips.push(chip('shield-check', 'без цен и сроков от себя', 'good'));
  if (a.type === 'unknown') chips.push(chip('user', 'ответит менеджер'));

  // материал из ответа есть на складе: его остатки светятся на стеллажах
  const same = (name, m) => name === m || name.startsWith(m + ' ') || name.startsWith(m + ',');
  const mat = Object.keys(MATS).find((k) => (a.sources || []).some((s) => same(s.name, MATS[k].name)));
  const pieces = mat ? STOCK.filter((r) => r[1] === mat && panes.has(r[0])).length : 0;
  markMaterial(pieces ? mat : null);
  if (pieces) chips.push(chip('warehouse', pieces + ' ' + (pieces % 10 === 1 && pieces % 100 !== 11 ? 'кусок' : pieces % 10 >= 2 && pieces % 10 <= 4 && (pieces % 100 < 12 || pieces % 100 > 14) ? 'куска' : 'кусков') + ' на складе'));
  $('qa-check').innerHTML = chips.join('');

  const src = [];
  if ((a.sources || []).length) {
    src.push(`<div class="src-card"><div class="src-head">${ic('receipt')}${a.base ? a.base.split(',')[0] : 'прайс'}</div>` +
      a.sources.map((s) => `<div class="src-row"><b>${s.name}</b>${s.prices.map((p) => `<span class="src-p${near(a.numbers || [], p.value) ? ' on' : ''}" data-v="${p.value}">${fmt(p.value)} ₸ ${p.label}</span>`).join('')}</div>`).join('') + '</div>');
  }
  if (a.rule && a.rule.text && a.type !== 'compute' && a.type !== 'price') {
    src.push(`<div class="src-card"><div class="src-head">${ic('book-open')}правило базы ${a.rule.id}</div><p>${a.rule.text}</p></div>`);
  }
  $('qa-src').innerHTML = src.join('');

  // в вопросе есть размер, а материал есть на складе — сразу подобрать кусок дешевле нового листа
  const req = parse(text), btn = $('qa-pick');
  btn.hidden = !(req && pieces);
  if (!btn.hidden) {
    req.mat = mat;
    btn.innerHTML = ic('scan-search') + '<span>Кусок со склада · ' + req.w + '×' + req.h + '</span>';
    btn.onclick = () => { markMaterial(null); picker.open(req); };
  }
}

$('qa-a').addEventListener('click', (e) => {
  const m = e.target.closest('mark.n-base'); if (!m) return;
  for (const p of document.querySelectorAll('#qa-src .src-p')) {
    if (Math.abs(+p.dataset.v - +m.dataset.v) < 0.51) { p.classList.add('flash'); setTimeout(() => p.classList.remove('flash'), 1200); }
  }
});
$('qa-copy').addEventListener('click', async (e) => {
  try { await navigator.clipboard.writeText($('qa-a').textContent); toast('Ответ скопирован', 2000); } catch { toast('Не удалось скопировать: выделите текст вручную', 3000); }
  e.currentTarget.blur();
});
$('try').addEventListener('click', (e) => {
  const b = e.target.closest('[data-q]'); if (!b) return;
  $('q').value = b.dataset.q; syncGo(); submit();
});

$('copy').addEventListener('click', async (e) => {
  const b = e.currentTarget;
  try { await navigator.clipboard.writeText(elReply.textContent); toast('Ответ скопирован', 2000); } catch { toast('Не удалось скопировать: выделите текст вручную', 3000); }
  b.blur();
});
$('remind-toggle').addEventListener('click', (e) => {
  const open = $('remind-list').hidden;
  $('remind-list').hidden = !open; e.currentTarget.setAttribute('aria-expanded', String(open));
});

const toast = (text, ms = 6000) => {
  const t = $('toast'); t.textContent = text; t.hidden = false;
  clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.hidden = true; }, ms);
};

// Заявка с витрины клиента приходит через общее хранилище браузера: менеджер сразу видит кусок на складе.
const handled = new Set();                       // одна заявка приходит и через сервер, и через хранилище
function incoming(raw) {
  let r; try { r = JSON.parse(raw); } catch { return; }
  if (!r || !MATS[r.mat] || Date.now() - r.at > 10 * 60 * 1000) return;
  if (r.id) { if (handled.has(r.id)) return; handled.add(r.id); }
  if (!$('qr').hidden) closeQR();                  // жюри отправило заявку: показываем, как она пришла
  picker.close(); sections.show('request');
  $('q').value = SHORT[r.mat] + ', ' + r.w + '×' + r.h;
  run($('q').value, false, r.remnant);
  countTo(elPrice, r.price);
  // сумма из заявки — текстом, не разметкой: заявку может прислать любой телефон
  elSaving.innerHTML = ic('store'); elSaving.append('заявка с витрины · ' + r.total);
  // ответ клиенту — по той цене, которую он выбрал на витрине, а не по цене нового стекла
  elReply.replaceChildren('Здравствуйте! ' + r.product + ', ' + r.w + '×' + r.h + ' мм, ' + String(r.offer || 'готовый кусок со склада').toLowerCase() + ': ',
    Object.assign(document.createElement('b'), { textContent: money(r.price) }), '. Окончательную стоимость подтвердит менеджер.');
  toast('Заявка с витрины: ' + r.product.toLowerCase() + ' ' + r.w + '×' + r.h, 7000);
}
addEventListener('storage', (e) => { if (e.key === 'naskvoz:request' && e.newValue) incoming(e.newValue); });

/* ------------------------------------------------------------------ QR для жюри */

// Заявки с витрины через сервер: с чужих телефонов по QR и из любой вкладки. Старые при запуске не показываем.
let reqAfter = null, phoneCount = 0;
async function pollRequests() {
  const res = await fetch('/api/requests?after=' + (reqAfter || 0), { cache: 'no-store' }).catch(() => null);
  if (res && (res.status === 404 || res.status === 405)) return;          // сайт без сервера: заявкам с телефонов неоткуда прийти
  const r = res && res.ok ? await res.json().catch(() => null) : null;
  if (r && r.items) {
    if (reqAfter === null) reqAfter = r.last;
    else for (const it of r.items) {
      reqAfter = Math.max(reqAfter, it.seq);
      if (it.phone) { phoneCount++; $('qr-count').textContent = String(phoneCount); }
      incoming(JSON.stringify({ ...it, at: Date.now() }));
    }
  }
  setTimeout(pollRequests, document.hidden ? 5000 : 2000);
}
pollRequests();

// Кнопка QR: сервер открывает публичную ссылку на витрину (cloudflared), экран показывает её QR-кодом.
let qrTimer = 0;
function showQR(s) {
  const box = $('qr-box'), url = $('qr-url');
  if (s && s.qr && s.url) {
    if (box.dataset.url !== s.url) { box.innerHTML = s.qr; box.dataset.url = s.url; }
    url.textContent = s.url.replace(/^https:\/\//, '');
    url.classList.toggle('warn', s.reachable === false);
    if (s.reachable === false) url.textContent += ' · отсюда не открывается, проверьте с телефона';
    return;
  }
  box.dataset.url = '';
  url.textContent = ''; url.classList.remove('warn');
  box.innerHTML = s && s.state === 'error'
    ? `<span class="qr-wait">${ic('triangle-alert')}${s.error || 'Ссылку открыть не получилось'}</span>`
    : `<span class="qr-wait">${ic('smartphone')}Открываю ссылку для телефонов…<br>до 20 секунд</span>`;
}
async function openQR() {
  picker.close(); hidePeek();
  $('qr').hidden = false; st.fadeIn($('qr'));
  let s = null;
  try { s = await post('public/start', {}); } catch (e) { s = { state: 'error', error: e.message }; }
  showQR(s);
  clearInterval(qrTimer);
  qrTimer = setInterval(async () => {
    const x = await fetch('/api/public', { cache: 'no-store' }).then((y) => (y.ok ? y.json() : null)).catch(() => null);
    if (!x) return;
    showQR(x);
    if (x.state === 'error' || (x.url && x.reachable !== null)) clearInterval(qrTimer);
  }, 1000);
}
function closeQR() { $('qr').hidden = true; clearInterval(qrTimer); }
$('qr-open').addEventListener('click', openQR);
// На сайте (Vercel) QR есть, если сайт умеет принимать заявки (health.qr): он ведёт на адрес клиента.
getJSON('health').then((h) => { if (!h || (h.static && !h.qr)) $('qr-open').hidden = true; });
$('qr-close').addEventListener('click', closeQR);
addEventListener('keydown', (e) => { if (e.key === 'Escape' && !$('qr').hidden) closeQR(); });

function shelfMoney() {
  let total = 0;
  for (const r of STOCK) if (panes.has(r[0])) total += r[2] * r[3] / 1e6 * MATS[r[1]].price;
  $('shelf-money').textContent = money0(total);
}
shelfMoney();

/* ------------------------------------------------------------------ склад меняется */

// Свободная ячейка для обрезка, если сервер не запущен (без сервера склад меняется только на экране).
function localRemnant(mat, L, W, defect) {
  const used = new Set(STOCK.filter((r) => panes.has(r[0])).map((r) => r[5] + r[6]));
  let rack = 'A', cell = 1;
  outer: for (const rk of ['A', 'B', 'C', 'D', 'E']) for (let c = 1; c <= 40; c++) if (!used.has(rk + c)) { rack = rk; cell = c; break outer; }
  const n = Math.max(...STOCK.map((r) => parseInt(String(r[0]).slice(1), 10) || 0)) + 1;
  return ['R' + String(n).padStart(3, '0'), mat, L, W, defect, rack, cell, 0];
}

const app = {
  materials: MATS, short: SHORT,
  stock: () => STOCK.filter((r) => panes.has(r[0])),
  toast,
  setRequestVisible(on) {
    const appearing = on && !requestVisible;
    requestVisible = on;
    $('panel').hidden = !on; $('shelf').hidden = !on;
    if (appearing) { st.fadeIn($('panel')); st.fadeIn($('shelf')); }
    callout.hidden = !on || !current; partTag.hidden = !on || !part.visible;
  },
  // новый остаток опускается на стеллаж сверху; обрезок после резки (from = 'table') прилетает со стола
  addRemnant(row, from) {
    STOCK.push(row);
    const p = addPane(row); if (!p) return;
    if (from === 'table' && !reduced) { flyToRack(p); shelfMoney(); return; }
    const y0 = p.home.y;
    p.mesh.position.y = y0 + 1.6;
    if (reduced) p.mesh.position.y = y0;
    else tween(0.9, (k) => { p.mesh.position.y = y0 + 1.6 * (1 - k); }, null, easeOut);
    shelfMoney(); invalidate();
  },
  // проданный или списанный кусок поднимается и исчезает
  removeRemnant(id) {
    const p = panes.get(id); if (!p) return;
    if (current === p) restore();
    panes.delete(id);
    const y0 = p.mesh.position.y;
    const done = () => { p.pivot.parent && p.pivot.parent.remove(p.pivot); invalidate(); };
    if (reduced) done(); else tween(0.6, (k) => { p.mesh.position.y = y0 + 1.4 * k; p.mesh.scale.y = p.W * (1 - k * 0.6); }, done, easeInOut);
    shelfMoney();
  },
  focusRemnant(id) {
    const r = STOCK.find((x) => x[0] === id); if (!r) return;
    picker.close(); sections.show('request');
    $('q').value = SHORT[r[1]] + ', ' + (r[2] - 10) + '×' + (r[3] - 10);
    run($('q').value, false, id);
  },
  pickClosed() { app.setRequestVisible(true); },
  // для AI-менеджера (docs/COPILOT.md)
  highlight, markMaterial,
  openPicker(req) { sections.show('request'); restore(); markMaterial(null); picker.open(req); },
  showSection(name) { picker.close(); sections.show(name); },
  askBase: (text) => askBase(text),
  playMonth: (cut) => playMonth(cut),
};

// Обрезок после резки: поднимается со стола резки, пролетает над цехом и встаёт в свою ячейку —
// тот же путь, что у куска со стеллажа на стол (select), только обратно. Подпись летит под ним.
function flyToRack(p) {
  const mesh = p.mesh;
  p.pivot.updateWorldMatrix(true, true);
  const end = p.home.clone().applyMatrix4(p.pivot.matrixWorld);
  const endQ = p.pivot.getWorldQuaternion(new THREE.Quaternion());
  const out = new THREE.Vector3(0, 0, p.f).transformDirection(p.pivot.matrixWorld);
  const front = end.clone().addScaledVector(out, 0.55); front.y += p.W * 0.5 + 0.75;
  if (p.f < 0) front.y = Math.max(front.y, 2.3 + p.W / 2);      // дальняя сторона: сверху над стеллажом
  const start = new THREE.Vector3(tablePos.x, TOP + p.T / 2 + 0.003, tablePos.z);
  const above = start.clone(); above.y += 0.75;
  const mid = above.clone().lerp(front, 0.5); mid.y = Math.max(mid.y + 0.9, 3.0);
  const path = new THREE.CatmullRomCurve3([start, above, mid, front, end], false, 'catmullrom', 0.35);
  scene.attach(mesh);
  mesh.position.copy(start); mesh.quaternion.copy(QFLAT);
  mesh.material = PICKED[p.mat]; p.outline.material = pickedLine; mesh.castShadow = true;
  const tag = Object.assign(document.createElement('div'), { className: 'part-tag', textContent: 'обрезок ' + p.rec[2] + '×' + p.rec[3] + ' → ' + p.rec[5] + '·' + p.rec[6] });
  partTag.after(tag);
  const box = new THREE.Box3();
  tween(2.4, (k) => {
    path.getPoint(k, mesh.position);
    mesh.quaternion.copy(QFLAT).slerp(endQ, easeInOut(clamp((k - 0.2) / 0.62, 0, 1)));
    renderer.shadowMap.needsUpdate = true;
    if (!requestVisible) { tag.hidden = true; return; }
    tag.hidden = false;
    mesh.updateMatrixWorld(); box.setFromObject(mesh);
    const pts = [];
    for (const x of [box.min.x, box.max.x]) for (const y of [box.min.y, box.max.y]) for (const z of [box.min.z, box.max.z]) pts.push(tagCorner.set(x, y, z).clone());
    tag.hidden = !placeTag(tag, pts);                             // кусок за краем кадра — подпись не липнет к краю
  }, () => {
    tag.remove();
    p.pivot.add(mesh); mesh.position.copy(p.home); mesh.quaternion.identity();
    mesh.material = p.skin; p.outline.material = LINES[p.mat]; mesh.castShadow = false;
    renderer.shadowMap.needsUpdate = true; invalidate();
  }, easeInOut);
}

// Мелкие обрезки (меньше полки 300×150 — см. picker.js) в дело не идут: соскальзывают со стола резки,
// падают на пол и гаснут. Подпись «в отход» летит под каждым.
// отход — оранжевый (на склад — лаймовый): разницу видно сразу
const wasteMat = new THREE.MeshBasicMaterial({ color: 0xf08c4a, transparent: true, opacity: 0.7, depthWrite: false });
function toWaste(list, mat) {
  const T = MATS[mat].thick / 1000 * 2;
  const toCam = Math.sign(st.camera.position.z - tablePos.z) || 1;        // край стола, ближний к камере
  list.forEach((k, i) => {
    const m = wasteMat.clone();
    const mesh = new THREE.Mesh(UNIT, m);
    mesh.add(new THREE.LineSegments(UNIT_EDGES, new THREE.LineBasicMaterial({ color: 0xb8410a, transparent: true })));
    mesh.scale.set(k.L / 1000, k.W / 1000, T);
    const x = tablePos.x + (i % 2 ? 1 : -1) * (0.55 + 0.25 * Math.floor(i / 2));
    const start = new THREE.Vector3(x, TOP + T / 2 + 0.003, tablePos.z);
    const edge = new THREE.Vector3(x, TOP + 0.16, tablePos.z + toCam * (S.table.d / 2 + 0.12));
    const floor = new THREE.Vector3(x, 0.04, tablePos.z + toCam * (S.table.d / 2 + 0.5));
    mesh.position.copy(start); mesh.quaternion.copy(QFLAT);
    scene.add(mesh);
    const tag = Object.assign(document.createElement('div'), { className: 'part-tag', textContent: 'в отход ' + k.L + '×' + k.W });
    partTag.after(tag);
    const box = new THREE.Box3(), tilt = new THREE.Quaternion(), axis = new THREE.Vector3(1, 0, 0);
    setTimeout(() => tween(1.5, (t) => {
      if (t < 0.45) mesh.position.lerpVectors(start, edge, easeOut(t / 0.45));
      else mesh.position.lerpVectors(edge, floor, ((t - 0.45) / 0.55) ** 2);         // падает с ускорением
      tilt.setFromAxisAngle(axis, toCam * 1.1 * clamp((t - 0.4) / 0.6, 0, 1));
      mesh.quaternion.copy(tilt).multiply(QFLAT);
      const fade = 1 - clamp((t - 0.62) / 0.38, 0, 1);
      m.opacity = 0.7 * fade; mesh.children[0].material.opacity = fade;
      tag.style.opacity = String(fade);
      if (!requestVisible) { tag.hidden = true; return; }
      tag.hidden = false;
      mesh.updateMatrixWorld(); box.setFromObject(mesh);
      const pts = [];
      for (const a of [box.min.x, box.max.x]) for (const b of [box.min.y, box.max.y]) for (const c of [box.min.z, box.max.z]) pts.push(new THREE.Vector3(a, b, c));
      tag.hidden = !placeTag(tag, pts);
    }, () => {
      tag.remove(); scene.remove(mesh); m.dispose(); mesh.children[0].material.dispose(); invalidate();
    }, (t) => t), i * 250);
  });
  invalidate();
}

// Менеджер взял кусок: он списывается со склада, обрезки ложатся на стеллажи новыми остатками.
async function onTake({ req, item }) {
  const rec = item.newSheet ? null : item.row;
  const keep = [];
  if (rec) {
    try { await post('stock/remove', { id: rec[0] }); } catch { /* без сервера — только на экране */ }
    app.removeRemnant(rec[0]);
    for (const k of item.plan.keep) {
      let row;
      try { const x = (await post('stock/add', { material: req.mat, L: k.L, W: k.W, defect: rec[4] })).remnant; row = [x.id, x.material, x.L, x.W, x.defect, x.rack, x.cell, x.age || 0]; }
      catch { row = localRemnant(req.mat, k.L, k.W, rec[4]); }
      keep.push(row);
    }
    // сначала мелкие обрезки уходят в отход, потом большие летят на стеллажи
    const waste = item.plan.waste || [];
    if (waste.length && !reduced) setTimeout(() => toWaste(waste, req.mat), 400);
    const after = waste.length && !reduced ? 1300 : 500;
    keep.forEach((row, i) => setTimeout(() => app.addRemnant(row, 'table'), reduced ? 0 : after + i * 900));
    if (sections.forget) sections.forget();
    toast(rec[0] + ' взят' + (keep.length ? ' · обрезки на склад: ' + keep.map((r) => r[5] + '·' + r[6]).join(', ') : '')
      + (waste.length ? ' · в отход: ' + waste.map((k) => k.L + '×' + k.W).join(', ') : ''), 6000);
  }
  describe(req, { rec, keep });
}

st.onFrame(() => {
  // подпись привязана к точке сцены, но не уходит за край экрана и на панель
  const pin = (el, v, ax, ay) => {
    if (el.hidden) return;
    const s = st.project(v), w = el.offsetWidth, h = el.offsetHeight;
    const x = clamp(s.x - ax * w, 8, st.size.w - w - 8);
    let bottom = st.size.h - 8;
    const pr = $('panel').hidden ? null : $('panel').getBoundingClientRect();
    if (pr && x + w > pr.left && x < pr.right) bottom = Math.min(bottom, pr.top - 8);
    const y = clamp(s.y - ay * h, 8, bottom - h);
    el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  };
  pin(callout, slotTop, 0.12, 1.08);
  // подпись куска — под стеклом на столе (не влезает — над ним), чтобы не закрывать само стекло
  if (!partTag.hidden && tagGlass) {
    const g = tagGlass;
    placeTag(partTag, [[-1, -1], [1, -1], [-1, 1], [1, 1]].map(([dx, dz]) => new THREE.Vector3(g.x + dx * g.hw, g.y, g.z + dz * g.hd)));
  }
});
const tagCorner = new THREE.Vector3();
// Подпись под стеклом, заданным точками сцены (углами); не влезает снизу — над ним. Не уходит за край и на панель.
// false — стекло целиком за кадром.
function placeTag(el, pts) {
  const w = el.offsetWidth, h = el.offsetHeight;
  let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
  for (const v of pts) { const s = st.project(v); x0 = Math.min(x0, s.x); x1 = Math.max(x1, s.x); y0 = Math.min(y0, s.y); y1 = Math.max(y1, s.y); }
  if (x1 < 0 || x0 > st.size.w || y1 < 0 || y0 > st.size.h) return false;
  const x = clamp((x0 + x1) / 2 - w / 2, 8, st.size.w - w - 8);
  let bottom = st.size.h - 8;
  const pr = $('panel').hidden ? null : $('panel').getBoundingClientRect();
  if (pr && x + w > pr.left && x < pr.right) bottom = Math.min(bottom, pr.top - 8);
  const y = clamp(y1 + 10 + h <= bottom ? y1 + 10 : y0 - 10 - h, 8, bottom - h);
  el.style.transform = `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px)`;
  return true;
}

const sections = initSections({ st, app });
const picker = createPicker({ st, app, mats: MATS, short: SHORT, onTake });
picker.prefetch();
const copilot = initCopilot({ st, app });
// вкладка во время подбора: подбор закрывается, раздел открывается как обычно
$('tabs').addEventListener('click', (e) => { if (!e.target.closest('.tab')) return; if (picker.isOpen) picker.close(); if (month) closeMonth(); }, true);

// «Подобрать»: все подходящие куски лентой и живой стол резки.
function pick() {
  const req = parse($('q').value);
  if (!req) { toast('Напишите материал и размер, например: зеркало 600×400', 4000); $('q').focus(); return; }
  sections.show('request'); restore(); markMaterial(null);
  picker.open(req);
}
// Одна строка на всё: размер — подбор куска, вопрос — ответ ассистента. Кнопка показывает, что будет.
const goBtn = document.querySelector('#ask .go');
function syncGo() {
  const q = isQuestion($('q').value);
  if (goBtn.dataset.mode === (q ? 'ask' : 'pick')) return;
  goBtn.dataset.mode = q ? 'ask' : 'pick';
  goBtn.innerHTML = ic(q ? 'message-circle-question' : 'scan-search') + '<span>' + (q ? 'Спросить' : 'Подобрать') + '</span>';
}
function submit() { $('q').blur(); if (isQuestion($('q').value)) copilot.ask($('q').value); else pick(); }
$('q').addEventListener('input', syncGo);
syncGo();
$('ask').addEventListener('submit', (e) => { e.preventDefault(); submit(); });

// Вступление: стекло встаёт на стеллажи волной, потом сразу открывается подбор для примера из строки.
function intro() {
  const order = Object.keys(racks);
  const jobs = [...panes.values()].map((p) => ({ p, at: order.indexOf(p.rec[5]) * 0.16 + ((p.rec[6] - 1) % 20) * 0.022 + (p.f < 0 ? 0.1 : 0) }));
  for (const j of jobs) j.p.mesh.visible = false;
  const span = Math.max(...jobs.map((j) => j.at)) + 0.5;
  tween(span, (k) => {
    const t = k * span;
    for (const j of jobs) {
      const v = clamp((t - j.at) / 0.5, 0, 1);
      j.p.mesh.visible = v > 0;
      j.p.mesh.position.y = j.p.home.y + (1 - easeOut(v)) * 0.45;
    }
  }, pick, (k) => k);
}

$('loader').classList.add('off');
if (reduced) pick(); else intro();
