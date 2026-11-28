// Насквозь, экран клиента «Витрина остатков».
// Клиент выбирает изделие, форму, стекло, размер, кромку и фурнитуру; изделие стоит в настоящем размере
// в комнате (кадры Blender: blender/build_rooms.py), рядом с раковиной, дверью, комодом, плитой или диваном.
// Справа три предложения: новое стекло, готовый кусок со склада и кусок чуть меньше — с ценой нового для сравнения.
// Несколько изделий собираются в одну заявку; заявка уходит менеджеру (POST /api/request и localStorage).
import { createStage, frameCamera, money, clamp, easeOut, reduced } from './stage.js';
import { getJSON } from './api.js';

const $ = (id) => document.getElementById(id);
const el = (tag, props = {}, ...kids) => { const n = Object.assign(document.createElement(tag), props); n.append(...kids.filter((k) => k != null && k !== false)); return n; };
const SVG = 'http://www.w3.org/2000/svg';
function icon(id, cls = 'ic') {
  const s = document.createElementNS(SVG, 'svg'); s.setAttribute('class', cls); s.setAttribute('aria-hidden', 'true');
  const u = document.createElementNS(SVG, 'use'); u.setAttribute('href', '#' + id); s.append(u);
  return s;
}

/* ------------------------------------------------------------------ данные */

const DATA = (await getJSON('vitrina')) || (await fetch('data/vitrina.json').then((r) => r.json()));
const { materials: MATS, free: FREE, products: PRODUCTS } = DATA;
const EDGE_M = (DATA.edge && DATA.edge.per_m) || {};          // правило базы r4: цена евро-кромки за метр по толщине
// Фурнитура на выбор. Старый ответ сервера знает только «hardware» — тогда она вся включена и не выбирается.
for (const p of Object.values(PRODUCTS)) {
  if (!p.fittings) p.fittings = (p.hardware || []).map((x) => ({ id: x.short, name: x.name, price: x.price, qty: x.qty, short: x.short, group: null, on: true }));
}

const SHORT = { 'clear-4': 'Прозрачное 4 мм', 'clear-6': 'Прозрачное 6 мм', 'clear-8': 'Прозрачное 8 мм', 'grey-8': 'Серое 8 мм', 'bronze-8': 'Бронза 8 мм', 'mirror-4': 'Зеркало 4 мм', 'temp-4': 'Калёное 4 мм', 'temp-6': 'Калёное 6 мм' };
const SWATCH = {
  'clear-4': ['linear-gradient(140deg, #f7fffb, #dcf3ea)'], 'clear-6': ['linear-gradient(140deg, #f2fff9, #cdeee1)'], 'clear-8': ['linear-gradient(140deg, #ecfff6, #bce8d6)'],
  'grey-8': ['linear-gradient(140deg, #8c97a1, #5d6873)', '#fff'], 'bronze-8': ['linear-gradient(140deg, #d2a676, #a2733f)', '#fff'],
  'mirror-4': ['linear-gradient(135deg, #fbfcfd, #b8c2c9 52%, #eef2f4)'], 'temp-4': ['linear-gradient(140deg, #f4fbff, #d4e7f2)'], 'temp-6': ['linear-gradient(140deg, #eef8ff, #c6def0)'],
};
// Изделия: слово на плитке, формы, комнаты (первая — по умолчанию), лежит ли (второй размер — глубина).
const KINDS = {
  mirror: { word: 'Зеркало', shapes: ['rect', 'round', 'oval', 'circle'], rooms: ['bath', 'hall', 'living'] },
  shelf: { word: 'Полка', shapes: ['rect', 'round'], rooms: ['bath', 'kitchen', 'hall'], flat: true },
  top: { word: 'Стол', shapes: ['rect', 'round', 'oval', 'circle'], rooms: ['living'], flat: true },
  backsplash: { word: 'Фартук', shapes: ['rect'], rooms: ['kitchen'] },
  shower: { word: 'Шторка', shapes: ['rect'], rooms: ['bath'] },
  door: { word: 'Дверца', shapes: ['rect'], rooms: ['kitchen'] },
  insert: { word: 'Вставка', shapes: ['rect'], rooms: ['kitchen'] },
  wall: { word: 'Перегородка', shapes: ['rect', 'round'], rooms: ['living'] },
};
const ORDER = Object.keys(KINDS).filter((k) => PRODUCTS[k]);
const SHAPES = { rect: 'Прямоугольник', round: 'Скруглённые углы', oval: 'Овал', circle: 'Круг' };
const ROOMS = { bath: ['Ванная', 'r-bath'], hall: ['Прихожая', 'i-door-open'], kitchen: ['Кухня', 'i-utensils-crossed'], living: ['Гостиная', 'i-sofa'] };
const FIT_ICON = { 'подвес': 'i-pin', 'силикон': 'i-droplet', 'лупа': 'i-search', 'сенсор': 'i-zap', 'колонка': 'f-speaker', 'уголки рамки': 'i-frame' };
const fitIcon = (f) => FIT_ICON[f.short] || (/держател/.test(f.short) ? 'i-bolt' : /петл/.test(f.short) ? 'i-door-open' : 'i-wrench');
const OFFER = { exact: ['Новое стекло', 'i-sparkles'], ready: ['Готовый кусок', 'i-warehouse'], less: ['Чуть меньше', 'i-scaling'] };

/* ------------------------------------------------------------------ состояние */

const state = { type: 'mirror', mat: 'mirror-4', shape: 'rect', w: 500, h: 400, edge: 'none', fit: new Set(), pick: 'exact', room: 'bath', sent: false };
let cart = [];            // изделия, уже добавленные в заявку (снимки), текущее — state
let sentItems = null;     // что ушло менеджеру последним
const isTall = () => innerWidth / Math.max(innerHeight, 1) < 0.8;
let tall = isTall();
const roomUrl = (room, t = tall) => 'assets/room_' + room + (t ? '_tall' : '') + '.json';

// На телефоне предложения и заявка переезжают в лист выбора (одна панель внизу), итог с кнопкой прилипает к его низу.
const mqPhone = matchMedia('(max-width: 980px)');
(function arrangePanels() {
  const left = document.querySelector('.panel.left'), right = document.querySelector('.panel.right');
  const deal = $('sec-deal'), order = $('sec-order'), finish = $('sec-finish'), checkout = $('checkout'), next = $('next'), lines = $('lines');
  const arrange = () => {
    if (mqPhone.matches) { left.insertBefore(deal, finish); left.append(lines, next, checkout); right.hidden = true; }
    else { right.append(deal, order); order.append(lines, checkout, next); right.hidden = false; }
  };
  mqPhone.addEventListener('change', () => { arrange(); placeAgain(); });
  arrange();
})();

