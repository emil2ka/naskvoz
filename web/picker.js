// Подбор куска: все подходящие остатки лентой карточек и стол резки во весь экран.
// Стол — кадр Blender с глубиной (тот же приём, что у цеха), поверх него живые портал резки и стекло.
// Листаешь карточки — листы едут по линии (загрузка → стол → ломка). «Взять этот» — портал надрезает стекло,
// лист ломается по надрезам, обрезки отъезжают на воздушной подушке и уходят обратно на склад.
import * as THREE from 'three';
import { HDRLoader } from './vendor/three/addons/loaders/HDRLoader.js';
import { GLTFLoader } from './vendor/three/addons/loaders/GLTFLoader.js';
import { money, clamp, easeOut, easeInOut, reduced, loadBackdrop, frameCamera } from './stage.js';
import { getJSON } from './api.js';

const TRIM = 5, KERF = 3;                       // мм: отступ от края, ширина реза
// Обрезок — на склад, если из него выйдет хотя бы самая маленькая вещь витрины (полка 300×150), иначе в отход.
const KEEP = 150, KEEP_LONG = 300;
const SHEET = [3210, 2250];                      // новый лист
const $ = (id) => document.getElementById(id);
const ic = (name) => `<svg class="ic" aria-hidden="true"><use href="#i-${name}"/></svg>`;

/* ------------------------------------------------------------------ расчёт */

// План сквозного реза детали w×h в остатке L×W: деталь в углу, два реза, обрезки.
export function cutPlan(L, W, w, h, temp) {
  if (temp) return { pw: L, ph: W, rot: false, cuts: [], pieces: [{ x: 0, y: 0, w: L, h: W, kind: 'part' }], keep: [] };
  let best = null;
  for (const [pw, ph, rot] of [[w, h, false], [h, w, true]]) {
    if (pw > L - 2 * TRIM || ph > W - 2 * TRIM) continue;
    const x1 = TRIM + pw, y1 = TRIM + ph;
    const plans = [
      // сначала рез поперёк (по x), потом левую полосу по y
      { cuts: [{ axis: 'x', at: x1, from: 0, to: W }, { axis: 'y', at: y1, from: 0, to: x1 }],
        pieces: [{ x: x1 + KERF, y: 0, w: L - x1 - KERF, h: W }, { x: 0, y: y1 + KERF, w: x1, h: W - y1 - KERF }] },
      // сначала рез вдоль (по y), потом верхнюю полосу по x
      { cuts: [{ axis: 'y', at: y1, from: 0, to: L }, { axis: 'x', at: x1, from: 0, to: y1 }],
        pieces: [{ x: 0, y: y1 + KERF, w: L, h: W - y1 - KERF }, { x: x1 + KERF, y: 0, w: L - x1 - KERF, h: y1 }] },
    ];
    for (const p of plans) {
      const pieces = p.pieces.filter((q) => q.w > 0 && q.h > 0).map((q) => ({ ...q, kind: Math.min(q.w, q.h) >= KEEP && Math.max(q.w, q.h) >= KEEP_LONG ? 'keep' : 'waste' }));
      const keepArea = pieces.filter((q) => q.kind === 'keep').map((q) => q.w * q.h);
      const score = (keepArea.length ? Math.max(...keepArea) : 0) * 1e3 + keepArea.reduce((a, b) => a + b, 0);
      if (!best || score > best.score) best = { score, pw, ph, rot, cuts: p.cuts, pieces: [{ x: TRIM, y: TRIM, w: pw, h: ph, kind: 'part' }, ...pieces] };
    }
  }
  if (!best) return null;
  const size = (q) => ({ L: Math.max(q.w, q.h), W: Math.min(q.w, q.h) });
  best.keep = best.pieces.filter((q) => q.kind === 'keep').map(size);
  best.waste = best.pieces.filter((q) => q.kind === 'waste').map(size);
  return best;
}

// Подходящие остатки: сначала свободные (не обещанные заказам в раскрое), среди них — меньше отхода.
// Кусок, который выбрал помощник (req.id), — первым. Строка склада: [id, материал, L, W, дефект, стеллаж, ячейка, возраст].
export function candidates(rows, mats, req, reserved = new Map()) {
  const temp = mats[req.mat].temp, premium = req.mat === 'mirror-4';
  const out = [];
  for (const r of rows) {
    if (r[1] !== req.mat || (premium && r[4])) continue;
    if (temp && !((Math.abs(req.w - r[2]) <= 2 && Math.abs(req.h - r[3]) <= 2) || (Math.abs(req.w - r[3]) <= 2 && Math.abs(req.h - r[2]) <= 2))) continue;
    const plan = cutPlan(r[2], r[3], req.w, req.h, temp);
    if (plan) out.push({ row: r, plan, waste: 1 - (req.w * req.h) / (r[2] * r[3]), reserved: reserved.get(r[0]) || null });
  }
  const rank = (c) => (c.row[0] === req.id ? 0 : c.reserved ? 2 : 1);
  out.sort((a, b) => rank(a) - rank(b) || a.row[2] * a.row[3] - b.row[2] * b.row[3]);
  return out.slice(0, 12);
}

/* ------------------------------------------------------------------ стекло */

