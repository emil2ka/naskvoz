// Общие детали монтажа: кадр из дубля с движением камеры, титры в стиле «Насквозь», матовое стекло.
import React from 'react';
import { AbsoluteFill, OffthreadVideo, Freeze, staticFile, useCurrentFrame, useVideoConfig, interpolate, Easing } from 'remotion';

export const INK = '#0d1217';
export const LIME = '#c8f25a';
export const LIME_DEEP = '#a9dc2e';
export const MUTED = '#56616b';
export const FONT = '"SF Pro Display", -apple-system, BlinkMacSystemFont, "Helvetica Neue", Arial, sans-serif';
export const SRC_W = 2880, SRC_H = 1620;

export const ez = {
  inOut: Easing.bezier(0.65, 0, 0.35, 1),
  out: Easing.bezier(0.16, 1, 0.3, 1),
  soft: Easing.bezier(0.45, 0, 0.25, 1),
  in: Easing.bezier(0.5, 0, 0.75, 0),
  linear: (k) => k,
};
export const clamp01 = (v) => Math.max(0, Math.min(1, v));
export const kf = (f, a, b, from, to, e = ez.inOut) => interpolate(f, [a, b], [from, to], { extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: e });
const easeOf = (e) => (typeof e === 'function' ? e : ez[e] || ez.inOut);

// Камера по ключам: [{ f, x, y, z, e }] — f в кадрах клипа, x/y — точка исходника (2880×1620), z — приближение (1 = весь кадр).
export function camAt(cam, f) {
  if (!cam || !cam.length) return { x: SRC_W / 2, y: SRC_H / 2, z: 1 };
  if (f <= cam[0].f) return cam[0];
  for (let i = 1; i < cam.length; i++) {
    const a = cam[i - 1], b = cam[i];
    if (f <= b.f) {
      const k = easeOf(b.e)(clamp01((f - a.f) / Math.max(1, b.f - a.f)));
      const z = Math.exp(Math.log(a.z) + (Math.log(b.z) - Math.log(a.z)) * k);   // зум равномерный на глаз
      return { x: a.x + (b.x - a.x) * k, y: a.y + (b.y - a.y) * k, z };
    }
  }
  return cam[cam.length - 1];
}

// Видео дубля с камерой. Кадр не выходит за края исходника.
export function TakeVideo({ take, from = 0, cam, still = false, filter }) {
  const f = useCurrentFrame();
  const { width: W, height: H } = useVideoConfig();
  const c = camAt(cam, f);
  const s = (W / SRC_W) * Math.max(1, c.z);
  const vw = SRC_W * s, vh = SRC_H * s;
  let tx = W / 2 - c.x * s, ty = H / 2 - c.y * s;
  tx = Math.min(0, Math.max(W - vw, tx)); ty = Math.min(0, Math.max(H - vh, ty));
  const v = <OffthreadVideo src={staticFile('takes/' + take + '.mp4')} startFrom={from} muted
    style={{ position: 'absolute', left: 0, top: 0, width: SRC_W, height: SRC_H, transformOrigin: '0 0', transform: `translate(${tx}px, ${ty}px) scale(${s})`, filter }} />;
  return (
    <AbsoluteFill style={{ overflow: 'hidden', backgroundColor: '#dfe7ea' }}>
      {still ? <Freeze frame={0}>{v}</Freeze> : v}
    </AbsoluteFill>
  );
}

export function Fade({ dur, fadeIn = 0, fadeOut = 0, children, black = false }) {
  const f = useCurrentFrame();
  let o = 1;
  if (fadeIn) o *= kf(f, 0, fadeIn, 0, 1, ez.soft);
  if (fadeOut) o *= kf(f, dur - fadeOut, dur, 1, 0, ez.soft);
  return <AbsoluteFill style={{ opacity: o }}>{children}</AbsoluteFill>;
}

// Размытый неподвижный кадр дубля — фон для титров и телефона.
export function Backdrop({ take, from, blur = 34, veil = 0.42, zoom = 1.08, drift = 0.04, dur = 120 }) {
  const f = useCurrentFrame();
  const z = zoom + drift * (f / Math.max(1, dur));
  return (
    <AbsoluteFill>
      <TakeVideo take={take} from={from} still cam={[{ f: 0, x: SRC_W / 2, y: SRC_H / 2, z }]} filter={`blur(${blur}px) saturate(1.15)`} />
      <AbsoluteFill style={{ background: `linear-gradient(180deg, rgba(250,252,252,${veil + 0.1}), rgba(240,245,246,${veil}))` }} />
      <AbsoluteFill style={{ background: 'radial-gradient(ellipse 70% 45% at 50% 108%, rgba(200,242,90,0.30), rgba(200,242,90,0) 70%)' }} />
    </AbsoluteFill>
  );
}

