// Насквозь, экран клиента «Витрина остатков».
// Клиент выбирает изделие, стекло и размер; изделие стоит у стены в настоящем размере,
// а справа три предложения: новое стекло, готовый кусок со склада и кусок чуть меньше.
import { createStage, money, clamp, easeOut, reduced } from './stage.js';
import { getJSON } from './api.js';

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids); return n; };
const LIME = 0xc8f25a;

const { materials: MATS, free: FREE, products: PRODUCTS } = (await getJSON('vitrina')) || (await fetch('data/vitrina.json').then((r) => r.json()));
const SHORT = { 'clear-4': 'прозрачное 4 мм', 'clear-6': 'прозрачное 6 мм', 'clear-8': 'прозрачное 8 мм', 'grey-8': 'серое 8 мм', 'bronze-8': 'бронза 8 мм', 'mirror-4': 'зеркало 4 мм', 'temp-4': 'калёное 4 мм', 'temp-6': 'калёное 6 мм' };
const FLAT = { shelf: true, top: true };                 // изделие лежит: второй размер — глубина

const st = await createStage({
  canvas: $('gl'), stage: $('stage'), sceneUrl: 'assets/show.json',
  focus: ({ S, THREE }) => new THREE.Vector3().fromArray(S.wall.pos).add(new THREE.Vector3(0, 1.2, 0)),
  place: (W) => (W > 980 ? { ax: (368 + (W - 430)) / 2 / W, ay: 0.55 } : { ax: 0.5, ay: 0.3 }),
});
const { THREE, S, scene } = st;

/* ------------------------------------------------------------------ сцена у стены */

// Оси группы: x — вдоль стены вправо на экране, y — вверх, z — от стены в зал.
const right = new THREE.Vector3().fromArray(S.wall.right), up = new THREE.Vector3(0, 1, 0), out = new THREE.Vector3().fromArray(S.wall.normal);
const root = new THREE.Group();
root.position.fromArray(S.wall.pos);
root.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(right, up, out));
scene.add(root);
root.updateMatrixWorld(true);

const wallCatch = st.catcher(8, 3.8, 0.26); root.add(wallCatch); wallCatch.position.set(0, 1.9, 0.004);
const floorCatch = st.catcher(8, 3.6, 0.3); root.add(floorCatch); floorCatch.rotation.x = -Math.PI / 2; floorCatch.position.set(0, 0.003, 1.8);
st.aimSun(root.localToWorld(new THREE.Vector3(0, 1.0, 0.5)), 3.4);

const UNIT = new THREE.BoxGeometry(1, 1, 1);
const face = (hex) => new THREE.MeshPhysicalMaterial({ color: hex, roughness: 0.03, transmission: 1, thickness: 0.012, ior: 1.52, clearcoat: 1, clearcoatRoughness: 0.02 });
const rim = (hex, glow) => new THREE.MeshStandardMaterial({ color: hex, roughness: 0.25, emissive: glow, emissiveIntensity: 0.45 });
const GLASS = {
  'clear-4': [face(0xeefff8), rim(0x9fe8cf, 0x39b592)], 'clear-6': [face(0xe2fff3), rim(0x8fe3c4, 0x33ad8a)], 'clear-8': [face(0xd6ffee), rim(0x7fdcb9, 0x2ca683)],
  'grey-8': [face(0x6f7a85), rim(0x49545e, 0x161a1e)], 'bronze-8': [face(0xc0935f), rim(0x9a6c38, 0x3a2410)],
  'mirror-4': [new THREE.MeshStandardMaterial({ color: 0xf4f7f8, metalness: 1, roughness: 0.02 }), rim(0xc9d3da, 0x39434a)],
};
const steel = new THREE.MeshStandardMaterial({ color: 0x2a2e33, roughness: 0.4, metalness: 0.7 });
const chrome = new THREE.MeshStandardMaterial({ color: 0xd5dade, roughness: 0.22, metalness: 1 });
const white = new THREE.MeshStandardMaterial({ color: 0xf2f3f2, roughness: 0.62 });