// Лицо листа пропускает свет (transmission) и красит его на толщине: att — что остаётся от света на пути dist (м).
// Серое и бронза 8 мм пропускают около трети света, прозрачное почти всё. Кромка светится зелёным, как у флоат-стекла.
const LOOK = {
  'clear-4': { att: 0xd6efe5, dist: 0.06, edge: 0x63c3a1, glow: 0x2a9d7a },
  'clear-6': { att: 0xd2ede2, dist: 0.05, edge: 0x5bbd9a, glow: 0x279674 },
  'clear-8': { att: 0xcdeadf, dist: 0.045, edge: 0x52b691, glow: 0x238f6c },
  'grey-8': { att: 0xb9c0c6, dist: 0.008, edge: 0x46515b, glow: 0x161b20 },
  'bronze-8': { att: 0xcaa987, dist: 0.008, edge: 0x8a5d2c, glow: 0x36200b },
  'mirror-4': { mirror: true, edge: 0x5aa68b, glow: 0x1f6e55 },
  'temp-4': { att: 0xd6e4f6, dist: 0.06, edge: 0x6ea9da, glow: 0x2e6fae },
  'temp-6': { att: 0xd0e0f4, dist: 0.05, edge: 0x66a2d6, glow: 0x2b68a6 },
};
const LIME = 0xc8f25a;
const glassCache = new Map();
function glassMats(mat, thick) {
  const key = mat + thick;
  if (glassCache.has(key)) return glassCache.get(key);
  const L = LOOK[mat] || LOOK['clear-4'];
  const face = L.mirror
    ? new THREE.MeshStandardMaterial({ color: 0xe9eff2, metalness: 1, roughness: 0.025, envMapIntensity: 1.2 })
    : new THREE.MeshPhysicalMaterial({ color: 0xffffff, metalness: 0, roughness: 0.015, transmission: 1, ior: 1.52, thickness: thick,
      attenuationColor: new THREE.Color(L.att), attenuationDistance: L.dist, specularIntensity: 1, clearcoat: 1, clearcoatRoughness: 0.02, envMapIntensity: 2.0 });
  const edge = new THREE.MeshPhysicalMaterial({ color: L.edge, roughness: 0.1, clearcoat: 1, clearcoatRoughness: 0.05, emissive: L.glow, emissiveIntensity: 0.55, envMapIntensity: 1.1 });
  const m = [face, edge];
  glassCache.set(key, m);
  return m;
}
const edgeLime = new THREE.MeshPhysicalMaterial({ color: LIME, roughness: 0.2, emissive: LIME, emissiveIntensity: 0.6 });

// Плита стекла w×h×t со снятой фаской: группа 0 — лицо и тыл, группа 1 — кромка с фаской.
function slab(w, h, t) {
  const b = Math.min(0.0009, t * 0.14), hw = w / 2 - b, hh = h / 2 - b;
  const s = new THREE.Shape();
  s.moveTo(-hw, -hh); s.lineTo(hw, -hh); s.lineTo(hw, hh); s.lineTo(-hw, hh); s.closePath();
  const g = new THREE.ExtrudeGeometry(s, { depth: Math.max(t - 2 * b, 0.0005), bevelEnabled: true, bevelThickness: b, bevelSize: b, bevelSegments: 2, curveSegments: 1, steps: 1 });
  g.rotateX(-Math.PI / 2); g.translate(0, b, 0);
  return g;
}

// мягкие пятна для блика колеса и свечения надреза
function softTexture(w, h, stops) {
  const c = document.createElement('canvas'); c.width = w; c.height = h;
  const x = c.getContext('2d');
  const g = h === w ? x.createRadialGradient(w / 2, h / 2, 0, w / 2, h / 2, w / 2) : x.createLinearGradient(0, 0, 0, h);
  stops.forEach(([at, col]) => g.addColorStop(at, col));
  x.fillStyle = g; x.fillRect(0, 0, w, h);
  const t = new THREE.CanvasTexture(c); t.colorSpace = THREE.SRGBColorSpace;
  return t;
}

/* ------------------------------------------------------------------ звук (синтез, без файлов) */