/* ------------------------------------------------------------------ сцена */

const F = { x: 0.5, y: 0.5 };                 // точка кадра, которую ставим в свободную часть экрана (центр изделия)
let S = null;                                 // данные текущего кадра комнаты (room_*.json)
const st = await createStage({ canvas: $('gl'), stage: $('stage'), sceneUrl: roomUrl(state.room), focus: F, place: (W, H) => place(W, H) });
const { THREE, scene } = st;
S = st.S;

// Куда на экране смотреть и насколько приблизить: изделие — в середину свободного места между панелями.
function place(W, H) {
  const top = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--top')) || 80;
  if (W > 980) {
    const ax = (366 + (W - 422)) / 2 / W, ay = (top + H) / 2 / H;
    return { ax, ay, zoom: fitZoom(W, H, ax, ay, 1.0, 1.14) };
  }
  const left = document.querySelector('.panel.left');
  const sheetTop = (left && left.getBoundingClientRect().top) || H * 0.5;
  const ay = (top + sheetTop) / 2 / H;
  return { ax: 0.5, ay, zoom: fitZoom(W, H, 0.5, ay, 1, 1.45) };
}
// Наименьшее приближение, при котором точку F можно поставить в (ax, ay) и кадр не откроет край.
function fitZoom(W, H, ax, ay, min, max) {
  if (!S) return min;
  const k0 = Math.max(W / S.width, H / S.height), dw = S.width * k0, dh = S.height * k0;
  const need = [min, (ax * W) / (F.x * dw), (W * (1 - ax)) / ((1 - F.x) * dw), (ay * H) / (F.y * dh), (H * (1 - ay)) / ((1 - F.y) * dh)];
  return clamp(Math.max(...need.filter(Number.isFinite)), 1, max);
}
function placeAgain() { requestAnimationFrame(() => st.relayout()); }

// Оси группы: x — вдоль стены вправо, y — вверх, z — от стены в комнату.
const root = new THREE.Group(); scene.add(root);
const wallCatch = st.catcher(6, 3, 0.12); root.add(wallCatch);
const floorCatch = st.catcher(6, 5, 0.17); root.add(floorCatch); floorCatch.rotation.x = -Math.PI / 2;
function placeRoot() {
  const right = new THREE.Vector3().fromArray(S.wall.right), up = new THREE.Vector3(0, 1, 0), out = new THREE.Vector3().fromArray(S.wall.normal);
  root.position.fromArray(S.wall.pos);
  root.quaternion.setFromRotationMatrix(new THREE.Matrix4().makeBasis(right, up, out));
  root.updateMatrixWorld(true);
  const room = S.room || { w: 5, d: 4.6, h: 2.7 };
  wallCatch.geometry.dispose(); wallCatch.geometry = new THREE.PlaneGeometry(room.w, room.h); wallCatch.position.set(0, room.h / 2, 0.003);
  floorCatch.geometry.dispose(); floorCatch.geometry = new THREE.PlaneGeometry(room.w, room.d); floorCatch.position.set(0, 0.002, room.d / 2);
}
placeRoot();

const face = (hex, tint = 0) => new THREE.MeshPhysicalMaterial({ color: hex, roughness: 0.03, transmission: 1, thickness: 0.012, ior: 1.52, clearcoat: 1, clearcoatRoughness: 0.02, attenuationColor: tint || hex, attenuationDistance: tint ? 0.05 : Infinity });
const rim = (hex, glow) => new THREE.MeshStandardMaterial({ color: hex, roughness: 0.25, emissive: glow, emissiveIntensity: 0.45 });
const GLASS = {
  'clear-4': [face(0xeefff8), rim(0x9fe8cf, 0x39b592)], 'clear-6': [face(0xe2fff3), rim(0x8fe3c4, 0x33ad8a)], 'clear-8': [face(0xd6ffee), rim(0x7fdcb9, 0x2ca683)],
  'grey-8': [face(0x6f7a85), rim(0x49545e, 0x161a1e)], 'bronze-8': [face(0xc0935f), rim(0x9a6c38, 0x3a2410)],
  'mirror-4': [new THREE.MeshStandardMaterial({ color: 0xf4f7f8, metalness: 1, roughness: 0.02 }), rim(0xc9d3da, 0x39434a)],
  'temp-4': [face(0xeef8ff), rim(0x9fd2ea, 0x3a8fb5)], 'temp-6': [face(0xe4f3ff), rim(0x8fc6e2, 0x3487ad)],
};
const steel = new THREE.MeshStandardMaterial({ color: 0x2a2e33, roughness: 0.4, metalness: 0.7 });
const chrome = new THREE.MeshStandardMaterial({ color: 0xd5dade, roughness: 0.22, metalness: 1 });
const carcass = new THREE.MeshStandardMaterial({ color: 0xb4c4b8, roughness: 0.75 });
const profile = new THREE.MeshStandardMaterial({ color: 0x24282c, roughness: 0.35, metalness: 0.6 });
const DECO = [0xa8642a, 0x5f8a70, 0xb5533a, 0x2f3a44].map((c, i) => new THREE.MeshStandardMaterial({ color: c, roughness: i % 2 ? 0.45 : 0.18 }));
const ghostMat = new THREE.LineDashedMaterial({ color: 0x0d1217, dashSize: 0.035, gapSize: 0.025, transparent: true, opacity: 0.85, depthTest: false });
const facetMat = new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.75 });

const UNIT = new THREE.BoxGeometry(1, 1, 1);
const item = new THREE.Group(); root.add(item);
const temp = [];                                     // геометрии этого кадра изделия: освобождаем при перестройке
const add = (mat, sx, sy, sz, x, y, z, parent = item) => {
  const m = new THREE.Mesh(UNIT, mat); m.scale.set(sx, sy, sz); m.position.set(x, y, z); m.castShadow = true; parent.add(m); return m;
};
const cyl = (mat, r, h, x, y, z) => { const g = new THREE.CylinderGeometry(r, r, h, 28); temp.push(g); const m = new THREE.Mesh(g, mat); m.position.set(x, y, z); m.castShadow = true; item.add(m); return m; };

