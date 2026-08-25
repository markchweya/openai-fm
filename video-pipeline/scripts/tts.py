#!/usr/bin/env python3
"""Generate one narration WAV per line from the manifest.

Usage: python3 tts.py <manifest.json> <out_dir> [--placeholder]

The engine comes from the manifest's voice block ("engine": "edge" or
"openai"). The default is Microsoft Edge TTS (voice en-US-AndrewNeural) via
the edge-tts package — free, no API key. The OpenAI Speech API engine (the
one this repo demos) is kept as an alternative; it needs OPENAI_API_KEY but
supports per-line delivery instructions, which Edge does not.

One request per narration line so the pauses can be laid in exactly during
assembly. Clips that already exist are skipped, so a partial run resumes
for free.

--placeholder uses espeak-ng (or timed silence) so the full assembly can be
validated end-to-end offline. Swap in real clips by re-running without the
flag after deleting the placeholder WAVs.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request

API_URL = "https://api.openai.com/v1/audio/speech"
PIPELINE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def iter_lines(manifest):
    for shot in manifest["shots"]:
        for ev in shot["events"]:
            if ev["kind"] == "line":
                yield shot, ev


def synth_openai(text, out_path, voice_cfg, instructions):
    body = json.dumps({
        "model": voice_cfg.get("model", "gpt-4o-mini-tts"),
        "voice": voice_cfg.get("voice", "ash"),
        "speed": voice_cfg.get("speed", 1.0),
        "input": text,
        "instructions": instructions,
        "response_format": "wav",
    }).encode()
    req = urllib.request.Request(API_URL, data=body, headers={
        "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = resp.read()
    with open(out_path, "wb") as f:
        f.write(data)


def synth_piper(text, out_path, voice_cfg, line_cfg=None):
    """Piper — a local neural TTS. No API key, no network once the voice is on disk.

    length_scale slows the read (the guard is tired, not brisk) and can be
    raised per line for the few beats the script marks as slower.
    """
    line_cfg = line_cfg or {}
    model = voice_cfg.get("model", "assets/voices/en-us-ryan-high.onnx")
    if not os.path.isabs(model):
        model = os.path.join(PIPELINE_ROOT, model)
    if not os.path.exists(model):
        raise SystemExit(
            f"piper voice not found: {model}\n"
            "Fetch one, e.g.:\n"
            "  mkdir -p assets/voices && cd assets/voices && curl -L -O \\\n"
            "    https://github.com/rhasspy/piper/releases/download/v0.0.2/"
            "voice-en-us-ryan-high.tar.gz && tar xzf voice-en-us-ryan-high.tar.gz")
    cmd = ["piper", "-m", model, "-f", out_path,
           "--length_scale", str(line_cfg.get("length_scale",
                                              voice_cfg.get("length_scale", 1.0))),
           "--noise_scale", str(voice_cfg.get("noise_scale", 0.667)),
           "--noise_w", str(voice_cfg.get("noise_w", 0.8)),
           "--sentence_silence", str(voice_cfg.get("sentence_silence", 0.2))]
    cfg = model + ".json"
    if os.path.exists(cfg):
        cmd += ["-c", cfg]
    subprocess.run(cmd, input=text.encode(), check=True, capture_output=True, timeout=300)


def synth_edge(text, out_path, voice_cfg):
    """Microsoft Edge TTS (free, keyless) via the edge-tts CLI."""
    cmd = ["edge-tts",
           "--voice", voice_cfg.get("voice", "en-US-AndrewNeural"),
           "--rate=" + voice_cfg.get("rate", "-10%"),
           "--pitch=" + voice_cfg.get("pitch", "+0Hz"),
           "--text", text]
    if os.environ.get("HTTPS_PROXY"):
        cmd += ["--proxy", os.environ["HTTPS_PROXY"]]
    with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tmp:
        tmp_mp3 = tmp.name
    try:
        last_err = None
        for attempt in range(3):
            try:
                subprocess.run(cmd + ["--write-media", tmp_mp3],
                               check=True, capture_output=True, timeout=120)
                break
            except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as e:
                last_err = e
                time.sleep(2 * (attempt + 1))
        else:
            detail = getattr(last_err, "stderr", b"") or b""
            raise RuntimeError(
                "edge-tts failed after 3 attempts (is speech.platform.bing.com "
                "reachable from this network?): " + detail.decode(errors="replace")[-300:])
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-i", tmp_mp3,
                        "-ar", "48000", "-ac", "1", out_path], check=True)
    finally:
        if os.path.exists(tmp_mp3):
            os.unlink(tmp_mp3)


def synth_placeholder(text, out_path):
    try:
        subprocess.run(
            ["espeak-ng", "-v", "en-us+m3", "-s", "135", "-p", "35", "-w", out_path, text],
            check=True, capture_output=True)
    except (FileNotFoundError, subprocess.CalledProcessError):
        dur = max(1.0, len(text.split()) / (140 / 60.0))
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
                        "-i", f"anullsrc=r=24000:cl=mono:d={dur:.2f}", out_path], check=True)


def main():
    manifest_path, out_dir = sys.argv[1], sys.argv[2]
    placeholder = "--placeholder" in sys.argv
    with open(manifest_path) as f:
        manifest = json.load(f)
    os.makedirs(out_dir, exist_ok=True)

    voice_cfg = manifest.get("voice", {})
    engine = voice_cfg.get("engine", "piper")
    base_instructions = voice_cfg.get("instructions", "Flat, tired, matter-of-fact.")

    if not placeholder and engine == "openai" and "OPENAI_API_KEY" not in os.environ:
        sys.exit("OPENAI_API_KEY is not set. Export it, switch the voice engine "
                 "to \"piper\", or run with --placeholder.")

    done = skipped = 0
    for shot, ev in iter_lines(manifest):
        out_path = os.path.join(out_dir, f"{ev['id']}.wav")
        if os.path.exists(out_path):
            skipped += 1
            continue
        if placeholder:
            synth_placeholder(ev["text"], out_path)
        elif engine == "piper":
            synth_piper(ev["text"], out_path, voice_cfg, ev)
        elif engine == "edge":
            synth_edge(ev["text"], out_path, voice_cfg)
        else:
            instructions = base_instructions
            if ev.get("instructions"):
                instructions = base_instructions + " For this line specifically: " + ev["instructions"]
            synth_openai(ev["text"], out_path, voice_cfg, instructions)
        done += 1
        print(f"  {ev['id']} ({shot['id']}) {'[placeholder]' if placeholder else '[' + engine + ']'} {ev['text'][:60]}")
    print(f"tts: {done} generated, {skipped} already present")


if __name__ == "__main__":
    main()
