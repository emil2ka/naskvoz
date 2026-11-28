#!/bin/bash
# Сборка трейлера из снятых дублей: сводка дублей → звуковой лист → сведение → рендер → мастер 1080p → копия 720p ≤ 20 МБ.
set -e
cd "$(dirname "$0")"
node tools/takes_index.mjs
node tools/audio_events.mjs
out/venv/bin/python audio/mix.py
# Remotion отдаёт кадры JPEG (полный диапазон яркости) — сначала почти без потерь, потом мастер в стандартном диапазоне
npx remotion render src/index.jsx Trailer out/render_raw.mp4 --codec h264 --crf 10 --audio-codec aac --audio-bitrate 256k
ffmpeg -y -loglevel error -i out/render_raw.mp4 -vf "scale=in_range=full:in_color_matrix=bt601,format=gbrp,scale=out_range=tv:out_color_matrix=bt709,format=yuv420p" \
  -c:v libx264 -preset slow -crf 16 -profile:v high -level 4.2 -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 \
  -c:a copy -movflags +faststart out/naskvoz-trailer-1080p.mp4
# копия для мессенджеров: 1280×720, 30 к/с, два прохода примерно под 19 МБ
DUR=$(ffprobe -v error -show_entries format=duration -of csv=p=0 out/naskvoz-trailer-1080p.mp4)
VB=$(python3 -c "print(int((18.4*8*1024*1024/float('$DUR') - 128000)/1000))")
ffmpeg -y -loglevel error -i out/naskvoz-trailer-1080p.mp4 -vf "scale=1280:720:flags=lanczos,fps=30" -c:v libx264 -preset slow -b:v ${VB}k -pass 1 -passlogfile out/x264pass -an -f mp4 /dev/null
ffmpeg -y -loglevel error -i out/naskvoz-trailer-1080p.mp4 -vf "scale=1280:720:flags=lanczos,fps=30" -c:v libx264 -preset slow -b:v ${VB}k -maxrate $((VB*2))k -bufsize $((VB*2))k \
  -pass 2 -passlogfile out/x264pass -pix_fmt yuv420p -color_range tv -colorspace bt709 -color_primaries bt709 -color_trc bt709 -c:a aac -b:a 128k -movflags +faststart out/naskvoz-trailer-720p.mp4
rm -f out/x264pass*
ls -la out/naskvoz-trailer-*.mp4
