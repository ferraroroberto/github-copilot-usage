"""The main page keeps the fleet's request budget in a real browser.

On a fake clock the page is loaded, left alone for a visible minute and then for a hidden minute,
and every API request is counted by path (the probe and its rules: `_request_budget.py`). The
records are synthetic. Needs Playwright with an installed Chromium and Python 3.11+ (the probe
reads `.fleet.toml` with `tomllib`); without them the module is skipped with that reason.
"""

from __future__ import annotations

import time
from pathlib import Path

import httpx
import pytest

pytest.importorskip("playwright.sync_api", reason="playwright is not installed")
pytest.importorskip("tomllib", reason="the request-budget probe reads .fleet.toml with tomllib (Python 3.11+)")

from tests.e2e.budget._request_budget import (  # noqa: E402
    assert_request_budget,
    measure_request_budget,
    visible_budget,
)
from tests.e2e.dashboard.test_dashboard_controls_ui import base_url  # noqa: E402,F401  (the shared synthetic-records server fixture)

REPO_ROOT = Path(__file__).resolve().parents[3]

# The one request the hidden minute may hold: the usage log sends its `session_end` event as a beacon
# in the same instant the page turns hidden, so the visit's last event is not lost with the tab. It
# is a single send at the transition; nothing is sent for the rest of the minute.
HIDE_BEACON = "/api/usage/events"

# The server's own answer while its startup update check (a real `git fetch`) is still running; the page's
# startup toast re-reads this path every 3 s of page time until the answer changes.
STARTUP_CHECK = "/api/restart/startup-check"
CHECKING = "checking"
# Real seconds the check may take. The fetch crosses the network, so this is a stated guess, not a measurement.
STARTUP_CHECK_WAIT_S = 60.0
STARTUP_CHECK_POLL_S = 0.25
# With the answer already there the page's startup toast reads it once and stops, so a visible minute holds at
# most that read; more means the page is polling a check that has already settled.
STARTUP_CHECK_READS_PER_MINUTE_MAX = 1


def settle_startup_check(base_url: str) -> None:
    """Wait, in real time, until the server's startup update check has an answer.

    The probe runs the page on a fake clock, so a visible minute passes in a few real seconds. A check
    still running then makes the page poll this path about 18 times, and those reads are the check's
    cost, not the page's own polling the budget is about. With the answer already there, the page's first
    read is its last. The budget itself is not touched.
    """
    deadline = time.monotonic() + STARTUP_CHECK_WAIT_S
    while True:
        state = httpx.get(base_url + STARTUP_CHECK, timeout=10).json().get("state")
        if state != CHECKING:
            return
        if time.monotonic() >= deadline:
            pytest.fail(f"the startup update check was still {CHECKING!r} after {STARTUP_CHECK_WAIT_S:.0f} s")
        time.sleep(STARTUP_CHECK_POLL_S)


def test_main_page_keeps_its_request_budget(phone_page, base_url):
    settle_startup_check(base_url)
    reading = measure_request_budget(phone_page, base_url + "/")
    assert reading.hidden.pop(HIDE_BEACON, 0) <= 1, f"the usage log beacons once on hiding: {reading.summary()}"
    reads = reading.visible.get(STARTUP_CHECK, 0)
    assert reads <= STARTUP_CHECK_READS_PER_MINUTE_MAX, (
        f"the startup check was read {reads} times in a visible minute, at most "
        f"{STARTUP_CHECK_READS_PER_MINUTE_MAX} once it has settled: {reading.summary()}"
    )
    assert_request_budget(reading, visible_budget(REPO_ROOT))
