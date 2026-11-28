// Жидкое стекло как в iOS 26: каждая стеклянная панель — линза над сценой.
// Слой 1: панели над сценой. Слой 2: кнопки и поля над панелями (видят уже стекло панелей).
// Порт движка из нашего проекта SAPAR (sapar-design/liquid/engine.js) на three.js.
// Элементы помечаются в разметке: data-glass="pane|sheet|bar|ghost|solid|accent|lens|clear",
// data-tint="lime|ink|white", data-alpha="0.4". Сам HTML-элемент становится прозрачным, стекло рисует WebGL под ним.
// Где WebGL-стекло отставало бы от текста, остаётся CSS-стекло (класс css-glass): внутри прокручиваемых областей
// ([data-scroll], когда им есть что листать), внутри <dialog> и [popover], а пока идёт прокрутка — везде (paused).
import * as THREE from 'three';

const MAX = 20;
const VERT = 'varying vec2 vS; void main(){ vS = position.xy * 0.5 + 0.5; gl_Position = vec4(position.xy, 0.0, 1.0); }';
const BLUR = `
uniform sampler2D uT; uniform vec2 uD; varying vec2 vS;
void main(){
  vec3 c = vec3(0.0); float w = 0.0;
  for (int i = -12; i <= 12; i++) { float k = exp(-float(i * i) / 46.0); c += texture2D(uT, clamp(vS + uD * float(i), 0.001, 0.999)).rgb * k; w += k; }
  gl_FragColor = vec4(c / w, 1.0);
}`;
const GLASS = `
#define MAX ${MAX}
uniform sampler2D uS; uniform sampler2D uA; uniform sampler2D uB; uniform sampler2D uC;
uniform vec2 uR; uniform int uN; uniform vec3 uTouch; uniform vec2 uLight;
uniform vec4 uBox[MAX]; uniform vec4 uPar[MAX]; uniform vec4 uTint[MAX]; uniform vec4 uLook[MAX]; uniform vec4 uMore[MAX]; uniform vec4 uMul[MAX]; uniform vec4 uFx[MAX];
varying vec2 vS;
vec3 pick(vec2 p, float b) {
  vec2 t = clamp(p / uR, 0.001, 0.999); t.y = 1.0 - t.y;
  if (b < 1.0) return mix(texture2D(uS, t).rgb, texture2D(uA, t).rgb, b);
  if (b < 2.0) return mix(texture2D(uA, t).rgb, texture2D(uB, t).rgb, b - 1.0);
  return mix(texture2D(uB, t).rgb, texture2D(uC, t).rgb, min(b - 2.0, 1.0));
}
float sdf(vec2 p, vec4 b, float r) {
  vec2 q = abs(p - b.xy - b.zw * 0.5) - b.zw * 0.5 + r; float m = min(max(q.x, q.y), 0.0); q = max(q, 0.0);
  float n = r < min(b.z, b.w) * 0.49 ? 2.45 : 2.0; return m + pow(pow(q.x, n) + pow(q.y, n) + 1e-6, 1.0 / n) - r;
}
vec3 look(vec3 c, float sat, float lum) { float y = dot(c, vec3(0.2126, 0.7152, 0.0722)); return max(mix(vec3(y), c, sat), 0.0) * lum; }
void main() {
  vec2 p = vec2(vS.x, 1.0 - vS.y) * uR; vec3 c = pick(p, 0.0);
  for (int i = 0; i < MAX; i++) {
    if (i >= uN) break;
    vec4 b = uBox[i]; float r = uPar[i].x, bez = uPar[i].y, dep = uPar[i].z, blur = uPar[i].w;
    float fade = uFx[i].x;
    if (b.z < 1.0 || fade < 0.002) continue;
    float sh = uMore[i].x * fade;
    if (sh > 0.0) { float o = max(sdf(p - vec2(0.0, uMore[i].y), b, r), 0.0); c *= 1.0 - sh * exp(-o * o / (uMore[i].z * uMore[i].z)); }
    float d = sdf(p, b, r); if (d > 1.0) continue;
    float e = 0.5;
    vec2 n = normalize(vec2(sdf(p + vec2(e, 0.0), b, r) - sdf(p - vec2(e, 0.0), b, r), sdf(p + vec2(0.0, e), b, r) - sdf(p - vec2(0.0, e), b, r)) + 1e-6);
    // профиль края: «капля» с крутым бортом, свет преломляется по закону Снелла
    float t = clamp(-d / bez, 0.004, 1.0); float u = 1.0 - t; float h4 = 1.0 - u * u * u * u; float h = pow(h4, 0.25);
    float slope = u * u * u / pow(h4, 0.75) * dep / bez;
    float ti = atan(slope), tr = asin(sin(ti) / 1.5); float disp = min((h * dep + dep * 0.6) * tan(ti - tr), bez * 2.4);
    float soft = uLook[i].w; float body = smoothstep(0.04, 0.62, t);
    float bl = mix(uMore[i].w, blur, body); float ca = 0.022 * (1.0 - body);
    vec3 g = vec3(pick(p - n * disp * (1.0 - ca), bl).r, pick(p - n * disp, bl).g, pick(p - n * disp * (1.0 + ca), bl).b);
    g = look(g, uLook[i].x, mix(1.0, uLook[i].y, mix(0.7, 1.0, body)));
    g *= mix(vec3(1.0), uMul[i].rgb, mix(0.35, 1.0, body));
    g = mix(g, uTint[i].rgb, uTint[i].a * mix(uLook[i].z, 1.0, body));
    // отражение окружения: слабое зеркало того, что над стеклом, сильнее у кромки
    vec2 q = (p - b.xy) / b.zw; float nz = 1.0 / sqrt(1.0 + slope * slope); float fr = pow(1.0 - nz, 2.4);
    vec3 sky = pick(vec2(p.x, mix(b.y - 40.0, b.y - 330.0, q.y)), 2.8); vec3 near = pick(p + n * 34.0, 2.2);
    g += sky * uMul[i].a * soft * body * (1.0 - 0.45 * q.y) + near * fr * 0.42 * soft;
    g *= 1.0 + 0.05 * soft * (1.0 - 2.0 * q.y) * body;
    // блик по кромке со стороны света
    float s = dot(n, uLight); float al = clamp((q.x * b.z + q.y * b.w) / (b.z + b.w), 0.0, 1.0);
    float sp = pow(max(s, 0.0), 2.2) * mix(1.0, 0.22, smoothstep(0.0, 0.75, al)) + 0.85 * pow(max(-s, 0.0), 2.6) * mix(0.16, 1.0, smoothstep(0.3, 1.0, al));
    float line = smoothstep(-1.5, -0.7, d) * (1.0 - smoothstep(-0.3, 0.4, d)); float glow = exp(d / 4.2);
    g += line * (0.1 + 1.05 * sp) + glow * sp * 0.34 * mix(0.35, 1.0, soft);
    g -= soft * exp(-pow((d + 3.4) / 1.8, 2.0)) * 0.06 * (1.0 - sp);
    vec2 tp = p - uTouch.xy;
    g += uTouch.z * (0.2 * exp(-dot(tp, tp) / 5200.0) + line * 0.8 * exp(-dot(tp, tp) / 16000.0));
    c = mix(c, g, smoothstep(0.55, -0.55, d) * fade);
  }
  c += (fract(sin(dot(gl_FragCoord.xy, vec2(12.9898, 78.233))) * 43758.5453) - 0.5) / 255.0;
  gl_FragColor = vec4(c, 1.0);
}`;

