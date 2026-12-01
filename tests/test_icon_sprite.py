"""The page's inline icon sprite defines every glyph its markup draws.

A `<use>` that points at a missing `<symbol>` renders as blank space and raises no error.
"""

from __future__ import annotations

import re
from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "app" / "webapp" / "static" / "index.html"


def test_every_icon_the_page_references_has_a_symbol() -> None:
    html = INDEX.read_text(encoding="utf-8")
    referenced = set(re.findall(r'href="#(i-[a-z0-9-]+)"', html))
    defined = set(re.findall(r'<symbol id="(i-[a-z0-9-]+)"', html))
    assert referenced, "no icon references found: the pattern no longer matches the page"
    assert sorted(referenced - defined) == []
