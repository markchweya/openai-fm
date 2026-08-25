#!/usr/bin/env python3
"""Synthesize the continuous audio-bed elements with ffmpeg. No API needed.

Usage: python3 audiobed.py <out_dir>

Elements (48 kHz mono WAV, loopable):
  hum        HVAC drone — brown noise lowpassed over a 55 Hz fundamental
  hum_low    the same drone a semitone lower (Act Three)
  buzz       fluorescent ballast buzz — 120 Hz + harmonics, tremolo
  air        near-silent room tone (the floor-four corridor)
  stairwell  hollow reverberant tone, HVAC dropped out
  elevator   deadened low drone
  rain       distant rain against the exterior shot
  subsonic   32 Hz build for the mid-story turn
  clank      one distant metallic clank (placed irregularly by assemble.py)

Existing files are skipped so the bed only renders once.
"""

import os
import subprocess
import sys

SR = 48000
LOOP = 120  # seconds per loopable element


def ff(out, *args):
    if os.path.exists(out):
        return
    cmd = ["ffmpeg", "-y", "-v", "error"] + list(args) + ["-ar", str(SR), "-ac", "1", out]
    subprocess.run(cmd, check=True)
    print(f"  {os.path.basename(out)}")


def main():
    out = sys.argv[1]
    os.makedirs(out, exist_ok=True)

    ff(os.path.join(out, "hum.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=brown:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=55:sample_rate={SR}:duration={LOOP}",
       "-filter_complex",
       "[0:a]lowpass=f=140,volume=0.5[n];[1:a]volume=0.22,tremolo=f=0.3:d=0.3[s];"
       "[n][s]amix=inputs=2:normalize=0,volume=0.8[a]", "-map", "[a]")

    ff(os.path.join(out, "hum_low.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=brown:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=51.9:sample_rate={SR}:duration={LOOP}",
       "-filter_complex",
       "[0:a]lowpass=f=132,volume=0.5[n];[1:a]volume=0.22,tremolo=f=0.3:d=0.3[s];"
       "[n][s]amix=inputs=2:normalize=0,volume=0.8[a]", "-map", "[a]")

    ff(os.path.join(out, "buzz.wav"),
       "-f", "lavfi", "-i", f"sine=frequency=120:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=240:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=360:sample_rate={SR}:duration={LOOP}",
       "-filter_complex",
       "[0:a]volume=0.10[a0];[1:a]volume=0.05[a1];[2:a]volume=0.025[a2];"
       "[a0][a1][a2]amix=inputs=3:normalize=0,tremolo=f=8:d=0.4,volume=0.5[a]", "-map", "[a]")

    ff(os.path.join(out, "air.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=pink:sample_rate={SR}:duration={LOOP}",
       "-af", "highpass=f=300,lowpass=f=3000,volume=0.03")

    ff(os.path.join(out, "stairwell.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=pink:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=40:sample_rate={SR}:duration={LOOP}",
       "-filter_complex",
       "[0:a]highpass=f=200,lowpass=f=2500,volume=0.05,"
       "aecho=0.8:0.7:120|310|560:0.5|0.35|0.2[n];"
       "[1:a]volume=0.12[s];[n][s]amix=inputs=2:normalize=0[a]", "-map", "[a]")

    ff(os.path.join(out, "elevator.wav"),
       "-f", "lavfi", "-i", f"sine=frequency=38:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"sine=frequency=76:sample_rate={SR}:duration={LOOP}",
       "-f", "lavfi", "-i", f"anoisesrc=color=brown:sample_rate={SR}:duration={LOOP}",
       "-filter_complex",
       "[0:a]volume=0.20[a0];[1:a]volume=0.08[a1];[2:a]lowpass=f=90,volume=0.35[a2];"
       "[a0][a1][a2]amix=inputs=3:normalize=0,tremolo=f=0.5:d=0.2,volume=0.85[a]", "-map", "[a]")

    ff(os.path.join(out, "rain.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=white:sample_rate={SR}:duration={LOOP}",
       "-af", "highpass=f=800,lowpass=f=6000,volume=0.06,tremolo=f=1.3:d=0.15")

    ff(os.path.join(out, "subsonic.wav"),
       "-f", "lavfi", "-i", f"sine=frequency=32:sample_rate={SR}:duration={LOOP}",
       "-af", "volume=0.30")

    ff(os.path.join(out, "clank.wav"),
       "-f", "lavfi", "-i", f"anoisesrc=color=white:sample_rate={SR}:duration=0.09",
       "-af",
       "bandpass=f=1050:width_type=h:w=260,volume=6,"
       "apad=pad_dur=3,afade=t=out:st=0.05:d=0.5,"
       "aecho=0.7:0.5:140|330|620:0.5|0.32|0.18,lowpass=f=3200,volume=0.5")

    print("audiobed: done")


if __name__ == "__main__":
    main()
