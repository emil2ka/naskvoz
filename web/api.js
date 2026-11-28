// Связь с сервером (python3 run.py). Без сервера экраны читают запасные файлы из data/api/.
// Сервера нет (сайт на хостинге) — после первого же 404 сразу идём к запасным файлам, без лишних запросов.
let noServer = false;
export async function getJSON(name) {
  // health спрашиваем у сервера всегда: на сайте сервера нет, но AI-менеджер там есть (функция Vercel /api/health)
  for (const url of [noServer && name !== 'health' ? null : '/api/' + name, 'data/api/' + name + '.json']) {
    if (!url) continue;
    try {
      const r = await fetch(url, { cache: 'no-store' });
      if (r.ok && (r.headers.get('content-type') || '').includes('json')) return await r.json();
      if (r.status === 404 && url.startsWith('/api/')) noServer = true;
    } catch { /* следующий источник */ }
  }
  return null;
}

export async function post(name, body) {
  let r;
  try {
    r = await fetch('/api/' + name, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body || {}) });
  } catch {
    throw new Error('Сервер не отвечает. Запустите программу командой python3 run.py');
  }
  const j = await r.json().catch(() => null);
  if (!j) throw new Error('Сервер не запущен: откройте программу через python3 run.py');
  if (!r.ok || j.ok === false) throw new Error(j.error || 'Сервер вернул ошибку');
  return j;
}

// Скачать текст как файл.
export function download(name, text) {
  const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(new Blob([text], { type: 'text/csv;charset=utf-8' })), download: name });
  document.body.append(a); a.click(); a.remove();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