// Контур формы в плоскости XY с центром в нуле.
function outline(shape, w, h) {
  const s = new THREE.Shape();
  if (shape === 'oval' || shape === 'circle') { s.absellipse(0, 0, w / 2, h / 2, 0, Math.PI * 2, false, 0); return s; }
  const r = shape === 'round' ? clamp(Math.min(w, h) * 0.14, 0.02, 0.12) : 0;
  const x0 = -w / 2, y0 = -h / 2;
  s.moveTo(x0 + r, y0); s.lineTo(x0 + w - r, y0);
  if (r) s.quadraticCurveTo(x0 + w, y0, x0 + w, y0 + r);
  s.lineTo(x0 + w, y0 + h - r);
  if (r) s.quadraticCurveTo(x0 + w, y0 + h, x0 + w - r, y0 + h);
  s.lineTo(x0 + r, y0 + h);
  if (r) s.quadraticCurveTo(x0, y0 + h, x0, y0 + h - r);
  s.lineTo(x0, y0 + r);
  if (r) s.quadraticCurveTo(x0, y0, x0 + r, y0);
  return s;
}
// Лист стекла в плоскости XY толщиной T (по z), центр в нуле.
function panel(mat, shape, w, h, T) {
  const [f, r] = GLASS[mat] || GLASS['clear-4'];
  if (shape === 'rect') return new THREE.Mesh(UNIT, [r, r, r, r, f, f]);
  const g = new THREE.ExtrudeGeometry(outline(shape, w, h), { depth: T, bevelEnabled: false, curveSegments: 56 });
  g.translate(0, 0, -T / 2); temp.push(g);
  return new THREE.Mesh(g, [f, r]);
}
function sheet(mat, shape, w, h, T, pose) {
  const m = panel(mat, shape, w, h, T);
  if (shape === 'rect') m.scale.set(w, h, T);
  m.castShadow = mat === 'mirror-4';            // прозрачное стекло почти не даёт тени: тень — только от зеркала и фурнитуры
  orient(m, pose); item.add(m);
  return m;
}
// Поза листа: plane 'wall' — на стене (лицом в комнату), 'flat' — лежит, 'side' — поперёк стены (шторка).
function orient(o, p) {
  o.position.set(p.x, p.y, p.z);
  o.rotation.set(p.plane === 'flat' ? -Math.PI / 2 : 0, p.plane === 'side' ? -Math.PI / 2 : 0, 0);
}
// Та же поза, сдвинутая на d по нормали листа (к зрителю).
const lift = (p, d) => ({ ...p, x: p.x + (p.plane === 'side' ? d : 0), y: p.y + (p.plane === 'flat' ? d : 0), z: p.z + (p.plane === 'wall' ? d : 0) });
function loop(shape, w, h, pose, mat, inset = 0) {
  const pts = outline(shape, Math.max(0.01, w - inset * 2), Math.max(0.01, h - inset * 2)).getPoints(64);
  const g = new THREE.BufferGeometry().setFromPoints(pts.map((p) => new THREE.Vector3(p.x, p.y, 0))); temp.push(g);
  const l = new THREE.LineLoop(g, mat); l.computeLineDistances(); l.renderOrder = 5;
  orient(l, pose); item.add(l);
  return l;
}

const SPOT = { mirror: { x: 0, bottom: 1.1, ceil: 2.6 }, shelf: { x: 0, y: 1.3 }, top: { x: 0, top: 0.74, z: 0.6 }, backsplash: { x: 0, bottom: 0.9, ceil: 1.6 },
  shower: { x: 0, rim: 0.55 }, door: { x: 0, y: 1.9, ceil: 2.6 }, insert: { x: 0, y: 1.9, ceil: 2.6 }, wall: { x: 0, z: 1.2 } };
const spot = (type) => (S.spots && S.spots[type]) || SPOT[type];

// Где стоит лист размером w × h (м) у изделия type: центр, плоскость, толщина.
function pose(type, w, h, T) {
  const s = spot(type);
  if (type === 'mirror' || type === 'backsplash') {
    let bottom = s.bottom;
    if (s.ceil && bottom + h > s.ceil) bottom = Math.max(0.05, s.ceil - h);
    return { plane: 'wall', x: s.x, y: bottom + h / 2, z: 0.012 + T / 2 };
  }
  if (type === 'shelf') return { plane: 'flat', x: s.x, y: s.y, z: h / 2 + 0.004 };
  if (type === 'top') return { plane: 'flat', x: s.x, y: s.top, z: s.z + h / 2 };
  if (type === 'shower') return { plane: 'wall', x: s.x + w / 2, y: s.rim + h / 2 + 0.004, z: s.z != null ? s.z : 0.715 };   // на борту ванны, от края с лейкой
  if (type === 'door' || type === 'insert') {
    const y = s.ceil && s.y + h / 2 + 0.03 > s.ceil ? s.ceil - h / 2 - 0.03 : s.y;
    const x = s.left != null ? s.left + w / 2 + 0.03 : s.x;                     // вплотную к верхним шкафам
    return { plane: 'wall', x, y, z: 0.34 + 0.004 + T / 2 };
  }
  return { plane: 'wall', x: s.x, y: h / 2 + 0.035, z: s.z };                    // перегородка на ножках
}

// Размерные линии: два отрезка в координатах группы, проецируются в окно.
const dims = { w: [new THREE.Vector3(), new THREE.Vector3()], h: [new THREE.Vector3(), new THREE.Vector3()] };
const center = new THREE.Vector3();
let shown = { type: '', mat: '', shape: '', w: 0, h: 0, gw: 0, gh: 0 };

