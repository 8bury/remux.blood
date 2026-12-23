#!/usr/bin/env bash
# Runs every check. It needs Blood, Python 3 and ffmpeg (see clips.sh), and leaves its files in
# .cache. Set BLOOD to use another Blood compiler. The whole run takes about a minute and a half.
set -euo pipefail
cd "$(dirname "$0")/.."
blood=${BLOOD:-blood}
$blood --all-errors check </dev/null
$blood test </dev/null
$blood lint </dev/null
mkdir -p .cache/out .cache/work
$blood build tools.main -o .cache/out/tools </dev/null
$blood build examples.main -o .cache/out/convert </dev/null
bash scripts/clips.sh .cache/clips
clips=(.cache/clips/*.{mkv,webm,mp4,mov,m4a})
tool=.cache/out/tools

python3 scripts/demux.py $tool "${clips[@]}"
bash scripts/seek.sh $tool "${clips[@]}"
python3 scripts/remux.py $tool .cache/work/mkv .cache/clips/*.mkv &
mkv=$!
python3 scripts/remux.py $tool .cache/work/mp4 .cache/clips/*.{webm,mp4,mov,m4a} &
wait $!
wait $mkv
python3 scripts/parts.py $tool .cache/work/parts "${clips[@]}"
python3 scripts/damage.py $tool .cache/work/damage "${DAMAGED:-2000}" "${SEED:-$RANDOM}" "${clips[@]}"

.cache/out/convert .cache/clips/h264-aac.mkv .cache/work/converted.mp4
count() { ffprobe -v error -count_frames -show_entries stream=codec_name,nb_read_frames -of csv "$1"; }
ffmpeg -nostdin -v error -xerror -i .cache/work/converted.mp4 -f null -
[ "$(count .cache/clips/h264-aac.mkv)" = "$(count .cache/work/converted.mp4)" ]
echo "example: good"
echo "all checks passed"
