#!/usr/bin/env python3
"""Assemble the episode: timeline -> CCTV shot renders -> audio mix -> master + TikTok cuts.

Usage: python3 assemble.py <manifest.json> <assets_dir> <out_dir> [--preview] [--skip-cuts] [--skip-thumbs]

assets_dir must contain tts/L*.wav (tts.py), frames/S*.png (images.py) and
bed/*.wav (audiobed.py). Renders land in <out_dir>; intermediates under
<assets_dir>/render/.

Treatment per the production spec: fixed 4:3 frame pillarboxed in 16:9,
desaturated with a faint green cast, ~15% temporal grain, vignette, burned
timestamp top-right (always running; frozen only on the floor-four corridor),
camera label top-left, hard cuts only. Pauses are laid in exactly as written
— narration clips are placed on the timeline individually, never
concatenated, so [P n] means n seconds of bed with no voice.
"""

import json
import math
import os
import random
import subprocess
import sys

FPS = 24
SR = 48000
MONO = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf"
MONO_BOLD = "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf"
BASE_EPOCH = 1770940800  # arbitrary night; only %H:%M:%S is burned

LEAD_IN = 1.0        # bed/visual before the first line of a shot
LINE_GAP = 0.9       # default gap between lines when no [P] is written
TAIL = 1.3           # minimum air after the last line before the cut
SILENCE_TAIL = 0.4   # cut happens this long after a "kill everything" starts


def run(cmd, **kw):
    subprocess.run(cmd, check=True, **kw)


def ffprobe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", path], check=True, capture_output=True, text=True)
    return float(out.stdout.strip())


def clock_epoch(clock):
    h, m, s = (int(x) for x in clock.split(":"))
    return BASE_EPOCH + h * 3600 + m * 60 + s


def dt_escape(text):
    return text.replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\\\'").replace("%", "\\%")


# ---------------------------------------------------------------- timeline

def build_timeline(manifest, tts_dir):
    """Assign absolute start/end to every shot and event. Returns (shots, extras)."""
    mute_windows = []
    clank_events = []
    t = 0.0
    for shot in manifest["shots"]:
        shot["start"] = t
        local = LEAD_IN if any(e["kind"] == "line" for e in shot["events"]) else 0.0
        prev_kind = None
        ended_in_silence = None
        for ev in shot["events"]:
            if ev["kind"] == "line":
                if prev_kind == "line":
                    local += LINE_GAP
                ev["dur"] = ffprobe_duration(os.path.join(tts_dir, ev["id"] + ".wav"))
                ev["start"] = t + local
                local += ev["dur"]
                prev_kind = "line"
            elif ev["kind"] == "pause":
                local += ev["seconds"]
                prev_kind = "pause"
            elif ev["kind"] == "audio":
                ev["start"] = t + local
                if ev.get("silence"):
                    mute_windows.append((t + local, t + local + ev["silence"]))
                    ended_in_silence = ev["silence"]
                if ev.get("clank"):
                    clank_events.append((t + local + 0.4, 0.9))
                prev_kind = "audio"
            elif ev["kind"] == "txt":
                ev["local_start"] = local + 0.3
                prev_kind = "txt"
        has_lines = any(e["kind"] == "line" for e in shot["events"])
        if ended_in_silence is not None and has_lines:
            # "kill everything" after the last line: cut to black right after
            dur = local + SILENCE_TAIL
        elif has_lines:
            dur = max(shot["hold"], local + TAIL)
        else:
            dur = shot["hold"]
        if shot["type"] == "black" and "silence" in shot["visual"].lower():
            mute_windows.append((t, t + dur))
        shot["dur"] = round(dur, 3)
        t = round(t + dur, 3)
    return manifest["shots"], {"total": t, "mutes": mute_windows, "clank_events": clank_events}


# ---------------------------------------------------------------- video

def txt_overlay_filters(shot, geom):
    """drawtext entries for [TXT] events, in shot-local time, pre-pillarbox coords."""
    W, H, fs = geom
    out = []
    for ev in shot["events"]:
        if ev["kind"] != "txt":
            continue
        if ev.get("lines"):
            t0 = ev["local_start"]
            for i, line in enumerate(ev["lines"]):
                at = t0 + i * 2.4
                out.append(
                    f"drawtext=fontfile={MONO}:text='{dt_escape(line)}'"
                    f":fontcolor=0xcfd8cf:fontsize={int(fs * 1.25)}"
                    f":x=(w-tw)/2:y={int(H * 0.32) + i * int(fs * 2.2)}"
                    f":alpha='min(1,max(0,(t-{at:.2f})/0.8))'")
        else:
            text = ev["text"]
            if ": " in text and text.lower().startswith(("fade in", "on screen")):
                text = text.split(": ", 1)[1]
            out.append(
                f"drawtext=fontfile={MONO}:text='{dt_escape(text)}'"
                f":fontcolor=0xb8c4b8:fontsize={fs}"
                f":x={int(W * 0.04)}:y=h-{int(H * 0.09)}"
                f":alpha='min(1,max(0,(t-0.8)/1.5))'")
    return out