function build(type, mat, shape, wmm, hmm, ghost) {
  item.clear(); for (const g of temp.splice(0)) g.dispose();
  const w = wmm / 1000, h = hmm / 1000, T = MATS[mat].thick / 1000 * 1.5;
  const p = pose(type, w, h, T);
  sheet(mat, shape, w, h, T, p);
  if (state.edge === 'facet') loop(shape, w, h, lift(p, T / 2 + 0.0008), facetMat, 0.022);
  const top = p.y + h / 2, bottom = p.y - h / 2, l = p.x - w / 2, r = p.x + w / 2;
  if (type === 'shelf') {
    for (const sx of [-1, 1]) add(chrome, 0.022, 0.018, 0.03, p.x + sx * (w / 2 - 0.08), p.y - T / 2 - 0.009, 0.015);
    // флаконы и баночки на полке: с уровня глаз тонкое стекло иначе почти не видно
    const n = clamp(Math.floor(w / 0.16), 1, 5);
    for (let i = 0; i < n; i++) {
      const hh = [0.17, 0.11, 0.21, 0.09][i % 4], rr = [0.032, 0.04, 0.026, 0.045][i % 4];
      cyl(DECO[i % DECO.length], rr, hh, l + (i + 0.5) * w / n, p.y + T / 2 + hh / 2, Math.min(h / 2, 0.11));
    }
  } else if (type === 'top') {
    const leg = p.y - T / 2;
    if (shape === 'oval' || shape === 'circle') {
      cyl(steel, 0.035, leg, p.x, leg / 2, p.z);
      const foot = new THREE.CylinderGeometry(Math.min(w, h) * 0.28, Math.min(w, h) * 0.3, 0.025, 40); temp.push(foot);
      const f = new THREE.Mesh(foot, steel); f.position.set(p.x, 0.0125, p.z); f.castShadow = true; item.add(f);
    } else {
      const z0 = p.z - h / 2;
      for (const sx of [-1, 1]) for (const sz of [0, 1]) add(steel, 0.04, leg, 0.04, p.x + sx * (w / 2 - 0.07), leg / 2, z0 + 0.07 + sz * (h - 0.14));
      for (const sx of [-1, 1]) add(steel, 0.03, 0.03, h - 0.14, p.x + sx * (w / 2 - 0.07), leg - 0.02, p.z);
    }
  } else if (type === 'shower') {
    for (const sx of [0.12, w - 0.12]) add(chrome, 0.06, 0.035, 0.05, l + sx, bottom + 0.012, p.z);
  } else if (type === 'door' || type === 'insert') {
    add(carcass, w + 0.06, h + 0.06, 0.34, p.x, p.y, 0.17);
    if (type === 'insert') {
      const b = 0.028, z = 0.34 + 0.012;
      add(profile, w + b * 2, b, 0.022, p.x, top + b / 2, z); add(profile, w + b * 2, b, 0.022, p.x, bottom - b / 2, z);
      add(profile, b, h, 0.022, l - b / 2, p.y, z); add(profile, b, h, 0.022, r + b / 2, p.y, z);
    } else {
      for (const k of [0.1, h - 0.1]) add(chrome, 0.035, 0.035, 0.012, l + 0.04, bottom + k, p.z + T / 2 + 0.006);
      cyl(chrome, 0.012, 0.03, r - 0.05, p.y, p.z + T / 2 + 0.015).rotation.x = Math.PI / 2;
    }
  } else if (type === 'wall') {
    for (const sx of [-1, 1]) add(chrome, 0.07, 0.06, 0.07, p.x + sx * (w / 2 - 0.14), 0.03, p.z);
  }
  // запрошенный размер пунктиром, если предложение меньше
  if (ghost && (ghost[0] !== wmm || ghost[1] !== hmm)) {
    const gw = ghost[0] / 1000, gh = ghost[1] / 1000;
    const gp = pose(type, gw, gh, T);
    loop(shape, gw, gh, lift(gp, T), ghostMat);
  }
  // размерные линии
  if (p.plane === 'wall') {
    dims.w[0].set(l, top + 0.09, p.z); dims.w[1].set(r, top + 0.09, p.z);
    dims.h[0].set(l - 0.09, bottom, p.z); dims.h[1].set(l - 0.09, top, p.z);
  } else if (p.plane === 'flat') {
    dims.w[0].set(l, p.y + 0.11, p.z + h / 2); dims.w[1].set(r, p.y + 0.11, p.z + h / 2);
    dims.h[0].set(l - 0.08, p.y + 0.01, p.z - h / 2); dims.h[1].set(l - 0.08, p.y + 0.01, p.z + h / 2);
  } else {
    dims.w[0].set(p.x, top + 0.09, p.z - w / 2); dims.w[1].set(p.x, top + 0.09, p.z + w / 2);
    dims.h[0].set(p.x, bottom, p.z + w / 2 + 0.07); dims.h[1].set(p.x, top, p.z + w / 2 + 0.07);
  }
  const circle = shape === 'circle';
  $('dim-w').textContent = (circle ? 'Ø ' : '') + wmm; $('dim-h').textContent = hmm;
  $('dim-h').classList.toggle('off', circle);
  center.set(p.x, p.y, p.z);
  shown = { type, mat, shape, w: wmm, h: hmm, edge: state.edge };
  st.aimSun(root.localToWorld(center.clone()), 3.2);
  st.renderer.shadowMap.needsUpdate = true;
  st.invalidate();
}

const a = {}, b = {}, v = new THREE.Vector3();
const toScreen = (p, o) => st.project(v.copy(p).applyMatrix4(root.matrixWorld), o);
st.onFrame(() => {
  // размерные линии не заходят на стеклянные панели: их HTML лежит поверх стекла, нарисованного на холсте
  const panels = [...document.querySelectorAll('.panel, .bar')].filter((p) => !p.hidden).map((p) => p.getBoundingClientRect());
  const covered = (x, y) => panels.some((r) => x > r.left - 6 && x < r.right + 6 && y > r.top - 6 && y < r.bottom + 6);
  for (const k of ['w', 'h']) {
    toScreen(dims[k][0], a); toScreen(dims[k][1], b);
    const off = covered(a.x, a.y) || covered(b.x, b.y) || (k === 'h' && shown.shape === 'circle');
    const line = $('dim-' + k + '-line'), tag = $('dim-' + k);
    line.style.visibility = off ? 'hidden' : ''; tag.style.visibility = off ? 'hidden' : '';
    line.setAttribute('x1', a.x); line.setAttribute('y1', a.y); line.setAttribute('x2', b.x); line.setAttribute('y2', b.y);
    tag.hidden = false;
    const vertical = Math.abs(b.y - a.y) > Math.abs(b.x - a.x);
    tag.style.transform = `translate(${((a.x + b.x) / 2).toFixed(1)}px, ${((a.y + b.y) / 2).toFixed(1)}px) translate(${vertical ? '-115%' : '-50%'}, ${vertical ? '-50%' : '-120%'})`;
  }
});

// Камера смотрит на изделие: точка кадра — центр изделия. Смена — наплыв (только прозрачность).
function aim(fade = true) {
  const p = new THREE.Vector3().copy(center).applyMatrix4(root.matrixWorld);
  const f = frameCamera(S).toFrame(p);
  if (Math.abs(f.x - F.x) < 1e-3 && Math.abs(f.y - F.y) < 1e-3) return;
  F.x = clamp(f.x, 0.02, 0.98); F.y = clamp(f.y, 0.02, 0.98);
  if (fade) st.crossfade(0.2);
  st.relayout();
}

/* ------------------------------------------------------------------ цены и предложения */

