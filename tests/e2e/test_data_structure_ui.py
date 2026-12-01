"""Settings, Data structure in a real browser at a phone width: the rows, the vendored sheet's list and diagram, and
Copy Mermaid when the clipboard API refuses, as it does on a plain-HTTP page.

The route is the real one, over a database this module builds in a throwaway data folder. Needs Playwright and an
installed Chromium; without them the module is skipped.
"""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Iterator

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from playwright.sync_api import expect  # noqa: E402

from src import aggregate, config, refresh  # noqa: E402
from tests.e2e._surface import surface  # noqa: E402
from tests.e2e.test_dashboard_controls_ui import _records  # noqa: E402

# The copy event says what the browser took: nothing at all when the selection could not be focused.
_NO_CLIPBOARD_API = """() => {
  navigator.clipboard.writeText = () => Promise.reject(new Error('not a secure context'));
  document.addEventListener('copy', () => { window.__copied = document.activeElement.value || ''; });
}"""


@pytest.fixture(scope="module")
def base_url(serve, tmp_path_factory) -> Iterator[str]:
    original = (aggregate.gather_records, config.CONFIG_PATH, refresh.store)
    aggregate.gather_records = lambda: (_records(), [])  # type: ignore[assignment]
    config.CONFIG_PATH = Path(tmp_path_factory.mktemp("cfg")) / "config.json"
    config._loaded, config._cache = False, {}
    refresh.store = refresh.SnapshotStore()
    with serve() as url:
        yield url
    aggregate.gather_records, config.CONFIG_PATH, refresh.store = original  # type: ignore[assignment]
    config._loaded, config._cache = False, {}


def test_settings_lists_each_database_with_its_tables_diagram_and_copy_mermaid(
    phone_page, base_url, tmp_path, monkeypatch
):
    monkeypatch.setenv("GITHUB_COPILOT_USAGE_DATA_DIR", str(tmp_path))
    with closing(sqlite3.connect(str(tmp_path / "usage.sqlite3"))) as conn:
        conn.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE taps (visit_id INTEGER, control TEXT)")
    page = phone_page
    page.goto(base_url + "/")
    page.wait_for_selector("#session-list li", state="attached")
    page.click("#settings-btn")

    rows = page.locator("#dataStructure .data-structure-row")
    expect(rows).to_have_count(2)
    expect(rows.first).to_contain_text("Read model")
    expect(rows.first).to_contain_text("Unknown")  # no such file here, which is never "0 tables"
    expect(rows.last).to_contain_text("Usage log")
    expect(rows.last).to_contain_text("2 tables")

    rows.last.click()
    sheet = page.locator(".data-structure-sheet")
    expect(sheet.locator(".schema-row")).to_have_count(2)
    page.evaluate(_NO_CLIPBOARD_API)
    sheet.locator(".schema-copy").click()
    expect(sheet.locator(".schema-status")).to_have_text("Mermaid copied")
    assert page.evaluate("window.__copied || ''").startswith("erDiagram")

    sheet.locator('[data-view="diagram"]').click()
    expect(sheet.locator(".schema-box")).to_have_count(2)
    surface(page, "settings.data-structure-sheet")
    assert page.evaluate("(b => b.scrollWidth <= b.clientWidth)(document.querySelector('.schema-body'))")
    for part in (".data-structure-sheet", ".data-structure-sheet .schema-done"):
        box, size = page.locator(part).bounding_box(), page.viewport_size
        assert box["x"] >= 0 and box["x"] + box["width"] <= size["width"], (part, box)
        assert box["y"] >= 0 and box["y"] + box["height"] <= size["height"], (part, box)
    sheet.locator(".schema-done").click()
    expect(sheet).to_be_hidden()
    assert [path.name for path in tmp_path.iterdir()] == ["usage.sqlite3"]