const item = new THREE.Group(); root.add(item);
const add = (mat, sx, sy, sz, x, y, z, cast = true) => {
  const m = new THREE.Mesh(UNIT, mat); m.scale.set(sx, sy, sz); m.position.set(x, y, z); m.castShadow = cast; item.add(m); return m;
};
// Лист стекла; flat = лежит (толщина по вертикали).
const sheet = (mat, w, h, T, x, y, z, flat) => {
  const [f, r] = GLASS[mat];
  return flat ? add([r, r, f, f, r, r], w, T, h, x, y, z) : add([r, r, r, r, f, f], w, h, T, x, y, z);
};

// Человек для масштаба: плоский серый силуэт ростом 1,75 м.
const person = (() => {
  const c = document.createElement('canvas'); c.width = 256; c.height = 704;
  const g = c.getContext('2d'); g.fillStyle = '#8f99a3';
  const rr = (x, y, w, h, r) => { g.beginPath(); g.roundRect(x, y, w, h, r); g.fill(); };
  g.beginPath(); g.ellipse(128, 50, 36, 43, 0, 0, Math.PI * 2); g.fill();      // голова
  rr(110, 86, 36, 26, 10);                                                    // шея
  rr(62, 104, 132, 236, 44);                                                  // корпус
  rr(40, 116, 36, 232, 18); rr(180, 116, 36, 232, 18);                        // руки
  rr(70, 318, 54, 372, 22); rr(132, 318, 54, 372, 22);                        // ноги
  rr(60, 676, 68, 26, 12); rr(128, 676, 68, 26, 12);                          // стопы
  const tex = new THREE.CanvasTexture(c); tex.colorSpace = THREE.SRGBColorSpace;
  const m = new THREE.Mesh(new THREE.PlaneGeometry(0.64, 1.75), new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0.6, depthWrite: false, toneMapped: false }));
  root.add(m); return m;
})();

// Размерные линии: два отрезка в координатах группы, проецируются в окно.
const dims = { w: [new THREE.Vector3(), new THREE.Vector3()], h: [new THREE.Vector3(), new THREE.Vector3()] };
let shown = { type: 'mirror', mat: 'mirror-4', w: 500, h: 400 };

function build(type, mat, wmm, hmm) {
  item.clear();
  const w = wmm / 1000, h = hmm / 1000, T = MATS[mat].thick / 1000 * 1.5;
  let half = w / 2, pz = 0.3;
  if (type === 'mirror') {
    const y = 1.45;
    sheet(mat, w, h, T, 0, y, 0.014 + T / 2);
    dims.w[0].set(-w / 2, y + h / 2 + 0.09, 0.03); dims.w[1].set(w / 2, y + h / 2 + 0.09, 0.03);
    dims.h[0].set(-w / 2 - 0.1, y - h / 2, 0.03); dims.h[1].set(-w / 2 - 0.1, y + h / 2, 0.03);
  } else if (type === 'shelf') {
    const y = 1.2;
    sheet(mat, w, h, T, 0, y, h / 2 + 0.003, true);
    for (const sx of [-1, 1]) add(chrome, 0.022, 0.018, 0.03, sx * (w / 2 - 0.08), y - T / 2 - 0.009, 0.015);
    dims.w[0].set(-w / 2, y + 0.12, 0.01); dims.w[1].set(w / 2, y + 0.12, 0.01);
    dims.h[0].set(-w / 2 - 0.07, y + 0.01, 0); dims.h[1].set(-w / 2 - 0.07, y + 0.01, h);
  } else if (type === 'top') {
    const y = 0.74, z0 = 0.5;
    sheet(mat, w, h, T, 0, y, z0 + h / 2, true);
    for (const sx of [-1, 1]) for (const sz of [0, 1]) add(steel, 0.04, y - T / 2, 0.04, sx * (w / 2 - 0.07), (y - T / 2) / 2, z0 + 0.07 + sz * (h - 0.14));
    for (const sx of [-1, 1]) add(steel, 0.03, 0.03, h - 0.14, sx * (w / 2 - 0.07), y - T / 2 - 0.02, z0 + h / 2);
    dims.w[0].set(-w / 2, y + 0.14, z0); dims.w[1].set(w / 2, y + 0.14, z0);
    dims.h[0].set(-w / 2 - 0.08, y + 0.01, z0); dims.h[1].set(-w / 2 - 0.08, y + 0.01, z0 + h);
    pz = z0 + h / 2;
  } else if (type === 'insert') {
    const y = 1.4, d = 0.3;
    add(white, w + 0.09, h + 0.09, d, 0, y, d / 2);
    sheet(mat, w, h, T, 0, y, d + 0.004 + T / 2);
    add(chrome, 0.012, Math.min(0.16, h * 0.4), 0.02, w / 2 - 0.05, y, d + T + 0.016);
    half = w / 2 + 0.045;
    dims.w[0].set(-w / 2, y + h / 2 + 0.13, d); dims.w[1].set(w / 2, y + h / 2 + 0.13, d);
    dims.h[0].set(-w / 2 - 0.14, y - h / 2, d); dims.h[1].set(-w / 2 - 0.14, y + h / 2, d);
  } else {
    const z0 = 0.85;
    sheet(mat, w, h, T, 0, h / 2 + 0.03, z0);
    for (const sx of [-1, 1]) add(chrome, 0.07, 0.06, 0.06, sx * (w / 2 - 0.14), 0.03, z0);
    dims.w[0].set(-w / 2, h + 0.12, z0); dims.w[1].set(w / 2, h + 0.12, z0);
    dims.h[0].set(-w / 2 - 0.1, 0.03, z0); dims.h[1].set(-w / 2 - 0.1, h + 0.03, z0);
    pz = z0;
  }
  person.position.set(half + 0.5, 0.875, pz);
  $('dim-w').textContent = wmm; $('dim-h').textContent = hmm;
  shown = { type, mat, w: wmm, h: hmm };
  st.renderer.shadowMap.needsUpdate = true;
  st.invalidate();
}

