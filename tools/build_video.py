#!/usr/bin/env python3
"""Build the narrated explainer video from rendered slides + narration text.

Pipeline: Piper TTS per segment -> loudness-normalized WAVs -> frame-quantized
timing table (build/timeline.json, the single source of truth for clip lengths,
xfade offsets, audio placement, and SRT cues) -> per-scene Ken Burns clips ->
absolute-offset audio mix (optional ambient bed) -> xfade chain + mux ->
output/site-visit-explainer.mp4, output/captions.srt, output/poster.png.
"""
import argparse
import json
import math
import os
import pathlib
import subprocess
import sys
import textwrap

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUTPUT = ROOT / "output"
# Edition-dependent; assigned in main(). The general edition keeps the legacy
# build/ root and unsuffixed output names so its shipped files stay stable.
BUILD = ROOT / "build"
SEGMENTS = []
MP4_NAME = "site-visit-explainer.mp4"
SRT_NAME = "captions.srt"
POSTER_NAME = "poster.png"

FPS = 30
XF = 0.5          # crossfade seconds (exactly 15 frames)
LEAD = 0.8        # silence before VO within each scene (> XF)
TAIL = 1.0        # silence after VO within each scene (> XF)
SR = 44100

PIPER_DIR = pathlib.Path(
    os.environ.get(
        "PIPER_DIR",
        "/tmp/claude-0/-home-user-cuddly-octo-disco/"
        "04beae2d-bdf6-5d17-8140-1c259c8261f8/scratchpad/tts",
    )
)
PIPER_BIN = PIPER_DIR / "piper" / "piper"
VOICE = pathlib.Path(os.environ.get("PIPER_VOICE", PIPER_DIR / "en-us-ryan-high.onnx"))

# Per-scene Ken Burns motion: (style, amount). Push-ins on even-ish scenes,
# gentle lateral pans between them, near-static on the security notice.
MOTION = {
    1: ("push", 0.05),
    2: ("push", 0.08),
    3: ("pan_lr", 1.06),
    4: ("push", 0.08),
    5: ("pan_rl", 1.06),
    6: ("push", 0.08),
    7: ("pan_lr", 1.06),
    8: ("push", 0.03),
    9: ("push", 0.06),
}


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd)[:220])
    subprocess.run([str(c) for c in cmd], check=True, **kw)


def ffprobe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        check=True, capture_output=True, text=True,
    )
    return float(out.stdout.strip())


def synthesize(no_tts_cache=False):
    """Piper TTS + loudness normalization for every narration segment."""
    durations = []
    for i, seg in enumerate(SEGMENTS, 1):
        text = " ".join(seg.read_text().split())
        raw = BUILD / f"vo_raw_{i:02d}.wav"
        norm = BUILD / f"vo_{i:02d}.wav"
        run(
            [PIPER_BIN, "--model", VOICE, "--length_scale", "1.05",
             "--output_file", raw],
            input=text.encode(),
        )
        run(
            ["ffmpeg", "-y", "-v", "error", "-i", raw,
             "-af", "loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100",
             "-ar", str(SR), "-ac", "2", norm]
        )
        dur = ffprobe_duration(norm)
        durations.append(dur)
        print(f"segment {i:02d}: {dur:.2f}s  [{text[:60]}...]")
    total = sum(durations)
    for i, d in enumerate(durations, 1):
        assert 4.0 <= d <= 15.0, f"segment {i} duration {d:.2f}s outside [4,15]s"
    assert 60.0 <= total <= 88.0, f"total VO {total:.2f}s outside [60,88]s"
    return durations