def shot_filter(shot, vertical, preview):
    """Full -filter_complex chain for one shot, written to a script file by caller."""
    scale = 0.5 if preview else 1.0
    if vertical:
        W, H = int(1080 * scale), int(1920 * scale)
        cw, ch = W, H
        pad = None
        ts_fs, cam_fs = int(H * 0.023), int(H * 0.019)
    else:
        H = int(1080 * scale)
        cw, ch = int(1440 * scale), H          # 4:3 active region
        W = int(1920 * scale)
        pad = (W - cw) // 2
        ts_fs, cam_fs = int(H * 0.032), int(H * 0.026)

    f = []
    if shot["type"] == "black":
        f.append(f"[0:v]scale={W}:{H},setsar=1[base]")
        chain = ["[base]null"]
        chain += txt_overlay_filters(shot, (W, H, cam_fs))
        f.append(",".join(chain) + ",fps=%d,format=yuv420p[v]" % FPS)
        return ";".join(f)

    grain = 8 if preview else 13
    steps = [
        f"[0:v]scale={cw}:{ch}:force_original_aspect_ratio=increase",
        f"crop={cw}:{ch}",
        "eq=saturation=0.22:contrast=1.05:brightness=-0.02",
        "colorbalance=gm=0.05:gh=0.03",
        "vignette=angle=PI/4.2",
        f"noise=alls={grain}:allf=t+u",
    ]
    if shot.get("flicker"):
        steps.append(
            "eq=eval=frame:brightness='-0.14*(between(mod(t\\,2.6)\\,0\\,0.12)"
            "+between(mod(t\\,2.6)\\,0.24\\,0.36)+between(mod(t\\,2.6)\\,0.48\\,0.6))'")
    if shot.get("fade_in"):
        steps.append(f"fade=t=in:st=0:d={shot['fade_in']}")

    if shot.get("cam"):
        if shot.get("freeze_clock"):
            ts_text = f"text='{shot['clock'].replace(':', chr(92) + ':')}'"
        else:
            ts_text = ("text='%{pts\\:gmtime\\:" + str(clock_epoch(shot["clock"]))
                       + "\\:%H\\\\\\:%M\\\\\\:%S}'")
        steps.append(
            f"drawtext=fontfile={MONO}:{ts_text}:fontcolor=0xd6ddd6@0.9"
            f":fontsize={ts_fs}:x=w-tw-{int(ch * 0.03)}:y={int(ch * 0.025)}")
        steps.append(
            f"drawtext=fontfile={MONO}:text='{dt_escape(shot['cam'])}':fontcolor=0xd6ddd6@0.8"
            f":fontsize={cam_fs}:x={int(ch * 0.03)}:y={int(ch * 0.025)}")

    steps += txt_overlay_filters(shot, (cw, ch, cam_fs))
    if pad:
        steps.append(f"pad={W}:{H}:{pad}:0:black")
    steps.append(f"fps={FPS},format=yuv420p[v]")
    return ",".join(steps)


def render_shot(shot, frames_dir, render_dir, vertical=False, preview=False,
                duration=None, tag=""):
    dur = duration if duration is not None else shot["dur"]
    out = os.path.join(render_dir, f"{'v' if vertical else ''}seg{tag}_{shot['id']}.ts")
    if os.path.exists(out):
        return out
    script = out + ".filter"
    with open(script, "w") as fh:
        fh.write(shot_filter(shot, vertical, preview))
    if shot["type"] == "black":
        src = ["-f", "lavfi", "-i", f"color=c=black:s=64x64:r={FPS}:d={dur:.3f}"]
    else:
        src = ["-loop", "1", "-framerate", str(FPS), "-t", f"{dur:.3f}",
               "-i", os.path.join(frames_dir, shot["id"] + ".png")]
    # Temporal grain makes every frame unique, so inter-frame prediction buys
    # almost nothing and the bitrate runs away. -tune grain plus a capped rate
    # keeps the texture without producing multi-hundred-megabyte segments.
    crf, preset = ("30", "veryfast") if preview else ("24", "medium")
    rate = "4M" if preview else "10M"
    run(["ffmpeg", "-y", "-v", "error"] + src +
        ["-filter_complex_script", script, "-map", "[v]",
         "-c:v", "libx264", "-preset", preset, "-crf", crf,
         "-tune", "grain", "-maxrate", rate, "-bufsize", "20M",
         "-g", str(FPS * 2), "-t", f"{dur:.3f}", "-f", "mpegts", out])
    return out


