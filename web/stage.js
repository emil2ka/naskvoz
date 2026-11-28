// Общая основа экранов: кадр из Blender с глубиной как фон, живая сцена поверх той же камерой
// и жидкое стекло поверх всего (liquid.js).
import * as THREE from 'three';
import { HDRLoader } from './vendor/three/addons/loaders/HDRLoader.js';
import { LiquidGlass } from './liquid.js';

export const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
export const easeInOut = (k) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);
export const easeOut = (k) => 1 - Math.pow(1 - k, 3);
// Пружина с лёгким перелётом — так двигается стекло в iOS.
export const spring = (k) => 1 - Math.exp(-6.5 * k) * Math.cos(9.5 * k) * (1 - k);
// разряды и знак тенге через неразрывный пробел: сумма не разрывается между строками
export const money = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, '\u00a0') + '\u00a0₸';
export const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

// Кадр из Blender с глубиной: полноэкранный треугольник пишет цвет и глубину кадра,
// живые объекты той же камерой прячутся за нарисованными. frame() кадрирует под экран (cover) и приближает.
export async function loadBackdrop(S, camera) {
  const loader = new THREE.TextureLoader();
  const [tColor, tDepth] = await Promise.all([loader.loadAsync('assets/' + S.image), loader.loadAsync('assets/' + S.depth)]);
  tColor.colorSpace = THREE.SRGBColorSpace; tColor.generateMipmaps = false; tColor.minFilter = THREE.LinearFilter;
  tDepth.colorSpace = THREE.NoColorSpace; tDepth.generateMipmaps = false; tDepth.minFilter = tDepth.magFilter = THREE.NearestFilter;
  const u = {
    tColor: { value: tColor }, tDepth: { value: tDepth },
    uU: { value: new THREE.Vector2(0, 1) }, uV: { value: new THREE.Vector2(0, 1) },
    uRange: { value: new THREE.Vector2(S.depthRange[0], S.depthRange[1]) },
    uNear: { value: camera.near }, uFar: { value: camera.far },
  };
  const geo = new THREE.BufferGeometry();
  geo.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
  const mesh = new THREE.Mesh(geo, new THREE.ShaderMaterial({
    uniforms: u,
    vertexShader: 'varying vec2 vS; void main(){ vS = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 1.0, 1.0); }',
    fragmentShader: `
      uniform sampler2D tColor; uniform sampler2D tDepth;
      uniform vec2 uU; uniform vec2 uV; uniform vec2 uRange; uniform float uNear; uniform float uFar;
      varying vec2 vS;
      void main(){
        vec2 uv = vec2(uU.x + vS.x * uU.y, uV.x + vS.y * uV.y);
        vec2 p = texture2D(tDepth, uv).rg;
        float d = mix(uRange.x, uRange.y, (p.r * 65280.0 + p.g * 255.0) / 65535.0);
        float ndc = (uFar + uNear) / (uFar - uNear) - (2.0 * uFar * uNear) / ((uFar - uNear) * d);
        gl_FragDepth = clamp(ndc * 0.5 + 0.5, 0.0, 1.0);
        gl_FragColor = vec4(texture2D(tColor, uv).rgb, 1.0);
        #include <colorspace_fragment>
      }`,
    depthFunc: THREE.AlwaysDepth,
  }));
  mesh.frustumCulled = false; mesh.renderOrder = -1000;
  // ax, ay — куда на экране поставить точку focus (доли кадра); zoom > 1 приближает (на узком экране иначе не сдвинуть по высоте)
  function frame(W, H, focus, { ax, ay, zoom = 1 }) {
    const k = Math.max(W / S.width, H / S.height) * zoom, dw = S.width * k, dh = S.height * k;
    const offX = clamp(ax * W - focus.x * dw, W - dw, 0), offY = clamp(ay * H - focus.y * dh, H - dh, 0);
    camera.setViewOffset(dw, dh, -offX, -offY, W, H);
    u.uU.value.set(-offX / dw, W / dw);
    u.uV.value.set(1 - (-offY + H) / dh, H / dh);
  }
  return { mesh, u, frame, dispose() { tColor.dispose(); tDepth.dispose(); geo.dispose(); mesh.material.dispose(); } };
}

