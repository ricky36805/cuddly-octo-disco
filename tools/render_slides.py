#!/usr/bin/env python3
"""Screenshot each scene of assets/slides.html to <build dir>/scene_NN.png.

Renders the 1920x1080 scenes at device_scale_factor=2 (3840x2160 PNGs) so the
Ken Burns zoompan pass has oversampled source material and stays jitter-free.

--edition selects the audience text overrides defined in slides.html
(general | subs | internal). The general edition keeps its PNGs in build/
(legacy layout); other editions render into build/<edition>/.
"""
import argparse
import glob
import pathlib
import sys

from playwright.sync_api import sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
SLIDES = ROOT / "assets" / "slides.html"
NUM_SCENES = 9


def build_dir(edition):
    return ROOT / "build" if edition == "general" else ROOT / "build" / edition


def launch_chromium(p):
    try:
        return p.chromium.launch()
    except Exception:
        # The pinned Playwright build may differ from the pre-installed browser
        # under /opt/pw-browsers; fall back to an explicit executable path.
        candidates = glob.glob("/opt/pw-browsers/**/chrome", recursive=True) + [
            "/opt/pw-browsers/chromium"
        ]
        for cand in candidates:
            try:
                return p.chromium.launch(executable_path=cand)
            except Exception:
                continue
        raise


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--edition", default="general",
                    choices=["general", "subs", "internal"])
    args = ap.parse_args()
    out = build_dir(args.edition)
    out.mkdir(parents=True, exist_ok=True)

    with sync_playwright() as p:
        browser = launch_chromium(p)
        page = browser.new_page(
            viewport={"width": 1920, "height": 1080}, device_scale_factor=2
        )
        page.goto(SLIDES.as_uri())
        page.evaluate("() => document.fonts.ready")
        page.evaluate(f"applyEdition({args.edition!r})")
        for i in range(1, NUM_SCENES + 1):
            page.evaluate(f"showScene({i})")
            page.wait_for_timeout(150)
            dest = out / f"scene_{i:02d}.png"
            page.screenshot(path=str(dest))
            print(f"rendered {dest}")
        browser.close()


if __name__ == "__main__":
    sys.exit(main())