const kind = () => KINDS[state.type];
const isCircle = () => state.shape === 'circle';
// Периметр в метрах: по нему считается кромка.
function perimeter(shape, wmm, hmm) {
  const w = wmm / 1000, h = hmm / 1000;
  if (shape === 'oval' || shape === 'circle') { const A = w / 2, B = h / 2; return Math.PI * (3 * (A + B) - Math.sqrt((3 * A + B) * (A + 3 * B))); }
  if (shape === 'round') { const r = clamp(Math.min(w, h) * 0.14, 0.02, 0.12); return 2 * (w + h) - 8 * r + 2 * Math.PI * r; }
  return 2 * (w + h);
}
// Цена кромки: число, 0 или null (цену назовёт менеджер — так в правиле базы).
function edgePrice(edge, mat, wmm, hmm, shape) {
  if (edge === 'none') return 0;
  if (edge === 'facet') return null;
  const per = EDGE_M[MATS[mat].thick];
  return per ? Math.round(perimeter(shape, wmm, hmm) * per) : null;
}
const fittings = (type = state.type) => PRODUCTS[type].fittings;
function fitSum(type, on) { return fittings(type).filter((f) => on.has(f.id)).reduce((s, f) => s + f.price * f.qty, 0); }

// Три предложения для размера w × h. Готовый кусок закрывает размер (калёное — только точно в размер:
// его не режут); «чуть меньше» — до 15 % по каждой стороне, итог по каждой стороне не больше нужного.
function offers(cfg = state) {
  const { mat, w, h } = cfg, m = MATS[mat], hard = !!m.temp;
  const exactPrice = Math.round(w * h / 1e6 * m.price);
  const taken = new Set(cart.map((i) => i.remnant).filter(Boolean));
  let ready = null, less = null;
  for (const r of FREE) {
    if (r.mat !== mat || taken.has(r.id)) continue;
    for (const d of [[r.L, r.W], [r.W, r.L]]) {
      const fits = hard ? Math.abs(d[0] - w) <= 2 && Math.abs(d[1] - h) <= 2 : d[0] >= w && d[1] >= h;
      if (fits) { if (r.price < exactPrice && (!ready || r.price < ready.r.price)) ready = { r, d }; continue; }
      if (hard && (d[0] > w + 2 || d[1] > h + 2)) continue;
      let fw = Math.min(d[0], w), fh = Math.min(d[1], h);
      if (cfg.shape === 'circle') fw = fh = Math.min(fw, fh);
      if (fw < w * 0.85 || fh < h * 0.85 || (fw >= w && fh >= h)) continue;
      if (r.price >= exactPrice) continue;
      const loss = (w - fw) / w + (h - fh) / h;
      if (!less || loss < less.loss - 1e-9 || (Math.abs(loss - less.loss) < 1e-9 && r.price < less.r.price)) less = { r, fw, fh, loss };
    }
  }
  if (less && ready && less.r.price >= ready.r.price) less = null;      // «чуть меньше» имеет смысл, только если дешевле готового
  const list = [{ key: 'exact', price: exactPrice, w, h, newPrice: exactPrice }];
  list.push(ready ? { key: 'ready', price: ready.r.price, w, h, r: ready.r, newPrice: exactPrice, piece: ready.d, cut: !hard && (ready.d[0] - w > 10 || ready.d[1] - h > 10) }
    : { key: 'ready', price: null, why: hard ? 'калёное не режут — такого размера нет' : 'нет на складе' });
  list.push(less ? { key: 'less', price: less.r.price, w: less.fw, h: less.fh, r: less.r, newPrice: exactPrice, cw: w - less.fw, ch: h - less.fh }
    : { key: 'less', price: null, why: 'подходящего куска нет' });
  return list;
}

// Сводка текущего изделия (или любого снимка cfg) с выбранным предложением.
function summary(cfg = state, list = offers(cfg)) {
  const o = list.find((x) => x.key === cfg.pick && x.price != null) || list[0];
  const edge = edgePrice(cfg.edge, cfg.mat, o.w, o.h, cfg.shape);
  const fit = fitSum(cfg.type, cfg.fit);
  const manager = [];
  if (edge === null) manager.push(cfg.edge === 'facet' ? 'фацет' : 'кромка');
  if (cfg.shape !== 'rect') manager.push('фигурная резка');
  const P = PRODUCTS[cfg.type];
  return {
    type: cfg.type, product: P.title, mat: cfg.mat, w: o.w, h: o.h, shape: cfg.shape, edge: cfg.edge, pick: o.key,
    offer: OFFER[o.key][0], price: o.price, remnant: o.r ? o.r.id : null, glass: o.price, edgeCost: edge, fitCost: fit,
    extras: fittings(cfg.type).filter((f) => cfg.fit.has(f.id)).map((f) => f.short + (f.qty > 1 ? ' ×' + f.qty : '')),
    total: o.price + (edge || 0) + fit, manager, save: o.newPrice > o.price ? o.newPrice - o.price : 0,
  };
}

/* ------------------------------------------------------------------ отрисовка */

const SHORT_MAT = (m) => SHORT[m] || MATS[m].name;
const cm = (mm) => Math.round(mm / 10);

// Маленький чертёж: пунктир — что нужно, заливка — что получите.
function diagram(o) {
  const s = document.createElementNS(SVG, 'svg'); s.setAttribute('viewBox', '0 0 44 44'); s.setAttribute('class', 'dg'); s.setAttribute('aria-hidden', 'true');
  const W = state.w, H = state.h, k = 36 / Math.max(W, H);
  const rw = W * k, rh = H * k, x = (44 - rw) / 2, y = (44 - rh) / 2;
  const fw = (o.w || W) * k, fh = (o.h || H) * k;
  const rect = (attrs) => { const r = document.createElementNS(SVG, isCircle() || state.shape === 'oval' ? 'ellipse' : 'rect'); for (const [n, val] of Object.entries(attrs)) r.setAttribute(n, val); return r; };
  const round = state.shape === 'round' ? 4 : 1.5;
  const ell = isCircle() || state.shape === 'oval';
  const box = (bx, by, bw, bh, cls) => rect(ell ? { cx: bx + bw / 2, cy: by + bh / 2, rx: bw / 2, ry: bh / 2, class: cls } : { x: bx, y: by, width: bw, height: bh, rx: round, class: cls });
  s.append(box(x, y + rh - fh, fw, fh, 'got'), box(x, y, rw, rh, 'want'));
  return s;
}

