"""Context %: the definition, the unknowns, the documented table and the figures built from them."""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.analysis import aggregate, context_window
from src.sources import cli_parser
from src.sources.cli_session_store import StoreSnapshot, UsageCall
from src.sources.vscode_parser import RequestRecord

DOC = Path(__file__).resolve().parents[3] / "docs" / "context-usage.md"


def _rec(n: int = 1, **kw) -> RequestRecord:
    base = dict(
        ide="Code", source="vscode", project_key="p", project_name="p", project_path=None,
        session_id="s", session_title="s", request_id="r%d" % n,
        ts=datetime.now(tz=timezone.utc) - timedelta(seconds=100 - n), message="", mode="agent",
        model_requested="m", model="claude-haiku-4.5", prompt_tokens=1, completion_tokens=1,
        credits=1.0, elapsed_ms=None, context_tokens=50_000,
    )
    base.update(kw)
    return RequestRecord(**base)


def test_the_percent_is_one_calls_prompt_over_the_window_and_unknown_is_never_zero():
    assert context_window.context_pct(_rec()) == 25.0
    assert context_window.context_pct(_rec(model="Claude Haiku 4-5")) == 25.0
    assert context_window.context_pct(_rec(model="claude-haiku-9")) is None  # no sibling's window
    assert context_window.context_pct(_rec(context_tokens=None)) is None
    assert context_window.context_pct(_rec(context_tokens=0)) is None


def test_stats_leave_unknown_requests_out_and_count_strictly_above_each_mark():
    records = [_rec(1, context_tokens=40_000), _rec(2, context_tokens=80_000), _rec(3, model="mystery")]
    s = context_window.stats(records)
    assert (s["context_peak_pct"], s["context_avg_pct"], s["context_median_pct"]) == (40.0, 30.0, 30.0)
    assert (s["context_above_20"], s["context_above_30"]) == (1, 1)  # exactly 20% is not above 20%
    assert (s["context_requests"], s["context_unknown_requests"]) == (2, 1)
    empty = context_window.stats([_rec(model="mystery")])
    assert empty["context_peak_pct"] is None and empty["context_above_20"] is None


def test_the_documented_table_is_the_one_in_the_code():
    rows = re.findall(r"^\| `([^`]+)` \| ([\d,]+) \|$", DOC.read_text(encoding="utf-8"), re.MULTILINE)
    assert {name: int(n.replace(",", "")) for name, n in rows} == context_window.WINDOWS


def test_a_cli_turn_takes_its_largest_call_not_the_sum_of_them():
    calls = [
        UsageCall("s", 0, "claude-haiku-4.5", total, 1, 0, 0, 0, "2026-11-01T00:00:0%d" % i, None)
        for i, total in enumerate((30_000, 90_000, None))
    ]
    record = cli_parser._store_records(StoreSnapshot(calls=calls), Path("no-such-folder"))[0]
    assert record.context_tokens == 90_000 and record.prompt_tokens == 120_000


def test_sessions_and_the_trend_carry_the_figures_and_the_trend_filters_narrow_only_them():
    records = [
        _rec(1, context_tokens=40_000),
        _rec(2, context_tokens=80_000, project_key="q", project_name="q", session_id="t"),
    ]
    by_id = {row["session_id"]: row for row in aggregate.get_sessions(records)}
    assert by_id["s"]["context_peak_pct"] == 20.0 and by_id["t"]["context_avg_pct"] == 40.0
    latest = aggregate.get_trends(records, "today", project="q")["time_series"][-1]
    assert latest["context"]["context_peak_pct"] == 40.0 and latest["context"]["context_requests"] == 1
    assert latest["models"]["claude-haiku-4.5"]["requests"] == 2
    detail = aggregate.get_session_detail(records, "s")["requests_detail"][0]
    assert (detail["context_window"], detail["context_pct"]) == (200_000, 20.0)
