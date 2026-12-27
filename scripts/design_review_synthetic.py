"""A throwaway dashboard over invented usage, for the design review's synthetic run.

``[design.review.synthetic]`` in ``.fleet.toml`` runs this with the venv python from the repo root. It serves
the real app in this process on a free loopback port over invented records, prints ``URL=<base>`` once the
server has started, waits until stdin closes, then stops it and removes its temp folder.

``isolated_machine`` keeps this machine out of it: no Copilot log, config.json, .env, token, runtime data or
app password is read or written. The browser tests run under it too, so their captures are as clean. This
script also blocks outbound connections and refuses every restart POST, which would restart the real tray.
"""

from __future__ import annotations

import contextlib
import logging
import os
import socket
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterator, List, Tuple
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src import config, password  # noqa: E402
from src.analysis import aggregate  # noqa: E402
from src.billing import billing, pace_alert  # noqa: E402
from src.sources import discovery  # noqa: E402
from src.sources.vscode_parser import RequestRecord  # noqa: E402

logger = logging.getLogger("design_review_synthetic")

STARTUP_TIMEOUT_S = 30.0
STOP_TIMEOUT_S = 10.0
# What a developer's shell or an earlier .env load may carry into this process.
MACHINE_ENV = (
    billing.PAT_ENV, pace_alert.TOKEN_ENV, pace_alert.CHAT_ENV, pace_alert.CHAT_FILE_ENV, pace_alert.CHAT_FILE_KEY_ENV,
    "COPILOT_USAGE_PORT", "COPILOT_USAGE_CONFIG",
)


@contextlib.contextmanager
def isolated_machine(workdir: Path) -> Iterator[None]:
    """Point everything the app would read or write on this machine at ``workdir``, and restore it after."""
    with mock.patch.dict(os.environ, {
        "GITHUB_COPILOT_USAGE_DATA_DIR": str(workdir / "data"),
        password.ENV_VAR: str(workdir / "app_password.json"),
    }):
        for name in MACHINE_ENV:
            os.environ.pop(name, None)
        with mock.patch.multiple(
            config, CONFIG_PATH=workdir / "config.json", ENV_PATH=workdir / ".env", _loaded=False, _cache={}
        ), mock.patch.object(discovery, "discover_roots", return_value=[]), mock.patch.object(
            discovery, "copilot_cli_dir", return_value=None
        ):
            yield


PROJECTS = ("atlas-web", "ledger-api", "field-notes", "build-scripts")
# (model, credits per request)
MODELS = (("claude-sonnet-4.5", 3.0), ("gpt-5", 2.0), ("gpt-5-mini", 0.5), ("gemini-2.5-pro", 1.5))
PROMPTS = (
    "Explain how the retry queue drains",
    "Add pagination to the list endpoint",
    "Why does this test fail only on the second run?",
    "Refactor the parser into smaller functions",
    "Write a migration for the new status column",
)
# A tool-heavy prompt, so the composition card, the drill-down and the insights all have something to say.
COMPOSITION = [
    {"category": "System", "label": "System Instructions", "percentageOfPrompt": 15},
    {"category": "System", "label": "Tool Definitions", "percentageOfPrompt": 55},
    {"category": "User Context", "label": "Messages", "percentageOfPrompt": 20},
    {"category": "User Context", "label": "Files", "percentageOfPrompt": 10},
]
SESSIONS = 40
PER_SESSION = 6


