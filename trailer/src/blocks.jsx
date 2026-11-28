// Крупные блоки трейлера: заставки разделов, телефон с витриной, большие числа, финал.
import React from 'react';
import { AbsoluteFill, OffthreadVideo, Sequence, staticFile, useCurrentFrame } from 'remotion';
import { Backdrop, Words, kf, ez, clamp01, INK, LIME, MUTED, FONT } from './lib.jsx';

// Заставка раздела: размытый кадр программы, крупная надпись по центру.
export function TitleCard({ text, sub, bg, dur }) {
  const f = useCurrentFrame();
  const inO = kf(f, 0, 12, 0, 1, ez.soft), outO = kf(f, dur - 10, dur, 1, 0, ez.soft);
  return (
    <AbsoluteFill style={{ opacity: Math.min(inO, 1) }}>
      <Backdrop take={bg.take} from={bg.from} blur={40} veil={0.5} dur={dur} />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', opacity: outO }}>
        <Words text={text} size={124} align="center" at={6} out={dur - 18} stagger={5} />
        {sub && <div style={{ marginTop: 26 }}><Words text={sub} size={40} weight={560} color={MUTED} tracking={-0.01} align="center" at={18} out={dur - 18} stagger={2} /></div>}
      </AbsoluteFill>
    </AbsoluteFill>
  );
}

/* ------------------------------------------------------------------ телефон */

const PS = 1.07, SCR_W = 390 * PS, BAR_H = 47 * PS, PAGE_H = 844 * PS, SCR_H = BAR_H + PAGE_H, BEZ = 13;
function StatusBar() {
  return (
    <div style={{ height: BAR_H, display: 'flex', alignItems: 'center', justifyContent: 'space-between', padding: '6px 34px 0 40px', fontFamily: FONT, fontWeight: 650, fontSize: 17 * PS, color: INK, background: '#eef3f4' }}>
      <span>9:14</span>
      <span style={{ display: 'flex', gap: 7, alignItems: 'center' }}>
        <svg width="19" height="12" viewBox="0 0 19 12"><rect x="0" y="8" width="3.2" height="4" rx="1" fill={INK} /><rect x="5" y="5.5" width="3.2" height="6.5" rx="1" fill={INK} /><rect x="10" y="3" width="3.2" height="9" rx="1" fill={INK} /><rect x="15" y="0" width="3.2" height="12" rx="1" fill={INK} /></svg>
        <svg width="17" height="12" viewBox="0 0 17 12"><path d="M8.5 11.5 L5.6 8.3 A4.2 4.2 0 0 1 11.4 8.3 Z" fill={INK} /><path d="M2.8 5.6 A8.2 8.2 0 0 1 14.2 5.6" stroke={INK} strokeWidth="2" fill="none" strokeLinecap="round" /><path d="M0.6 3 A11.4 11.4 0 0 1 16.4 3" stroke={INK} strokeWidth="2" fill="none" strokeLinecap="round" /></svg>
        <svg width="27" height="13" viewBox="0 0 27 13"><rect x="0.5" y="0.5" width="23" height="12" rx="3.5" stroke={INK} strokeOpacity="0.4" fill="none" /><rect x="2.5" y="2.5" width="17" height="8" rx="2" fill={INK} /><rect x="24.5" y="4" width="1.8" height="5" rx="0.9" fill={INK} fillOpacity="0.45" /></svg>
      </span>
    </div>
  );
}