def concat_ts(segments, out_path, audio=None, trim=None, afade_out=None):
    lst = out_path + ".list"
    with open(lst, "w") as fh:
        for seg in segments:
            fh.write(f"file '{os.path.abspath(seg)}'\n")
    cmd = ["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst]
    if audio:
        cmd += ["-i", audio]
    af = f"afade=t=out:st={afade_out:.2f}:d=0.8" if afade_out else "anull"
    if trim:
        # audio is already pre-trimmed to the cut span; trim only the video
        ss, to = trim
        cmd += ["-filter_complex",
                f"[0:v]trim=start={ss:.3f}:end={to:.3f},setpts=PTS-STARTPTS[v];[1:a]{af}[a]",
                "-map", "[v]", "-map", "[a]", "-c:a", "aac", "-b:a", "192k",
                "-c:v", "libx264", "-preset", "medium", "-crf", "24",
                "-tune", "grain", "-maxrate", "10M", "-bufsize", "20M"]
    elif audio:
        cmd += ["-filter_complex", f"[1:a]{af}[a]", "-map", "0:v", "-map", "[a]",
                "-c:a", "aac", "-b:a", "192k", "-c:v", "copy"]
    else:
        cmd += ["-c:v", "copy"]
    cmd += ["-movflags", "+faststart", "-shortest", out_path]
    run(cmd)


# ---------------------------------------------------------------- audio

VOICE_FX = {
    "stairwell": "aecho=0.5:0.35:70|130:0.3|0.18,",
    "elevator": "lowpass=f=7500,",
}

BED_RECIPES = {
    # name -> list of (loop_file, volume)
    "black": [("hum.wav", 0.5)],
    "elevator": [("elevator.wav", 1.0)],
    "office": [("hum.wav", 1.0), ("buzz.wav", 1.0)],
    "corridor": [("hum.wav", 1.0), ("buzz.wav", 0.6)],
    "exterior": [("hum.wav", 0.35), ("rain.wav", 1.0)],
    "stairwell": [("stairwell.wav", 1.0)],
    "air": [("air.wav", 1.0)],
    "hum_low": [("hum_low.wav", 1.0), ("buzz.wav", 0.5)],
    "stairwell_double": [("stairwell.wav", 1.0)],
}


def build_voice(shots, total, tts_dir, out_path):
    inputs, filters, labels = [], [], []
    idx = 0
    for shot in shots:
        fx = VOICE_FX.get(shot["profile"], "")
        for ev in shot["events"]:
            if ev["kind"] != "line":
                continue
            inputs += ["-i", os.path.join(tts_dir, ev["id"] + ".wav")]
            ms = int(ev["start"] * 1000)
            filters.append(
                f"[{idx}:a]aresample={SR},aformat=channel_layouts=mono,"
                f"highpass=f=90,lowpass=f=9500,{fx}adelay={ms}|{ms}[u{idx}]")
            labels.append(f"[u{idx}]")
            idx += 1
    filters.append("".join(labels) + f"amix=inputs={idx}:normalize=0,apad=whole_dur={total:.3f}[v]")
    script = out_path + ".filter"
    with open(script, "w") as fh:
        fh.write(";".join(filters))
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-filter_complex_script", script, "-map", "[v]",
         "-t", f"{total:.3f}", "-ar", str(SR), "-ac", "1", out_path])


