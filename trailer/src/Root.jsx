import React from 'react';
import { Composition } from 'remotion';
import { Trailer, TRAILER_FRAMES } from './Trailer.jsx';
import { EDIT } from './edit.js';

// Trailer — весь ролик. Остальные — куски для проверки по разделам (те же слои, без пересборки).
const S = EDIT.sections;
const parts = [['Open', 0, S.cut], ['Cut', S.cut, S.client], ['Client', S.client, S.ai], ['Ai', S.ai, S.month], ['Month', S.month, S.numbers], ['Numbers', S.numbers, S.end]];

export const Root = () => (
  <>
    <Composition id="Trailer" component={Trailer} durationInFrames={TRAILER_FRAMES} fps={60} width={1920} height={1080} />
    {parts.map(([id, a, b]) => (
      <Composition key={id} id={id} component={Trailer} durationInFrames={b - a} fps={60} width={1920} height={1080} defaultProps={{ from: a, to: b, audio: false }} />
    ))}
  </>
);
