#!/usr/bin/env bash
# Build "No Fourth Floor" Episode 01 end to end.
#
#   ./run_all.sh              full build. Narration uses the free Edge TTS voice
#                             (en-US-AndrewNeural) — no API key needed. Stills use
#                             gpt-image-1 when OPENAI_API_KEY is set, otherwise
#                             placeholder slates are rendered with a warning.
#   ./run_all.sh --preview    placeholder voice AND frames, fast encode — offline.
#
# Stages are idempotent: existing TTS clips, frames, bed elements and shot
# renders are reused, so re-runs only rebuild what's missing. To replace
# placeholder assets with real ones:
#   rm -rf assets/tts assets/frames assets/render assets/render_preview
# and run again without --preview.
set -euo pipefail
cd "$(dirname "$0")"

TTS_MODE=""
IMG_MODE=""
FLAG=""
if [[ "${1:-}" == "--preview" ]]; then
  TTS_MODE="--placeholder"
  IMG_MODE="--placeholder"
  FLAG="--preview"
else
  if ! command -v edge-tts >/dev/null; then
    echo "edge-tts is not installed. Run: pip install edge-tts" >&2
    exit 1
  fi
  if [[ -z "${OPENAI_API_KEY:-}" ]]; then
    echo "NOTE: OPENAI_API_KEY is not set — narration will be real (Edge TTS)," >&2
    echo "      but stills will be placeholder slates until you provide a key." >&2
    IMG_MODE="--placeholder"
  fi
fi

mkdir -p assets output

echo "== 1/5 parse script -> manifest"
python3 scripts/parse_script.py script/episode01.md assets/manifest.json script/episode01.overrides.json

echo "== 2/5 narration (TTS)"
python3 scripts/tts.py assets/manifest.json assets/tts $TTS_MODE

echo "== 3/5 stills"
python3 scripts/images.py assets/manifest.json assets/frames $IMG_MODE

echo "== 4/5 audio bed"
python3 scripts/audiobed.py assets/bed

echo "== 5/5 assemble"
python3 scripts/assemble.py assets/manifest.json assets output $FLAG

echo
echo "Outputs in video-pipeline/output/:"
ls -lh output/*.mp4 output/cuts/*.mp4 2>/dev/null || true