def compute_timeline(durations):
    """Frame-quantized timing table — the single source of truth for sync."""
    n = len(durations)
    scenes = []
    p = 0.0
    for i, vo in enumerate(durations, 1):
        frames = math.ceil((LEAD + vo + TAIL) * FPS)
        d = frames / FPS
        scenes.append({"n": i, "vo": vo, "frames": frames, "D": d, "P": p,
                       "S": p + LEAD, "E": p + LEAD + vo})
        p = p + d - XF
    total = sum(s["D"] for s in scenes) - (n - 1) * XF
    tl = {"fps": FPS, "xf": XF, "lead": LEAD, "tail": TAIL, "T": total,
          "scenes": scenes}
    (BUILD / "timeline.json").write_text(json.dumps(tl, indent=2))
    print(f"timeline: T={total:.3f}s over {n} scenes")
    return tl


def render_clips(tl):
    for s in tl["scenes"]:
        i, f, d = s["n"], s["frames"], s["D"]
        style, amt = MOTION[i]
        if style == "push":
            z = f"1+{amt}*on/{f - 1}"
            x = "(iw-iw/zoom)/2"
            y = "(ih-ih/zoom)/2"
        elif style == "pan_lr":
            z = f"{amt}"
            x = f"(iw-iw/zoom)*on/{f - 1}"
            y = "(ih-ih/zoom)/2"
        else:  # pan_rl
            z = f"{amt}"
            x = f"(iw-iw/zoom)*(1-on/{f - 1})"
            y = "(ih-ih/zoom)/2"
        vf = (f"zoompan=z='{z}':x='{x}':y='{y}':d={f}:s=1920x1080:fps={FPS},"
              "format=yuv420p")
        if i == 1:
            vf += ",fade=t=in:st=0:d=0.6"
        if i == len(tl["scenes"]):
            vf += f",fade=t=out:st={d - 0.8:.3f}:d=0.8"
        run(
            ["ffmpeg", "-y", "-v", "error", "-i", BUILD / f"scene_{i:02d}.png",
             "-filter_complex", vf, "-frames:v", str(f),
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "12",
             "-an", BUILD / f"clip_{i:02d}.mp4"]
        )
        print(f"clip {i:02d}: {f} frames ({d:.2f}s, {style})")


def build_audio(tl, music=True):
    T = tl["T"]
    scenes = tl["scenes"]
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for s in scenes:
        cmd += ["-i", BUILD / f"vo_{s['n']:02d}.wav"]
    n = len(scenes)
    cmd += ["-f", "lavfi", "-i", f"anullsrc=r={SR}:cl=stereo:d={T:.3f}"]
    parts = []
    labels = ""
    for idx, s in enumerate(scenes):
        ms = round(s["S"] * 1000)
        parts.append(f"[{idx}:a]adelay={ms}|{ms}[a{idx}]")
        labels += f"[a{idx}]"
    graph = (
        ";".join(parts)
        + f";[{n}:a]{labels}amix=inputs={n + 1}:normalize=0:duration=first,"
        + f"atrim=0:{T:.3f},alimiter=limit=0.95[aout]"
    )
    cmd += ["-filter_complex", graph, "-map", "[aout]", "-ar", str(SR),
            BUILD / "mix_vo.wav"]
    run(cmd)

    if not music:
        (BUILD / "mix.wav").write_bytes((BUILD / "mix_vo.wav").read_bytes())
        return

    # Subtle synthesized pad (Am-add9 voicing), heavily lowpassed, far below VO.
    expr = ("0.20*sin(2*PI*110.0*t)+0.16*sin(2*PI*164.81*t)"
            "+0.13*sin(2*PI*220.0*t)"
            "+0.10*sin(2*PI*261.63*t)*(0.5+0.5*sin(2*PI*0.045*t))")
    run(
        ["ffmpeg", "-y", "-v", "error", "-f", "lavfi",
         "-i", f"aevalsrc={expr}|{expr}:s={SR}:d={T:.3f}",
         "-af",
         (f"lowpass=f=850,tremolo=f=0.1:d=0.3,afade=t=in:d=3,"
          f"afade=t=out:st={max(T - 5, 0):.3f}:d=5,volume=-27dB"),
         BUILD / "bed.wav"]
    )
    run(
        ["ffmpeg", "-y", "-v", "error", "-i", BUILD / "mix_vo.wav",
         "-i", BUILD / "bed.wav", "-filter_complex",
         "[0:a][1:a]amix=inputs=2:normalize=0:duration=first,"
         "alimiter=limit=0.95[a]",
         "-map", "[a]", BUILD / "mix.wav"]
    )