const rgba = (hex, a = 1) => [parseInt(hex.slice(1, 3), 16) / 255, parseInt(hex.slice(3, 5), 16) / 255, parseInt(hex.slice(5, 7), 16) / 255, a];
const TINTS = { lime: '#c8f25a', ink: '#10161c', white: '#ffffff', milk: '#f6f9fa' };
const SHADOW = 0.14;
const MUL = [0.93, 0.97, 1.08, 0.1];
const PLAIN = [1, 1, 1, 0.1];
const LAYER1 = new Set(['pane', 'sheet', 'bar']);

// Параметры подобраны на глаз по макету «Свет дня: стекло» (SAPAR), дневной свет.
function shape(kind, box, radius, tint, alpha) {
  const r = Math.min(radius, box[2] / 2, box[3] / 2);
  const a = (v) => (alpha == null ? v : alpha);
  switch (kind) {
    case 'pane': { const bez = Math.min(28, box[3] * 0.27); return { box, par: [r, bez, bez * 3.15, 1.45], tint: rgba(TINTS.milk, a(0.5)), look: [1.15, 1.0, 0.45, 0.45], more: [SHADOW, 10, 30, 0.62], mul: MUL }; }
    case 'sheet': { const bez = Math.min(30, box[3] * 0.2); return { box, par: [r, bez, bez * 3.0, 2.7], tint: rgba(TINTS.milk, a(0.46)), look: [1.1, 1.02, 0.45, 0.5], more: [SHADOW * 1.2, 14, 40, 0.9], mul: MUL }; }
    case 'bar': return { box, par: [r, 24, 62, 1.1], tint: rgba(TINTS.milk, a(0.42)), look: [1.65, 1.04, 0.3, 0.9], more: [SHADOW, 8, 24, 0.5], mul: [(MUL[0] + 1) / 2, (MUL[1] + 1) / 2, (MUL[2] + 1) / 2, MUL[3]] };
    case 'solid': return { box, par: [r, 8, 9, 0.4], tint: [tint[0], tint[1], tint[2], a(0.95)], look: [1.2, 1, 0.82, 0.12], more: [SHADOW * 0.5, 4, 12, 0], mul: PLAIN };
    case 'accent': return { box, par: [r, 8, 9, 0.4], tint: [tint[0], tint[1], tint[2], a(0.9)], look: [1.2, 1, 0.82, 0.12], more: [SHADOW * 0.28, 4, 12, 0], mul: PLAIN };
    case 'lens': return { box, par: [r, 9, 13, 0.4], tint: [tint[0], tint[1], tint[2], a(0.95)], look: [1.2, 1, 0.7, 0.2], more: [SHADOW * 0.5, 4, 12, 0], mul: PLAIN };
    case 'clear': return { box, par: [r, Math.min(16, box[3] * 0.3), 34, 0.15], tint: [tint[0], tint[1], tint[2], a(0.08)], look: [1.3, 1.06, 0.4, 0.6], more: [SHADOW * 0.4, 4, 14, 0], mul: PLAIN };
    default: return { box, par: [r, 14, 26, 0.6], tint: rgba(TINTS.white, a(0.4)), look: [1.25, 1.03, 0.5, 0.55], more: [SHADOW * 0.3, 3, 10, 0], mul: PLAIN };   // ghost
  }
}

