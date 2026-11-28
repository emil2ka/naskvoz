// Сводка дублей для монтажа: кадры, метки, щелчки (без покадрового времени) → src/takes.gen.js.
import { readdirSync, readFileSync, writeFileSync } from 'node:fs';
import { join, dirname } from 'node:path';
import { fileURLToPath } from 'node:url';
const HERE = dirname(fileURLToPath(import.meta.url));
const dir = join(HERE, '..', 'out', 'public', 'takes');
const out = {};
for (const f of readdirSync(dir).filter((x) => x.endsWith('.json'))) {
  const m = JSON.parse(readFileSync(join(dir, f), 'utf8'));
  out[m.name] = { frames: m.frames, w: m.w, h: m.h, marks: Object.fromEntries(m.marks.map((x) => [x.label, x.frame])), clicks: m.clicks || [] };
}
writeFileSync(join(HERE, '..', 'src', 'takes.gen.js'), '// Создано tools/takes_index.mjs из out/public/takes/*.json — не править руками.\nexport const TAKES = ' + JSON.stringify(out, null, 1) + ';\n');
console.log(Object.entries(out).map(([k, v]) => `${k}: ${v.frames} кадров, метки ${JSON.stringify(v.marks)}, щелчки ${JSON.stringify(v.clicks)}`).join('\n'));