function renderOffers(list) {
  const flat = kind().flat;
  $('offers').replaceChildren(...list.map((o) => {
    const on = o.key === state.pick, none = o.price == null;
    const [title, ic] = OFFER[o.key];
    const head = el('span', { className: 'of-head' }, icon(ic), el('b', { textContent: title }));
    const price = el('span', { className: 'of-price' }, el('b', { textContent: none ? '—' : money(o.price) }));
    const save = !none && o.newPrice > o.price ? o.newPrice - o.price : 0;
    if (save) price.append(el('s', { textContent: money(o.newPrice) }));
    const tags = el('span', { className: 'bds' });
    if (none) tags.append(el('span', { className: 'bd muted', textContent: o.why }));
    else {
      const sz = isCircle() ? 'Ø ' + o.w : o.w + '×' + o.h;
      tags.append(el('span', { className: 'bd' }, icon('i-ruler'), el('span', { textContent: sz })));
      if (o.key === 'exact') tags.append(el('span', { className: 'bd' }, icon('i-scissors'), el('span', { textContent: 'режем из листа' })));
      if (o.key === 'ready') tags.append(el('span', { className: 'bd' }, icon(o.cut ? 'i-scissors' : 'i-check'), el('span', { textContent: o.cut ? 'подрежем' : 'без резки' })));
      if (o.key === 'less') {
        if (o.cw) tags.append(el('span', { className: 'bd' }, icon('i-move-horizontal'), el('span', { textContent: '−' + cm(o.cw) + ' см' })));
        if (o.ch && !isCircle()) tags.append(el('span', { className: 'bd' }, icon(flat ? 'i-move-diagonal' : 'i-move-vertical'), el('span', { textContent: '−' + cm(o.ch) + ' см' })));
      }
      if (o.r && o.r.defect) tags.append(el('span', { className: 'bd warn' }, icon('i-triangle-alert'), el('span', { textContent: 'скол на краю' })));
      if (save) tags.append(el('span', { className: 'bd sale' }, el('span', { textContent: '−' + money(save) })));
    }
    const btn = el('button', { type: 'button', className: 'offer v-offer' + (on ? ' on' : '') + (none ? ' none' : ''), disabled: none },
      el('span', { className: 'of-main' }, head, price), el('span', { className: 'of-row' }, tags, none ? null : diagram(o)));
    btn.setAttribute('role', 'radio'); btn.setAttribute('aria-checked', String(on));
    btn.setAttribute('aria-label', [title, none ? o.why : money(o.price), save ? 'выгода ' + money(save) + ' от цены нового' : '', none ? '' : 'размер ' + o.w + ' на ' + o.h + ' мм', o.r && o.r.defect ? 'со сколом на краю' : ''].filter(Boolean).join(', '));
    btn.addEventListener('click', () => { state.pick = o.key; touched(); render(); });
    return btn;
  }));
}

function renderLines(cur) {
  const box = $('lines');
  if (!cart.length && !state.sent) { box.replaceChildren(); box.hidden = true; return; }
  box.hidden = false;
  const items = state.sent ? sentItems : [...cart, cur];
  const head = el('div', { className: 'lines-h' }, icon(state.sent ? 'i-circle-check' : 'i-list-checks'),
    el('b', { textContent: state.sent ? 'Ушло менеджеру' : 'В заявке' }), el('span', { textContent: items.length + ' ' + plural(items.length, 'изделие', 'изделия', 'изделий') }));
  const rows = items.map((it, i) => {
    const now = !state.sent && i === items.length - 1;
    const row = el('div', { className: 'line' + (now ? ' now' : '') },
      icon('p-' + it.type, 'ic pic'),
      el('span', { className: 'ln-t' }, el('b', { textContent: it.product + ' ' + (it.shape === 'circle' ? 'Ø ' + it.w : it.w + '×' + it.h) }),
        el('small', { textContent: now ? 'сейчас настраиваете' : it.offer.toLowerCase() + ' · ' + SHORT_MAT(it.mat).toLowerCase() })),
      el('span', { className: 'ln-p', textContent: money(it.total) }));
    if (!state.sent && !now) {
      const x = el('button', { type: 'button', className: 'ln-x', title: 'Убрать из заявки' }, icon('i-x'));
      x.setAttribute('aria-label', 'Убрать ' + it.product.toLowerCase() + ' из заявки');
      x.addEventListener('click', () => { cart.splice(i, 1); render(false); });
      row.append(x);
    }
    return row;
  });
  box.replaceChildren(head, ...rows);
}
const plural = (n, one, few, many) => (n % 10 === 1 && n % 100 !== 11 ? one : n % 10 >= 2 && n % 10 <= 4 && (n % 100 < 10 || n % 100 >= 20) ? few : many);

let current = [], cur = null;
function render(animate = true) {
  current = offers();
  if (!current.find((o) => o.key === state.pick && o.price != null)) state.pick = 'exact';
  cur = summary(state, current);
  renderOffers(current);
  renderLines(cur);
  renderFinish(cur);
  // итог: все изделия заявки; «у менеджера» — что в базе без цены
  const all = state.sent ? sentItems : [...cart, cur];
  const sum = all.reduce((s, it) => s + it.total, 0);
  const mgr = [...new Set(all.flatMap((it) => it.manager))];
  $('total').textContent = money(sum);
  const save = all.reduce((s, it) => s + (it.save || 0), 0);
  $('total-cap').textContent = (all.length > 1 ? 'Итого за ' + all.length : 'Итого') + (save ? ' · выгода ' + money(save) : '');
  $('total-cap-s').textContent = save ? 'выгода ' + money(save) : all.length > 1 ? 'Итого за ' + all.length : 'Итого';      // на телефоне место только для одного
  $('total-note').hidden = !mgr.length;
  $('total-note').textContent = mgr.length ? '+ ' + mgr.join(', ') + ' — цену назовёт менеджер' : '';
  const send = $('send');
  send.classList.toggle('done', state.sent);
  send.dataset.tint = state.sent ? 'ink' : 'lime'; send.dataset.glass = state.sent ? 'solid' : 'accent';
  $('send-ic').setAttribute('href', state.sent ? '#i-circle-check' : '#i-send');
  $('send-full').textContent = state.sent ? 'Заявка у менеджера' : all.length > 1 ? 'Отправить ' + all.length + ' ' + plural(all.length, 'изделие', 'изделия', 'изделий') : 'Отправить менеджеру';
  $('send-short').textContent = state.sent ? 'У менеджера' : 'Отправить';
  send.setAttribute('aria-label', $('send-full').textContent);
  $('more').hidden = state.sent;
  $('again').hidden = !state.sent;
  $('steps').classList.toggle('live', state.sent);
  $('bag').hidden = !cart.length || state.sent; $('bag-n').textContent = String(cart.length + 1);
  const o = current.find((x) => x.key === state.pick);
  morph(o.w, o.h, animate, [state.w, state.h]);
}

// Плавно меняем размер изделия.
let morphing = null;
function morph(w, h, animate, ghost) {
  if (morphing) { const i = st.tweens.indexOf(morphing); if (i >= 0) st.tweens.splice(i, 1); morphing = null; }
  const from = { w: shown.w, h: shown.h }, same = shown.type === state.type && shown.mat === state.mat && shown.shape === state.shape;
  if (!animate || reduced || !same) { build(state.type, state.mat, state.shape, w, h, ghost); return; }
  if (from.w === w && from.h === h && shown.edge === state.edge) { build(state.type, state.mat, state.shape, w, h, ghost); return; }
  morphing = st.tween(0.32, (k) => build(state.type, state.mat, state.shape, Math.round(from.w + (w - from.w) * k), Math.round(from.h + (h - from.h) * k), ghost),
    () => { morphing = null; build(state.type, state.mat, state.shape, w, h, ghost); }, easeOut);
}