// Камера кадра Blender и доля кадра, куда попадает точка сцены (пока камера показывает весь кадр).
export function frameCamera(S, near = 0.3, far = 150) {
  const camera = new THREE.PerspectiveCamera(S.camera.vfov, S.camera.aspect, near, far);
  new THREE.Matrix4().fromArray(S.camera.matrix).decompose(camera.position, camera.quaternion, camera.scale);
  camera.updateMatrixWorld();
  const toFrame = (v) => { const p = v.clone().project(camera); return { x: p.x * 0.5 + 0.5, y: -p.y * 0.5 + 0.5 }; };
  return { camera, toFrame };
}

// place(W, H) -> { ax, ay }: куда на экране поставить точку кадра focus (в долях кадра).
export async function createStage({ canvas, stage, sceneUrl, focus, place }) {
  let S = await fetch(sceneUrl).then((r) => r.json());
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  renderer.transmissionResolutionScale = 0.75;

  const scene = new THREE.Scene();
  scene.environmentIntensity = 1.25;
  const { camera, toFrame } = frameCamera(S);
  if (typeof focus === 'function') focus = toFrame(focus({ S, THREE }));

  let dirty = true, glassDirty = true;
  const invalidate = () => { dirty = true; };
  const invalidateGlass = () => { glassDirty = true; };
  const tweens = [];
  const tween = (dur, step, done, ease = easeInOut, glassOnly = false) => { const t = { t: 0, dur, step, done, ease, glassOnly }; tweens.push(t); return t; };
  const tweenGlass = (dur, step, done, ease = easeOut) => tween(dur, step, done, ease, true);

  let backdrop = await loadBackdrop(S, camera);
  scene.add(backdrop.mesh);

  let envName = '';
  const loadEnv = (name) => {
    if (name === envName) return;
    envName = name;
    new HDRLoader().load('assets/' + name, (hdr) => {
      if (name !== envName) { hdr.dispose(); return; }
      hdr.mapping = THREE.EquirectangularReflectionMapping;
      const pm = new THREE.PMREMGenerator(renderer);
      const old = scene.environment;
      scene.environment = pm.fromEquirectangular(hdr).texture;
      if (old) old.dispose();
      hdr.dispose(); pm.dispose(); invalidate();
    });
  };
  loadEnv(S.env);

  const sunDir = new THREE.Vector3().fromArray(S.sunDir).normalize();
  const sun = new THREE.DirectionalLight(0xfff3e2, 1.5);
  sun.castShadow = true;
  sun.shadow.mapSize.set(2048, 2048);
  sun.shadow.bias = -0.0004; sun.shadow.normalBias = 0.02;
  scene.add(sun, sun.target);
  // Тень считается вокруг точки center, в коробке со стороной 2 * half.
  const aimSun = (center, half) => {
    sun.target.position.copy(center);
    sun.position.copy(center).addScaledVector(sunDir, -34);
    Object.assign(sun.shadow.camera, { left: -half, right: half, top: half, bottom: -half, near: 1, far: 80 });
    sun.shadow.camera.updateProjectionMatrix();
    renderer.shadowMap.needsUpdate = true;
  };
  const catcher = (w, h, opacity = 0.3) => {
    const m = new THREE.Mesh(new THREE.PlaneGeometry(w, h), new THREE.ShadowMaterial({ opacity, polygonOffset: true, polygonOffsetFactor: -2, polygonOffsetUnits: -6 }));
    m.receiveShadow = true; scene.add(m); return m;
  };

  /* ---------- жидкое стекло ---------- */
  let glass = null;
  try {
    glass = new LiquidGlass(renderer, stage);
    document.documentElement.classList.add('lg');
  } catch (e) {
    console.warn('Жидкое стекло не запустилось, остаётся обычное размытие:', e);
  }
  if (glass) {
    // любые изменения стеклянных элементов перерисовывают только стекло, сцена не пересчитывается
    const ro = new ResizeObserver(invalidateGlass);
    const watch = () => stage.querySelectorAll('[data-glass]').forEach((el) => { if (!el._watched) { el._watched = true; ro.observe(el); } });
    watch();
    new MutationObserver(() => { watch(); invalidateGlass(); }).observe(stage, { subtree: true, childList: true, attributes: true, attributeFilter: ['hidden', 'class', 'data-glass', 'data-tint', 'data-alpha', 'aria-pressed', 'aria-checked', 'aria-expanded'] });
    // Прокрутка: WebGL-стекло отстаёт от текста на кадр, а Firefox может не перерисовать его после прокрутки.
    // Поэтому пока что-то листается, всё стекло CSS (класс lg-scroll), и через 160 мс после последней прокрутки — снова WebGL.
    let scrollTimer = 0;
    addEventListener('scroll', () => {
      if (!glass.paused) { glass.paused = true; document.documentElement.classList.add('lg-scroll'); }
      invalidateGlass();
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(() => { glass.paused = false; document.documentElement.classList.remove('lg-scroll'); invalidateGlass(); }, 160);
    }, { capture: true, passive: true });
    // свет на кромках чуть следует за курсором, как блики на iPhone при наклоне
    const base = new THREE.Vector2(-0.66, -0.75);
    stage.addEventListener('pointermove', (e) => {
      if (reduced) return;
      glass.light.set(base.x + (e.clientX / size.w - 0.5) * 0.55, base.y + (e.clientY / size.h - 0.5) * 0.35).normalize();
      invalidateGlass();
    });
    // нажатие: стекло чуть разбухает и светится в точке касания
    stage.addEventListener('pointerdown', (e) => {
      const el = e.target.closest('[data-glass]');
      if (!el || !el.matches('button, a, label, input, [role="button"], [data-press]')) return;
      glass.touch.set(e.clientX, e.clientY, 0);
      const from = el._press || 0;
      if (el._pt) { const i = tweens.indexOf(el._pt); if (i >= 0) tweens.splice(i, 1); }
      el._pt = tweenGlass(0.16, (k) => { el._press = from + (1 - from) * k; glass.touch.z = el._press; });
      const up = () => {
        removeEventListener('pointerup', up); removeEventListener('pointercancel', up);
        if (el._pt) { const i = tweens.indexOf(el._pt); if (i >= 0) tweens.splice(i, 1); }
        const start = el._press || 0;
        el._pt = tweenGlass(0.55, (k) => { el._press = start * (1 - k); glass.touch.z = el._press; }, () => { el._press = 0; glass.touch.z = 0; }, spring);
      };
      addEventListener('pointerup', up); addEventListener('pointercancel', up);
    });
  }

  // Другой экран на том же холсте (подбор: стол резки). Жидкое стекло тогда преломляет его, а не цех.
  // Смена экранов — наплыв: снимок прежнего кадра гаснет поверх нового (только прозрачность).
  let view = null;
  const snap = { rt: null, k: 0, tw: null, scene: new THREE.Scene(), cam: new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1),
    mat: new THREE.MeshBasicMaterial({ transparent: true, depthTest: false, depthWrite: false, toneMapped: false }) };
  snap.scene.add(new THREE.Mesh(new THREE.PlaneGeometry(2, 2), snap.mat));
  const shown = () => view || { scene, camera };
  // Наплыв: снимок текущего кадра гаснет поверх следующего (только прозрачность).
  function crossfade(dur) {
    if (!(dur > 0) || reduced) return;
    const px = renderer.getDrawingBufferSize(new THREE.Vector2());
    if (!snap.rt || snap.rt.width !== px.x || snap.rt.height !== px.y) { if (snap.rt) snap.rt.dispose(); snap.rt = new THREE.WebGLRenderTarget(px.x, px.y); }
    const cur = shown();
    renderer.setRenderTarget(snap.rt); renderer.render(cur.scene, cur.camera); renderer.setRenderTarget(null);
    snap.mat.map = snap.rt.texture; snap.mat.needsUpdate = true;
    if (snap.tw) { const i = tweens.indexOf(snap.tw); if (i >= 0) tweens.splice(i, 1); }
    snap.k = 1;
    snap.tw = tween(dur, (k) => { snap.k = 1 - k; }, () => { snap.k = 0; snap.tw = null; }, easeOut);
  }
  // Другой кадр из Blender на той же камере (витрина: комнаты). Возвращает новые данные кадра.
  async function swapScene(url, dur = 0.2) {
    const next = await fetch(url).then((r) => r.json());
    const fresh = frameCamera(next).camera;
    const bd = await loadBackdrop(next, camera);
    crossfade(dur);
    scene.remove(backdrop.mesh); backdrop.dispose();
    backdrop = bd; scene.add(bd.mesh);
    camera.fov = fresh.fov; camera.aspect = fresh.aspect;
    camera.position.copy(fresh.position); camera.quaternion.copy(fresh.quaternion); camera.updateMatrixWorld();
    if (next.sunDir) sunDir.fromArray(next.sunDir).normalize();
    loadEnv(next.env);
    S = next;
    layout();
    renderer.shadowMap.needsUpdate = true;
    invalidateGlass();
    return next;
  }
  function setView(next, dur = 0.32) {
    next = next || null;
    if (next === view) return;
    if (dur > 0 && !reduced) {
      const px = renderer.getDrawingBufferSize(new THREE.Vector2());
      if (!snap.rt || snap.rt.width !== px.x || snap.rt.height !== px.y) { if (snap.rt) snap.rt.dispose(); snap.rt = new THREE.WebGLRenderTarget(px.x, px.y); }
      const cur = shown();
      renderer.setRenderTarget(snap.rt); renderer.render(cur.scene, cur.camera); renderer.setRenderTarget(null);
      snap.mat.map = snap.rt.texture; snap.mat.needsUpdate = true;
      if (snap.tw) { const i = tweens.indexOf(snap.tw); if (i >= 0) tweens.splice(i, 1); }
      snap.k = 1;
      snap.tw = tween(dur, (k) => { snap.k = 1 - k; }, () => { snap.k = 0; snap.tw = null; }, easeOut);
    }
    view = next;
    if (view && view.layout) view.layout(size.w, size.h);
    renderer.shadowMap.needsUpdate = true;
    invalidate(); invalidateGlass();
  }

  const size = { w: 1, h: 1 };
  const tmp = new THREE.Vector3();
  function layout() {
    const W = stage.clientWidth || 1, H = stage.clientHeight || 1;
    size.w = W; size.h = H;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2, 2880 / W));
    renderer.setSize(W, H, false);
    backdrop.frame(W, H, focus, place(W, H));
    if (view && view.layout) view.layout(W, H);
    if (glass) glass.resize(W, H);
    invalidate();
  }
  new ResizeObserver(layout).observe(stage);
  layout();

  // Точка сцены -> пиксели окна.
  const project = (v, out = {}) => { tmp.copy(v).project(camera); out.x = (tmp.x * 0.5 + 0.5) * size.w; out.y = (-tmp.y * 0.5 + 0.5) * size.h; return out; };

  const frameHooks = [];
  let last = performance.now();
  function tick(now) {
    const dt = Math.min((now - last) / 1000, 0.05); last = now;
    if (tweens.length) {
      for (let i = tweens.length - 1; i >= 0; i--) {
        const tw = tweens[i]; if (!tw) continue;
        tw.t += dt;
        const k = Math.min(tw.t / tw.dur, 1);
        tw.step(tw.ease(k));
        if (tw.glassOnly) glassDirty = true; else dirty = true;
        if (k >= 1) { const at = tweens.indexOf(tw); if (at >= 0) tweens.splice(at, 1); if (tw.done) tw.done(); }
      }
    }
    if (dirty) {
      if (!view) for (const fn of frameHooks) fn();
      const v = shown();
      renderer.setRenderTarget(null);
      renderer.render(v.scene, v.camera);
      if (snap.k > 0) {
        snap.mat.opacity = snap.k;
        renderer.autoClear = false; renderer.render(snap.scene, snap.cam); renderer.autoClear = true;
      }
    }
    if (glass && (dirty || glassDirty)) glass.draw(dirty);
    dirty = false; glassDirty = false;
  }
  const frame = (now) => { tick(now); requestAnimationFrame(frame); };
  requestAnimationFrame(frame);

  // Для проверки без окна: прокрутить сцену на n кадров по 50 мс.
  window.__naskvoz = { step(n = 1) { for (let i = 0; i < n; i++) { dirty = true; tick(last + 50); } return tweens.length; } };

  // Появление экрана: только прозрачность. Текст проявляется CSS-анимацией, стекло на холсте — той же длительностью.
  // Уход — мгновенный (элемент просто прячется), поэтому старое и новое не видны одновременно.
  function fadeIn(el) {
    if (!el) return;
    el.classList.remove('page-in'); void el.offsetWidth; el.classList.add('page-in');
    if (el._ft) { const i = tweens.indexOf(el._ft); if (i >= 0) tweens.splice(i, 1); }
    if (reduced) { el._fade = null; invalidateGlass(); return; }
    el._fade = 0;
    el._ft = tweenGlass(0.2, (k) => { el._fade = k; }, () => { el._fade = null; el._ft = null; }, easeOut);
  }

  return { THREE, S, renderer, scene, camera, size, sun, sunDir, aimSun, catcher, invalidate, invalidateGlass, tween, tweenGlass, tweens, project, onFrame: (fn) => frameHooks.push(fn), glass, fadeIn, setView, get view() { return view; },
    swapScene, crossfade, relayout: () => layout() };
}
