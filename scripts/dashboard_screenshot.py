"""Screenshot the Metabase dashboards into docs/img/ with headless Chrome/Edge.

dashboard.png (full page), dashboard-overview.png (top of the same dashboard, shown in the README) and
dashboard-treasury.png.

    python scripts/dashboard_screenshot.py     # make dashboard-screenshot

Runs scripts/metabase_setup.py --public to get a public (login-free) link, then renders it in a throwaway
browser profile. The browser is found on PATH or in the usual Windows/macOS/Linux install locations.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# (dashboard name in docs/dashboard.md, screenshot file, window size). Headless Chrome captures the window
# only, so a short window gives the top of a dashboard.
SHOTS = [
    ("ECB Markets Monitor", ROOT / "docs/img/dashboard.png", "1600,2560"),
    ("ECB Markets Monitor", ROOT / "docs/img/dashboard-overview.png", "1280,1000"),
    ("Treasury", ROOT / "docs/img/dashboard-treasury.png", "1600,1700"),
]
CANDIDATES = [
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "google-chrome",
    "chromium",
    "chromium-browser",
]


def find_browser() -> str:
    for c in CANDIDATES:
        path = shutil.which(c) or (c if Path(c).exists() else None)
        if path:
            return path
    raise SystemExit("no Chrome/Edge/Chromium found")


def main() -> int:
    setup = subprocess.run(
        [sys.executable, str(ROOT / "scripts/metabase_setup.py"), "--public"],
        check=True, capture_output=True, text=True,
    )  # fmt: skip
    dashboards = json.loads(setup.stdout.strip().splitlines()[-1])["dashboards"]
    browser = find_browser()
    for name, out, size in SHOTS:
        url = dashboards[name]["public_url"]
        out.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory() as profile:
            subprocess.run(
                [
                    browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={profile}",
                    f"--window-size={size}", "--virtual-time-budget=60000", "--run-all-compositor-stages-before-draw",
                    f"--screenshot={out}", url,
                ],
                check=True, capture_output=True,
            )  # fmt: skip
        print(f"wrote {out.relative_to(ROOT)} from {url}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
