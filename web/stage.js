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
export const money = (n) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ') + ' ₸';
export const reduced = matchMedia('(prefers-reduced-motion: reduce)').matches;

// place(W, H) -> { ax, ay }: куда на экране поставить точку кадра focus (в долях кадра).
export async function createStage({ canvas, stage, sceneUrl, focus, place }) {
  const S = await fetch(sceneUrl).then((r) => r.json());
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, powerPreference: 'high-performance' });
  renderer.toneMapping = THREE.NeutralToneMapping;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFShadowMap;
  renderer.shadowMap.autoUpdate = false;
  renderer.shadowMap.needsUpdate = true;
  renderer.transmissionResolutionScale = 0.75;

  const scene = new THREE.Scene();
  scene.environmentIntensity = 1.25;
  const camera = new THREE.PerspectiveCamera(S.camera.vfov, S.camera.aspect, 0.3, 150);
  new THREE.Matrix4().fromArray(S.camera.matrix).decompose(camera.position, camera.quaternion, camera.scale);
  camera.updateMatrixWorld();
  if (typeof focus === 'function') {                      // точка сцены -> доли кадра, пока камера показывает весь кадр
    const p = focus({ S, THREE }).clone().project(camera);
    focus = { x: p.x * 0.5 + 0.5, y: -p.y * 0.5 + 0.5 };
  }

  let dirty = true, glassDirty = true;
  const invalidate = () => { dirty = true; };
  const invalidateGlass = () => { glassDirty = true; };
  const tweens = [];
  const tween = (dur, step, done, ease = easeInOut, glassOnly = false) => { const t = { t: 0, dur, step, done, ease, glassOnly }; tweens.push(t); return t; };
  const tweenGlass = (dur, step, done, ease = easeOut) => tween(dur, step, done, ease, true);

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
  const backdrop = new THREE.Mesh(geo, new THREE.ShaderMaterial({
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
  backdrop.frustumCulled = false; backdrop.renderOrder = -1000;
  scene.add(backdrop);

  new HDRLoader().load('assets/' + S.env, (hdr) => {
    hdr.mapping = THREE.EquirectangularReflectionMapping;
    const pm = new THREE.PMREMGenerator(renderer);
    scene.environment = pm.fromEquirectangular(hdr).texture;
    hdr.dispose(); pm.dispose(); invalidate();
  });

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
    stage.addEventListener('scroll', invalidateGlass, true);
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

  const size = { w: 1, h: 1 };
  const tmp = new THREE.Vector3();
  function layout() {
    const W = stage.clientWidth || 1, H = stage.clientHeight || 1;
    const k = Math.max(W / S.width, H / S.height), dw = S.width * k, dh = S.height * k;
    const { ax, ay } = place(W, H);
    const offX = clamp(ax * W - focus.x * dw, W - dw, 0), offY = clamp(ay * H - focus.y * dh, H - dh, 0);
    size.w = W; size.h = H;
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2, 2880 / W));
    renderer.setSize(W, H, false);
    camera.setViewOffset(dw, dh, -offX, -offY, W, H);
    u.uU.value.set(-offX / dw, W / dw);
    u.uV.value.set(1 - (-offY + H) / dh, H / dh);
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
      for (const fn of frameHooks) fn();
      renderer.setRenderTarget(null);
      renderer.render(scene, camera);
    }
    if (glass && (dirty || glassDirty)) glass.draw(dirty);
    dirty = false; glassDirty = false;
  }
  const frame = (now) => { tick(now); requestAnimationFrame(frame); };
  requestAnimationFrame(frame);
  // Для проверки без окна: прокрутить сцену на n кадров по 50 мс.
  window.__naskvoz = { step(n = 1) { for (let i = 0; i < n; i++) { dirty = true; tick(last + 50); } return tweens.length; } };

  return { THREE, S, renderer, scene, camera, size, sun, sunDir, aimSun, catcher, invalidate, invalidateGlass, tween, tweenGlass, tweens, project, onFrame: (fn) => frameHooks.push(fn), glass };
}