export class LiquidGlass {
  constructor(renderer, root) {
    this.r = renderer; this.root = root;
    const tri = new THREE.BufferGeometry();
    tri.setAttribute('position', new THREE.Float32BufferAttribute([-1, -1, 0, 3, -1, 0, -1, 3, 0], 3));
    this.quad = new THREE.Mesh(tri); this.quad.frustumCulled = false;
    this.qs = new THREE.Scene(); this.qs.add(this.quad);
    this.cam = new THREE.OrthographicCamera(-1, 1, 1, -1, 0, 1);
    const pass = (fs, uniforms) => new THREE.ShaderMaterial({ uniforms, vertexShader: VERT, fragmentShader: fs, depthTest: false, depthWrite: false, toneMapped: false });
    this.blur = pass(BLUR, { uT: { value: null }, uD: { value: new THREE.Vector2() } });
    const arr = () => ({ value: Array.from({ length: MAX }, () => new THREE.Vector4()) });
    this.glass = pass(GLASS, {
      uS: { value: null }, uA: { value: null }, uB: { value: null }, uC: { value: null },
      uR: { value: new THREE.Vector2(1, 1) }, uN: { value: 0 }, uTouch: { value: new THREE.Vector3() }, uLight: { value: new THREE.Vector2(-0.66, -0.75) },
      uBox: arr(), uPar: arr(), uTint: arr(), uLook: arr(), uMore: arr(), uMul: arr(), uFx: arr(),
    });
    this.light = this.glass.uniforms.uLight.value;
    this.touch = this.glass.uniforms.uTouch.value;
    this.W = 0; this.H = 0; this.hasScene = false; this.paused = false;
  }

  resize(W, H) {
    // копии кадра — в пикселях холста: при смене плотности пикселей (замер качества) их тоже пересоздаём
    const size = this.r.getDrawingBufferSize(new THREE.Vector2());
    if (W === this.W && H === this.H && this.texA && this.texA.image.width === size.x && this.texA.image.height === size.y) { this.hasScene = false; return; }
    this.W = W; this.H = H; this.hasScene = false;
    for (const t of [this.texA, this.texB]) t && t.dispose();
    for (const lv of [...(this.pyrA || []), ...(this.pyrB || [])]) { lv.a.dispose(); lv.b.dispose(); }
    const fb = () => { const t = new THREE.FramebufferTexture(size.x, size.y); t.minFilter = t.magFilter = THREE.LinearFilter; return t; };
    this.texA = fb(); this.texB = fb();
    const rt = (s) => new THREE.WebGLRenderTarget(Math.max(1, Math.round(W * s)), Math.max(1, Math.round(H * s)), { depthBuffer: false, minFilter: THREE.LinearFilter, magFilter: THREE.LinearFilter, generateMipmaps: false });
    const pyr = () => [[2.4, 0.75], [8, 0.5], [26, 0.25]].map(([px, s]) => ({ px, a: rt(s), b: rt(s) }));
    this.pyrA = pyr(); this.pyrB = pyr();
    this.glass.uniforms.uR.value.set(W, H);
  }

