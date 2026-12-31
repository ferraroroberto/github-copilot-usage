"""Optional Telegram nudge when the billing-cycle projection passes the allowance.

The burn-down on the dashboard is only seen when the page is open. When a
Telegram bot token and a chat are set in ``.env``, the server checks the
cycle budget on a timer and sends one message the first time the linear
projection reaches 100% of the allowance, then stays quiet for the rest of
that cycle. Nothing configured → nothing runs, and the settings dialog says
why.

The chat is ``.env``'s own chat id, or, when that is empty, one entry of a
chat file the machine already keeps for its tools. Settings names which of the
two is in use, never the id.

Which cycle already alerted is kept in a small JSON file in the app's
runtime-data folder (never inside the repo), and is written only after
Telegram accepted the message, so a failed send is retried on the next check.
"""

from __future__ import annotations

import json
import logging
import os
import re
from pathlib import Path
from typing import Any, Dict, NamedTuple, Optional

from src import config
from src.runtime_data import runtime_data_dir

try:
    import httpx
except ImportError:  # httpx is a runtime dep, but the alert must never break the server
    httpx = None  # type: ignore[assignment]

_log = logging.getLogger(__name__)
# httpx logs every request URL at INFO, and a Telegram URL carries the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)

APP = "github-copilot-usage"
STATE_FILENAME = "pace-alert.json"
TOKEN_ENV = "COPILOT_USAGE_TELEGRAM_BOT_TOKEN"
CHAT_ENV = "COPILOT_USAGE_TELEGRAM_CHAT_ID"
CHAT_FILE_ENV = "COPILOT_USAGE_TELEGRAM_CHAT_FILE"
CHAT_FILE_KEY_ENV = "COPILOT_USAGE_TELEGRAM_CHAT_FILE_KEY"
# A pace alert is a record to read later, not a call to act now, so the log chat.
DEFAULT_CHAT_FILE_KEY = "telegram_chat_log"
# A table header of the chat file; only the top level and [global] apply to every tool.
_TABLE_LINE = re.compile(r"\s*\[\[?\s*([^\[\],=]+?)\s*\]\]?\s*(?:#.*)?$")
# What Telegram's refusal says when the fault is the chat, not the token or the text.
_UNREACHABLE_CHAT = ("chat not found", "not a member", "bot was kicked")

# The projection is the allowance this cycle will reach at the current pace.
THRESHOLD_PCT = 100.0
# Day one or two of a cycle extrapolates a single busy morning across a month;
# below this the alert waits unless the allowance is already used up.
MIN_DAYS_ELAPSED = 3
# A stated guess: the budget changes only as fast as you use Copilot, so half an
# hour is prompt enough without re-reading logs needlessly.
CHECK_INTERVAL_SECS = 30 * 60
_TIMEOUT_SECS = 10.0


class Chat(NamedTuple):
    """The chat the alert posts to, or why there is none."""

    chat_id: str
    source: Optional[str]  # where the id came from, by name: safe to show
    problem: Optional[str]


def _env(name: str) -> str:
    config.load()  # .env values must be in the environment before reading it
    return os.environ.get(name, "").strip()


def _chat_file_entry(text: str, key: str) -> str:
    """``key``'s value at the top level or under ``[global]``, else empty.

    Reads only ``key = "value"`` lines: Python 3.9 has no TOML parser.
    """
    line_of_key = re.compile(r"""\s*%s\s*=\s*(?:"([^"]*)"|'([^']*)'|(-?\d+))\s*(?:#.*)?$""" % re.escape(key))
    table = ""
    for line in text.splitlines():
        header = _TABLE_LINE.match(line)
        if header:
            table = header.group(1)
            continue
        found = line_of_key.match(line) if table in ("", "global") else None
        if found:
            return next(group for group in found.groups() if group is not None).strip()
    return ""


def resolve_chat() -> Chat:
    """``.env``'s own chat id wins; otherwise the named entry of the shared chat file."""
    own = _env(CHAT_ENV)
    if own:
        return Chat(own, CHAT_ENV + " in .env", None)
    configured = _env(CHAT_FILE_ENV)
    if not configured:
        return Chat("", None, "not set: add %s (or %s) to .env" % (CHAT_ENV, CHAT_FILE_ENV))
    key = _env(CHAT_FILE_KEY_ENV) or DEFAULT_CHAT_FILE_KEY
    path = config.PROJECT_ROOT / Path(configured).expanduser()  # an absolute path replaces the root
    # Only the file's name is ever reported: its folder can carry a user name.
    try:
        text = path.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as exc:
        return Chat("", None, "chat file %s cannot be read (%s)" % (path.name, type(exc).__name__))
    value = _chat_file_entry(text, key)
    if not value:
        return Chat("", None, "chat file %s has no %s entry at the top level or under [global]" % (path.name, key))
    return Chat(value, "%s from %s" % (key, path.name), None)


def chat_source() -> Optional[str]:
    """Which chat the alert uses, by name and never by id; None when there is none."""
    return resolve_chat().source


