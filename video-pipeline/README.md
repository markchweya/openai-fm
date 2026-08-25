# No Fourth Floor — video pipeline

Builds Episode 01 ("The Counting") of *I Work the Night Shift at a Hospital
That Has No Fourth Floor* from `script/episode01.md`: a fixed-camera CCTV
horror episode for YouTube, plus the four vertical TikTok cuts and three
thumbnail comps.

## Run it

```bash
pip install piper-tts
mkdir -p assets/voices && cd assets/voices \
  && curl -L -O https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-ryan-high.tar.gz \
  && tar xzf voice-en-us-ryan-high.tar.gz && cd ../..
./run_all.sh
```

No API key required. Narration is **Piper**, a local neural TTS, using the
`en-us-ryan-high` voice slowed to `length_scale` 1.2 for the tired,
unhurried read the spec asks for. Frames are **drawn procedurally** by
`scripts/scenes.py` — corridors in one-point perspective, the eleven-button
panel, stairwell landings, the monitor bank — then graded to CCTV in ffmpeg.

Everything runs offline. Two optional upgrades, both a drop-in swap:

| Want | Do |
|---|---|
| Photoreal stills instead of drawn ones | `export OPENAI_API_KEY=… && ./run_all.sh --openai-images` |
| A different narration voice | edit `voice.engine` in `script/episode01.overrides.json` — `piper` (default), `edge` (Microsoft Andrew, needs `pip install edge-tts` and network), or `openai` (needs a key, supports per-line delivery direction) |

Outputs land in `output/`:

| File | What |
|---|---|
| `no-fourth-floor-ep01.mp4` | the full episode, 1080p24, 16:9 with 4:3 pillarbox |
| `cuts/..._cutA_primary.mp4` | primary TikTok cut (mid-story turn), 1080×1920 |
| `cuts/..._cutB_cold-open.mp4` | launch clip — the cold open verbatim |
| `cuts/..._cutC_skipped-number.mp4` | the tetraphobia logic-puzzle clip |
| `cuts/..._cutD_log-book.mp4` | "four fine" clip |
| `thumbs/*.png` | three thumbnail variants, text burned in, CCTV treatment |
| `timeline.json` | computed shot timing (debugging) |

`./run_all.sh --preview` swaps in espeak narration and a fast encode if you
only want to check pacing.

Every stage is idempotent — existing files are skipped — so a re-run after
tweaking one thing only rebuilds that thing. To redo one shot or one line,
delete `assets/frames/S09.png` or `assets/tts/L039.wav` and run again.

**Cost:** zero by default. Only `--openai-images` spends anything: ~21
stills + 3 thumbnails on `gpt-image-1` (high, 1536×1024) ≈ $4–6.