  pass(mat, target) { this.quad.material = mat; this.r.setRenderTarget(target); this.r.render(this.qs, this.cam); }

  pyramid(levels, src) {
    let s = src;
    for (const l of levels) {
      const step = l.px / 4.8;
      this.blur.uniforms.uT.value = s; this.blur.uniforms.uD.value.set(step / this.W, 0); this.pass(this.blur, l.a);
      this.blur.uniforms.uT.value = l.a.texture; this.blur.uniforms.uD.value.set(0, step / this.H); this.pass(this.blur, l.b);
      s = l.b.texture;
    }
  }

  collect() {
    const panes = [], controls = [];
    if (this.paused) return { panes, controls };          // идёт прокрутка: всё стекло сейчас CSS
    for (const el of this.root.querySelectorAll('[data-glass]')) {
      if (el.closest('[hidden]')) continue;
      const sc = el.parentElement && el.parentElement.closest('[data-scroll]');
      const css = !!el.closest('dialog, [popover]') || !!(sc && (sc.scrollHeight > sc.clientHeight + 1 || sc.scrollWidth > sc.clientWidth + 1));
      if (el.classList.contains('css-glass') !== css) el.classList.toggle('css-glass', css);
      if (css) continue;
      let fade = 1;
      for (let n = el; n && n !== this.root; n = n.parentElement) if (n._fade != null) fade *= n._fade;
      const rc = el.getBoundingClientRect();
      if (rc.width < 1 || rc.height < 1 || rc.bottom < 0 || rc.top > this.H) continue;
      const kind = el.dataset.glass, k = 1 + 0.07 * (el._press || 0);
      const box = [rc.left + rc.width * (1 - k) / 2, rc.top + rc.height * (1 - k) / 2, rc.width * k, rc.height * k];
      const radius = (parseFloat(el.dataset.radius || getComputedStyle(el).borderTopLeftRadius) || 0) * k;
      const g = shape(kind, box, radius, rgba(TINTS[el.dataset.tint] || TINTS.white), el.dataset.alpha ? +el.dataset.alpha : null);
      g.fx = [fade, 0, 0, 0];
      (LAYER1.has(kind) ? panes : controls).push(g);
    }
    return { panes: panes.slice(0, MAX), controls: controls.slice(0, MAX) };
  }

  setList(list) {
    const u = this.glass.uniforms;
    u.uN.value = list.length;
    list.forEach((g, i) => {
      u.uBox.value[i].fromArray(g.box); u.uPar.value[i].fromArray(g.par); u.uTint.value[i].fromArray(g.tint);
      u.uLook.value[i].fromArray(g.look); u.uMore.value[i].fromArray(g.more); u.uMul.value[i].fromArray(g.mul); u.uFx.value[i].fromArray(g.fx);
    });
  }

  bind(src, levels) {
    const u = this.glass.uniforms;
    u.uS.value = src; u.uA.value = levels[0].b.texture; u.uB.value = levels[1].b.texture; u.uC.value = levels[2].b.texture;
  }

  // Кадр сцены уже нарисован на экране (fresh) или берётся из прошлой копии, если менялось только стекло.
  draw(fresh) {
    const r = this.r, auto = r.autoClear;
    r.autoClear = false;
    const { panes, controls } = this.collect();
    if (fresh || !this.hasScene) {
      r.setRenderTarget(null);
      r.copyFramebufferToTexture(this.texA);
      this.pyramid(this.pyrA, this.texA);
      this.hasScene = true;
    }
    this.setList(panes); this.bind(this.texA, this.pyrA); this.pass(this.glass, null);
    if (controls.length) {
      r.copyFramebufferToTexture(this.texB);
      this.pyramid(this.pyrB, this.texB);
      // второй слой рисуется только там, где есть кнопки (с запасом на тень)
      let x0 = Infinity, y0 = Infinity, x1 = -Infinity, y1 = -Infinity;
      for (const g of controls) { x0 = Math.min(x0, g.box[0]); y0 = Math.min(y0, g.box[1]); x1 = Math.max(x1, g.box[0] + g.box[2]); y1 = Math.max(y1, g.box[1] + g.box[3]); }
      x0 = Math.max(0, x0 - 30); y0 = Math.max(0, y0 - 30); x1 = Math.min(this.W, x1 + 30); y1 = Math.min(this.H, y1 + 40);
      r.setScissor(x0, this.H - y1, x1 - x0, y1 - y0); r.setScissorTest(true);
      this.setList(controls); this.bind(this.texB, this.pyrB); this.pass(this.glass, null);
      r.setScissorTest(false);
    }
    r.autoClear = auto;
  }
}
