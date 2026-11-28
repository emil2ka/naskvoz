#!/bin/bash
# Все дубли подряд на своём сервере (порт 8774, свой --work): склад сбрасывается перед дублями, которые его меняют.
# Для дубля «клиент» нужна публичная ссылка: POST /api/public/start (скрипт сам её включает и ждёт).
set -e
cd "$(dirname "$0")/.."
API=${NASKVOZ_URL:-http://127.0.0.1:8774}/api
reset() { curl -s -X POST $API/reset -H 'Content-Type: application/json' -d '{}' > /dev/null; }
only=${1:-all}
run() { [ "$only" = all ] || [ "$only" = "$1" ]; }
if run hall;   then reset; node capture/take_hall.mjs; fi
if run cut;    then reset; node capture/take_cut.mjs; fi
if run ai;     then reset; node capture/take_ai.mjs ai 'Что делать со старыми зеркалами?'; fi
if run month;  then reset; node capture/take_month.mjs; python3 capture/retime.py month month_fast "0:1,300:1,420:5,1600:5,1700:2.5,1900:2.5,1960:1"; fi
if run client; then
  reset
  curl -s -X POST $API/public/start -H 'Content-Type: application/json' -d '{}' > /dev/null
  for i in $(seq 1 30); do sleep 2; curl -s $API/public | grep -q '"reachable": true' && break; done
  node capture/take_client.mjs
fi
reset
echo "все дубли сняты"
