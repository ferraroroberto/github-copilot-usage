"""The loading toast a period switch raises while its load runs, in a real browser at a phone viewport.

Summary requests are held back by hand so a load can outlast the toast's half-second delay. Needs
Playwright and an installed Chromium; without them the module is skipped with that reason.
"""

from __future__ import annotations

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from tests.e2e.dashboard.test_dashboard_controls_ui import base_url  # noqa: E402,F401  (the shared synthetic-records server fixture)

SHOW = "document.dispatchEvent(new Event('visibilitychange'))"
SKEW_JS = """
window.__skew = 0;
const realNow = Date.now.bind(Date);
Date.now = () => realNow() + window.__skew;
"""
TOAST = "#toast:not([hidden])"


@pytest.fixture
def page(phone_page, base_url):
    """A loaded dashboard whose summary requests wait in `held` while `hold` is set."""
    phone_page.add_init_script(SKEW_JS)
    phone_page.held = []  # type: ignore[attr-defined]
    phone_page.hold = False  # type: ignore[attr-defined]

    def on_summary(route) -> None:
        if phone_page.hold:
            phone_page.held.append(route)
        else:
            route.continue_()

    phone_page.route("**/api/summary*", on_summary)
    phone_page.goto(base_url + "/")
    phone_page.wait_for_selector("#session-list li", state="attached")
    phone_page.wait_for_function("document.getElementById('freshness').textContent.length > 0")
    return phone_page


def _switch(page, period: str) -> None:
    page.click(f'#period-seg button[data-period="{period}"]')


def _wait_held(page, count: int) -> None:
    for _ in range(50):
        if len(page.held) >= count:
            return
        page.wait_for_timeout(100)
    raise AssertionError("expected %d held summary requests, saw %d" % (count, len(page.held)))


def _release(page) -> None:
    page.hold = False
    for route in page.held:
        route.continue_()
    page.held.clear()


def test_a_slow_switch_counts_the_seconds_then_goes_and_a_newer_switch_restarts_the_count(page):
    page.hold = True
    _switch(page, "week")
    _wait_held(page, 1)
    page.wait_for_selector(TOAST)
    assert page.locator("#toast").inner_text().startswith("Loading data")
    page.wait_for_function("/Loading data.* [1-9]\\d* s/.test(document.getElementById('toast').textContent)", timeout=4000)

    _switch(page, "month")  # a newer switch reuses the toast, so there is still exactly one, counting from zero
    _wait_held(page, 2)
    assert page.evaluate("document.querySelectorAll('.toast').length") == 1
    assert page.locator("#toast").inner_text().strip() == "Loading data…"

    _release(page)
    page.wait_for_selector(TOAST, state="hidden")
    page.wait_for_function("document.querySelector('#period-seg [data-period=month]').getAttribute('aria-pressed') === 'true'")


def test_a_fast_switch_and_a_background_load_show_no_toast(page):
    _switch(page, "week")  # answers at once, well inside the delay
    page.wait_for_function("document.querySelector('#period-seg [data-period=week]').getAttribute('aria-pressed') === 'true'")
    page.wait_for_timeout(900)
    assert page.locator("#toast").is_hidden()

    page.hold = True  # a stale tab coming back loads on its own, and may take as long as it likes
    page.evaluate("window.__skew = 31000")
    page.evaluate(SHOW)
    _wait_held(page, 1)
    page.wait_for_timeout(1200)
    assert page.locator("#toast").is_hidden()
    _release(page)


def test_a_failed_switch_drops_the_toast_and_keeps_the_error_state(page):
    page.hold = True
    _switch(page, "all")
    _wait_held(page, 1)
    page.wait_for_selector(TOAST)
    page.hold = False
    page.held.pop().fulfill(status=500, body="{}")
    page.wait_for_selector(TOAST, state="hidden")
    assert "Live data unavailable" in page.locator("#head-status").inner_text()