/* ------------------------------------------------------------------ управление */

// items: [ключ, подпись для чтения с экрана, ...содержимое кнопки]
function chips(box, cls, items, active, onPick) {
  box.replaceChildren(...items.map(([key, label, ...kids]) => {
    const on = key === active;
    const c = el('button', { type: 'button', className: cls + (on ? ' on' : ''), title: label }, ...kids);
    c.setAttribute('role', 'radio'); c.setAttribute('aria-checked', String(on)); c.setAttribute('aria-label', label);
    c.addEventListener('click', () => onPick(key));
    return c;
  }));
}

const range = (k) => {
  const p = PRODUCTS[state.type];
  if (isCircle()) return [Math.max(p.w[0], p.h[0]), Math.min(p.w[1], p.h[1])];
  return k === 'w' ? p.w : p.h;
};
function setRange(id, value) {
  const [min, max] = range(id);
  const r = $(id); r.min = min; r.max = max; r.value = value;
  r.style.setProperty('--fill', ((value - min) / (max - min)) * 100 + '%');
  $(id + '-num').min = min; $(id + '-num').max = max;
  if (document.activeElement !== $(id + '-num')) $(id + '-num').value = value;
  const [lo, hi] = $(id + '-range').children; lo.textContent = min; hi.textContent = max;
}

// Стартовый размер: если на складе есть готовый кусок этого стекла, показываем сразу его.
function seed() {
  const p = PRODUCTS[state.type], hard = MATS[state.mat].temp;
  const hit = FREE.filter((r) => r.mat === state.mat && !r.defect && !cart.some((i) => i.remnant === r.id))
    .flatMap((r) => [[r.L, r.W, r.price], [r.W, r.L, r.price]])
    .map(([L, W, price]) => (hard ? [L, W, price] : [L - 10, W - 10, price]))
    .filter(([w, h]) => w >= p.w[0] && w <= p.w[1] && h >= p.h[0] && h <= p.h[1] && (!isCircle() || w === h))
    .sort((x, y) => x[2] - y[2])[0];
  if (hit) { state.w = hit[0]; state.h = hit[1]; state.pick = 'ready'; }
}

function resetFit() { state.fit = new Set(fittings().filter((f) => f.on).map((f) => f.id)); }

async function setRoom(room) {
  if (room === state.room) return;
  state.room = room;
  renderRooms();
  await swapTo(roomUrl(room));
}
// Смены комнат идут по очереди: кадр, который попросили раньше, не перебьёт более поздний.
let swapChain = Promise.resolve(), wantUrl = null;
function swapTo(url) {
  wantUrl = url;
  swapChain = swapChain.then(async () => {
    if (url !== wantUrl) return;
    const next = await st.swapScene(url, 0.2).catch((e) => { console.warn('Комната не загрузилась:', url, e); return null; });
    if (!next) { hideItem(false); return; }
    S = next; placeRoot();
    const o = current.find((x) => x.key === state.pick) || current[0];
    build(state.type, state.mat, state.shape, o.w, o.h, [state.w, state.h]);
    hideItem(false);
    aim(false);
  });
  return swapChain;
}
// Пока грузится другая комната, новое изделие не показываем в старой (иначе стол мелькнёт в ванной).
function hideItem(on) { item.visible = !on; $('stage').classList.toggle('swapping', on); st.invalidate(); }

function renderRooms() {
  const rooms = kind().rooms;
  $('rooms').replaceChildren(...rooms.map((k) => {
    const on = k === state.room, [word, ic] = ROOMS[k];
    const b = el('button', { type: 'button', className: 'room' + (on ? ' on' : ''), title: word }, icon(ic), el('span', { textContent: word }));
    b.dataset.glass = on ? 'accent' : 'ghost'; if (on) b.dataset.tint = 'lime';
    b.setAttribute('role', 'radio'); b.setAttribute('aria-checked', String(on)); b.setAttribute('aria-label', word);
    b.addEventListener('click', () => setRoom(k));
    return b;
  }));
}

function controls() {
  const p = PRODUCTS[state.type], k = kind();
  chips($('products'), 'vchip kind', ORDER.map((t) => [t, PRODUCTS[t].title, icon('p-' + t), el('span', { textContent: KINDS[t].word, className: KINDS[t].word.length > 9 ? 'long' : '' })]), state.type, pickType);
  chips($('shapes'), 'shp', k.shapes.map((s) => [s, SHAPES[s], icon('s-' + s)]), state.shape, (s) => {
    state.shape = s; touched();
    if (s === 'circle') { const [lo, hi] = range('w'); state.w = state.h = clamp(Math.round(Math.max(state.w, state.h) / 10) * 10, lo, hi); }
    controls(); render(false); aim();
  });
  $('shape-col').hidden = k.shapes.length < 2;
  chips($('materials'), 'sw', p.mats.map((m) => {
    const [bg, ink] = SWATCH[m] || SWATCH['clear-4'];
    const dot = el('i', { textContent: MATS[m].thick }); dot.style.setProperty('--c', bg); if (ink) dot.style.color = ink;
    return [m, SHORT_MAT(m), dot];
  }), state.mat, (m) => { state.mat = m; touched(); state.pick = 'exact'; seed(); controls(); render(false); });
  $('mat-name').textContent = SHORT_MAT(state.mat);
  const flat = k.flat, side = false;
  $('w-name').textContent = isCircle() ? 'Диаметр' : flat ? 'Длина' : 'Ширина';
  $('h-name').textContent = flat ? 'Глубина' : 'Высота';
  $('w-ic').setAttribute('href', isCircle() ? '#i-circle' : side ? '#i-move-diagonal' : '#i-move-horizontal');
  $('h-ic').setAttribute('href', flat ? '#i-move-diagonal' : '#i-move-vertical');
  $('w').setAttribute('aria-label', $('w-name').textContent + ', мм'); $('h').setAttribute('aria-label', $('h-name').textContent + ', мм');
  $('f-h').hidden = isCircle();
  setRange('w', state.w); setRange('h', state.h);
  renderRooms();
}