def final_mux(tl):
    scenes = tl["scenes"]
    n = len(scenes)
    cmd = ["ffmpeg", "-y", "-v", "error"]
    for s in scenes:
        cmd += ["-i", BUILD / f"clip_{s['n']:02d}.mp4"]
    cmd += ["-i", BUILD / "mix.wav"]
    parts = [f"[{i}:v]settb=AVTB,fps={FPS}[v{i}]" for i in range(n)]
    prev = "v0"
    for k in range(1, n):
        out = f"x{k}" if k < n - 1 else "xv"
        offset = scenes[k]["P"]
        parts.append(
            f"[{prev}][v{k}]xfade=transition=fade:duration={XF}:"
            f"offset={offset:.3f}[{out}]"
        )
        prev = out
    cmd += [
        "-filter_complex", ";".join(parts), "-map", "[xv]", "-map", f"{n}:a",
        "-c:v", "libx264", "-preset", "slow", "-crf", "20",
        "-pix_fmt", "yuv420p", "-profile:v", "high",
        "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", "-shortest",
        OUTPUT / MP4_NAME,
    ]
    run(cmd)


def fmt_ts(t):
    ms = round(t * 1000)
    h, rem = divmod(ms, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def write_srt(tl):
    scenes = tl["scenes"]
    lines = []
    for idx, s in enumerate(scenes):
        text = " ".join(SEGMENTS[idx].read_text().split())
        nxt = scenes[idx + 1]["P"] if idx + 1 < len(scenes) else tl["T"]
        start, end = s["S"], min(s["E"] + 0.2, nxt)
        wrapped = "\n".join(textwrap.wrap(text, width=48))
        lines.append(f"{idx + 1}\n{fmt_ts(start)} --> {fmt_ts(end)}\n{wrapped}\n")
    (OUTPUT / SRT_NAME).write_text("\n".join(lines))
    print(f"wrote {SRT_NAME}")


def write_poster():
    run(
        ["ffmpeg", "-y", "-v", "error", "-i", BUILD / "scene_01.png",
         "-vf", "scale=1920:1080:flags=lanczos", OUTPUT / POSTER_NAME]
    )


def main():
    global BUILD, SEGMENTS, MP4_NAME, SRT_NAME, POSTER_NAME
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition", default="general",
                    choices=["general", "subs", "internal"])
    ap.add_argument("--no-music", action="store_true",
                    help="skip the ambient bed; voice-over only")
    args = ap.parse_args()

    ed = args.edition
    if ed != "general":
        BUILD = ROOT / "build" / ed
        MP4_NAME = f"site-visit-explainer-{ed}.mp4"
        SRT_NAME = f"captions-{ed}.srt"
        POSTER_NAME = f"poster-{ed}.png"
    SEGMENTS = sorted((ROOT / "narration" / ed).glob("*.txt"))

    BUILD.mkdir(parents=True, exist_ok=True)
    OUTPUT.mkdir(exist_ok=True)
    assert len(SEGMENTS) == 9, f"expected 9 narration segments, found {len(SEGMENTS)}"
    for s in (BUILD / f"scene_{i:02d}.png" for i in range(1, 10)):
        assert s.exists(), f"missing {s} — run tools/render_slides.py --edition {ed} first"

    durations = synthesize()
    tl = compute_timeline(durations)
    render_clips(tl)
    build_audio(tl, music=not args.no_music)
    final_mux(tl)
    write_srt(tl)
    write_poster()
    print(f"done: {OUTPUT / MP4_NAME} (T={tl['T']:.2f}s)")


if __name__ == "__main__":
    sys.exit(main())