def build_bed(shots, extras, bed_dir, work_dir, out_path):
    # 1) per-shot segments from the loop elements
    seg_paths = []
    for shot in shots:
        recipe = BED_RECIPES[shot.get("bed", shot["profile"] if shot["profile"] in BED_RECIPES else "corridor")]
        seg = os.path.join(work_dir, f"bed_{shot['id']}.wav")
        seg_paths.append(seg)
        if os.path.exists(seg):
            continue
        offset = shot["start"] % 55.0
        inputs, parts, labels = [], [], []
        for i, (fname, vol) in enumerate(recipe):
            inputs += ["-stream_loop", "-1", "-i", os.path.join(bed_dir, fname)]
            parts.append(f"[{i}:a]atrim=start={offset:.2f}:duration={shot['dur']:.3f},"
                         f"asetpts=PTS-STARTPTS,volume={vol}[b{i}]")
            labels.append(f"[b{i}]")
        extra = ""
        if shot.get("bed") == "stairwell_double":
            # the same room tone, half a second behind itself
            parts.append(f"[b0]asplit[b0a][b0b];[b0b]adelay=500|500,volume=0.45[dbl]")
            labels = ["[b0a]", "[dbl]"] + labels[1:]
        n = len(labels)
        parts.append("".join(labels) + f"amix=inputs={n}:normalize=0[a]")
        run(["ffmpeg", "-y", "-v", "error"] + inputs +
            ["-filter_complex", ";".join(parts), "-map", "[a]",
             "-t", f"{shot['dur']:.3f}", "-ar", str(SR), "-ac", "1", seg])
    lst = os.path.join(work_dir, "bed.list")
    with open(lst, "w") as fh:
        for p in seg_paths:
            fh.write(f"file '{os.path.abspath(p)}'\n")
    run(["ffmpeg", "-y", "-v", "error", "-f", "concat", "-safe", "0", "-i", lst,
         "-c", "copy", out_path])


def subsonic_windows(shots):
    """(start, end, mode) for the low tone: a slow build through the mid-story
    turn, then a constant low presence through the log act."""
    by_id = {s["id"]: s for s in shots}
    wins = []
    if "S14" in by_id and "S16" in by_id:
        s16 = by_id["S16"]
        kill = next((e["start"] for e in s16["events"]
                     if e["kind"] == "audio" and e.get("silence")), s16["start"] + s16["dur"])
        wins.append((by_id["S14"]["start"], kill, "build"))
    if "S19" in by_id and "S23" in by_id:
        wins.append((by_id["S19"]["start"], by_id["S23"]["start"], "hold"))
    return wins


def build_mix(shots, extras, bed_dir, work_dir, out_path, bed_path, voice_path):
    total = extras["total"]
    inputs = ["-i", bed_path, "-i", voice_path]
    parts, fx_labels = [], ["[0:a]"]
    idx = 2

    for (t0, t1, mode) in subsonic_windows(shots):
        inputs += ["-stream_loop", "-1", "-i", os.path.join(bed_dir, "subsonic.wav")]
        dur = t1 - t0
        ms = int(t0 * 1000)
        if mode == "build":
            vol = f"volume='min(1,t/{dur:.2f})*0.9':eval=frame"
        else:
            vol = "volume=0.45"
        parts.append(f"[{idx}:a]atrim=duration={dur:.3f},{vol},"
                     f"afade=t=out:st={max(0, dur - 1):.2f}:d=1,adelay={ms}|{ms}[sub{idx}]")
        fx_labels.append(f"[sub{idx}]")
        idx += 1

    # irregular distant clanks, 40-90 s apart, never inside a mute window or the
    # floor-four corridor; explicit script clanks come in louder
    rng = random.Random(41)
    mutes = extras["mutes"]
    air_spans = [(s["start"], s["start"] + s["dur"]) for s in shots if s.get("bed") == "air"]
    clanks = list(extras["clank_events"])
    t = rng.uniform(40, 90)
    while t < total - 10:
        if not any(a - 4 < t < b + 2 for a, b in mutes + air_spans):
            clanks.append((t, rng.uniform(0.25, 0.5)))
        t += rng.uniform(40, 90)
    for ct, cv in clanks:
        inputs += ["-i", os.path.join(bed_dir, "clank.wav")]
        ms = int(ct * 1000)
        parts.append(f"[{idx}:a]volume={cv:.2f},adelay={ms}|{ms}[c{idx}]")
        fx_labels.append(f"[c{idx}]")
        idx += 1

    mix = "".join(fx_labels) + f"amix=inputs={len(fx_labels)}:normalize=0,apad=whole_dur={total:.3f}"
    if mutes:
        cond = "+".join(f"between(t,{a:.3f},{b:.3f})" for a, b in mutes)
        mix += f",volume=0:enable='{cond}'"
    parts.append(mix + "[fx]")
    parts.append(f"[fx][1:a]amix=inputs=2:normalize=0,alimiter=limit=0.9,"
                 f"aformat=channel_layouts=stereo[a]")
    script = out_path + ".filter"
    with open(script, "w") as fh:
        fh.write(";".join(parts))
    run(["ffmpeg", "-y", "-v", "error"] + inputs +
        ["-filter_complex_script", script, "-map", "[a]",
         "-t", f"{total:.3f}", "-ar", str(SR), out_path])


# ---------------------------------------------------------------- cuts & thumbs

def line_span(shots, line_id):
    for s in shots:
        for ev in s["events"]:
            if ev.get("id") == line_id:
                return s, ev
    raise KeyError(line_id)


