"""The session explorer's model filter, over synthetic records."""

from __future__ import annotations

from src import config
from src.explore import session_explorer


def _ids(body: dict) -> list:
    return [s["session_id"] for s in body["sessions"]]


def test_a_model_keeps_its_sessions_ordered_by_what_it_billed_in_them(rec, settings_file) -> None:
    records = [
        # "big" costs the most overall, but little of it is the chosen model.
        rec(0, session_id="big", model="gpt-5", credits=50.0),
        rec(1, session_id="big", model="claude-sonnet-4", credits=1.0),
        rec(2, session_id="mid", model="claude-sonnet-4", credits=4.0),
        rec(3, session_id="mid", model="Claude Sonnet 4", credits=2.0),  # another spelling of the same model
        rec(4, session_id="free", model="claude-sonnet-4", credits=None),
        rec(5, session_id="other", model="gpt-5", credits=9.0),
    ]
    every = session_explorer.explore(records, "all")
    assert every["model"] == "" and _ids(every)[0] == "big"
    assert "model_use" not in every["sessions"][0]

    body = session_explorer.explore(records, "all", "Claude Sonnet 4")
    assert body["model"] == "claude-sonnet-4"
    assert _ids(body) == ["mid", "big", "free"]
    assert body["sessions"][0]["model_use"] == {"requests": 2, "billed_requests": 2, "credits": 6.0}
    big = body["sessions"][1]
    assert big["model_use"]["credits"] == 1.0 and big["credits"] == 51.0 and big["requests"] == 2
    assert body["sessions"][2]["model_use"]["billed_requests"] == 0  # unbilled, not zero spend
    # The option counts are sessions, the number of rows picking that model shows.
    assert {o["value"]: o["count"] for o in body["models"]} == {"claude-sonnet-4": 3, "gpt-5": 2}


def test_the_options_follow_the_period_and_a_chosen_model_stays_listed(rec, settings_file) -> None:
    records = [rec(0, model="gpt-5"), rec(1, days_ago=40, session_id="old", model="claude-sonnet-4")]
    body = session_explorer.explore(records, "week", "claude-sonnet-4")
    assert body["sessions"] == []
    assert {o["value"]: o["count"] for o in body["models"]} == {"gpt-5": 1, "claude-sonnet-4": 0}


def test_an_alias_filters_as_the_model_it_merges_into(rec, settings_file) -> None:
    config.save({"model_aliases": {"gpt-5": "claude-sonnet-4"}})
    records = [rec(0, model="gpt-5", credits=2.0), rec(1, model="claude-sonnet-4", credits=3.0)]
    body = session_explorer.explore(records, "all", "gpt-5")
    assert body["model"] == "claude-sonnet-4"
    assert body["sessions"][0]["model_use"] == {"requests": 2, "billed_requests": 2, "credits": 5.0}