/* ------------------------------------------------------------------ титры */

// text: строка, \n — новая строка; слово в *звёздочках* — с лаймовой чертой, как в логотипе «Насквозь».
// Слова поднимаются из размытия по очереди, черта прорисовывается слева направо.
export function Words({ text, size = 96, weight = 720, color = INK, stagger = 4, at = 0, out = null, align = 'left', lineHeight = 1.06, tracking = -0.035, mark = LIME, markH = 0.2 }) {
  const f = useCurrentFrame() - at;
  const lines = text.split('\n');
  let idx = 0;
  const exit = out == null ? 0 : kf(f, out, out + 14, 0, 1, ez.in);
  return (
    <div style={{ fontFamily: FONT, fontSize: size, fontWeight: weight, color, letterSpacing: tracking + 'em', lineHeight, textAlign: align, opacity: 1 - exit, filter: exit > 0.001 ? `blur(${exit * 10}px)` : undefined, fontFeatureSettings: '"tnum" 1' }}>
      {lines.map((ln, li) => (
        <div key={li} style={{ whiteSpace: 'nowrap' }}>
          {ln.split(' ').map((w, wi, arr) => {
            const i = idx++;
            const k = ez.out(clamp01((f - i * stagger) / 22));
            const marked = /\*/.test(w);
            const clean = w.replace(/\*/g, '');
            const u = ez.inOut(clamp01((f - i * stagger - 12) / 20));
            return (
              <span key={wi} style={{ display: 'inline-block', position: 'relative', marginRight: wi < arr.length - 1 ? '0.25em' : 0, opacity: k, transform: `translateY(${(1 - k) * 0.4}em)`, filter: k < 0.999 ? `blur(${(1 - k) * 12}px)` : undefined }}>
                {marked && <span style={{ position: 'absolute', left: '-0.04em', right: '-0.06em', bottom: '0.06em', height: markH + 'em', borderRadius: '0.06em', background: mark, transform: `rotate(-1.8deg) scaleX(${u})`, transformOrigin: '0 50%' }} />}
                <span style={{ position: 'relative' }}>{clean}</span>
              </span>
            );
          })}
        </div>
      ))}
    </div>
  );
}

// Матовая стеклянная плашка, как панели программы (жидкое стекло iOS): появляется пружиной, уходит размытием.
export function GlassPlate({ children, f, dur, pad = '26px 38px 30px', radius = 36, style }) {
  const inK = ez.out(clamp01(f / 20)), outK = kf(f, dur - 14, dur, 0, 1, ez.in);
  const o = inK * (1 - outK);
  return (
    <div style={{ padding: pad, borderRadius: radius, background: 'linear-gradient(140deg, rgba(255,255,255,0.74), rgba(255,255,255,0.5))', border: '1.5px solid rgba(255,255,255,0.9)',
      boxShadow: '0 24px 60px rgba(24,44,62,0.22), inset 0 1px 0 rgba(255,255,255,0.9)', backdropFilter: 'blur(26px) saturate(1.6)', WebkitBackdropFilter: 'blur(26px) saturate(1.6)',
      opacity: o, transform: `translateY(${(1 - inK) * 16}px) scale(${0.97 + 0.03 * inK})`, transformOrigin: '0 100%', ...style }}>
      {children}
    </div>
  );
}

// Титр поверх кадра на стеклянной плашке.
export function Caption({ text, sub, side = 'left', y = 'top', size = 74, dur = 120 }) {
  const f = useCurrentFrame();
  const out = dur - 16;
  const pos = { left: { left: 84 }, right: { right: 84 }, center: { left: '50%', transform: 'translateX(-50%)' } }[side];
  const vy = y === 'bottom' ? { bottom: 84 } : { top: 120 };
  return (
    <AbsoluteFill style={{ pointerEvents: 'none' }}>
      <div style={{ position: 'absolute', ...pos, ...vy }}>
        <GlassPlate f={f} dur={dur}>
          <Words text={text} size={size} at={6} out={out} />
          {sub && <div style={{ marginTop: 10 }}><Words text={sub} size={Math.round(size * 0.4)} weight={560} color={MUTED} tracking={-0.01} stagger={2} at={16} out={out} /></div>}
        </GlassPlate>
      </div>
    </AbsoluteFill>
  );
}
export function Pill(props) { return <Caption size={50} y="bottom" {...props} />; }
