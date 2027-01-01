"""The Sessions list narrowed to one model, in a real browser at a phone viewport, over synthetic records.

Needs Playwright and an installed Chromium; without them the module is skipped with that reason.
The page's usage-log posts are intercepted so the run writes nothing to the user's data.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Iterator, List

import pytest

sync_api = pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from src.analysis import aggregate  # noqa: E402
from src.sources.vscode_parser import RequestRecord  # noqa: E402
from tests.conftest import TODAY_NOON  # noqa: E402
from tests.e2e._geometry import assert_min_target  # noqa: E402


def _records() -> List[RequestRecord]:
    """"Big" costs the most overall but little of it is claude-sonnet, so the two orders differ."""
    rows = [("big", "gpt-5-mini", 50.0), ("big", "claude-sonnet", 1.0), ("mid", "claude-sonnet", 6.0),
            ("other", "gpt-5-mini", 9.0)]
    return [
        RequestRecord(
            ide="Code", source="vscode", project_key="e:\\alpha", project_name="alpha", project_path=None,
            session_id="sess-" + sid, session_title=sid.title() + " session", request_id="req-%d" % n,
            ts=TODAY_NOON - timedelta(minutes=n), message="synthetic prompt %d" % n, mode="agent",
            model_requested="m", model=model, prompt_tokens=1000, completion_tokens=100, credits=credits,
            elapsed_ms=500,
        )
        for n, (sid, model, credits) in enumerate(rows)
    ]


@pytest.fixture(scope="module")
def base_url(serve) -> Iterator[str]:
    original = aggregate.gather_records
    aggregate.gather_records = lambda: (_records(), [])  # type: ignore[assignment]
    with serve() as url:
        yield url
    aggregate.gather_records = original  # type: ignore[assignment]


def _wait_rows(page, expected: List[str]) -> None:
    """Wait until the list reads exactly these "title figure" rows, in order."""
    page.wait_for_function(
        "want => JSON.stringify([...document.querySelectorAll('#session-list li')].map(li =>"
        " li.querySelector('.action-row-title').textContent + ' ' +"
        " li.querySelector('.action-row-meta-tail').textContent)) === JSON.stringify(want)",
        arg=expected,
    )


EVERY = ["Big session 51 cr", "Other session 9 cr", "Mid session 6 cr"]
SONNET = ["Mid session 6 cr", "Big session 1 cr"]
MINI = ["Big session 50 cr", "Other session 9 cr"]


def test_the_model_filter_narrows_and_reorders_the_list_and_survives_reload_back_and_by_model(phone_page, base_url):
    page = phone_page
    page.goto(base_url + "/")
    page.click('.tabs .tab[data-tab="sessions"]')
    _wait_rows(page, EVERY)

    page.click("#filters-btn")
    assert page.locator("#filters-model option").all_inner_texts() == [
        "All models", "claude-sonnet (2)", "gpt-5-mini (2)",
    ]
    page.select_option("#filters-model", "claude-sonnet")
    _wait_rows(page, SONNET)
    page.click("#filters-done")
    assert "session_model=claude-sonnet" in page.url
    assert page.inner_text("#filters-count") == "1"
    assert "claude-sonnet" in page.inner_text("#sessions-model-note")
    assert "1 of 2 req" in page.locator("#session-list li").nth(1).inner_text()

    page.reload()
    _wait_rows(page, SONNET)
    page.go_back()
    _wait_rows(page, EVERY)
    assert "session_model" not in page.url and page.locator("#sessions-model-note").is_hidden()
    page.go_forward()
    _wait_rows(page, SONNET)

    # "By model" opens the list narrowed to the tapped model, and Back returns to the table.
    page.click('.tabs .tab[data-tab="breakdown"]')
    link = page.locator('#model-table .reference-link[data-model="gpt-5-mini"]')
    assert_min_target(link)
    # The cell clips, so the expanded area counts only where a tap really lands on the link.
    link.scroll_into_view_if_needed()
    assert link.evaluate(
        "el => { const r = el.getBoundingClientRect(), x = r.left + r.width / 2, y = r.top + r.height / 2;"
        " return [[0, -21], [0, 21], [-21, 0], [21, 0]].every(([dx, dy]) =>"
        " el.contains(document.elementFromPoint(x + dx, y + dy))); }"
    )
    link.click()
    page.wait_for_selector("#pane-sessions:not([hidden])")
    _wait_rows(page, MINI)
    page.go_back()
    page.wait_for_selector("#pane-breakdown:not([hidden])")
    assert "session_model=claude-sonnet" in page.url

    # A link naming a model nothing used opens on Sessions and offers one way out at a time.
    page.goto(base_url + "/?session_model=no-such-model")
    page.wait_for_selector("#pane-sessions:not([hidden]) #sessions-empty:not([hidden])")
    assert "no-such-model" in page.inner_text("#sessions-empty-text")
    assert page.locator("#sessions-all-models").is_hidden()
    page.click("#sessions-empty [data-show-all]")
    page.click("#sessions-all-models")
    _wait_rows(page, EVERY)
    assert "session_model" not in page.url
    assert page.evaluate("document.documentElement.scrollWidth <= document.documentElement.clientWidth")