def render_cut(name, cut, shots, frames_dir, render_dir, mix_path, out_path, preview):
    s0, ev0 = line_span(shots, cut["start_line"])
    s1, ev1 = line_span(shots, cut["end_line"])
    t0 = max(s0["start"], ev0["start"] - 1.0)
    t1 = min(ev1["start"] + ev1["dur"] + 1.8, s1["start"] + s1["dur"])
    involved = [s for s in shots if s["start"] + s["dur"] > t0 and s["start"] < t1]
    segs = [render_shot(s, frames_dir, render_dir, vertical=True, preview=preview, tag=name)
            for s in involved]
    base = involved[0]["start"]
    atrim = os.path.join(render_dir, f"cutaudio_{name}.wav")
    run(["ffmpeg", "-y", "-v", "error", "-ss", f"{t0:.3f}", "-to", f"{t1:.3f}",
         "-i", mix_path, atrim])
    concat_ts(segs, out_path, audio=atrim, trim=(t0 - base, t1 - base),
              afade_out=max(0.0, (t1 - t0) - 1.0))


def render_thumbs(manifest, frames_dir, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    for th in manifest.get("thumbnails", []):
        src = os.path.join(frames_dir, th["name"] + ".png")
        if not os.path.exists(src):
            continue
        out = os.path.join(out_dir, th["name"] + ".png")
        vf = ("scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,"
              "eq=saturation=0.22:contrast=1.06:brightness=-0.02,colorbalance=gm=0.05:gh=0.03,"
              "vignette=angle=PI/4.2,noise=alls=10:allf=u,"
              f"drawtext=fontfile={MONO_BOLD}:text='{dt_escape(th['text'])}'"
              ":fontcolor=0xe8eee8:borderw=6:bordercolor=black@0.85:fontsize=150"
              ":x=(w-tw)/2:y=h-th-90")
        run(["ffmpeg", "-y", "-v", "error", "-i", src, "-vf", vf,
             "-frames:v", "1", "-update", "1", out])
        print(f"  thumb {th['name']}")


# ---------------------------------------------------------------- main

def main():
    manifest_path, assets, out_dir = sys.argv[1], sys.argv[2], sys.argv[3]
    preview = "--preview" in sys.argv
    with open(manifest_path) as f:
        manifest = json.load(f)
    tts_dir = os.path.join(assets, "tts")
    frames_dir = os.path.join(assets, "frames")
    bed_dir = os.path.join(assets, "bed")
    render_dir = os.path.join(assets, "render_preview" if preview else "render")
    os.makedirs(render_dir, exist_ok=True)
    os.makedirs(out_dir, exist_ok=True)
    base = manifest.get("output_basename", "episode")

    shots, extras = build_timeline(manifest, tts_dir)
    total = extras["total"]
    with open(os.path.join(out_dir, "timeline.json"), "w") as f:
        json.dump({"total": total, "shots": [
            {"id": s["id"], "start": s["start"], "dur": s["dur"], "section": s["section"]}
            for s in shots], **extras}, f, indent=2)
    print(f"timeline: {total / 60:.1f} min over {len(shots)} shots")

    print("audio: voice + bed + mix")
    voice_path = os.path.join(render_dir, "voice.wav")
    bed_path = os.path.join(render_dir, "bed.wav")
    mix_path = os.path.join(render_dir, "mix.wav")
    build_voice(shots, total, tts_dir, voice_path)
    build_bed(shots, extras, bed_dir, render_dir, bed_path)
    build_mix(shots, extras, bed_dir, render_dir, mix_path, bed_path, voice_path)

    print("video: rendering shots")
    segs = []
    for s in shots:
        segs.append(render_shot(s, frames_dir, render_dir, preview=preview))
        print(f"  {s['id']} {s['dur']:.1f}s")
    master = os.path.join(out_dir, f"{base}{'_preview' if preview else ''}.mp4")
    concat_ts(segs, master, audio=mix_path)
    print(f"master: {master}")

    if "--skip-cuts" not in sys.argv:
        cuts_dir = os.path.join(out_dir, "cuts")
        os.makedirs(cuts_dir, exist_ok=True)
        for name, cut in manifest.get("cuts", {}).items():
            out = os.path.join(cuts_dir, f"{base}_{name}_{cut['label']}{'_preview' if preview else ''}.mp4")
            render_cut(name, cut, shots, frames_dir, render_dir, mix_path, out, preview)
            print(f"  cut {name} -> {out}")

    if "--skip-thumbs" not in sys.argv:
        render_thumbs(manifest, frames_dir, os.path.join(out_dir, "thumbs"))
    print("done")


if __name__ == "__main__":
    main()