const a = {}, b = {}, v = new THREE.Vector3();
const toScreen = (p, o) => st.project(v.copy(p).applyMatrix4(root.matrixWorld), o);
st.onFrame(() => {
  for (const k of ['w', 'h']) {
    toScreen(dims[k][0], a); toScreen(dims[k][1], b);
    const line = $('dim-' + k + '-line');
    line.setAttribute('x1', a.x); line.setAttribute('y1', a.y); line.setAttribute('x2', b.x); line.setAttribute('y2', b.y);
    const tag = $('dim-' + k); tag.hidden = false;
    tag.style.transform = `translate(${((a.x + b.x) / 2).toFixed(1)}px, ${((a.y + b.y) / 2).toFixed(1)}px) translate(-50%, ${k === 'w' ? '-120%' : '-50%'}) ${k === 'h' ? 'translate(-70%, 0)' : ''}`;
  }
});

/* ------------------------------------------------------------------ предложения */

const state = { type: 'mirror', mat: 'mirror-4', w: 500, h: 400, pick: 'exact', sent: false };

// Кусок закрывает размер? Возвращает его стороны в порядке «ширина, высота» или null.
const covers = (r, w, h) => (r.L >= w && r.W >= h ? [r.L, r.W] : r.W >= w && r.L >= h ? [r.W, r.L] : null);

