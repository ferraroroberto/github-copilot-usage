"""Settings → Available features in a real browser, at a phone width, in both themes.

Each block is switched off and on again through the page: its UI hides, its calls stop, and it
returns with no reload. Needs Playwright and an installed Chromium; without them the module is skipped.
Every usage-log post is intercepted and counted, so the run writes nothing to the user's data.
"""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, List

import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")

from src import config  # noqa: E402
from src.analysis import aggregate  # noqa: E402
from src.billing import billing  # noqa: E402
from src.store import refresh  # noqa: E402
from tests.e2e.dashboard.test_dashboard_controls_ui import _records  # noqa: E402


@pytest.fixture(scope="module")
def base_url(serve, tmp_path_factory) -> Iterator[str]:
    original = (aggregate.gather_records, config.CONFIG_PATH, refresh.store, billing._read_pat)
    aggregate.gather_records = lambda: (_records(), [])  # type: ignore[assignment]
    config.CONFIG_PATH = Path(tmp_path_factory.mktemp("cfg")) / "config.json"
    config._loaded, config._cache = False, {}
    refresh.store = refresh.SnapshotStore()
    billing._read_pat = lambda: ""  # type: ignore[assignment]
    with serve() as url:
        yield url
    aggregate.gather_records, config.CONFIG_PATH, refresh.store, billing._read_pat = original  # type: ignore[assignment]
    config._loaded, config._cache = False, {}


@pytest.fixture
def page(phone_page, phone_context, base_url):
    config.save({"features": {}})
    phone_page.usage_posts = phone_context.usage_posts  # type: ignore[attr-defined]
    phone_page.billing_calls = []  # type: ignore[attr-defined]
    phone_page.route("**/api/billing*", lambda route: (phone_page.billing_calls.append(route.request.url), route.continue_()))
    phone_page.goto(base_url + "/")
    phone_page.wait_for_selector("#session-list li", state="attached")
    yield phone_page
    config.save({"features": {}})


def _open_settings(page) -> None:
    page.click("#settings-btn")
    page.wait_for_selector("#settings-dialog[open]")


def _switch(page, block: str):
    return page.locator('[data-feature="%s"]' % block)


LABELS = {
    "copilot_cli": "Copilot CLI sessions", "billing_card": "Official billing card",
    "pace_alert": "Pace alert", "usage_log": "Usage log",
}


def _toggle(page, block: str, on: bool) -> None:
    """Flip one switch and wait for the server's answer to have been applied to the page (the toast says so)."""
    if _switch(page, block).get_attribute("aria-checked") == str(on).lower():
        return
    _switch(page, block).click()
    page.wait_for_function(
        "t => document.querySelector('#toast').textContent === t",
        arg=LABELS[block] + (" on" if on else " off"),
    )


def _flush_usage(page) -> int:
    """Leave the page the way a visitor does, which makes a running usage log send, and count the sends."""
    before = len(page.usage_posts)
    page.evaluate("window.dispatchEvent(new Event('pagehide'))")
    page.wait_for_timeout(300)
    return len(page.usage_posts) - before


def test_billing_card_off_hides_it_and_stops_its_calls_then_restores_them_and_says_when_it_cannot_run(page):
    page.wait_for_function("document.querySelector('#billing-note').textContent !== ''")
    assert page.locator("#billing-card").is_visible() and page.billing_calls
    _open_settings(page)
    assert [b.get_attribute("aria-checked") for b in page.locator("[data-feature]").all()] == ["true"] * 4
    assert page.locator('.settings-row[data-feature-ui="billing_card"]').is_visible()
    # With no token the block says so and stays switchable.
    hint = _switch(page, "billing_card").locator("xpath=ancestor::label").locator(".settings-row-hint")
    assert hint.inner_text() == "Unavailable on this machine"
    note = page.locator("#features-note")
    assert note.is_visible() and "GITHUB_COPILOT_BILLING_PAT" in note.inner_text()
    # Each setup instruction is said once on the whole page, with its restart step.
    page_text = page.locator("#settings-dialog").inner_text()
    assert page_text.count("GITHUB_COPILOT_BILLING_PAT") == 1
    assert page_text.count("COPILOT_USAGE_TELEGRAM_BOT_TOKEN") == 1
    assert "Restart after editing .env." in note.inner_text()

    _toggle(page, "billing_card", False)
    assert page.locator("#billing-card").is_hidden()
    assert page.locator('.settings-row[data-feature-ui="billing_card"]').is_hidden()
    calls = len(page.billing_calls)
    page.click("#settings-close")
    page.click('[data-period="week"]')  # a refresh, which is what polls the billing card
    page.wait_for_timeout(500)
    assert len(page.billing_calls) == calls

    _open_settings(page)
    _toggle(page, "billing_card", True)
    page.click("#settings-close")
    page.wait_for_function("document.querySelector('#billing-card').offsetParent !== null")
    assert len(page.billing_calls) > calls