function renderFinish(c) {
  const thick = MATS[state.mat].thick, per = EDGE_M[thick];
  const euro = per ? Math.round(perimeter(state.shape, c.w, c.h) * per) : null;
  const opts = [['none', 'Без обработки', 'i-square', '0 ₸'], ['euro', 'Евро-кромка', 'i-sparkles', euro == null ? 'у менеджера' : '+' + money(euro)], ['facet', 'Фацет', 'f-gem', 'у менеджера']];
  chips($('edges'), 'edg', opts.map(([k, word, ic, sub]) => [k, word + ', ' + sub, icon(ic), el('span', { className: 'e-w', textContent: word }), el('small', { textContent: sub })]), state.edge, (e) => {
    state.edge = e; touched(); render(false);
  });
  const fits = fittings();
  $('fit-h').hidden = $('fits').hidden = !fits.length;
  $('fits').replaceChildren(...fits.map((f) => {
    const on = state.fit.has(f.id);
    const b = el('button', { type: 'button', className: 'fit' + (on ? ' on' : ''), title: f.name },
      icon(fitIcon(f)), el('span', { textContent: f.short }), f.qty > 1 ? el('i', { textContent: '×' + f.qty }) : null, el('b', { textContent: money(f.price * f.qty) }));
    b.setAttribute('aria-pressed', String(on)); b.setAttribute('aria-label', f.name + (f.qty > 1 ? ', ' + f.qty + ' шт.' : '') + ', ' + money(f.price * f.qty));
    b.addEventListener('click', () => {
      if (on) state.fit.delete(f.id);
      else { if (f.group) for (const g of fits) if (g.group === f.group) state.fit.delete(g.id); state.fit.add(f.id); }
      touched(); render(false);
    });
    return b;
  }));
}

// Любая правка после отправки начинает новую заявку.
function touched() { if (state.sent) { state.sent = false; sentItems = null; } }

function pickType(t) {
  if (t === state.type) return;
  const n = PRODUCTS[t];
  touched();
  Object.assign(state, { type: t, mat: n.mats[0], w: n.w[2], h: n.h[2], pick: 'exact', shape: 'rect', edge: 'none' });
  resetFit(); seed(); controls(); render(false);
  const rooms = KINDS[t].rooms;
  if (!rooms.includes(state.room)) { hideItem(true); setRoom(rooms[0]); } else aim();
}

for (const id of ['w', 'h']) {
  const apply = (val, snapNear) => {
    const [lo, hi] = range(id);
    state[id] = clamp(Math.round(val / 10) * 10, lo, hi);
    if (isCircle()) state.w = state.h = state[id];
    touched();
    if (snapNear) snap();
    setRange('w', state.w); setRange('h', state.h);
  };
  $(id).addEventListener('input', (e) => { apply(+e.target.value); render(); });
  // Отпустили ползунок рядом с готовым куском: размер сам встаёт точно в него.
  $(id).addEventListener('change', () => { apply(state[id], true); render(); });
  $(id + '-num').addEventListener('change', (e) => { if (e.target.value !== '') apply(+e.target.value); render(); });
  $(id + '-num').addEventListener('keydown', (e) => { if (e.key === 'Enter') e.target.blur(); });
}
function snap() {
  const p = PRODUCTS[state.type];
  const near = FREE.filter((r) => r.mat === state.mat && !cart.some((i) => i.remnant === r.id))
    .map((r) => (Math.abs(r.L - state.w) <= 20 && Math.abs(r.W - state.h) <= 20 ? [r.L, r.W] : Math.abs(r.W - state.w) <= 20 && Math.abs(r.L - state.h) <= 20 ? [r.W, r.L] : null)).find(Boolean);
  if (!near || (isCircle() && near[0] !== near[1])) return;
  state.w = clamp(near[0], p.w[0], p.w[1]); state.h = clamp(near[1], p.h[0], p.h[1]); state.pick = 'ready';
}

// «Ещё»: текущее изделие уходит в список заявки, а настраивать можно следующее (те же настройки — поменяйте что нужно).
$('more').addEventListener('click', () => {
  cart.push({ ...cur, fit: [...state.fit] });
  if (state.pick !== 'exact') { state.pick = 'exact'; }
  render(false);
  $('lines').classList.remove('page-in'); void $('lines').offsetWidth; $('lines').classList.add('page-in');
});
$('bag').addEventListener('click', () => $('lines').scrollIntoView({ block: 'nearest', behavior: reduced ? 'auto' : 'smooth' }));

$('send').addEventListener('click', () => {
  if (state.sent) return;
  const items = [...cart, cur].map((it) => ({ product: it.product, mat: it.mat, w: it.w, h: it.h, offer: it.offer, price: it.price, remnant: it.remnant,
    shape: it.shape, edge: it.edge, extras: it.extras, line: money(it.total) }));
  const sum = [...cart, cur].reduce((s, it) => s + it.total, 0);
  const first = items[0];
  // поля как раньше (экран менеджера показывает по ним первое изделие и общий итог), остальное — в items
  const req = { at: Date.now(), product: first.product, mat: first.mat, w: first.w, h: first.h, offer: first.offer, price: first.price, total: $('total').textContent,
    remnant: first.remnant, shape: first.shape, edge: first.edge, extras: first.extras, count: items.length, sum, items };
  req.id = window.crypto && crypto.randomUUID ? crypto.randomUUID() : String(Date.now()) + Math.random().toString(36).slice(2);
  // через сервер заявка доходит и с чужого телефона (QR для жюри), через хранилище — в соседнюю вкладку того же браузера
  fetch('/api/request', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(req) }).catch(() => {});
  try { localStorage.setItem('naskvoz:request', JSON.stringify(req)); } catch { /* без хранилища заявка дойдёт через сервер */ }
  sentItems = [...cart, cur]; cart = [];
  state.sent = true; render(false);
});
$('again').addEventListener('click', () => { touched(); render(false); });

// Телефон ↔ компьютер: другой кадр комнаты (высокий или широкий).
addEventListener('resize', () => {
  const t = isTall();
  if (t !== tall) { tall = t; swapTo(roomUrl(state.room)); }
});

// Первый показ: зеркало того размера, для которого на складе есть готовый кусок.
resetFit();
const firstMirror = FREE.filter((r) => r.mat === 'mirror-4' && !r.defect && r.L >= 450 && r.W >= 380).sort((x, y) => x.price - y.price)[0];
if (firstMirror) { state.w = firstMirror.L - 10; state.h = firstMirror.W - 10; state.pick = 'ready'; } else seed();
controls();
render(false);
aim(false);
$('loader').classList.add('off');

// Остальные комнаты подгружаем заранее, чтобы переключение было мгновенным.
setTimeout(() => {
  for (const r of Object.keys(ROOMS)) fetch(roomUrl(r)).then((x) => x.json()).then((j) => { new Image().src = 'assets/' + j.image; new Image().src = 'assets/' + j.depth; }).catch(() => {});
}, 1500);
