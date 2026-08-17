# Job-Site Visit Explainer Video

A ~90-second narrated explainer for the job-site visit under Navy solicitation
**RFP N4425526RA021 — CMP DB · Modify EHW-2 for SLCM-N (B7137)** (NAVFAC
Northwest, Naval Base Kitsap–Bangor, WA). It answers, for a general audience:
what is this project, what does the job entail, and why does the site visit
exist?

**Deliverables** (in [`output/`](output/)):

- [`site-visit-explainer.mp4`](output/site-visit-explainer.mp4) — 1080p30, H.264 + AAC, faststart
- [`captions.srt`](output/captions.srt) — sidecar subtitles matching the narration
- [`poster.png`](output/poster.png) — title-card thumbnail

All visuals are original generated motion graphics (no photography). The
narration is synthetic speech (Piper TTS, `en-us-ryan-high` voice).

> **Note on scene 8 (security notice):** the stated access requirement —
> nuclear-weapons-level project, PIDAS zone, DoE//Q or COSMIC TOP SECRET
> ATOMAL (CTS-A) required for the site visit — was specified by the project
> team. Confirm current requirements against the solicitation before
> distributing.

## Layout

```
storyboard.md               scene-by-scene narration + visuals
assets/slides.html          all 9 scenes (self-contained HTML/SVG, 1920×1080 each)
narration/segments/NN.txt   voice-over text, one file per scene
tools/render_slides.py      Playwright → build/scene_NN.png (3840×2160)
tools/build_video.py        TTS → timing table → Ken Burns clips → mix → mux
tools/verify.py             sync/spec/audio verification suite
```

## Rebuilding

Requires: Ubuntu with `ffmpeg`, `fonts-inter`, Python 3 with `playwright`
(Chromium available), and the Piper TTS v0.0.2 binary + `en-us-ryan-high`
voice — download both from the same release so the voice format matches:

```sh
curl -LO https://github.com/rhasspy/piper/releases/download/v0.0.2/piper_amd64.tar.gz
curl -LO https://github.com/rhasspy/piper/releases/download/v0.0.2/voice-en-us-ryan-high.tar.gz
tar xzf piper_amd64.tar.gz && tar xzf voice-en-us-ryan-high.tar.gz   # into $PIPER_DIR
```

Then:

```sh
python3 tools/render_slides.py                 # slides → build/scene_NN.png
PIPER_DIR=/path/to/tts python3 tools/build_video.py   # add --no-music for VO only
python3 tools/verify.py
```

Timing is drift-proof by construction: `tools/build_video.py` computes one
frame-quantized timeline (`build/timeline.json`) that dictates clip frame
counts, crossfade offsets, absolute voice-over placement, and SRT cues, and
`tools/verify.py` asserts the final duration matches the prediction to within
two frames.
