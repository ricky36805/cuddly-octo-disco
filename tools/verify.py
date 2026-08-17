#!/usr/bin/env python3
"""Programmatic verification of output/site-visit-explainer.mp4.

Asserts the container/stream specs, the frame-accurate duration prediction from
build/timeline.json (the A/V sync assertion), faststart layout, clean decode,
black/silence anomalies, VO placement via volumedetect probes, and SRT sanity.
Also extracts small check frames at each VO start and mid-transition for visual
inspection. Exits non-zero on any failure.
"""
import argparse
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
# Edition-dependent; reassigned in main() (general keeps legacy paths/names).
BUILD = ROOT / "build"
MP4 = ROOT / "output" / "site-visit-explainer.mp4"
SRT = ROOT / "output" / "captions.srt"

failures = []


def check(name, ok, detail=""):
    print(f"{'PASS' if ok else 'FAIL'}  {name}  {detail}")
    if not ok:
        failures.append(name)


def sh(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def mean_volume(start, length):
    r = sh(["ffmpeg", "-ss", f"{start:.3f}", "-t", f"{length:.3f}", "-i", str(MP4),
            "-map", "a", "-af", "volumedetect", "-f", "null", "-"])
    m = re.search(r"mean_volume: ([-\d.]+) dB", r.stderr)
    return float(m.group(1)) if m else None


def main():
    global BUILD, MP4, SRT
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition", default="general",
                    choices=["general", "subs", "internal"])
    args = ap.parse_args()
    if args.edition != "general":
        BUILD = ROOT / "build" / args.edition
        MP4 = ROOT / "output" / f"site-visit-explainer-{args.edition}.mp4"
        SRT = ROOT / "output" / f"captions-{args.edition}.srt"

    tl = json.loads((BUILD / "timeline.json").read_text())
    T = tl["T"]
    scenes = tl["scenes"]

    probe = json.loads(sh(
        ["ffprobe", "-v", "error", "-show_entries",
         "format=duration,size:stream=codec_type,codec_name,width,height,"
         "pix_fmt,avg_frame_rate,sample_rate,channels,duration",
         "-of", "json", str(MP4)]).stdout)
    v = next(s for s in probe["streams"] if s["codec_type"] == "video")
    a = next(s for s in probe["streams"] if s["codec_type"] == "audio")
    dur = float(probe["format"]["duration"])
    size_mb = int(probe["format"]["size"]) / 1e6

    check("video spec", v["codec_name"] == "h264" and v["width"] == 1920
          and v["height"] == 1080 and v["pix_fmt"] == "yuv420p"
          and v["avg_frame_rate"] == "30/1",
          f"{v['codec_name']} {v['width']}x{v['height']} {v['pix_fmt']} {v['avg_frame_rate']}")
    check("audio spec", a["codec_name"] == "aac" and a["sample_rate"] == "44100"
          and a["channels"] == 2, f"{a['codec_name']} {a['sample_rate']}Hz x{a['channels']}")
    check("duration == predicted T", abs(dur - T) <= 2 / tl["fps"],
          f"dur={dur:.3f} T={T:.3f} diff={abs(dur - T) * 1000:.0f}ms")
    check("A/V stream lengths match",
          abs(float(v.get("duration", dur)) - float(a.get("duration", dur))) <= 0.1,
          f"v={v.get('duration')} a={a.get('duration')}")
    check("size < 45 MB", size_mb < 45, f"{size_mb:.1f} MB")

    head = MP4.read_bytes()[:3_000_000]
    check("faststart (moov before mdat)",
          0 < head.find(b"moov") < head.find(b"mdat"),
          f"moov@{head.find(b'moov')} mdat@{head.find(b'mdat')}")

    r = sh(["ffmpeg", "-v", "error", "-i", str(MP4), "-f", "null", "-"])
    check("clean decode", r.stderr.strip() == "", r.stderr.strip()[:120])

    r = sh(["ffmpeg", "-i", str(MP4), "-vf", "blackdetect=d=0.4:pix_th=0.10",
            "-an", "-f", "null", "-"])
    bad_black = []
    for m in re.finditer(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr):
        s, e = float(m.group(1)), float(m.group(2))
        if not (e <= 1.0 or s >= T - 1.0):
            bad_black.append((s, e))
    check("no unintended black", not bad_black, str(bad_black))

    r = sh(["ffmpeg", "-i", str(MP4), "-af", "silencedetect=n=-45dB:d=3.0",
            "-f", "null", "-"])
    silences = re.findall(r"silence_duration: ([\d.]+)", r.stderr)
    check("no dead air >= 3s", not silences, str(silences))

    for s in scenes:
        invol = mean_volume(s["S"] + 0.2, min(1.0, s["vo"] - 0.2))
        check(f"VO audible at scene {s['n']}", invol is not None and invol >= -30,
              f"mean={invol} dB @ {s['S'] + 0.2:.2f}s")
        if s["n"] >= 2:
            gap = mean_volume(s["P"] + 0.05, 0.5)
            check(f"pre-VO gap quieter at scene {s['n']}",
                  gap is not None and invol is not None and gap <= invol - 6,
                  f"gap={gap} vs vo={invol} dB")

    cues = re.findall(
        r"(\d+)\n(\d\d:\d\d:\d\d,\d\d\d) --> (\d\d:\d\d:\d\d,\d\d\d)",
        SRT.read_text())

    def ts(t):
        h, m, rest = t.split(":")
        s, ms = rest.split(",")
        return int(h) * 3600 + int(m) * 60 + int(s) + int(ms) / 1000

    ok, prev_end = len(cues) == len(scenes), -1.0
    for _, st, en in cues:
        if ts(st) < prev_end or ts(en) <= ts(st) or ts(en) > T + 0.01:
            ok = False
        prev_end = ts(en)
    check("SRT well-formed", ok, f"{len(cues)} cues")

    for s in scenes:
        sh(["ffmpeg", "-y", "-ss", f"{s['S'] + 0.1:.3f}", "-i", str(MP4),
            "-frames:v", "1", "-vf", "scale=960:540",
            str(BUILD / f"check_scene_{s['n']:02d}.png")])
        if s["n"] >= 2:
            sh(["ffmpeg", "-y", "-ss", f"{s['P'] + 0.25:.3f}", "-i", str(MP4),
                "-frames:v", "1", "-vf", "scale=960:540",
                str(BUILD / f"check_xfade_{s['n']:02d}.png")])
    print("check frames extracted to build/check_*.png")

    if failures:
        print(f"\n{len(failures)} FAILURES: {failures}")
        return 1
    print("\nall checks passed")
    return 0


if __name__ == "__main__":
    sys.exit(main())