def synthetic_records(now: datetime) -> List[RequestRecord]:
    """Invented requests, newest first: several a day for the last week, then thinning out over ten weeks."""
    rows: List[RequestRecord] = []
    for s in range(SESSIONS):
        project = PROJECTS[s % len(PROJECTS)]
        cli = s % 7 == 6
        start = now - timedelta(days=s // 3 if s < 21 else 7 + (s - 21) * 3, hours=s % 3)
        for n in range(PER_SESSION):
            model, credits = MODELS[(s + n // 3) % len(MODELS)]
            tokens = 8_000 + 3_000 * n + 500 * (s % 5)
            rows.append(RequestRecord(
                ide="Copilot CLI" if cli else "Code",
                source="cli" if cli else "vscode",
                project_key=project,
                project_name=project,
                project_path=None,
                session_id="synthetic-%02d" % s,
                session_title="%s (%s)" % (PROMPTS[s % len(PROMPTS)], project),
                request_id="synthetic-%02d-%d" % (s, n),
                ts=start - timedelta(minutes=(PER_SESSION - n) * 4),
                message=PROMPTS[(s + n) % len(PROMPTS)],
                mode=("agent", "ask", "edit")[s % 3],
                model_requested="auto",
                model=model,
                prompt_tokens=tokens,
                context_tokens=tokens * (3 + n % 5),
                completion_tokens=300 + 40 * n,
                credits=None if (s + n) % 17 == 16 else credits,
                elapsed_ms=2_000 + 350 * n,
                prompt_details=[] if cli else COMPOSITION,
                context_items=[] if cli else ["README.md", "run tests", "search the workspace"][: 1 + n % 3],
                error=(s + n) % 23 == 22,
                cache_read_tokens=tokens // 2 if cli else 0,
                cache_write_tokens=400 if cli else 0,
                usage_source="session-store" if cli else "vscode",
            ))
    return sorted(rows, key=lambda r: r.ts, reverse=True)


def synthetic_gather() -> Tuple[List[RequestRecord], List[dict]]:
    """The stand-in for ``aggregate.gather_records``: the records and one invented source row per editor."""
    records = synthetic_records(datetime.now().astimezone())
    sources = []
    for ide, kind, path in (("Code", "vscode", "invented/editor/User"), ("Copilot CLI", "cli", "invented/session-state")):
        mine = [r for r in records if r.ide == ide]
        sources.append({
            "ide": ide, "path": path, "origin": "auto", "kind": kind,
            "session_files": len({r.session_id for r in mine}), "requests": len(mine),
            "duplicates_ignored": 0, "last_activity": mine[0].ts.isoformat(),
        })
    return records, sources


def without_restart(app: Any) -> Any:
    """``app`` refusing every restart write: the POSTs run this checkout's ``tray.bat``, the real tray.

    The read stays, so the footer still wires its restart sheet and the review sees it.
    """
    async def wrapped(scope, receive, send):
        if scope["type"] == "http" and scope["path"].startswith("/api/restart") and scope["method"] != "GET":
            await send({"type": "http.response.start", "status": 403, "headers": []})
            await send({"type": "http.response.body", "body": b""})
            return
        await app(scope, receive, send)

    return wrapped


@contextlib.contextmanager
def synthetic_server() -> Iterator[str]:
    """Yield the base URL of the dashboard served over invented records; stop it on exit."""
    with tempfile.TemporaryDirectory(prefix="copilot-usage-synthetic-", ignore_cleanup_errors=True) as tmp:
        with isolated_machine(Path(tmp)), mock.patch.object(aggregate, "gather_records", synthetic_gather):
            config.save({"monthly_credits": 1000})
            # Imported here: importing the app resolves the data folder, which must already be the temp one.
            import uvicorn

            from app.health_check_run import block_network
            from app.server import app

            block_network()
            sock = socket.socket()
            sock.bind(("127.0.0.1", 0))
            server = uvicorn.Server(uvicorn.Config(without_restart(app), log_level="warning"))
            thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
            thread.start()
            try:
                deadline = time.monotonic() + STARTUP_TIMEOUT_S
                while not server.started:
                    if not thread.is_alive() or time.monotonic() > deadline:
                        raise RuntimeError("the synthetic server did not start")
                    time.sleep(0.05)
                yield "http://127.0.0.1:%d" % sock.getsockname()[1]
            finally:
                server.should_exit = True
                thread.join(timeout=STOP_TIMEOUT_S)
                sock.close()


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(message)s", stream=sys.stderr)
    try:
        with synthetic_server() as base:
            sys.stdout.write("URL=%s\n" % base)
            sys.stdout.flush()
            # The review closes our stdin when it is done; reading to EOF blocks until then.
            sys.stdin.read()
    except (RuntimeError, OSError) as exc:
        logger.error("❌ synthetic dashboard: %s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
