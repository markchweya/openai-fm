# No Fourth Floor — video pipeline

Builds Episode 01 ("The Counting") of *I Work the Night Shift at a Hospital
That Has No Fourth Floor* from `script/episode01.md`: a fixed-camera CCTV
horror episode for YouTube, plus the four vertical TikTok cuts and three
thumbnail comps.

## Run it

```bash
pip install edge-tts           # narration voice (free, no API key)
export OPENAI_API_KEY=sk-...   # only needed for the generated stills
./run_all.sh
```

Narration uses **Microsoft Edge TTS, voice `en-US-AndrewNeural`** ("Andrew"),
which is free and keyless. Without `OPENAI_API_KEY`, `./run_all.sh` still
builds the episode with real Andrew narration and placeholder slate frames;
add the key later and re-run to fill in the gpt-image-1 stills.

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

No API key yet? `./run_all.sh --preview` builds the whole thing with
espeak placeholder narration and dark slate frames — full assembly, real
audio bed, real timing — so you can check pacing before spending anything.

**Approximate API cost per full build:** narration is free (Edge TTS);
~21 image-shot stills + 3 thumbnails on `gpt-image-1` (high, 1536×1024)
≈ $4–6. Both stages are idempotent — existing files are skipped, so a
re-run after tweaking one prompt only regenerates that one asset. To
regenerate one shot: delete `assets/frames/S09.png` (or
`assets/tts/L039.wav`) and re-run.

**Switching voices:** the `voice` block in
`script/episode01.overrides.json` selects the engine. `"engine": "edge"`
(current) uses Andrew with `rate`/`pitch` controls; `"engine": "openai"`
plus the fields in `openai_alternative` uses `gpt-4o-mini-tts`, which costs
a little but honors the per-line delivery instructions (the marked
exception on "And the doors opened.", the dead-flat "Four fine."). Edge TTS
has no per-line direction — Andrew reads everything in one register.

Note for remote/CI runs: Edge TTS talks to `speech.platform.bing.com`;
sandboxed environments that block that host must run the TTS stage
elsewhere (the clips in `assets/tts/` are then reused as-is).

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
b. scripts/tts.py            one OpenAI TTS call per line (voice: ash,
                             flat/tired instruction set, per-line overrides)
c. scripts/images.py         gpt-image-1, one clean dim still per shot;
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
  narration words, but the script as written contains ~1,430. As assembled
  (placeholder voice) the episode runs ≈ 11–13 min; real TTS at 0.93 speed
  will land in the same range. Getting to 22 min means roughly doubling the
  narration, not padding shots — the shot count is deliberately low and the
  assembler will absorb new lines automatically.
- No end card yet (the script calls for 4 s of black *before* any end card;
  the black is there, the card is an asset for when the channel has one).
- The electrical tick synced to the floor-9 flicker is not implemented; the
  ballast buzz covers that shot.
- Image generation is prompt-seeded per shot but not style-locked across
  shots beyond the shared prompt prefix + shared ffmpeg grade. If shot-to-
  shot consistency isn't tight enough, regenerate individual frames, or
  switch `images.py` to the edits endpoint using a reference frame.
- Episode 02+ : point `run_all.sh` at a new `script/episodeNN.md` — the cue
  grammar is the contract.