function offers() {
  const { mat, w, h } = state, exactPrice = Math.round(w * h / 1e6 * MATS[mat].price);
  const pool = FREE.filter((r) => r.mat === mat);
  let ready = null, less = null;
  for (const r of pool) {
    const d = covers(r, w, h);
    if (d) { if (!ready || r.price < ready.r.price) ready = { r, d }; continue; }
    for (const d2 of [[r.L, r.W], [r.W, r.L]]) {                      // чуть меньше: до 15 % по каждой стороне
      const cw = Math.max(0, w - d2[0]), ch = Math.max(0, h - d2[1]);
      if (cw > w * 0.15 || ch > h * 0.15) continue;
      const loss = cw / w + ch / h;
      if (!less || loss < less.loss || (loss === less.loss && r.price < less.r.price)) less = { r, d: d2, cw, ch, loss };
    }
  }
  const off = (price) => (price < exactPrice ? '−' + Math.round(100 * (1 - price / exactPrice)) + ' %' : '');
  const cm = (mm) => { const c = Math.ceil(mm / 10); return c + ' см'; };
  const list = [{ key: 'exact', title: 'Точно в размер', cap: 'новое стекло ' + w + '×' + h, price: exactPrice, w, h, badge: '' }];
  list.push(ready
    ? { key: 'ready', title: 'Готовый кусок', cap: ready.d[0] + '×' + ready.d[1] + ', уже на складе' + (ready.r.defect ? ', со сколом' : ''), price: ready.r.price, w: ready.d[0], h: ready.d[1], badge: off(ready.r.price), r: ready.r }
    : { key: 'ready', title: 'Готовый кусок', cap: 'такого размера на складе нет', price: null });
  if (less) {
    const cut = [less.cw ? cm(less.cw) + ' по ' + (FLAT[state.type] ? 'длине' : 'ширине') : '', less.ch ? cm(less.ch) + ' по ' + (FLAT[state.type] ? 'глубине' : 'высоте') : ''].filter(Boolean).join(' и ');
    list.push({ key: 'less', title: 'Чуть меньше', cap: less.d[0] + '×' + less.d[1] + ', уберите ' + cut + (less.r.defect ? ', со сколом' : ''), price: less.r.price, w: less.d[0], h: less.d[1], badge: off(less.r.price), r: less.r });
  } else list.push({ key: 'less', title: 'Чуть меньше', cap: 'подходящего куска поменьше нет', price: null });
  return list;
}

let current = [];
function render(animate = true) {
  const p = PRODUCTS[state.type];
  current = offers();
  if (!current.find((o) => o.key === state.pick && o.price != null)) state.pick = 'exact';
  const box = $('offers');
  box.replaceChildren(...current.map((o) => {
    const on = o.key === state.pick, none = o.price == null;
    const btn = el('button', { type: 'button', className: 'offer' + (on ? ' on' : '') + (none ? ' none' : ''), disabled: none },
      el('span', { className: 'offer-text' }, el('b', { textContent: o.title }), el('span', { textContent: o.cap })),
      el('span', { className: 'offer-price', textContent: none ? '—' : money(o.price) }),
      ...(o.badge ? [el('span', { className: 'offer-badge', textContent: o.badge })] : []));
    btn.setAttribute('role', 'radio'); btn.setAttribute('aria-checked', String(on));
    btn.dataset.glass = on ? 'accent' : 'ghost'; if (on) btn.dataset.tint = 'lime';
    btn.addEventListener('click', () => { state.pick = o.key; state.sent = false; render(); });
    return btn;
  }));
  const sel = current.find((o) => o.key === state.pick);
  const hw = p.hardware, hwSum = hw.reduce((s, x) => s + x.price * x.qty, 0);
  $('hardware').textContent = hw.length ? 'Фурнитура: ' + hw.map((x) => x.short + ' ' + (x.qty > 1 ? x.qty + ' × ' : '') + money(x.price)).join(', ') : 'Фурнитуру для этого изделия подберёт менеджер';
  $('total').textContent = money(sel.price + hwSum);
  $('send').textContent = state.sent ? 'Заявка у менеджера' : 'Отправить менеджеру';
  $('send').classList.toggle('done', state.sent);
  $('send').dataset.tint = state.sent ? 'ink' : 'lime'; $('send').dataset.glass = state.sent ? 'solid' : 'accent';
  $('send-note').textContent = state.sent ? 'Менеджер увидит её на своём экране и подтвердит цену' : 'Цена предварительная, подтвердит менеджер';
  morph(sel.w, sel.h, animate);
}

// Плавно меняем размер изделия на стене.
let morphing = null;
function morph(w, h, animate) {
  if (morphing) { const i = st.tweens.indexOf(morphing); if (i >= 0) st.tweens.splice(i, 1); morphing = null; }
  const from = { w: shown.w, h: shown.h }, same = shown.type === state.type && shown.mat === state.mat;
  if (!animate || reduced || !same) { build(state.type, state.mat, w, h); return; }
  if (from.w === w && from.h === h) return;
  morphing = st.tween(0.32, (k) => build(state.type, state.mat, Math.round(from.w + (w - from.w) * k), Math.round(from.h + (h - from.h) * k)), () => { morphing = null; build(state.type, state.mat, w, h); }, easeOut);
}

/* ------------------------------------------------------------------ управление */