// segs: [[кадр_с, кадр_по], …] дубля client_phone — склеиваются подряд с коротким наплывом.
export function Phone({ segs, bg, dur, sendAt, lines = [] }) {
  const f = useCurrentFrame();
  const rise = ez.out(clamp01((f - 2) / 34));
  const out = kf(f, dur - 16, dur, 0, 1, ez.in);
  const W = SCR_W + BEZ * 2, H = SCR_H + BEZ * 2;
  let acc = 40;
  const parts = segs.map(([a, b], i) => { const at = i === 0 ? 0 : acc - 8; const len = (b - a) + (i === 0 ? 40 : 8); acc = (i === 0 ? 40 : acc) + (b - a); return { at, len, from: i === 0 ? a - 40 : a - 8, i }; });
  return (
    <AbsoluteFill>
      <Backdrop take={bg.take} from={bg.from} blur={22} veil={0.32} zoom={1.12} dur={dur} />
      {lines.map((ln, i) => (
        <Sequence key={'l' + i} from={ln.at} durationInFrames={ln.dur} layout="none">
          <div style={{ position: 'absolute', left: 150, top: 0, bottom: 0, display: 'flex', flexDirection: 'column', justifyContent: 'center' }}>
            <Words text={ln.text} size={84} at={0} out={ln.dur - 16} stagger={4} />
            {ln.sub && <div style={{ marginTop: 22 }}><Words text={ln.sub} size={34} weight={540} color={MUTED} tracking={-0.01} at={12} out={ln.dur - 16} stagger={2} /></div>}
          </div>
        </Sequence>
      ))}
      <div style={{ position: 'absolute', left: 1300 - W / 2, top: (1080 - H) / 2 + (1 - rise) * 760 + out * 40, width: W, height: H, borderRadius: 64, opacity: 1 - out,
        background: 'linear-gradient(145deg, #3a4148, #0f1316 40%, #1d2328)', boxShadow: '0 50px 110px rgba(13,18,23,0.42), 0 0 0 1.5px rgba(255,255,255,0.18) inset, 0 0 0 3px #7d878f' , transform: `rotate(${(1 - rise) * 4}deg) scale(${1 + 0.06 * ez.inOut(clamp01(f / dur))})` }}>
        <div style={{ position: 'absolute', left: BEZ, top: BEZ, width: SCR_W, height: SCR_H, borderRadius: 52, overflow: 'hidden', background: '#eef3f4' }}>
          <StatusBar />
          <div style={{ position: 'absolute', left: 0, top: BAR_H, width: SCR_W, height: PAGE_H, overflow: 'hidden' }}>
            {parts.map((p) => (
              <Sequence key={p.i} from={p.at} durationInFrames={p.len} layout="none">
                <SegFade len={p.len} first={p.i === 0}>
                  <OffthreadVideo src={staticFile('takes/client_phone.mp4')} startFrom={Math.max(0, p.from)} muted style={{ width: SCR_W, height: PAGE_H }} />
                </SegFade>
              </Sequence>
            ))}
          </div>
          <div style={{ position: 'absolute', left: '50%', top: 11, width: 118, height: 34, marginLeft: -59, borderRadius: 20, background: '#05070a' }} />
        </div>
      </div>
      {sendAt != null && <Flyer f={f - sendAt - 4} x0={1300 - W / 2 + BEZ + 300 * PS} y0={(1080 - H) / 2 + BEZ + BAR_H + 795 * PS} />}
    </AbsoluteFill>
  );
}
// заявка улетает с телефона к менеджеру: лаймовая точка со следом
function Flyer({ f, x0, y0 }) {
  if (f < 0 || f > 30) return null;
  const pts = [];
  for (let i = 0; i < 9; i++) {
    const k = ez.in(clamp01((f - i * 1.3) / 24));
    if (f - i * 1.3 < 0) continue;
    const x = x0 + (2050 - x0) * k, y = y0 + (-160 - y0) * k - Math.sin(Math.PI * k) * 120;
    pts.push(<div key={i} style={{ position: 'absolute', left: x - 22 + i * 1.5, top: y - 22 + i * 1.5, width: 44 - i * 3, height: 44 - i * 3, borderRadius: '50%', background: LIME, opacity: (1 - i / 9) * 0.9, boxShadow: i === 0 ? '0 0 40px 14px rgba(200,242,90,0.75)' : 'none' }} />);
  }
  return <>{pts}</>;
}
function SegFade({ len, first, children }) {
  const f = useCurrentFrame();
  const o = first ? 1 : kf(f, 0, 8, 0, 1, ez.soft);
  return <div style={{ position: 'absolute', inset: 0, opacity: o }}>{children}</div>;
}

/* ------------------------------------------------------------------ числа */

// разряды — отдельными блоками с отступом: тонкий пробел шрифт почти не показывает
const Groups = ({ n }) => String(Math.round(n)).replace(/\B(?=(\d{3})+(?!\d))/g, ' ').split(' ').map((g, i) => <span key={i} style={{ marginLeft: i ? '0.2em' : 0 }}>{g}</span>);

// Большое число по центру: удар, число собирается из размытия, лаймовая черта.
export function BigNum({ value, unit, text, sub, bg, dur }) {
  const f = useCurrentFrame();
  const k = ez.out(clamp01(f / 26));
  const inO = kf(f, 0, 8, 0, 1, ez.soft), outO = kf(f, dur - 14, dur, 1, 0, ez.soft);
  const shown = value * (0.965 + 0.035 * ez.out(clamp01(f / 40)));
  const u = ez.inOut(clamp01((f - 14) / 22));
  return (
    <AbsoluteFill style={{ opacity: inO }}>
      <Backdrop take={bg.take} from={bg.from} blur={30} veil={0.46} dur={dur} />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', opacity: outO }}>
        <div style={{ position: 'relative', fontFamily: FONT, fontWeight: 760, fontSize: 230, letterSpacing: '-0.045em', color: INK, fontFeatureSettings: '"tnum" 1', transform: `scale(${1.1 - 0.1 * k})`, filter: k < 0.999 ? `blur(${(1 - k) * 16}px)` : undefined, opacity: k }}>
          <span style={{ position: 'absolute', left: '0.02em', right: '0.02em', bottom: '0.1em', height: '0.13em', borderRadius: '0.05em', background: LIME, transform: `rotate(-1.4deg) scaleX(${u})`, transformOrigin: '0 50%' }} />
          <span style={{ position: 'relative' }}><Groups n={shown} /><span style={{ marginLeft: '0.25em' }}>{unit}</span></span>
        </div>
        <div style={{ marginTop: 18 }}><Words text={text} size={60} weight={650} align="center" at={20} stagger={3} out={dur - 18} /></div>
        {sub && <div style={{ marginTop: 18 }}><Words text={sub} size={32} weight={520} color={MUTED} tracking={-0.01} align="center" at={34} stagger={2} out={dur - 18} /></div>}
      </AbsoluteFill>
    </AbsoluteFill>
  );
}

