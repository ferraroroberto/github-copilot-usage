"""The Telegram pace alert over a stubbed Telegram API: no network, state in tmp_path."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from src.billing import pace_alert


def _budget(**over):
    b = {
        "cycle_start": "2026-11-01",
        "cycle_end": "2026-11-30",
        "days_elapsed": 15,
        "days_total": 30,
        "allowance_credits": 300,
        "used_credits": 160.0,
        "used_pct": 53.3,
        "projected_credits": 320.0,
        "projected_pct": 106.7,
    }
    b.update(over)
    return b


CHAT_FILE_ENV = "COPILOT_USAGE_TELEGRAM_CHAT_FILE"
CHAT_FILE_KEY_ENV = "COPILOT_USAGE_TELEGRAM_CHAT_FILE_KEY"

SHARED_CHATS = """# chats every local tool shares
[some-project]
telegram_chat_log = "-100999"

[global]
telegram_chat     = "-100111"
telegram_chat_log = "-100222"   # activity record
"""


@pytest.fixture
def channel(monkeypatch, tmp_path):
    monkeypatch.setenv(pace_alert.TOKEN_ENV, "123:abc")
    monkeypatch.setenv(pace_alert.CHAT_ENV, "42")
    # Empty, not absent: a developer's own .env must not fill them in during a test.
    monkeypatch.setenv(CHAT_FILE_ENV, "")
    monkeypatch.setenv(CHAT_FILE_KEY_ENV, "")
    monkeypatch.setenv("GITHUB_COPILOT_USAGE_DATA_DIR", str(tmp_path))
    return tmp_path


class Telegram:
    """A stand-in Telegram API that records each sendMessage body."""

    def __init__(self, status=200, body=None):
        self.status = status
        self.body = body if body is not None else {"ok": True, "result": {"message_id": 1}}
        self.sent = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.sent.append(json.loads(request.content))
        return httpx.Response(self.status, json=self.body)

    @property
    def transport(self):
        return httpx.MockTransport(self)


def _check(budget, api):
    return asyncio.run(pace_alert.check(budget, transport=api.transport))


@pytest.mark.parametrize("budget, alerted, expected", [
    (_budget(), None, True),
    (_budget(projected_pct=99.9), None, False),
    (_budget(projected_pct=None), None, False),
    (_budget(), "2026-11-01", False),
    (_budget(), "2026-10-01", True),
    (_budget(days_elapsed=2), None, False),
    (_budget(days_elapsed=1, used_pct=100.0, projected_pct=3000.0), None, True),
])
def test_should_alert(budget, alerted, expected):
    assert pace_alert.should_alert(budget, alerted) is expected


def test_sends_once_per_cycle(channel):
    api = Telegram()
    assert _check(_budget(), api) is True
    assert _check(_budget(projected_pct=120.0), api) is False
    assert len(api.sent) == 1
    assert api.sent[0]["chat_id"] == "42"
    assert "106.7%" in api.sent[0]["text"] and "300 credits" in api.sent[0]["text"]

    nxt = _budget(cycle_start="2026-12-01", cycle_end="2026-12-31")
    assert _check(nxt, api) is True
    assert len(api.sent) == 2


def test_failed_send_is_retried_next_check(channel):
    refused = Telegram(status=400, body={"ok": False, "description": "Bad Request: chat not found"})
    with pytest.raises(RuntimeError, match="chat not found"):
        _check(_budget(), refused)
    assert pace_alert.load_alerted_cycle() is None

    assert _check(_budget(), Telegram()) is True
    assert pace_alert.load_alerted_cycle() == "2026-11-01"


def test_network_error_does_not_leak_the_token(channel):
    def boom(request):
        raise httpx.ConnectError("failed for " + str(request.url))

    with pytest.raises(RuntimeError) as err:
        asyncio.run(pace_alert.send_telegram("hi", transport=httpx.MockTransport(boom)))
    assert "123:abc" not in str(err.value)


def test_not_configured_sends_nothing(channel, monkeypatch):
    monkeypatch.setenv(pace_alert.CHAT_ENV, "")
    assert pace_alert.CHAT_ENV in pace_alert.channel_reason()
    api = Telegram()
    assert _check(_budget(), api) is False
    assert api.sent == []
    with pytest.raises(RuntimeError, match="not set"):
        asyncio.run(pace_alert.send_telegram("hi", transport=api.transport))


def test_unreadable_state_counts_as_not_alerted(channel):
    (channel / pace_alert.STATE_FILENAME).write_text("{not json", encoding="utf-8")
    assert pace_alert.load_alerted_cycle() is None


def test_send_returns_telegrams_message_id(channel):
    api = Telegram(body={"ok": True, "result": {"message_id": 777}})
    assert asyncio.run(pace_alert.send_telegram("hi", transport=api.transport)) == 777


def test_a_200_without_a_message_id_is_not_a_delivery(channel):
    api = Telegram(body={"ok": True})
    with pytest.raises(RuntimeError, match="without confirming delivery"):
        asyncio.run(pace_alert.send_telegram("hi", transport=api.transport))
    # check() must not mark the cycle alerted on an unconfirmed send, so the next check retries.
    with pytest.raises(RuntimeError):
        _check(_budget(), api)
    assert pace_alert.load_alerted_cycle() is None


def test_test_endpoint_reports_the_message_id_and_marks_the_text(channel, monkeypatch, settings_file):
    from starlette.testclient import TestClient

    from app.server import app

    api = Telegram(body={"ok": True, "result": {"message_id": 4242}})
    real = pace_alert.send_telegram

    async def via_stub(text, transport=None):
        return await real(text, transport=api.transport)

    monkeypatch.setattr(pace_alert, "send_telegram", via_stub)
    # Never entered as a context manager: startup runs the alert timer, which scans this machine's logs.
    body = TestClient(app).post("/api/alerts/test").json()
    assert body == {"ok": True, "reason": None, "message_id": 4242}
    assert api.sent[0]["text"].startswith("TEST ONLY")
    assert api.sent[0]["chat_id"] == "42"


@pytest.fixture
def shared(channel, monkeypatch):
    """No chat id of its own, and a shared chat file to fall back on."""
    path = channel / "chats.toml"
    path.write_text(SHARED_CHATS, encoding="utf-8")
    monkeypatch.setenv(pace_alert.CHAT_ENV, "")
    monkeypatch.setenv(CHAT_FILE_ENV, str(path))
    return path


def _send(api):
    return asyncio.run(pace_alert.send_telegram("hi", transport=api.transport))


@pytest.mark.parametrize("key, expected", [("", "-100222"), ("telegram_chat", "-100111")])
def test_an_unset_chat_id_falls_back_to_the_global_entry_of_the_chat_file(shared, monkeypatch, key, expected):
    monkeypatch.setenv(CHAT_FILE_KEY_ENV, key)
    api = Telegram()
    assert pace_alert.channel_reason() is None
    _send(api)
    assert api.sent[0]["chat_id"] == expected
    source = pace_alert.chat_source()
    assert (key or "telegram_chat_log") in source and "chats.toml" in source
    assert expected not in source and str(shared.parent) not in source


def test_a_set_chat_id_wins_over_the_chat_file(shared, monkeypatch):
    monkeypatch.setenv(pace_alert.CHAT_ENV, "42")
    api = Telegram()
    _send(api)
    assert api.sent[0]["chat_id"] == "42"
    assert pace_alert.CHAT_ENV in pace_alert.chat_source()


@pytest.mark.parametrize("content, expected", [
    (None, "cannot be read"),
    ('[global]\ntelegram_chat_log = ""\n', "no telegram_chat_log entry"),
    ('[some-project]\ntelegram_chat_log = "-100999"\n', "no telegram_chat_log entry"),
])
def test_a_chat_file_that_gives_no_chat_says_why(shared, content, expected):
    if content is None:
        shared.unlink()
    else:
        shared.write_text(content, encoding="utf-8")
    assert expected in pace_alert.channel_reason()
    assert pace_alert.chat_source() is None


def test_no_token_and_no_chat_are_distinct_reasons(channel, monkeypatch):
    monkeypatch.setenv(pace_alert.TOKEN_ENV, "")
    no_token = pace_alert.channel_reason()
    monkeypatch.setenv(pace_alert.TOKEN_ENV, "123:abc")
    monkeypatch.setenv(pace_alert.CHAT_ENV, "")
    no_chat = pace_alert.channel_reason()
    assert pace_alert.TOKEN_ENV in no_token and pace_alert.CHAT_ENV not in no_token
    assert pace_alert.CHAT_ENV in no_chat and pace_alert.TOKEN_ENV not in no_chat
    assert CHAT_FILE_ENV in no_chat


@pytest.mark.parametrize("status, description", [
    (400, "Bad Request: chat not found"),
    (403, "Forbidden: bot is not a member of the supergroup chat"),
    (403, "Forbidden: bot was kicked from the channel chat"),
])
def test_a_chat_the_bot_cannot_post_to_says_so_plainly(channel, status, description):
    api = Telegram(status=status, body={"ok": False, "description": description})
    with pytest.raises(RuntimeError) as err:
        _send(api)
    text = str(err.value)
    assert "add the bot to the chat" in text and description in text
    assert pace_alert.CHAT_ENV in text and "123:abc" not in text


def test_another_refusal_keeps_telegrams_own_words(channel):
    api = Telegram(status=401, body={"ok": False, "description": "Unauthorized"})
    with pytest.raises(RuntimeError, match=r"HTTP 401\) Unauthorized") as err:
        _send(api)
    assert "add the bot" not in str(err.value)


def test_settings_names_the_chat_in_use_without_its_id(shared, settings_file):
    from starlette.testclient import TestClient

    from app.server import app

    body = TestClient(app).get("/api/config").json()  # not entered: see the endpoint test above
    assert body["pace_alert_reason"] is None
    assert body["pace_alert_chat"] == "telegram_chat_log from chats.toml"
    assert "-100222" not in json.dumps(body)


def test_a_send_at_the_servers_log_level_never_logs_the_token(channel, caplog):
    import app.server  # noqa: F401 -- sets the logging the running server has

    caplog.set_level("INFO")
    _send(Telegram())
    assert "123:abc" not in caplog.text


def test_a_missing_token_and_chat_read_as_one_sentence(monkeypatch):
    for name in (pace_alert.TOKEN_ENV, pace_alert.CHAT_ENV, pace_alert.CHAT_FILE_ENV):
        monkeypatch.delenv(name, raising=False)
    reason = pace_alert.channel_reason()
    assert reason.count("not set") == 1
    assert pace_alert.TOKEN_ENV in reason and pace_alert.CHAT_ENV in reason