function chips(box, items, active, onPick) {
  box.replaceChildren(...items.map(([key, title]) => {
    const c = el('button', { type: 'button', className: 'pick' + (key === active ? ' on' : ''), textContent: title });
    c.dataset.glass = key === active ? 'accent' : 'ghost'; if (key === active) c.dataset.tint = 'lime';
    c.setAttribute('aria-pressed', String(key === active));
    c.addEventListener('click', () => onPick(key));
    return c;
  }));
}

function setRange(id, [min, max], value) {
  const r = $(id); r.min = min; r.max = max; r.value = value;
  r.style.setProperty('--fill', ((value - min) / (max - min)) * 100 + '%');
}

// Стартовый размер: если на складе есть готовый кусок этого стекла, показываем сразу его.
function seed() {
  const p = PRODUCTS[state.type];
  const hit = FREE.filter((r) => r.mat === state.mat && !r.defect)
    .map((r) => [r.L - 10, r.W - 10, r.price])
    .filter(([w, h]) => w >= p.w[0] && w <= p.w[1] && h >= p.h[0] && h <= p.h[1])
    .sort((x, y) => x[2] - y[2])[0];
  if (hit) { state.w = hit[0]; state.h = hit[1]; state.pick = 'ready'; }
}

function controls() {
  const p = PRODUCTS[state.type];
  chips($('products'), Object.entries(PRODUCTS).map(([k, x]) => [k, x.title]), state.type, (k) => {
    const n = PRODUCTS[k];
    Object.assign(state, { type: k, mat: n.mats[0], w: n.w[2], h: n.h[2], pick: 'exact', sent: false });
    seed(); controls(); render(false);
  });
  chips($('materials'), p.mats.map((m) => [m, SHORT[m]]), state.mat, (m) => { state.mat = m; state.sent = false; state.pick = 'exact'; seed(); controls(); render(false); });
  $('w-name').textContent = FLAT[state.type] ? 'Длина' : 'Ширина';
  $('h-name').textContent = FLAT[state.type] ? 'Глубина' : 'Высота';
  setRange('w', p.w, state.w); setRange('h', p.h, state.h);
  $('w-val').textContent = state.w + ' мм'; $('h-val').textContent = state.h + ' мм';
}

for (const id of ['w', 'h']) {
  $(id).addEventListener('input', (e) => {
    state[id] = +e.target.value; state.sent = false;
    const p = PRODUCTS[state.type];
    setRange(id, p[id], state[id]); $(id + '-val').textContent = state[id] + ' мм';
    render();
  });
  // Отпустили ползунок рядом с готовым куском: размер сам встаёт точно в него.
  $(id).addEventListener('change', () => {
    const p = PRODUCTS[state.type];
    const near = FREE.filter((r) => r.mat === state.mat).map((r) => (Math.abs(r.L - state.w) <= 20 && Math.abs(r.W - state.h) <= 20 ? [r.L, r.W] : Math.abs(r.W - state.w) <= 20 && Math.abs(r.L - state.h) <= 20 ? [r.W, r.L] : null)).find(Boolean);
    if (!near) return;
    state.w = clamp(near[0], p.w[0], p.w[1]); state.h = clamp(near[1], p.h[0], p.h[1]); state.pick = 'ready';
    controls(); render();
  });
}

$('send').addEventListener('click', () => {
  const sel = current.find((o) => o.key === state.pick);
  const req = { at: Date.now(), product: PRODUCTS[state.type].title, mat: state.mat, w: sel.w, h: sel.h, offer: sel.title, price: sel.price, total: $('total').textContent, remnant: sel.r ? sel.r.id : null };
  try { localStorage.setItem('naskvoz:request', JSON.stringify(req)); } catch { /* без хранилища заявка просто не дойдёт */ }
  state.sent = true; render(false);
});

// Первый показ: зеркало того размера, для которого на складе есть готовый кусок.
const firstMirror = FREE.filter((r) => r.mat === 'mirror-4' && !r.defect && r.L >= 450 && r.W >= 380).sort((x, y) => x.price - y.price)[0];
if (firstMirror) { state.w = firstMirror.L - 10; state.h = firstMirror.W - 10; state.pick = 'ready'; } else seed();
controls();
render(false);
$('loader').classList.add('off');