def channel_reason() -> Optional[str]:
    """Why the alert cannot send, or None when it can."""
    reasons = []
    if not _env(TOKEN_ENV):
        reasons.append("not set: add %s to .env" % TOKEN_ENV)
    problem = resolve_chat().problem
    if problem:
        # With the token missing too, the sentence already opens with "not set".
        reasons.append(problem[len("not set: "):] if reasons and problem.startswith("not set: ") else problem)
    if reasons:
        return "; ".join(reasons)
    if httpx is None:
        return "httpx not installed"
    return None


def should_alert(budget: Dict[str, Any], alerted_cycle: Optional[str]) -> bool:
    """True when the projection crossed the threshold and this cycle has not alerted yet."""
    projected = budget.get("projected_pct")
    if projected is None or projected < THRESHOLD_PCT:
        return False
    if budget.get("cycle_start") == alerted_cycle:
        return False
    used = budget.get("used_pct") or 0.0
    return budget.get("days_elapsed", 0) >= MIN_DAYS_ELAPSED or used >= THRESHOLD_PCT


def format_message(budget: Dict[str, Any]) -> str:
    return (
        "Copilot credits are on pace to exceed your allowance.\n"
        "Projected: {projected:g} of {allowance} credits ({projected_pct:g}%) by {end}.\n"
        "Used so far: {used:g} ({used_pct:g}%) on day {day} of {days}.\n"
        "Local data from one machine only."
    ).format(
        projected=budget["projected_credits"],
        allowance=budget["allowance_credits"],
        projected_pct=budget["projected_pct"],
        end=budget["cycle_end"],
        used=budget["used_credits"],
        used_pct=budget.get("used_pct") or 0.0,
        day=budget["days_elapsed"],
        days=budget["days_total"],
    )


def state_path() -> Path:
    config.load()  # the data-dir override may come from .env
    return runtime_data_dir(APP) / STATE_FILENAME


def load_alerted_cycle() -> Optional[str]:
    try:
        raw = json.loads(state_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as exc:
        _log.warning("⚠️ pace alert: state file unreadable (%s); treating the cycle as not alerted", exc)
        return None
    value = raw.get("alerted_cycle") if isinstance(raw, dict) else None
    return value if isinstance(value, str) else None


def save_alerted_cycle(cycle_start: str) -> None:
    path = runtime_data_dir(APP, create=True) / STATE_FILENAME
    path.write_text(json.dumps({"alerted_cycle": cycle_start}) + "\n", encoding="utf-8")


TEST_TEXT = "TEST ONLY, not a real alert: github-copilot-usage pace alerts will arrive in this chat."


async def send_telegram(text: str, transport: Optional[Any] = None) -> int:
    """Send ``text`` to the configured chat and return Telegram's message id.

    Raises RuntimeError with the reason on any failure, including a 200 that carries no message id,
    so a caller never reports a delivery Telegram did not confirm.
    """
    reason = channel_reason()
    if reason is not None:
        raise RuntimeError("Telegram " + reason)
    chat = resolve_chat()
    url = "https://api.telegram.org/bot" + _env(TOKEN_ENV) + "/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT_SECS, transport=transport) as client:
            # security-exempt: the host is the literal api.telegram.org above; only the owner's bot token and chat id
            # vary, no URL comes from a request or a page, and httpx does not follow redirects by default
            resp = await client.post(url, json={"chat_id": chat.chat_id, "text": text})
    except httpx.HTTPError as exc:
        # The exception text can carry the URL, and the URL carries the token.
        raise RuntimeError("could not reach Telegram (" + type(exc).__name__ + ")") from None
    if resp.status_code != 200:
        try:
            detail = str(resp.json().get("description", ""))
        except ValueError:
            detail = ""
        if any(words in detail.lower() for words in _UNREACHABLE_CHAT):
            raise RuntimeError(
                "Telegram cannot post to the chat given by %s: add the bot to the chat and check the id "
                "(HTTP %d: %s)" % (chat.source, resp.status_code, detail)
            )
        raise RuntimeError("Telegram refused the message (HTTP %d) %s" % (resp.status_code, detail))
    try:
        message_id = resp.json()["result"]["message_id"]
    except (ValueError, KeyError, TypeError):
        message_id = None
    if not isinstance(message_id, int) or isinstance(message_id, bool):
        raise RuntimeError("Telegram answered without confirming delivery (no message id)")
    return message_id


async def check(budget: Dict[str, Any], transport: Optional[Any] = None) -> bool:
    """Alert once per cycle when due; True when a message was sent."""
    if channel_reason() is not None or not should_alert(budget, load_alerted_cycle()):
        return False
    message_id = await send_telegram(format_message(budget), transport=transport)
    save_alerted_cycle(budget["cycle_start"])
    _log.info("✅ pace alert sent (message %d) for the cycle starting %s (projected %s%%)",
              message_id, budget["cycle_start"], budget["projected_pct"])
    return True