def test_pace_alert_off_hides_its_status_and_on_restores_it(page):
    row = page.locator('.settings-row[data-feature-ui="pace_alert"]')
    _open_settings(page)
    assert row.is_visible() and page.locator("#set-alert-note").is_visible()
    # No bot token here, so there is no test message to send: the Alerts group has no row and stays away.
    assert page.locator("#group-alerts").is_hidden() and page.locator("#alert-test").is_hidden()
    _toggle(page, "pace_alert", False)
    assert row.is_hidden() and page.locator("#set-alert-note").is_hidden()
    _toggle(page, "pace_alert", True)
    assert row.is_visible() and page.locator("#set-alert-note").is_visible()


def test_usage_log_off_sends_nothing_and_on_sends_again(page):
    assert _flush_usage(page) > 0  # the log is running
    _open_settings(page)
    _toggle(page, "usage_log", False)
    page.click("#settings-close")
    page.click("#tab-trends")
    assert _flush_usage(page) == 0

    _open_settings(page)
    _toggle(page, "usage_log", True)
    page.click("#settings-close")
    assert _flush_usage(page) > 0


def test_copilot_cli_switch_persists_across_a_reload(page, base_url):
    _open_settings(page)
    _toggle(page, "copilot_cli", False)
    page.reload()
    page.wait_for_selector("#session-list li", state="attached")
    _open_settings(page)
    assert _switch(page, "copilot_cli").get_attribute("aria-checked") == "false"
    assert config.load()["features"] == {"copilot_cli": False}


# How far the Text size control and its segments stick out of the row's padding box, in px.
TEXT_SIZE_FIT = """() => {
  const control = document.querySelector('#set-textsize');
  const row = control.closest('.settings-row');
  const style = getComputedStyle(row), box = row.getBoundingClientRect();
  const left = box.left + parseFloat(style.paddingLeft), right = box.right - parseFloat(style.paddingRight);
  const parts = [control, ...control.children].map((el) => el.getBoundingClientRect());
  return {
    outside: Math.max(0, ...parts.map((r) => Math.max(left - r.left, r.right - right))),
    scrolls: row.scrollWidth - row.clientWidth,
  };
}"""


def test_the_settings_rows_fit_the_screen_in_both_themes(page):
    _open_settings(page)
    for width in (390, 360):
        page.set_viewport_size({"width": width, "height": 844})
        for theme in ("light", "dark"):
            for size in ("small", "default", "large"):
                page.evaluate(
                    "([t, s]) => Object.assign(document.documentElement.dataset, {theme: t, textsize: s})",
                    [theme, size],
                )
                fit = page.evaluate(TEXT_SIZE_FIT)
                assert fit["outside"] <= 0.5 and fit["scrolls"] == 0, (width, theme, size, fit)
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("document.documentElement.dataset.textsize = 'default'")
    for theme in ("light", "dark"):
        page.evaluate("t => document.documentElement.setAttribute('data-theme', t)", theme)
        page.locator("#group-features").scroll_into_view_if_needed()
        overflow: List[bool] = page.evaluate(
            "() => [document.documentElement, document.querySelector('#settings-dialog')]"
            ".map(el => el.scrollWidth > el.clientWidth)"
        )
        assert overflow == [False, False], theme
        for switch in page.locator("[data-feature]").all():
            box = switch.bounding_box()
            row = switch.locator("xpath=ancestor::label").bounding_box()
            assert box["x"] + box["width"] <= row["x"] + row["width"] + 1, theme
            assert row["height"] >= 44, theme

    # Security: the Password row opens the sheet, and a save shows on the row with no restart to take.
    state = page.locator("#securityPasswordRow .settings-row-value")
    assert state.inner_text() == "Not set"
    page.click("#securityPasswordRow")
    page.fill(".security-password-new", "correct horse")
    page.fill(".security-password-confirm", "correct horse")
    page.click(".security-password-save")
    page.wait_for_selector(".security-password-done", state="visible")
    assert page.locator(".security-password-restart").is_hidden()
    page.click(".security-password-done")
    assert state.inner_text() == "Set"
