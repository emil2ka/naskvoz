// Трейлер целиком: слои монтажного листа (edit.js) по порядку, звук — один сведённый файл (audio/mix.py).
import React from 'react';
import { AbsoluteFill, Sequence, Audio, staticFile } from 'remotion';
import { EDIT } from './edit.js';
import { TakeVideo, Fade, Caption, Pill } from './lib.jsx';
import { TitleCard, Phone, BigNum, Stat, Final } from './blocks.jsx';

export const TRAILER_FRAMES = EDIT.frames;

function Layer({ l }) {
  switch (l.type) {
    case 'shot': return <Fade dur={l.dur} fadeIn={l.fadeIn} fadeOut={l.fadeOut}><TakeVideo take={l.take} from={l.from} cam={l.cam} /></Fade>;
    case 'caption': return <Caption text={l.text} sub={l.sub} side={l.side} y={l.y} dur={l.dur} />;
    case 'pill': return <Pill text={l.text} sub={l.sub} side={l.side} dur={l.dur} />;
    case 'card': return <TitleCard text={l.text} sub={l.sub} bg={l.bg} dur={l.dur} />;
    case 'phone': return <Phone segs={l.segs} bg={l.bg} dur={l.dur} sendAt={l.sendAt} lines={l.lines} />;
    case 'bignum': return <BigNum {...l} />;
    case 'stat': return <Stat {...l} />;
    case 'final': return <Final bg={l.bg} dur={l.dur} />;
    default: return null;
  }
}

// Порядок слоёв: кадры снизу, поверх — заставки и числа, сверху — титры.
const ORDER = { shot: 0, card: 1, phone: 1, bignum: 1, stat: 1, final: 1, caption: 2, pill: 2 };

export function Trailer({ from = 0, to = EDIT.frames, audio = true }) {
  const layers = [...EDIT.layers].sort((a, b) => ORDER[a.type] - ORDER[b.type] || a.at - b.at);
  return (
    <AbsoluteFill style={{ backgroundColor: '#0d1217' }}>
      {layers.filter((l) => l.at < to && l.at + l.dur > from).map((l, i) => (
        <Sequence key={i} from={l.at - from} durationInFrames={l.dur} layout="none">
          <AbsoluteFill><Layer l={l} /></AbsoluteFill>
        </Sequence>
      ))}
      {audio && <Audio src={staticFile('mix.wav')} startFrom={from} />}
    </AbsoluteFill>
  );
}