let ac = null, noiseBuf = null;
function audio() {
  if (!ac) { try { ac = new (window.AudioContext || window.webkitAudioContext)(); } catch { return null; } }
  if (ac.state === 'suspended') ac.resume();
  if (!noiseBuf) {
    noiseBuf = ac.createBuffer(1, ac.sampleRate, ac.sampleRate);
    const d = noiseBuf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = Math.random() * 2 - 1;
  }
  return ac;
}
function noise(a, type, freq, q) {
  const s = a.createBufferSource(); s.buffer = noiseBuf; s.loop = true;
  const f = a.createBiquadFilter(); f.type = type; f.frequency.value = freq; if (q) f.Q.value = q;
  s.connect(f);
  return { s, f };
}
const sfx = {
  // колесо по стеклу: сухое шипение
  score(dur) {
    const a = audio(); if (!a) return;
    const t = a.currentTime, { s, f } = noise(a, 'bandpass', 5200, 1.3), g = a.createGain();
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.05, t + 0.05); g.gain.setValueAtTime(0.05, t + Math.max(0.06, dur - 0.08)); g.gain.linearRampToValueAtTime(0, t + dur);
    f.connect(g).connect(a.destination); s.start(t); s.stop(t + dur + 0.05);
  },
  // привод портала
  servo(dur) {
    const a = audio(); if (!a) return;
    const t = a.currentTime, o = a.createOscillator(), lp = a.createBiquadFilter(), g = a.createGain();
    o.type = 'sawtooth'; o.frequency.setValueAtTime(140, t); o.frequency.linearRampToValueAtTime(230, t + dur * 0.5); o.frequency.linearRampToValueAtTime(150, t + dur);
    lp.type = 'lowpass'; lp.frequency.value = 900;
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.014, t + 0.08); g.gain.linearRampToValueAtTime(0, t + dur);
    o.connect(lp).connect(g).connect(a.destination); o.start(t); o.stop(t + dur + 0.05);
  },
  // лист ломается по надрезу: щелчок и звон
  snap() {
    const a = audio(); if (!a) return;
    const t = a.currentTime, { s, f } = noise(a, 'highpass', 1800), g = a.createGain();
    g.gain.setValueAtTime(0.45, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.09);
    f.connect(g).connect(a.destination); s.start(t); s.stop(t + 0.12);
    for (const [hz, v] of [[2900, 0.05], [4650, 0.025]]) {
      const o = a.createOscillator(), og = a.createGain();
      o.frequency.value = hz; og.gain.setValueAtTime(v, t); og.gain.exponentialRampToValueAtTime(0.0005, t + 0.3);
      o.connect(og).connect(a.destination); o.start(t); o.stop(t + 0.32);
    }
  },
  // обрезок отъезжает на воздушной подушке
  air(dur) {
    const a = audio(); if (!a) return;
    const t = a.currentTime, { s, f } = noise(a, 'lowpass', 650), g = a.createGain();
    g.gain.setValueAtTime(0, t); g.gain.linearRampToValueAtTime(0.035, t + 0.08); g.gain.linearRampToValueAtTime(0, t + dur);
    f.connect(g).connect(a.destination); s.start(t); s.stop(t + dur + 0.05);
  },
};

/* ------------------------------------------------------------------ стол резки */

async function loadTable(st, variant) {
  const S = await fetch('assets/table_' + variant + '.json').then((r) => r.json());
  const { camera, toFrame } = frameCamera(S, 0.3, 150);
  const [backdrop, hdr, gltf] = await Promise.all([
    loadBackdrop(S, camera),
    new HDRLoader().loadAsync('assets/' + S.env),
    new GLTFLoader().loadAsync('assets/gantry.glb'),
  ]);
  const { renderer } = st;
  const scene = new THREE.Scene();
  scene.add(backdrop.mesh);
  hdr.mapping = THREE.EquirectangularReflectionMapping;
  const pm = new THREE.PMREMGenerator(renderer);
  scene.environment = pm.fromEquirectangular(hdr).texture; hdr.dispose(); pm.dispose();
  scene.environmentIntensity = 1.0;

  const center = new THREE.Vector3().fromArray(S.table.center);         // середина стола резки на уровне войлока
  const half = S.table.w / 2 + S.table.gap + S.table.side;               // от середины до конца линии
  const sunDir = new THREE.Vector3().fromArray(S.sunDir).normalize();
  const sun = new THREE.DirectionalLight(0xffe6c8, 2.1);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 1024);
  sun.shadow.bias = -0.0003; sun.shadow.normalBias = 0.01;
  sun.target.position.copy(center); sun.position.copy(center).addScaledVector(sunDir, -12);
  Object.assign(sun.shadow.camera, { left: -half - 0.5, right: half + 0.5, top: 3, bottom: -3, near: 1, far: 30 });
  sun.shadow.camera.updateProjectionMatrix();
  scene.add(sun, sun.target, new THREE.HemisphereLight(0xf2f6f8, 0x5d646a, 0.35));
  const catcher = new THREE.Mesh(new THREE.PlaneGeometry(half * 2, S.table.d), new THREE.ShadowMaterial({ opacity: 0.38, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -6 }));
  catcher.rotation.x = -Math.PI / 2; catcher.position.copy(center); catcher.position.y += 0.0005; catcher.receiveShadow = true;
  scene.add(catcher);

  const gantry = gltf.scene;
  gantry.position.copy(center);
  gantry.traverse((o) => { if (o.isMesh) { o.castShadow = true; o.receiveShadow = true; } });
  scene.add(gantry);
  const head = gantry.getObjectByName('HEAD'), tool = gantry.getObjectByName('TOOL'), wheel = gantry.getObjectByName('WHEEL');
  gantry.updateMatrixWorld(true);
  const toolX = tool.getWorldPosition(new THREE.Vector3()).x - gantry.position.x;   // колесо стоит перед балкой

  const row = new THREE.Group(); row.position.copy(center); scene.add(row);
  return { S, variant, scene, camera, backdrop, focus: toFrame(center), center, half, gantry, head, tool, wheel, toolX, row, park: S.table.park };
}

/* ------------------------------------------------------------------ подбор */

