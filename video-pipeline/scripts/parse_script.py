#!/usr/bin/env python3
"""Parse an episode script (markdown with [V]/[A]/[P]/[TXT] cues) into a shot manifest.

Usage: python3 parse_script.py <script.md> <manifest.json> [overrides.json]

The manifest is the single source of truth for every downstream stage
(tts.py, images.py, audiobed.py, assemble.py). Cue grammar:

  `[V] ...`   new shot (or CUT TO BLACK). "Hold N seconds" sets the minimum hold.
  `[A] ...`   audio note, attached at its position in the current shot.
  `[P n]`     pause of n seconds between narration lines.
  `[TXT] ...` on-screen text; italic-only paragraphs that immediately follow
              (until the next cue) are additional typed lines.
  plain paragraphs = narration, attached to the current shot.

Timeline sections end at "## SECONDARY TIKTOK CUTS".
"""

import json
import re
import sys

TIMELINE_END = "SECONDARY TIKTOK CUTS"

CUE_RE = re.compile(r"^`\[(V|A|P|TXT)\s*([^\]]*)\]\s*(.*?)`?\s*$")
HOLD_RE = re.compile(r"[Hh]old\s+(\d+(?:\.\d+)?)\s*seconds?|(?<![:\d])(\d+(?:\.\d+)?)\s*seconds?")
SECTION_RE = re.compile(r"^##\s+([^#].*?)(?:\s+—\s+[\d:–\-\.]+)?\s*$")

# Location profile drives the audio bed + camera label defaults.
PROFILE_KEYWORDS = [
    ("stairwell", "stairwell"),
    ("landing", "stairwell"),
    ("elevator", "elevator"),
    ("button panel", "elevator"),
    ("exterior", "exterior"),
    ("parking lot", "exterior"),
    ("security office", "office"),
    ("monitor", "office"),
    ("log book", "office"),
    ("filing cabinet", "office"),
    ("corridor", "corridor"),
    ("floor plan", "corridor"),
]

CAM_DEFAULTS = {
    "elevator": "CAM 04",
    "exterior": "CAM 01",
    "office": "CAM 02",
    "corridor": "CAM 09",
    "stairwell": "CAM 11",
    "black": "",
}


def strip_emphasis(text: str) -> str:
    text = re.sub(r"\*{1,2}([^*]+)\*{1,2}", r"\1", text)
    return text.strip()


def is_italic_only(par: str) -> bool:
    return bool(re.fullmatch(r"\*[^*]+\*\.?", par.strip()))


def extract_hold(text: str):
    m = HOLD_RE.search(text)
    if not m:
        return None
    return float(m.group(1) or m.group(2))


def profile_for(visual: str) -> str:
    v = visual.lower()
    for kw, prof in PROFILE_KEYWORDS:
        if kw in v:
            return prof
    return "corridor"


