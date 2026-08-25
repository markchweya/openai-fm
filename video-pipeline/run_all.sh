#!/usr/bin/env bash
# Build "No Fourth Floor" Episode 01 end to end.
#
#   ./run_all.sh              full quality (requires OPENAI_API_KEY for TTS + images)
#   ./run_all.sh --preview    placeholder voice/frames, fast encode — no API key needed
#
# Stages are idempotent: existing TTS clips, frames, bed elements and shot
# renders are reused, so re-runs only rebuild what's missing. To go from a
# preview to the real thing: export OPENAI_API_KEY, then
#   rm -rf assets/tts assets/frames assets/render assets/render_preview
# and run again without --preview.
set -euo pipefail
cd "$(dirname "$0")"

MODE=""
FLAG=""
if [[ "${1:-}" == "--preview" ]]; then
  MODE="--placeholder"
  FLAG="--preview"
elif [[ -z "${OPENAI_API_KEY:-}" ]]; then
  echo "OPENAI_API_KEY is not set. Export it, or run: ./run_all.sh --preview" >&2
  exit 1
fi

mkdir -p assets output

echo "== 1/5 parse script -> manifest"
python3 scripts/parse_script.py script/episode01.md assets/manifest.json script/episode01.overrides.json

echo "== 2/5 narration (TTS)"
python3 scripts/tts.py assets/manifest.json assets/tts $MODE

echo "== 3/5 stills"
python3 scripts/images.py assets/manifest.json assets/frames $MODE

echo "== 4/5 audio bed"
python3 scripts/audiobed.py assets/bed

echo "== 5/5 assemble"
python3 scripts/assemble.py assets/manifest.json assets output $FLAG

echo
echo "Outputs in video-pipeline/output/:"
ls -lh output/*.mp4 output/cuts/*.mp4 2>/dev/null || true
