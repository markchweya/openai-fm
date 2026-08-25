#!/usr/bin/env python3
"""Generate one still frame per image shot, plus the three thumbnail bases.

Usage: python3 images.py <manifest.json> <out_dir> [--procedural|--openai]

Default (--procedural) draws each shot with scenes.py: hospital corridors in
one-point perspective, the eleven-button elevator panel, stairwell landings,
the monitor bank. No API key, no network, deterministic — so the four
button-panel shots come out pixel-identical, which the repeated framing needs.

--openai calls the Images API (gpt-image-1) instead, using the per-shot
prompt from the overrides, for photoreal stills. Either way the CCTV
treatment — desaturation, green cast, grain, vignette, timestamp — is applied
later in ffmpeg, so prompts and scenes both stay clean and dim.

Existing files are skipped, so you can mix: render everything procedurally,
delete the few frames you want photoreal, and re-run with --openai.
"""

import base64
import json
import os
import sys
import urllib.request

API_URL = "https://api.openai.com/v1/images/generations"

STYLE_PREFIX = (
    "A single still frame from a fixed security camera in an aging regional hospital at night. "
    "Slightly high vantage point, wide fixed lens, mundane institutional realism, dim practical "
    "lighting, muted colors, no people anywhere, nothing dramatic staged in frame, photographic. "
)


def gen_openai(prompt, out_path, size="1536x1024"):
    body = json.dumps({
        "model": "gpt-image-1",
        "prompt": prompt,
        "size": size,
        "quality": "high",
        "n": 1,
    }).encode()
    req = urllib.request.Request(API_URL, data=body, headers={
        "Authorization": f"Bearer {os.environ['OPENAI_API_KEY']}",
        "Content-Type": "application/json",
    })
    with urllib.request.urlopen(req, timeout=300) as resp:
        data = json.loads(resp.read())
    png = base64.b64decode(data["data"][0]["b64_json"])
    with open(out_path, "wb") as f:
        f.write(png)


def gen_procedural(spec, out_path):
    """Draw the shot with scenes.py. `spec` is the shot or thumbnail dict."""
    import scenes
    scene = spec.get("scene")
    if not scene:
        raise SystemExit(
            f"{spec.get('id', spec.get('name'))} has no \"scene\" key — add one in "
            f"episode01.overrides.json (options: {', '.join(sorted(scenes.SCENES))})")
    scenes.render(scene, out_path, **spec.get("scene_args", {}))


def main():
    manifest_path, out_dir = sys.argv[1], sys.argv[2]
    use_openai = "--openai" in sys.argv
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    with open(manifest_path) as f:
        manifest = json.load(f)
    os.makedirs(out_dir, exist_ok=True)

    if use_openai and "OPENAI_API_KEY" not in os.environ:
        sys.exit("OPENAI_API_KEY is not set. Export it, or drop --openai to draw "
                 "the frames procedurally.")
    mode = "openai" if use_openai else "procedural"

    done = skipped = 0
    for shot in manifest["shots"]:
        if shot["type"] != "image":
            continue
        out_path = os.path.join(out_dir, f"{shot['id']}.png")
        if os.path.exists(out_path):
            skipped += 1
            continue
        if use_openai:
            gen_openai(STYLE_PREFIX + shot.get("prompt", shot["visual"]), out_path)
        else:
            gen_procedural(shot, out_path)
        done += 1
        print(f"  {shot['id']} [{mode}] {shot['visual'][:58]}")

    for thumb in manifest.get("thumbnails", []):
        out_path = os.path.join(out_dir, f"{thumb['name']}.png")
        if os.path.exists(out_path):
            skipped += 1
            continue
        if use_openai:
            gen_openai(thumb["prompt"], out_path)
        else:
            gen_procedural(thumb, out_path)
        done += 1
        print(f"  {thumb['name']} [{mode}]")
    print(f"images: {done} generated, {skipped} already present")


if __name__ == "__main__":
    main()