def parse(md_text: str) -> dict:
    lines = md_text.splitlines()
    shots = []
    current = None
    section = ""
    line_no = 0
    shot_no = 0
    pending_txt = False  # absorbing italic lines after a [TXT] cue
    markers = {}

    def new_shot(visual: str, is_black: bool):
        nonlocal current, shot_no
        shot_no += 1
        hold = extract_hold(visual)
        prof = "black" if is_black else profile_for(visual)
        current = {
            "id": f"S{shot_no:02d}",
            "section": section,
            "type": "black" if is_black else "image",
            "visual": visual,
            "hold": hold if hold is not None else (2.0 if is_black else 12.0),
            "profile": prof,
            "cam": CAM_DEFAULTS.get(prof, ""),
            "events": [],
        }
        shots.append(current)

    # timeline starts at the first section after the production spec
    start = 0
    for idx, ln in enumerate(lines):
        if ln.strip().upper().startswith("## COLD OPEN"):
            start = idx
            break

    i = start
    while i < len(lines):
        raw = lines[i].rstrip()
        i += 1
        stripped = raw.strip()
        if not stripped or stripped == "---":
            continue

        if "PRIMARY TIKTOK CUT" in stripped:
            key = "cutA_end" if "END" in stripped else "cutA_start"
            markers[key] = {"shot": current["id"] if current else None,
                            "after_event": len(current["events"]) if current else 0}
            pending_txt = False
            continue

        m = SECTION_RE.match(stripped)
        if m:
            name = m.group(1).strip()
            if TIMELINE_END in name.upper() or name.upper().startswith(("TITLE", "THUMBNAIL", "SERIES")):
                break
            if not name.startswith("★"):
                section = name
            pending_txt = False
            continue

        if stripped.startswith("#") or stripped.startswith("**"):
            continue

        cm = CUE_RE.match(stripped)
        if cm:
            kind, arg, body = cm.group(1), cm.group(2).strip(), cm.group(3).strip()
            pending_txt = False
            if kind == "V":
                text = (arg + " " + body).strip()
                new_shot(text, "CUT TO BLACK" in text.upper() or text.upper().startswith("FADE") and "BLACK" in text.upper())
            elif kind == "A":
                text = (arg + " " + body).strip()
                ev = {"kind": "audio", "note": text}
                low = text.lower()
                if "kill everything" in low or "cut all audio" in low or "full silence" in low:
                    dur = extract_hold(text)
                    ev["silence"] = dur if dur else 1.0
                if "clank" in low:
                    ev["clank"] = True
                if current:
                    current["events"].append(ev)
            elif kind == "P":
                secs = float(arg) if arg else 1.0
                if current:
                    current["events"].append({"kind": "pause", "seconds": secs})
            elif kind == "TXT":
                text = (arg + " " + body).strip()
                if current:
                    current["events"].append({"kind": "txt", "text": strip_emphasis(text), "lines": []})
                pending_txt = text.endswith(":")
            continue

        # plain paragraph: gather continuation lines until blank/cue
        par = [stripped]
        while i < len(lines) and lines[i].strip() and not lines[i].strip().startswith("`") \
                and not lines[i].strip().startswith("#") and lines[i].strip() != "---":
            par.append(lines[i].strip())
            i += 1
        par_text = " ".join(par)

        if pending_txt and is_italic_only(par_text) and current:
            for ev in reversed(current["events"]):
                if ev["kind"] == "txt":
                    ev["lines"].append(strip_emphasis(par_text))
                    break
            continue
        pending_txt = False

        if current is None:
            # narration before any [V]: start on black
            new_shot("CUT TO BLACK (implicit)", True)
        line_no += 1
        current["events"].append({
            "kind": "line",
            "id": f"L{line_no:03d}",
            "text": strip_emphasis(par_text),
            "raw": par_text,
        })

    title = ""
    for ln in lines:
        if ln.startswith("# "):
            title = ln[2:].strip()
            break

    return {"title": title, "shots": shots, "markers": markers}


def find_line(shots, substring):
    for s in shots:
        for ev in s["events"]:
            if ev["kind"] == "line" and substring.lower() in ev["text"].lower():
                return ev["id"]
    raise SystemExit(f"cut anchor not found: {substring!r}")


def build_cuts(manifest):
    shots = manifest["shots"]
    cuts = {
        "cutA": {  # primary — mid-story turn
            "label": "primary",
            "start_line": find_line(shots, "Here's the part I've thought about the most"),
            "end_line": find_line(shots, "your body will do the job whether or not"),
        },
        "cutB": {  # cold open verbatim
            "label": "cold-open",
            "start_line": find_line(shots, "The hospital has eleven floors"),
            "end_line": find_line(shots, "twelve landings"),
        },
        "cutC": {
            "label": "skipped-number",
            "start_line": find_line(shots, "when a building skips a floor"),
            "end_line": find_line(shots, "And twelve landings in the stairwell"),
        },
        "cutD": {
            "label": "log-book",
            "start_line": find_line(shots, "There are eleven references"),
            "end_line": find_line(shots, "Four fine."),
        },
    }
    manifest["cuts"] = cuts


def apply_overrides(manifest, overrides):
    by_id = {s["id"]: s for s in manifest["shots"]}
    for sid, patch in overrides.get("shots", {}).items():
        if sid in by_id:
            by_id[sid].update(patch)
    lines = {}
    for s in manifest["shots"]:
        for ev in s["events"]:
            if ev["kind"] == "line":
                lines[ev["id"]] = ev
    for lid, patch in overrides.get("lines", {}).items():
        if lid in lines:
            lines[lid].update(patch)
    for k, v in overrides.items():
        if k not in ("shots", "lines"):
            manifest[k] = v


def main():
    src, dst = sys.argv[1], sys.argv[2]
    with open(src) as f:
        manifest = parse(f.read())
    build_cuts(manifest)
    if len(sys.argv) > 3:
        with open(sys.argv[3]) as f:
            apply_overrides(manifest, json.load(f))
    with open(dst, "w") as f:
        json.dump(manifest, f, indent=2)
    n_lines = sum(1 for s in manifest["shots"] for e in s["events"] if e["kind"] == "line")
    words = sum(len(e["text"].split()) for s in manifest["shots"] for e in s["events"] if e["kind"] == "line")
    print(f"{len(manifest['shots'])} shots, {n_lines} narration lines, {words} words")


if __name__ == "__main__":
    main()
