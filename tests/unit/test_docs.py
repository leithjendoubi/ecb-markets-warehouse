"""Repository documentation: local links resolve, and the README's dashboard images are reproducible."""

from __future__ import annotations

import importlib.util
import re
import sys
from pathlib import Path

import pytest

from tests.conftest import ROOT

DOCS = [
    ROOT / "README.md",
    ROOT / "docs/runbook.md",
    ROOT / "docs/dashboard.md",
    *sorted(ROOT.glob("docs/decisions/*.md")),
]
# Markdown links/images and HTML src/srcset attributes; external links and anchors are skipped.
_LINK = re.compile(r"\]\(([^)\s]+)\)|\b(?:src|srcset)=\"([^\"]+)\"")


def _local_targets(md: Path) -> list[str]:
    targets = []
    for m in _LINK.finditer(md.read_text(encoding="utf-8")):
        target = (m.group(1) or m.group(2)).split("#")[0]
        if target and not re.match(r"[a-z]+:", target):
            targets.append(target)
    return targets


@pytest.mark.parametrize("md", DOCS, ids=lambda p: str(p.relative_to(ROOT)))
def test_local_links_resolve(md):
    missing = [t for t in _local_targets(md) if not (md.parent / t).exists()]
    assert not missing, missing


def test_readme_dashboard_images_come_from_the_screenshot_script():
    spec = importlib.util.spec_from_file_location("dashboard_screenshot", ROOT / "scripts/dashboard_screenshot.py")
    shots = importlib.util.module_from_spec(spec)
    sys.modules["dashboard_screenshot"] = shots
    spec.loader.exec_module(shots)
    produced = {out.relative_to(ROOT).as_posix() for _, out, _ in shots.SHOTS}
    readme = set(re.findall(r"docs/img/dashboard[\w-]*\.png", (ROOT / "README.md").read_text(encoding="utf-8")))
    assert readme and readme <= produced, readme - produced
    names = set(re.findall(r'"name": "([^"]+)"', (ROOT / "docs/dashboard.md").read_text(encoding="utf-8")))
    assert {name for name, _, _ in shots.SHOTS} <= names | {"ECB Markets Monitor"}
