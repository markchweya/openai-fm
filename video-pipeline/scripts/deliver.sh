#!/usr/bin/env bash
# Transcode the finished renders into smaller files you can actually move around.
#
#   ./scripts/deliver.sh            # 1080p upload copies  -> output/deliver/
#   ./scripts/deliver.sh review     # 720p review copies, much smaller
#
# The masters keep full grain at a high bitrate, which is right for a YouTube
# upload but awkward to email or attach. This re-encodes them once.
set -euo pipefail
cd "$(dirname "$0")/.."

MODE="${1:-upload}"
OUT=output/deliver
mkdir -p "$OUT"

if [[ "$MODE" == "review" ]]; then
  VF_H="scale=-2:720"; VF_V="scale=-2:1280"; CRF=30; RATE=2M
else
  VF_H="scale=-2:1080"; VF_V="scale=-2:1920"; CRF=26; RATE=5M
fi

enc() {  # enc <in> <out> <scale-filter>
  local in="$1" out="$2" vf="$3"
  [[ -f "$in" ]] || return 0
  ffmpeg -y -v error -i "$in" -vf "$vf" \
    -c:v libx264 -preset medium -crf "$CRF" -tune grain \
    -maxrate "$RATE" -bufsize "$(( ${RATE%M} * 2 ))M" \
    -c:a aac -b:a 160k -movflags +faststart "$out"
  printf '  %-52s %s\n' "$(basename "$out")" "$(du -h "$out" | cut -f1)"
}

echo "== $MODE copies -> $OUT"
for f in output/*.mp4; do
  [[ -e "$f" ]] || continue
  enc "$f" "$OUT/$(basename "${f%.mp4}")_${MODE}.mp4" "$VF_H"
done
for f in output/cuts/*.mp4; do
  [[ -e "$f" ]] || continue
  enc "$f" "$OUT/$(basename "${f%.mp4}")_${MODE}.mp4" "$VF_V"
done
echo "done"
