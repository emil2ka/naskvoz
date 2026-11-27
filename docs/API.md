# Сервер «Насквозь»: договор между движками и экранами

Один процесс на стандартной библиотеке Python 3: отдаёт папку `web/` и отвечает на запросы `/api/…`.
Запуск: `python3 run.py` (порт 8765, открывает браузер; `--port N`, `--no-browser`).

Рабочие данные лежат в `work/` (при первом запуске туда копируются открытые данные из `data/PACK_for_teams`).
Все ответы — JSON в UTF-8. Ошибка: `{"ok": false, "error": "понятный текст по-русски"}` и код 400.
Деньги — целые тенге, доли — числа от 0 до 1, размеры — миллиметры.

## Чтение

| Запрос | Ответ |
|---|---|
| `GET /api/health` | `{"ok": true, "busy": null, "cutting_ready": true, "copilot": {"model": "claude-haiku-5-5", "ready": true, "error": null}}` — `copilot.ready: false` и `error` с текстом, если нет пакета `anthropic` или ключа `ANTHROPIC_API_KEY` |
| `GET /api/stock` | `{"materials": {id: {"name", "price", "thick", "temp"}}, "stock": [{"id", "material", "L", "W", "age", "defect", "rack", "cell", "place"}], "total_value": 1458940}` |
| `GET /api/cutting` | последний раскрой, форма ниже; если ещё не считали — посчитать на текущих данных |
| `GET /api/clients` | `{"picks": [{"app_id", "client_id", "type", "group", "past", "days", "complaint", "manager", "sum", "score", "reason", "message"}], "base_rate": 0.426, "n": 700}` — 25 заявок, `reason` — одна фраза, почему клиент вернётся, `message` — готовый текст напоминания |
| `GET /api/managers` | `{"managers": [{"id": "M1", "n", "reply_min", "conversion", "returned", "avg_check", "complaints", "discounts"}], "insight": "одна фраза", "dialogs": [{"id", "client", "manager", "verdict": "OK"/"ERROR", "said", "correct", "item"}]}` |
| `GET /api/sale` | `{"cards": [{"remnant_id", "title", "price_tg", "description", "target_buyer", "top3_buyers"}], "buyers": [{"name", "city", "category", "url", "why", "score"}]}` |
| `GET /api/vitrina` | то же, что сейчас в `web/data/vitrina.json`: `{"materials", "free": [{"id", "mat", "L", "W", "age", "defect", "rack", "cell", "new", "price", "pct"}], "products"}`; `free` — остатки, не занятые в последнем раскрое |

Раскрой:

```json
{"coverage": 0.5914, "money": 1020407, "parts_total": 298, "parts_from_stock": 202, "errors": 0,
 "bound": 0.5996, "seconds": 25,
 "remnants": [{"id": "R007", "material": "clear-4", "name": "Стекло 4 мм прозрачное", "L": 1890, "W": 1120,
               "place": "Стеллаж A, ячейка 7",
               "parts": [{"id": "P0012", "order": "O005", "x": 5, "y": 5, "w": 650, "h": 510, "rot": 0, "type": "зеркало"}]}],
 "new_parts": [{"id": "P0002", "order": "O002", "material": "mirror-4", "L": 1600, "W": 1090}]}
```

`x`, `y` — левый верхний угол детали внутри остатка, `w`, `h` — размеры уже с учётом поворота (как видит `validate.py`).

## Действия

| Запрос | Тело | Ответ |
|---|---|---|
| `POST /api/find` | `{"text": "серое 8 мм, 500×500"}` | `{"ok": true, "request": {"material", "w", "h"}, "remnant": {…как в /api/stock…} или null, "price": 5000, "saving": 5000, "reply": "текст ассистента", "remind": [{"client_id", "type", "past", "days", "complaint"}]}` |
| `POST /api/assistant` | `{"question": "…"}` | `{"answer": "…", "type": "price/sheet/compute/hardware/rule/unknown", "numbers": [числа из базы и посчитанные из них], "sources": [{"id", "name", "prices": [{"label", "value"}]}], "rule": {"id", "text"} или null, "base": "источник базы"}` — только по базе знаний |
| `POST /api/copilot` | `{"messages": [{"role": "user"/"assistant", "content": "текст"}], "brief": false}` | AI-менеджер (Claude Haiku 5.5): поток `application/x-ndjson`, по событию на строку — `step`, `action`, `card`, `text`, `done` или `error`; `brief: true` — «Утро менеджера», 3–5 дел на сегодня. Поля событий и карточек — в `docs/COPILOT.md` |
| `POST /api/stock/add` | `{"material", "L", "W", "defect": 0}` (место можно не указывать: первая свободная ячейка) | `{"ok": true, "remnant": {…}}` |
| `POST /api/stock/remove` | `{"id": "R017"}` | `{"ok": true}` |
| `POST /api/upload` | `{"kind": "stock" / "orders" / "questions" / "applications" / "dialogs", "csv": "текст файла"}` | `{"ok": true, "rows": 200}` — файл проверяется по заголовкам, рабочая копия заменяется |
| `POST /api/cutting/run` | `{"seconds": 30}` | раскрой в форме выше (ждём ответа, экран показывает ожидание) |
| `POST /api/closed-run` | `{"stock": csv, "orders": csv, "questions": csv, "applications": csv, "dialogs": csv}` | `{"ok": true, "dir": "closed_run", "files": {"solution.csv": "текст", "sale_cards.csv": "…", "answers.csv": "…", "picks.csv": "…", "verdicts.csv": "…"}, "summary": {"coverage", "errors", "answers", "picks", "verdicts", "seconds"}}` — файлы также пишутся в папку `closed_run/` в корне проекта |
| `POST /api/reset` | `{}` | вернуть в `work/` открытые данные |

## Запасные файлы без сервера

`python3 engine/export_static.py` пишет ответы на запросы чтения в `web/data/api/`:
`stock.json`, `cutting.json`, `clients.json`, `managers.json`, `sale.json`, `vitrina.json`.
Экраны сначала спрашивают сервер, а если его нет — читают эти файлы.
