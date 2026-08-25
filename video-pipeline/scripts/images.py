#!/usr/bin/env python3
"""Generate one still frame per image shot, plus the three thumbnail bases.

Usage: python3 images.py <manifest.json> <out_dir> [--placeholder]

Real mode calls the OpenAI Images API (gpt-image-1) with a shared CCTV style
prefix plus the per-shot prompt from the overrides (falling back to the [V]
cue text). The heavy CCTV treatment — desaturation, green cast, grain,
vignette, timestamp — is applied later in ffmpeg, so prompts ask for clean,
dim, naturalistic frames. Existing files are skipped.

--placeholder renders dark slates with the shot label so assembly can be
validated without an API key.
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


def gen_placeholder(label, sublabel, out_path, w=1536, h=1024):
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (w, h), (14, 16, 14))
    d = ImageDraw.Draw(img)
    # faint floor/wall hint so the frame reads as "a room" at a glance
    d.polygon([(0, h), (w, h), (int(w * 0.72), int(h * 0.58)), (int(w * 0.28), int(h * 0.58))],
              fill=(22, 25, 22))
    d.line([(int(w * 0.28), int(h * 0.58)), (int(w * 0.72), int(h * 0.58))], fill=(38, 44, 38), width=2)
    d.text((w // 2, int(h * 0.42)), label, fill=(70, 82, 70), anchor="mm")
    d.text((w // 2, int(h * 0.48)), sublabel[:80], fill=(46, 54, 46), anchor="mm")
    img.save(out_path)


def main():
    manifest_path, out_dir = sys.argv[1], sys.argv[2]
    placeholder = "--placeholder" in sys.argv
    with open(manifest_path) as f:
        manifest = json.load(f)
    os.makedirs(out_dir, exist_ok=True)

    if not placeholder and "OPENAI_API_KEY" not in os.environ:
        sys.exit("OPENAI_API_KEY is not set. Export it, or run with --placeholder.")

    done = skipped = 0
    for shot in manifest["shots"]:
        if shot["type"] != "image":
            continue
        out_path = os.path.join(out_dir, f"{shot['id']}.png")
        if os.path.exists(out_path):
            skipped += 1
            continue
        prompt = STYLE_PREFIX + shot.get("prompt", shot["visual"])
        if placeholder:
            gen_placeholder(shot["id"], shot["visual"], out_path)
        else:
            gen_openai(prompt, out_path)
        done += 1
        print(f"  {shot['id']} {'[placeholder]' if placeholder else ''} {shot['visual'][:60]}")

    for thumb in manifest.get("thumbnails", []):
        out_path = os.path.join(out_dir, f"{thumb['name']}.png")
        if os.path.exists(out_path):
            skipped += 1
            continue
        if placeholder:
            gen_placeholder(thumb["name"], thumb["text"], out_path)
        else:
            gen_openai(thumb["prompt"], out_path)
        done += 1
        print(f"  {thumb['name']}")
    print(f"images: {done} generated, {skipped} already present")


if __name__ == "__main__":
    main()