**Tuning the read.** Piper's `length_scale` is the main dial — higher is
slower and more tired. It's 1.2 globally in the `voice` block, and can be
raised per line in `lines` (the script's marked beats — "And the doors
opened.", "Four fine.", "I check every night." — are already set higher).
Piper carries no emotional direction beyond pacing; the `openai` engine is
the option that honours the written delivery notes.

**Voices.** `en-us-ryan-high` is the default. Other Piper voices come from
the same GitHub release (`voice-en-us-lessac-high`, `voice-en-us-libritts-high`,
…) — download, extract into `assets/voices/`, and point `voice.model` at the
`.onnx`. The voice is 22.05 kHz, which suits the found-footage treatment.

## Pipeline

```
script/episode01.md ──ᵃ──> assets/manifest.json
                             │
            ┌────────────────┼─────────────────┐
            ᵇ                ᶜ                 ᵈ
       assets/tts/      assets/frames/    assets/bed/
       L001..L062.wav   S01..S24.png      hum, buzz, clanks…
            └────────────────┼─────────────────┘
                             ᵉ
                     output/*.mp4, thumbs

a. scripts/parse_script.py   [V]/[A]/[P]/[TXT] cues -> shot manifest
b. scripts/tts.py            one Piper clip per line, slowed per the spec
                             (engines: piper | edge | openai)
c. scripts/images.py         one still per shot, drawn by scenes.py
                             (or gpt-image-1 with --openai);
                             the CCTV look is added in ffmpeg, not prompted
d. scripts/audiobed.py       fully synthesized, no API: HVAC hum, ballast
                             buzz, stairwell reverb tone, elevator drone,
                             rain, 32 Hz subsonic, distant clank
e. scripts/assemble.py       timeline -> per-shot CCTV renders -> audio mix
                             -> master + cuts + thumbnails
```

### How the spec is honored

- **Pauses are load-bearing.** Each narration line is a separate TTS clip
  placed at an absolute timestamp; `[P n]` becomes n seconds of bed with no
  voice. Nothing is concatenated, so TTS can never eat a pause.
- **CCTV treatment** is applied in ffmpeg per shot: desaturation with a
  faint green cast, vignette, ~15% temporal grain, 4:3 active area
  pillarboxed in 16:9, hard cuts only, no camera movement (stills + grain).
- **Timestamp burn-in** runs top-right per shot (seeded per camera/location
  in `script/episode01.overrides.json`), with one exception: the floor-four
  corridor shot (S18), where the clock is frozen — "always correct, except
  where noted."
- **Audio bed** never goes fully silent except the three scripted kills
  (verified at −91 dB), changes room tone by location (stairwell loses the
  HVAC and gains reverb, the elevator is deadened), drops the hum a semitone
  for Act Three, builds the subsonic tone through the mid-story turn, and
  scatters clanks irregularly every 40–90 s — never during the silences or
  the floor-four corridor. The landing-4 shot gets the doubled,
  half-second-late room tone.
- **Shot discipline:** 25 shots; the button panel appears four times in the
  identical framing (same source still, same treatment), holds 12/12/17/18 s.
- The floor-9 fluorescent flickers in threes (brightness-pulse expression on
  that shot only).

### Tuning

- Voice, per-line delivery notes, camera labels, clocks, image prompts, and
  special shot flags all live in `script/episode01.overrides.json`.
- Global pacing: `LEAD_IN`, `LINE_GAP`, `TAIL` at the top of
  `scripts/assemble.py`.
- Loudness: bed element levels in `scripts/audiobed.py`; the final mix is
  peak-limited but deliberately not loudness-normalized (the quiet is the
  point). If YouTube's normalization bothers you, add
  `loudnorm=I=-18:TP=-1.5` to the final mix chain in `build_mix`.

## Known gaps / notes

- **Runtime.** The script's header targets 21–24 min assuming ~3,000
  narration words, but the script as written contains ~1,430. Assembled at
  `length_scale` 1.2 the episode runs ≈ 9.5 min. Raising `length_scale`
  buys a minute or two; getting to 22 min means roughly doubling the
  narration, not padding shots — the shot count is deliberately low and the
  assembler will absorb new lines automatically.
- **The drawn frames are stylised, not photoreal.** They are built from
  geometry, so they read as clean architectural CCTV rather than a
  photograph — which suits the fixed-camera treatment, but is a distinct
  look. `--openai-images` swaps in photoreal stills shot-for-shot with no
  other changes.
- No end card yet (the script calls for 4 s of black *before* any end card;
  the black is there, the card is an asset for when the channel has one).
- The electrical tick synced to the floor-9 flicker is not implemented; the
  ballast buzz covers that shot.
- **File sizes.** Temporal grain defeats inter-frame compression, so shots
  are encoded with `-tune grain` and a 10 Mbps cap; the master still lands
  in the hundreds of MB. That is fine for a YouTube upload — transcode down
  if you need to move it around.
- Episode 02+ : point `run_all.sh` at a new `script/episodeNN.md` — the cue
  grammar is the contract.