// Карточка цифры: значение крупно, подпись, мелкая сноска. Число набирается счётчиком.
export function Stat({ value, text, sub, bg, dur }) {
  const f = useCurrentFrame();
  const inO = kf(f, 0, 10, 0, 1, ez.soft), outO = kf(f, dur - 12, dur, 1, 0, ez.soft);
  const k = ez.out(clamp01(f / 34));
  const num = value.match(/\d+(?:[ \u00a0]\d{3})*(?:,\d+)?/);
  let shown = value;
  if (num) {
    const raw = num[0].replace(/[ \u00a0]/g, '');
    const target = parseFloat(raw.replace(',', '.'));
    const dec = (raw.split(',')[1] || '').length;
    const cur = (target * k).toFixed(dec).replace('.', ',');
    shown = value.replace(num[0], cur);
  }
  const u = ez.inOut(clamp01((f - 16) / 22));
  return (
    <AbsoluteFill style={{ opacity: inO }}>
      <Backdrop take={bg.take} from={bg.from} blur={36} veil={0.55} dur={dur} drift={0.02} />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center', opacity: outO }}>
        <div style={{ position: 'relative', fontFamily: FONT, fontWeight: 760, fontSize: 210, letterSpacing: '-0.045em', color: INK, fontFeatureSettings: '"tnum" 1', transform: `translateY(${(1 - ez.out(clamp01(f / 22))) * 40}px)`, opacity: ez.out(clamp01(f / 16)) }}>
          <span style={{ position: 'absolute', left: '0.02em', right: '0.02em', bottom: '0.1em', height: '0.13em', borderRadius: '0.05em', background: LIME, transform: `rotate(-1.4deg) scaleX(${u})`, transformOrigin: '0 50%' }} />
          <span style={{ position: 'relative' }}>{shown}</span>
        </div>
        <div style={{ marginTop: 14 }}><Words text={text} size={58} weight={650} align="center" at={12} stagger={3} out={dur - 16} /></div>
        {sub && <div style={{ marginTop: 18 }}><Words text={sub} size={32} weight={520} color={MUTED} tracking={-0.01} align="center" at={26} stagger={2} out={dur - 16} /></div>}
      </AbsoluteFill>
    </AbsoluteFill>
  );
}

/* ------------------------------------------------------------------ финал */

export function Final({ bg, dur }) {
  const f = useCurrentFrame();
  const inO = kf(f, 0, 16, 0, 1, ez.soft);
  const k = ez.out(clamp01((f - 6) / 34));
  const u = ez.inOut(clamp01((f - 24) / 26));
  const fadeBlack = kf(f, dur - 40, dur, 0, 1, ez.soft);
  return (
    <AbsoluteFill style={{ opacity: inO }}>
      <Backdrop take={bg.take} from={bg.from} blur={44} veil={0.58} zoom={1.06} drift={0.05} dur={dur} />
      <AbsoluteFill style={{ alignItems: 'center', justifyContent: 'center' }}>
        <div style={{ position: 'relative', fontFamily: FONT, fontWeight: 760, fontSize: 196, letterSpacing: '-0.05em', color: INK, opacity: k, transform: `translateY(${(1 - k) * 30}px)`, filter: k < 0.999 ? `blur(${(1 - k) * 14}px)` : undefined }}>
          <span style={{ position: 'absolute', left: '0.01em', width: '66%', bottom: '0.03em', height: '0.075em', borderRadius: '0.04em', background: '#a9dc2e', transform: `rotate(-2deg) scaleX(${u})`, transformOrigin: '0 50%' }} />
          <span style={{ position: 'relative' }}>Насквозь</span>
        </div>
        <div style={{ marginTop: 34 }}><Words text="команда *Кызылту*" size={58} weight={650} align="center" at={40} stagger={4} /></div>
        <div style={{ marginTop: 26 }}><Words text="GENESIS Hackathon 2026 · кейс KSM «Стекло → деньги → клиент»" size={28} weight={520} color={MUTED} tracking={-0.005} align="center" at={60} stagger={1} /></div>
      </AbsoluteFill>
      <AbsoluteFill style={{ background: '#0d1217', opacity: fadeBlack }} />
    </AbsoluteFill>
  );
}