export function createPicker({ st, app, mats, short, onTake }) {
  const root = $('pick'), cards = $('cards'), take = $('take');
  let T = null, loading = null, items = [], req = null, current = 0, open = false, busy = false, sheets = [], positions = [], zoom = 1;
  const mine = [];                                  // свои анимации, чтобы закрытие их снимало
  const tw = (dur, step, done, ease = easeInOut) => { const t = st.tween(dur, step, () => { const i = mine.indexOf(t); if (i >= 0) mine.splice(i, 1); if (done) done(); }, ease); mine.push(t); return t; };
  const stopAll = () => { for (const t of mine) { const i = st.tweens.indexOf(t); if (i >= 0) st.tweens.splice(i, 1); } mine.length = 0; };
  const shadows = () => { st.renderer.shadowMap.needsUpdate = true; };

  const variantFor = () => (st.size.w >= st.size.h ? 'wide' : 'tall');
  function ensure() {
    const want = variantFor();
    if (T && T.variant === want) return Promise.resolve(T);
    if (loading && loading.variant === want) return loading.p;
    const p = loadTable(st, want).then((t) => {
      if (T && T !== t) { T.backdrop.dispose(); }
      T = t; T.view = { scene: T.scene, camera: T.camera, layout }; addFx(T);
      loading = null;
      return T;
    });
    loading = { variant: want, p };
    return p;
  }

  // где на экране середина стола: между шапкой подбора и лентой карточек
  function layout(W, H) {
    if (!T) return;
    const head = root.querySelector('.pick-head').getBoundingClientRect(), foot = root.querySelector('.pick-foot').getBoundingClientRect();
    const top = head.bottom > 0 ? head.bottom + 8 : H * 0.15, bottom = foot.top > 0 ? foot.top - 8 : H * 0.75;
    const ay = clamp((top + bottom) / 2 / H, 0.25, 0.7);
    T.backdrop.frame(W, H, T.focus, { ax: 0.5, ay, zoom: zoom * (T.variant === 'tall' ? 1.06 : 1) });
  }

  /* ---------- надрез, блик колеса, стеклянная пыль ---------- */
  let fx = null;
  function addFx(t) {
    const glintTex = softTexture(64, 64, [[0, 'rgba(255,255,255,1)'], [0.18, 'rgba(255,255,250,0.85)'], [0.45, 'rgba(255,250,235,0.18)'], [1, 'rgba(255,255,255,0)']]);
    const glowTex = softTexture(4, 32, [[0, 'rgba(255,255,255,0)'], [0.5, 'rgba(255,255,255,1)'], [1, 'rgba(255,255,255,0)']]);
    const glint = new THREE.Sprite(new THREE.SpriteMaterial({ map: glintTex, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false, opacity: 0 }));
    glint.scale.setScalar(0.07); t.scene.add(glint);
    const N = 90, pos = new Float32Array(N * 3), vel = new Float32Array(N * 3), life = new Float32Array(N);
    const dustGeo = new THREE.BufferGeometry(); dustGeo.setAttribute('position', new THREE.BufferAttribute(pos, 3));
    const dust = new THREE.Points(dustGeo, new THREE.PointsMaterial({ color: 0xffffff, size: 0.0045, transparent: true, opacity: 0.85, depthWrite: false, toneMapped: false }));
    dust.frustumCulled = false; t.scene.add(dust);
    fx = { glint, glowTex, dust, pos, vel, life, next: 0, N };
  }
  function puff(at, dir) {
    const { pos, vel, life, N } = fx;
    for (let n = 0; n < 3; n++) {
      const i = fx.next++ % N;
      pos[i * 3] = at.x; pos[i * 3 + 1] = at.y + 0.002; pos[i * 3 + 2] = at.z;
      vel[i * 3] = (Math.random() - 0.5) * 0.12 - dir.x * 0.05; vel[i * 3 + 1] = 0.05 + Math.random() * 0.12; vel[i * 3 + 2] = (Math.random() - 0.5) * 0.12 - dir.z * 0.05;
      life[i] = 0.5 + Math.random() * 0.5;
    }
  }
  function stepDust(dt) {
    const { pos, vel, life, N, dust } = fx;
    let alive = false;
    for (let i = 0; i < N; i++) {
      if (life[i] <= 0) { pos[i * 3 + 1] = -99; continue; }
      life[i] -= dt; alive = true;
      vel[i * 3 + 1] -= 0.45 * dt;
      pos[i * 3] += vel[i * 3] * dt; pos[i * 3 + 1] = Math.max(T.center.y + 0.006, pos[i * 3 + 1] + vel[i * 3 + 1] * dt); pos[i * 3 + 2] += vel[i * 3 + 2] * dt;
    }
    dust.geometry.attributes.position.needsUpdate = true;
    return alive;
  }

  /* ---------- листы на линии ---------- */
  function buildSheet(it) {
    const g = new THREE.Group();
    const mat = req.mat, L = it.row[2] / 1000, W = it.row[3] / 1000, Tk = mats[mat].thick / 1000;
    const skin = glassMats(mat, Tk);
    const piece = (q, kind) => {
      const m = new THREE.Mesh(slab(q.w / 1000, q.h / 1000, Tk), skin);
      m.position.set(-L / 2 + (q.x + q.w / 2) / 1000, 0, -W / 2 + (q.y + q.h / 2) / 1000);
      m.receiveShadow = true;
      m.userData = { kind, q };
      return m;
    };
    const whole = piece({ x: 0, y: 0, w: it.row[2], h: it.row[3] }, 'whole'); g.add(whole);
    g.userData = { L, W, Tk, whole, parts: [], scores: [] };
    if (!it.newSheet && it.plan.cuts.length) {
      g.userData.parts = it.plan.pieces.map((q) => { const m = piece(q, q.kind); m.visible = false; g.add(m); return m; });
    }
    // деталь: контур маркером по стеклу
    const p = it.newSheet ? { x: TRIM, y: TRIM, w: req.w, h: req.h } : it.plan.pieces[0];
    const x0 = -L / 2 + p.x / 1000, z0 = -W / 2 + p.y / 1000, x1 = x0 + p.w / 1000, z1 = z0 + p.h / 1000, y = Tk + 0.0006;
    const mark = new THREE.Group();
    const fill = new THREE.Mesh(new THREE.PlaneGeometry(p.w / 1000, p.h / 1000), new THREE.MeshBasicMaterial({ color: LIME, transparent: true, opacity: 0.16, depthWrite: false, toneMapped: false }));
    fill.rotation.x = -Math.PI / 2; fill.position.set((x0 + x1) / 2, y, (z0 + z1) / 2); mark.add(fill);
    const line = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(x0, y, z0), new THREE.Vector3(x1, y, z0), new THREE.Vector3(x1, y, z1), new THREE.Vector3(x0, y, z1)]), new THREE.LineBasicMaterial({ color: LIME, toneMapped: false }));
    mark.add(line);
    g.add(mark); g.userData.mark = mark;
    const rim = new THREE.LineLoop(new THREE.BufferGeometry().setFromPoints([new THREE.Vector3(-L / 2, y, -W / 2), new THREE.Vector3(L / 2, y, -W / 2), new THREE.Vector3(L / 2, y, W / 2), new THREE.Vector3(-L / 2, y, W / 2)]), new THREE.LineBasicMaterial({ color: 0xffffff, transparent: true, opacity: 0.4, toneMapped: false }));
    g.add(rim); g.userData.rim = rim;
    // пунктир будущих надрезов
    if (!it.newSheet) {
      const dash = new THREE.LineDashedMaterial({ color: 0xffffff, dashSize: 0.03, gapSize: 0.02, transparent: true, opacity: 0.75, toneMapped: false });
      g.userData.dashes = it.plan.cuts.map((c) => {
        const pts = c.axis === 'x'
          ? [new THREE.Vector3(-L / 2 + (c.at + 1.5) / 1000, y, -W / 2 + c.from / 1000), new THREE.Vector3(-L / 2 + (c.at + 1.5) / 1000, y, -W / 2 + c.to / 1000)]
          : [new THREE.Vector3(-L / 2 + c.from / 1000, y, -W / 2 + (c.at + 1.5) / 1000), new THREE.Vector3(-L / 2 + c.to / 1000, y, -W / 2 + (c.at + 1.5) / 1000)];
        const ln = new THREE.Line(new THREE.BufferGeometry().setFromPoints(pts), dash); ln.computeLineDistances(); g.add(ln);
        return ln;
      });
    }
    return g;
  }

  function disposeSheet(s) {
    s.traverse((o) => { if (o.geometry) o.geometry.dispose(); if (o.material && !Array.isArray(o.material) && !glassCacheHas(o.material)) o.material.dispose(); });
  }
  const glassCacheHas = (m) => { for (const v of glassCache.values()) if (v.includes(m)) return true; return m === edgeLime; };

  function layoutRow() {
    sheets.forEach((s) => { T.row.remove(s); disposeSheet(s); });
    sheets = items.map(buildSheet);
    positions = [];
    let x = 0;
    sheets.forEach((s, i) => {
      if (i) x += (sheets[i - 1].userData.L + s.userData.L) / 2 + 0.45;
      positions.push(x); s.position.x = x; T.row.add(s);
    });
  }

  // положение ленты карточек -> листы едут по линии (непрерывно, пока листаешь)
  function cardStep() { const c = cards.children; return c.length > 1 ? c[1].offsetLeft - c[0].offsetLeft : 0; }
  function syncFromCards() {
    if (!T || !sheets.length || cards.hidden || !open) return;
    const step = cardStep();
    const f = step > 0 ? clamp(cards.scrollLeft / step, 0, sheets.length - 1) : current;
    const i0 = Math.floor(f), i1 = Math.min(i0 + 1, sheets.length - 1), k = f - i0;
    const shift = positions[i0] + (positions[i1] - positions[i0]) * k;
    T.row.position.x = T.center.x - shift;
    sheets.forEach((s, i) => { s.visible = Math.abs(positions[i] - shift) + s.userData.L / 2 < T.half + 0.35; });
    const L = sheets[i0].userData.L * (1 - k) + sheets[i1].userData.L * k, W = sheets[i0].userData.W * (1 - k) + sheets[i1].userData.W * k;
    zoom = clamp(2.7 / Math.max(L, W * 1.3), 1, T.variant === 'tall' ? 1.1 : 1.32);
    layout(st.size.w, st.size.h);
    const sel = Math.round(f);
    if (sel !== current) { current = sel; paintCards(); }
    st.invalidate();
  }

  function cardHTML(it, i) {
    if (it.newSheet) {
      return `<button type="button" class="card-pick${i === current ? ' on' : ''}" data-i="${i}">
        <span class="cp-top"><b>Новый лист</b>${ic('package')}</span>
        <span class="cp-row">${ic('ruler')}${SHEET[0]}×${SHEET[1]}</span>
        <span class="cp-row muted">${ic('scissors')}из целого листа</span></button>`;
    }
    const r = it.row;
    return `<button type="button" class="card-pick${i === current ? ' on' : ''}" data-i="${i}">
      <span class="cp-top"><b>${r[0]}</b>${i === 0 && !it.reserved ? '<span class="cp-best">лучший</span>' : ''}${r[4] ? `<span class="cp-warn" title="скол">${ic('triangle-alert')}</span>` : ''}${it.reserved ? `<span class="cp-warn" title="обещан заказу ${it.reserved.join(', ')}">${ic('lock')}</span>` : ''}</span>
      <span class="cp-row">${ic('ruler')}${r[2]}×${r[3]}</span>
      <span class="cp-row">${ic('map-pin')}${r[5]}·${r[6]}<span class="sep"></span>${ic('recycle')}${Math.round(it.waste * 100)}%</span></button>`;
  }
  function paintCards() {
    sheets.forEach((s, i) => {
      const on = i === current;
      s.userData.mark.visible = on;
      s.userData.rim.visible = !on;
      (s.userData.dashes || []).forEach((d) => { d.visible = on; });
    });
    st.invalidate();
    cards.querySelectorAll('.card-pick').forEach((b, i) => { b.classList.toggle('on', i === current); b.setAttribute('aria-pressed', String(i === current)); });
    take.disabled = busy;
    const it = items[current];
    take.innerHTML = ic(it && it.newSheet ? 'scissors' : 'hand-grab') + '<span>' + (it && it.newSheet ? 'Резать новый лист' : 'Взять ' + (it ? it.row[0] : '')) + '</span>';
  }

  function scrollToCard(i, smooth = true) {
    const c = cards.children[i]; if (!c) return;
    cards.scrollTo({ left: c.offsetLeft - cards.children[0].offsetLeft, behavior: smooth && !reduced ? 'smooth' : 'auto' });
  }

  function park() {
    T.gantry.position.x = T.center.x + T.park; T.head.position.z = 0;
    T.tool.position.y = 0.02; T.tool.rotation.y = 0;
    fx.glint.material.opacity = 0;
  }

  // куски, обещанные заказам в последнем раскрое: id -> номера заказов
  let reservedAt = 0, reserved = new Map();
  async function loadReserved() {
    if (Date.now() - reservedAt < 15000) return reserved;
    const cut = await getJSON('cutting').catch(() => null);
    if (cut && cut.remnants) {
      reserved = new Map(cut.remnants.filter((r) => r.parts && r.parts.length).map((r) => [r.id, [...new Set(r.parts.map((p) => p.order))]]));
      reservedAt = Date.now();
    }
    return reserved;
  }

  async function openFor(request) {
    req = request;
    const list = candidates(app.stock(), mats, req, await loadReserved());
    items = [...list, { newSheet: true, row: ['NEW', req.mat, SHEET[0], SHEET[1]], waste: 1 - (req.w * req.h) / (SHEET[0] * SHEET[1]) }];
    current = 0; busy = false; stopAll();
    $('pick-req').textContent = short[req.mat] + ' · ' + req.w + '×' + req.h;
    $('pick-count').textContent = list.length ? String(list.length) : '0';
    $('pick-count').title = list.length ? list.length + ' ' + plural(list.length, 'кусок подходит', 'куска подходят', 'кусков подходят') : 'подходящих кусков нет';
    cards.innerHTML = items.map(cardHTML).join('');
    $('pick-result').hidden = true; cards.hidden = false; take.hidden = false;
    paintCards();
    app.setRequestVisible(false);
    root.hidden = false; open = true;
    st.fadeIn(root);
    take.disabled = true;
    await ensure();
    if (!open || req !== request) return;
    park(); layoutRow();
    cards.scrollLeft = 0; syncFromCards(); paintCards();
    take.disabled = false;
    shadows();
    st.setView(T.view);
  }

  function close() {
    if (!open) return;
    open = false; busy = false; stopAll();
    root.hidden = true;
    st.setView(null);
    app.pickClosed();
  }

  /* ---------- резка ---------- */
  // Мировые координаты точки листа (мм от его угла).
  function onSheet(s, xmm, ymm) {
    return new THREE.Vector3(T.row.position.x + s.position.x - s.userData.L / 2 + xmm / 1000, T.center.y, T.center.z - s.userData.W / 2 + ymm / 1000);
  }
  function scoreLine(s, a, b) {
    const len = a.distanceTo(b), dir = b.clone().sub(a).normalize();
    const g = new THREE.Group();
    const core = new THREE.Mesh(new THREE.BoxGeometry(1, 0.0003, 0.0012), new THREE.MeshBasicMaterial({ color: 0xffffff, toneMapped: false, transparent: true, opacity: 0.95 }));
    const glow = new THREE.Mesh(new THREE.PlaneGeometry(1, 0.014), new THREE.MeshBasicMaterial({ map: fx.glowTex, color: 0xf4fff0, transparent: true, opacity: 0.4, blending: THREE.AdditiveBlending, depthWrite: false, toneMapped: false }));
    glow.rotation.x = -Math.PI / 2;
    core.position.x = glow.position.x = 0.5;
    g.add(core, glow);
    s.updateWorldMatrix(true, false);
    const local = s.worldToLocal(a.clone()); local.y = s.userData.Tk + 0.0004;
    g.position.copy(local);
    g.rotation.y = Math.atan2(-dir.z, dir.x);
    g.scale.x = 0.0001;
    s.add(g); s.userData.scores.push(g);
    return { g, len, dir };
  }

  function cut() {
    const it = items[current]; if (!it || busy || !T) return;
    busy = true; take.disabled = true;
    audio();
    const s = sheets[current], { L, W, Tk } = s.userData;
    const done = () => { busy = false; showResult(it); };
    if (reduced || it.newSheet || it.plan.cuts.length === 0) {           // калёное точно в размер или новый лист — без резки
      tw(0.5, (k) => { s.position.y = 0.03 * Math.sin(k * Math.PI); }, done, easeOut);
      return;
    }
    (s.userData.dashes || []).forEach((d) => { d.visible = false; });
    s.userData.rim.visible = false;
    const G = T.gantry, H = T.head, TL = T.tool, cz = T.center.z;
    const steps = it.plan.cuts.map((c) => (c.axis === 'x'
      ? { axis: 'x', a: onSheet(s, c.at + 1.5, c.from), b: onSheet(s, c.at + 1.5, c.to) }
      : { axis: 'y', a: onSheet(s, c.from, c.at + 1.5), b: onSheet(s, c.to, c.at + 1.5) }));
    let last = 0;
    const moveTo = (p, axis, next) => {
      const gx0 = G.position.x, hz0 = H.position.z, gx1 = p.x - T.toolX, hz1 = p.z - cz;
      const dist = Math.hypot(gx1 - gx0, hz1 - hz0), dur = clamp(0.35 + dist * 0.28, 0.4, 1.0);
      const r0 = TL.rotation.y, r1 = axis === 'x' ? 0 : Math.PI / 2;
      sfx.servo(dur);
      tw(dur, (k) => { G.position.x = gx0 + (gx1 - gx0) * k; H.position.z = hz0 + (hz1 - hz0) * k; TL.rotation.y = r0 + (r1 - r0) * k; shadows(); },
        () => tw(0.12, (k) => { TL.position.y = 0.02 + (Tk - 0.02) * k; }, next, easeOut));
    };
    const score = (st0, next) => {
      const { g, len, dir } = scoreLine(s, st0.a, st0.b);
      const dur = clamp(0.45 + len * 0.38, 0.55, 1.4);
      sfx.score(dur);
      fx.glint.material.opacity = 0.95;
      const gx0 = G.position.x, hz0 = H.position.z;
      last = performance.now();
      tw(dur, (k) => {
        const p = st0.a.clone().lerp(st0.b, k);
        G.position.x = p.x - T.toolX; H.position.z = p.z - cz;
        T.wheel.rotation.x -= 0.6;
        g.scale.x = Math.max(0.0001, len * k);
        fx.glint.position.set(p.x, T.center.y + Tk + 0.004, p.z);
        fx.glint.material.opacity = 0.75 + 0.25 * Math.sin(k * 60);
        const now = performance.now(), dt = Math.min((now - last) / 1000, 0.05); last = now;
        puff(p.clone().setY(T.center.y + Tk), dir); stepDust(dt);
        shadows();
      }, () => {
        fx.glint.material.opacity = 0;
        tw(0.1, (k) => { TL.position.y = Tk + (0.02 - Tk) * k; }, next, easeOut);
      }, (k) => k);
      void gx0; void hz0;
    };
    // лом по надрезу: обрезок приподнимается на 2°, щёлкает и отъезжает на воздушной подушке
    const breakOff = (piece, axis, lineWorld, then) => {
      if (!piece) return then();
      const q = piece.userData.q;
      const pivot = new THREE.Group();
      const lineLocal = s.worldToLocal(lineWorld.clone());
      const centerX = -L / 2 + (q.x + q.w / 2) / 1000, centerZ = -W / 2 + (q.y + q.h / 2) / 1000;
      const dir = axis === 'x' ? Math.sign(centerX - lineLocal.x) : Math.sign(centerZ - lineLocal.z);
      pivot.position.set(axis === 'x' ? lineLocal.x : centerX, 0, axis === 'x' ? centerZ : lineLocal.z);
      s.add(pivot); pivot.attach(piece);
      const a = THREE.MathUtils.degToRad(2.2);
      tw(0.16, (k) => { if (axis === 'x') pivot.rotation.z = dir * a * k; else pivot.rotation.x = -dir * a * k; }, () => {
        sfx.snap();
        tw(0.07, (k) => { if (axis === 'x') pivot.rotation.z = dir * a * (1 - k); else pivot.rotation.x = -dir * a * (1 - k); }, () => {
          sfx.air(0.5);
          const p0 = pivot.position.clone(), d = 0.07 + Math.random() * 0.03;
          tw(0.5, (k) => { if (axis === 'x') pivot.position.x = p0.x + dir * d * k; else pivot.position.z = p0.z + dir * d * k; }, then, easeOut);
        }, easeOut);
      }, easeOut);
    };
    // dust дожигает частицы после надреза
    const settleDust = () => { last = performance.now(); tw(0.9, () => { const now = performance.now(); stepDust(Math.min((now - last) / 1000, 0.05)); last = now; }, null, (k) => k); };

    moveTo(steps[0].a, steps[0].axis, () => score(steps[0], () => {
      settleDust();
      moveTo(steps[1].a, steps[1].axis, () => score(steps[1], () => {
        settleDust();
        // портал уезжает на стоянку, лист ломается
        const gx0 = G.position.x, hz0 = H.position.z;
        sfx.servo(0.9);
        tw(0.9, (k) => { G.position.x = gx0 + (T.center.x + T.park - gx0) * k; H.position.z = hz0 * (1 - k); shadows(); });
        s.userData.whole.visible = false;
        s.userData.parts.forEach((m) => { m.visible = true; });
        const [part, offA, offB] = s.userData.parts;
        part.attach(s.userData.mark);                    // разметка детали остаётся на ней
        breakOff(offA, steps[0].axis, steps[0].a, () => breakOff(offB, steps[1].axis, steps[1].a, () => {
          part.material = [part.material[0], edgeLime];
          s.userData.scores.forEach((g) => { g.visible = false; });
          tw(0.35, (k) => { part.position.y = 0.012 * easeOut(k); shadows(); }, done, easeOut);
        }));
      }));
    }));
  }

  function showResult(it) {
    const price = req.w * req.h / 1e6 * mats[req.mat].price;
    const keep = it.newSheet ? [] : it.plan.keep;
    const res = $('pick-result');
    res.innerHTML = `
      <div class="pr-main"><span class="pr-price">${money(price)}</span><span class="pr-cap">${ic('user')}клиенту</span></div>
      <div class="pr-chips">
        ${it.newSheet ? `<span class="chip-s">${ic('package')}новый лист</span>` : `<span class="chip-s good">${ic('recycle')}${money(price)} из остатка</span>`}
        ${keep.map((k) => `<span class="chip-s">${ic('warehouse')}${k.L}×${k.W} на склад</span>`).join('')}
        ${(it.newSheet ? [] : it.plan.waste || []).map((k) => `<span class="chip-s">${ic('trash')}${k.L}×${k.W} в отход</span>`).join('')}
      </div>
      <div class="pr-actions">
        <button type="button" class="btn ghost" id="pick-again">${ic('refresh-cw')}Другой</button>
        <button type="button" class="btn lime" id="pick-done">${ic('check')}Готово</button>
      </div>`;
    cards.hidden = true; take.hidden = true; res.hidden = false;
    st.fadeIn(res);
    $('pick-again').addEventListener('click', () => openFor(req));
    $('pick-done').addEventListener('click', () => { close(); onTake({ req, item: it, price, keep }); });
  }

  cards.addEventListener('scroll', syncFromCards, { passive: true });
  cards.addEventListener('click', (e) => { const b = e.target.closest('.card-pick'); if (b) scrollToCard(+b.dataset.i); });
  take.addEventListener('click', cut);
  $('pick-close').addEventListener('click', close);
  addEventListener('keydown', (e) => {
    if (!open || busy) return;
    if (e.key === 'ArrowRight') scrollToCard(Math.min(current + 1, items.length - 1));
    else if (e.key === 'ArrowLeft') scrollToCard(Math.max(current - 1, 0));
    else if (e.key === 'Escape') close();
  });
  // тянуть стол пальцем: листает куски
  let drag = null;
  root.addEventListener('pointerdown', (e) => {
    if (busy || e.target !== root || cards.hidden) return;
    drag = { x: e.clientX, s: cards.scrollLeft }; root.setPointerCapture(e.pointerId); root.classList.add('dragging');
    cards.style.scrollSnapType = 'none';
  });
  root.addEventListener('pointermove', (e) => {
    if (!drag) return;
    cards.scrollLeft = drag.s - (e.clientX - drag.x) * (cardStep() / Math.max(160, st.size.w * 0.3));
  });
  const end = () => { if (!drag) return; drag = null; root.classList.remove('dragging'); cards.style.scrollSnapType = ''; scrollToCard(current); };
  root.addEventListener('pointerup', end); root.addEventListener('pointercancel', end);
  // экран повернули: другой кадр стола (широкий или высокий)
  new ResizeObserver(() => { if (open && T && T.variant !== variantFor() && !busy) ensure().then(() => { if (!open) return; park(); layoutRow(); syncFromCards(); st.setView(T.view, 0); }); }).observe(document.getElementById('stage'));

  return { open: openFor, close, prefetch: () => ensure().catch(() => {}), get isOpen() { return open; } };
}

function plural(n, one, few, many) {
  const a = n % 10, b = n % 100;
  return a === 1 && b !== 11 ? one : a >= 2 && a <= 4 && (b < 12 || b > 14) ? few : many;
}
