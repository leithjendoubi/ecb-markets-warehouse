"""Full-page screenshots of docs/site/index.html at 1280 px and 390 px wide (headless Chrome/Edge, no extra deps).

    python scripts/site_screenshot.py      # make site-screenshots

Desktop: render once with --dump-dom to read the height the page reports in <html data-height>, then screenshot
with exactly that window height.
Mobile: headless Chrome will not make a window narrower than ~500 px, so the page is loaded in an iframe that is
exactly 390 px wide (the page's own media queries see a 390 px viewport) and the frame is scaled up to fill the
window. The page reports its height to the wrapper with postMessage.
Output: docs/img/site-desktop.png, docs/img/site-mobile.png.
"""

from __future__ import annotations

import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PAGE = ROOT / "docs/site/index.html"
OUT_DIR = ROOT / "docs/img"
MOBILE_WIDTH, WINDOW_MIN = 390, 520
MOBILE_SCALE = 1.2  # device pixels per css px; keeps the PNG under the 1 MB pre-commit limit (page is taller now)

sys.path.insert(0, str(ROOT / "scripts"))
from dashboard_screenshot import find_browser  # noqa: E402

WRAPPER = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{{margin:0;background:#F6F7FB;overflow:hidden}}
iframe{{border:0;width:{w}px;height:{h}px;transform:scale({s});transform-origin:0 0;display:block}}
</style></head><body><iframe id="f" src="{src}" title="dashboard"></iframe><script>
window.addEventListener("message", function (e) {{
  if (!e.data || !e.data.ecbHeight) return;
  document.documentElement.setAttribute("data-height", String(e.data.ecbHeight));
  document.documentElement.setAttribute("data-viewport", String(e.data.ecbWidth));
}});
</script></body></html>"""


def _chrome(browser: str, url: str, width: int, height: int, scale: int, *extra: str) -> str:
    with tempfile.TemporaryDirectory() as profile:
        cmd = [
            browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", f"--user-data-dir={profile}",
            "--allow-file-access-from-files", f"--window-size={width},{height}", f"--force-device-scale-factor={scale}",
            "--virtual-time-budget=10000", "--run-all-compositor-stages-before-draw", *extra, url,
        ]  # fmt: skip
        return subprocess.run(cmd, check=True, capture_output=True, text=True, encoding="utf-8").stdout


def _attr(dom: str, name: str) -> int:
    match = re.search(rf'data-{name}="(\d+)"', dom)
    if not match:
        raise SystemExit(f"page did not report data-{name} (JavaScript error?)")
    return int(match.group(1))


def desktop(browser: str) -> None:
    dom = _chrome(browser, PAGE.as_uri(), 1280, 900, 1, "--dump-dom")
    height = _attr(dom, "height")
    _chrome(browser, PAGE.as_uri(), 1280, height, 1, f"--screenshot={OUT_DIR / 'site-desktop.png'}")
    print(f"wrote docs/img/site-desktop.png (viewport {_attr(dom, 'viewport')} css px, height {height})")


def mobile(browser: str) -> None:
    scale = WINDOW_MIN / MOBILE_WIDTH
    with tempfile.TemporaryDirectory() as tmp:
        wrapper = Path(tmp) / "mobile.html"
        wrapper.write_text(WRAPPER.format(w=MOBILE_WIDTH, h=20000, s=f"{scale:.6f}", src=PAGE.as_uri()), "utf-8")
        dom = _chrome(browser, wrapper.as_uri(), WINDOW_MIN, 900, 1, "--dump-dom")
        height, viewport = _attr(dom, "height"), _attr(dom, "viewport")
        if viewport != MOBILE_WIDTH:
            raise SystemExit(f"mobile frame rendered at {viewport} px, expected {MOBILE_WIDTH}")
        wrapper.write_text(WRAPPER.format(w=MOBILE_WIDTH, h=height, s=f"{scale:.6f}", src=PAGE.as_uri()), "utf-8")
        window_h = math.ceil(height * scale)
        _chrome(
            browser, wrapper.as_uri(), WINDOW_MIN, window_h, MOBILE_SCALE, f"--screenshot={OUT_DIR / 'site-mobile.png'}"
        )
    print(
        f"wrote docs/img/site-mobile.png (viewport {viewport} css px, height {height}, "
        f"zoom {scale:.2f}, {MOBILE_SCALE}x)"
    )


def main() -> int:
    if not PAGE.exists():
        raise SystemExit("docs/site/index.html not found: run `make site` first")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    browser = find_browser()
    desktop(browser)
    mobile(browser)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
