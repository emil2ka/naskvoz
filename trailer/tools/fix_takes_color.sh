#!/bin/bash
# Разово: дубли, снятые до исправления, хранили цвета снимков JPEG (матрица BT.601) с пометкой BT.709.
# Переводим в настоящий BT.709: YUV(601) → RGB → YUV(709), диапазон ограниченный.
set -e
cd "$(dirname "$0")/../out/public/takes"
for t in "$@"; do
  ffmpeg -y -loglevel error -i "$t.mp4" -vf "scale=in_range=tv:in_color_matrix=bt601,format=gbrp,scale=out_range=tv:out_color_matrix=bt709,format=yuv420p" \
    -c:v libx264 -preset medium -crf 11 -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -movflags +faststart "$t.709.mp4"
  mv "$t.709.mp4" "$t.mp4"
  echo "  $t: BT.709"
done
