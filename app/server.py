"""FastAPI app: JSON API + the static dashboard.

This is a personal tool: app/listeners.py serves it on 127.0.0.1, and over HTTPS on every interface only
while remote access is on and an app password is set (src/remote_bind.py decides). Every caller that is not
this PC signs in through POST /api/login before it reaches any /api route. All endpoints are read-only over
Copilot's own log files except POST /api/config, PUT /api/sessions/{id}/name, PUT /api/features/{id} and
PUT /api/remote (all write config.json), and POST /api/security/password, which writes the password hash; the
refresh and cache-clear endpoints only change this process's parsed state and its read model in the
runtime-data folder.
POST /api/health-check works on a temporary copy of the read model and writes only its own result file there.
"""

from __future__ import annotations

import asyncio
import logging
import re
from pathlib import Path
from typing import List, Optional
from urllib.parse import urlsplit

from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, PlainTextResponse, Response
from starlette.middleware import Middleware

from app import build_info
from app.version import VERSION
from src import config, features, password, remote_bind
from src.analysis import aggregate, context_drilldown, insights, model_labels
from src.billing import billing, pace_alert
from src.explore import index_queries, request_explorer, session_explorer
from src.health_routes import health_router
from src.login_lockout import retry_after_header
from src.request_timing import RequestTimingMiddleware
from src.security_routes import security_router
from src.self_restart import TRAY_RESTART, RestartTarget, restart_router
from src.shell_etag import shell_response
from src.sources.vscode_parser import RequestRecord
from src.store import data_structure, health_check, read_model, refresh
from src.store.usage_store import usage_db_path
from src.web import pools, remote_access
from src.web.security_headers import SecurityHeadersMiddleware
from src.web.static_versioning import CachingStaticFiles, StaticVersion

logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
_log = logging.getLogger(__name__)

STATIC_DIR = Path(__file__).resolve().parent / "webapp" / "static"
# Hashed once at import: the app restarts on every code edit, so the stamp never goes stale.
STATIC_VERSION = StaticVersion(STATIC_DIR)

app = FastAPI(
    title="github-copilot-usage", version=VERSION, docs_url="/api/docs",
    middleware=[Middleware(SecurityHeadersMiddleware)],
)
# A phone on a slow link pays for every byte of the shell, the module graph and the JSON.
app.add_middleware(GZipMiddleware, minimum_size=500)
# Added last so it is outermost: Server-Timing then covers the compression too.
app.add_middleware(RequestTimingMiddleware)

# Open to every caller: the sign-in route itself, the watchdog's wedge probe, and the shell + assets (code
# only, no data). Everything else under /api, plus the build probe and the route list, needs a session
# unless the caller is this PC.
_OPEN_PATHS = ("/api/login", "/healthz")
_GUARDED_EXACT = ("/health", "/openapi.json")


@app.middleware("http")
async def _sign_in_gate(request: Request, call_next):  # noqa: ANN001, ANN202 - Starlette's middleware shape
    path = request.url.path
    guarded = (path.startswith("/api/") or path in _GUARDED_EXACT) and path not in _OPEN_PATHS
    if guarded and not remote_access.allowed(
        request.client.host if request.client else None,
        request.headers,
        request.cookies.get(remote_access.SESSION_COOKIE),
        request.headers.get("authorization"),
    ):
        return JSONResponse({"detail": "sign in"}, status_code=401)
    return await call_next(request)


def _requires(block_id: str):
    """A route dependency that refuses the call while a feature block is switched off."""

    async def check() -> None:
        if not config.feature_enabled(block_id):
            raise HTTPException(status_code=404, detail="turned off in Settings, Available features: " + block_id)

    return Depends(check)


# Local-only view/tap log: the vendored router over a per-user database. Resolving the path creates
# nothing, so an unwritable data folder cannot stop the server from starting.
# Mounted before the catch-all static mount below. The vendored module targets Python 3.11+ while
# this app promises 3.9+, so a failed import drops only the log: the dashboard still starts.
try:
    from src.usage_log import usage_router
except Exception as exc:  # any failure of this optional component must not stop the server
    _log.warning("⚠️ usage log disabled, the dashboard runs without it: %s: %s", type(exc).__name__, exc)
else:
    app.include_router(usage_router(usage_db_path()), dependencies=[_requires("usage_log")])

# The build readout's restart sheet runs this repo's own `tray.bat --restart`. The sign-in gate above already
# keeps every caller but this PC and a signed-in device out of it, so the route's own guard is open like
# every other write route here; the POST still refuses a cross-origin request.
app.include_router(restart_router(
    targets=[RestartTarget("app", "Restart app", TRAY_RESTART)],
    status_dir=usage_db_path().parent / "restart",
    guard=lambda: None,
    startup_target="app",
))


def _own_page_write(request: Request) -> None:
    """Refuse a password write another site sent: the vendored route reads a body of any content type."""
    origin = request.headers.get("origin")
    if request.method == "POST" and origin:
        if urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
            raise HTTPException(status_code=403, detail="origin does not match this app")


# Settings, Security. The sign-in gate above keeps out every caller but this PC and a signed-in device; a
# browser on this PC needs no session, so the guard also holds the write to the app's own page.
app.include_router(security_router(guard=_own_page_write, restart_needed=remote_access.password_awaits_restart))


async def _pace_alert_loop() -> None:
    """Check the cycle projection on a timer; a failed check is logged and retried next tick."""
    while True:
        try:
            if pace_alert.channel_reason() is None:
                await pace_alert.check(aggregate.budget_status(await _records()))
        except Exception as exc:  # the optional alert must never stop the loop or the server
            _log.warning("⚠️ pace alert check failed: %s", exc)
        await asyncio.sleep(pace_alert.CHECK_INTERVAL_SECS)


# Held here so the event loop's weak reference is not the task's only one.
_pace_task: Optional["asyncio.Task[None]"] = None


def _sync_pace_alert() -> None:
    """Run the pace-alert timer exactly while its feature block is on."""
    global _pace_task
    running = _pace_task is not None and not _pace_task.done()
    if config.feature_enabled("pace_alert"):
        if not running:
            _pace_task = asyncio.create_task(_pace_alert_loop())
    elif _pace_task is not None:
        _pace_task.cancel()
        _pace_task = None


@app.on_event("startup")
async def _startup() -> None:
    reason = pace_alert.channel_reason()
    if reason is not None:
        _log.info("ℹ️ pace alert off: Telegram %s", reason)
    _sync_pace_alert()


@app.on_event("shutdown")
async def _shutdown() -> None:
    if _pace_task is not None:
        _pace_task.cancel()
    await billing.close_client()


# ---------------------------------------------------------------------------
# API
# ---------------------------------------------------------------------------


async def _records() -> List[RequestRecord]:
    """The parsed records as the dashboard may see them: after the start date, sessions renamed."""
    return aggregate.visible((await refresh.store.snapshot()).records)


def _summary_of(records: List[RequestRecord], period: str) -> dict:
    return aggregate.get_summary(aggregate.visible(records), period)


@app.get("/health")
async def health() -> dict:
    return {"status": "ok", "version": VERSION, "git_sha": build_info.GIT_SHA}


app.include_router(health_router(
    service="github-copilot-usage",
    identity={"git_sha": build_info.GIT_SHA, "built_at": build_info.BUILT_AT},
    extra={"version": VERSION},
))


@app.get("/api/schema")
async def api_schema(response: Response) -> dict:
    """The tables and links of this app's own databases, for Settings, Data structure. Never a row of data."""
    response.headers["Cache-Control"] = "no-store"
    return {"databases": await asyncio.get_running_loop().run_in_executor(pools.SCHEMA, data_structure.payloads)}


@app.get("/api/summary")
async def api_summary(
    period: str = Query("today", description="today | week | month | cycle | all | range:YYYY-MM-DD..YYYY-MM-DD"),
) -> dict:
    snap = await refresh.store.snapshot()
    body = refresh.store.summary(snap, period, _summary_of)
    body["sources"] = snap.sources
    return body


@app.get("/api/trends")
async def api_trends(
    period: str = Query("week", description="today | week | month | cycle | all | range:YYYY-MM-DD..YYYY-MM-DD"),
    offset: int = Query(0, ge=0, le=520, description="how many whole windows before the latest"),
    model: str = Query("", description="narrows the context figures to one model key"),
    project: str = Query("", description="narrows the context figures to one project key"),
) -> dict:
    return aggregate.get_trends(await _records(), period, offset, model, project)


@app.get("/api/sessions")
async def api_sessions(
    period: str = Query("all", description="today | week | month | cycle | all | range:YYYY-MM-DD..YYYY-MM-DD"),
    model: str = Query("", description="a model key or label; empty means every model"),
) -> dict:
    snap = await refresh.store.snapshot()
    with read_model.model.reading(snap.index) as conn:
        rows = index_queries.sessions(conn, snap.index, period) if conn is not None else None
    return session_explorer.explore(aggregate.visible(snap.records), period, model, rows)


@app.get("/api/sessions/{session_id}")
async def api_session_detail(session_id: str) -> dict:
    detail = aggregate.get_session_detail(await _records(), session_id)
    if detail is None:
        return {"error": "session not found", "session_id": session_id}
    return detail


@app.put("/api/sessions/{session_id}/name")
async def api_session_name(session_id: str, body: dict) -> dict:
    """Set a session's custom name, or clear it (empty or null) to restore the parsed title."""
    try:
        name = config.clean_session_name((body or {}).get("name"))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="name: %s" % exc)
    names = dict(config.load().get("session_names") or {})
    if name:
        if not any(r.session_id == session_id for r in await _records()):
            raise HTTPException(status_code=404, detail="session not found")
        names[session_id] = name
    else:
        names.pop(session_id, None)
    try:
        config.save({"session_names": names})
    except config.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _log.info("ℹ️ session %s: %s", session_id[:8], "renamed" if name else "name cleared")
    return {"session_id": session_id, "name": name or None}


@app.get("/api/requests")
async def api_requests(
    period: str = Query("week", description="today | week | month | cycle | all"),
    project: str = Query("", description="project key from the facets"),
    model: str = Query(""),
    mode: str = Query(""),
    ide: str = Query(""),
    result: str = Query("", description="ok | error"),
    min_credits: Optional[float] = Query(None, ge=0, description="billed requests only"),
    max_credits: Optional[float] = Query(None, ge=0, description="billed requests only"),
    q: str = Query("", description="text in the prompt preview or the session title"),
    sort: str = Query("ts", description="ts | credits | tokens | elapsed"),
    order: str = Query("desc", description="asc | desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(request_explorer.DEFAULT_PAGE_SIZE, ge=1, le=request_explorer.MAX_PAGE_SIZE),
) -> dict:
    query = request_explorer.Query.build(
        period=period, project=project, model=model, mode=mode, ide=ide, result=result,
        min_credits=min_credits, max_credits=max_credits, q=q, sort=sort, order=order,
        page=page, page_size=page_size,
    )
    snap = await refresh.store.snapshot()
    with read_model.model.reading(snap.index) as conn:
        if conn is not None:
            return index_queries.explore(conn, snap.index, query)
    return request_explorer.explore(aggregate.visible(snap.records), query)


@app.get("/api/insights")
async def api_insights(
    period: str = Query("week", description="today | week | month | cycle | all"),
) -> dict:
    return insights.build_insights(await _records(), period)


@app.get("/api/context")
async def api_context(
    period: str = Query("week", description="today | week | month | cycle | all"),
    label: str = Query("", description="a prompt-composition label; empty means the whole prompt"),
) -> dict:
    return context_drilldown.drilldown(await _records(), period, label)


@app.get("/api/export.csv")
async def api_export(
    period: str = Query("all", description="today | week | month | cycle | all"),
) -> PlainTextResponse:
    period = aggregate.normalize_period(period, "all")
    csv_text = aggregate.export_csv(await _records(), period)
    return PlainTextResponse(
        csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition":
                'attachment; filename="copilot-usage-' + re.sub(r"[^A-Za-z0-9-]+", "_", period) + '.csv"'
        },
    )


@app.get("/api/billing", dependencies=[_requires("billing_card")])
async def api_billing(days: int = Query(14, ge=1, le=30)) -> dict:
    try:
        return await billing.get_daily_credits(days)
    except Exception as exc:  # never let the optional card break the page
        _log.warning("⚠️ billing endpoint error: %s", exc, exc_info=True)
        return billing.failed_response(exc)


@app.post("/api/refresh")
async def api_refresh(force: bool = Query(False, description="drop every parsed record and the read model, then rebuild everything")) -> dict:
    """Rebuild the snapshot now, or join the rebuild in flight; the body says which."""
    try:
        return refresh.describe(await refresh.store.refresh(force))
    except Exception as exc:  # the reason goes back to the toast
        _log.warning("⚠️ refresh failed: %s", exc, exc_info=True)
        return {"ok": False, "reason": type(exc).__name__ + ": " + str(exc)}


@app.post("/api/cache/clear")
async def api_cache_clear() -> dict:
    """Drop the snapshot, the cached summaries and every parsed record; the next read rebuilds."""
    await refresh.store.clear()
    return {"ok": True}


@app.get("/api/health-check")
async def api_health_check_get() -> dict:
    """Whether a read-model health check is running, and the last result."""
    return health_check.status()


@app.post("/api/health-check", status_code=202)
async def api_health_check_post() -> dict:
    """Start a health check over a disposable copy of the read model; 409 while one is running."""
    if not health_check.start():
        raise HTTPException(status_code=409, detail="a health check is already running")
    return health_check.status()


@app.get("/api/config")
async def api_config_get() -> dict:
    cfg = config.load()
    cfg["billing_pat_configured"] = billing.pat_configured()
    cfg["pace_alert_reason"] = pace_alert.channel_reason()
    cfg["pace_alert_chat"] = pace_alert.chat_source()
    return cfg


@app.post("/api/config")
async def api_config_post(updates: dict) -> dict:
    try:
        return config.save(updates or {})
    except config.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/api/features")
async def api_features_get() -> dict:
    """The feature blocks with their switch and whether this machine can run each."""
    return {"blocks": features.describe()}


@app.put("/api/features/{block_id}")
async def api_features_put(block_id: str, body: dict) -> dict:
    """Switch one block on or off; takes effect now, with no restart."""
    enabled = (body or {}).get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(status_code=400, detail="enabled: must be true or false")
    try:
        features.set_enabled(block_id, enabled)
    except KeyError:
        raise HTTPException(status_code=404, detail="unknown feature block")
    except config.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _sync_pace_alert()
    return {"blocks": features.describe()}


@app.get("/api/remote")
async def api_remote_get() -> dict:
    """Remote access: the saved switch, what this server serves, the address to open, or why it is on this PC only."""
    return remote_access.describe()


@app.put("/api/remote")
async def api_remote_put(body: dict) -> dict:
    """Switch remote access; the bind is made at server start, so it applies at the next one."""
    enabled = (body or {}).get("enabled")
    if not isinstance(enabled, bool):
        raise HTTPException(status_code=400, detail="enabled: must be true or false")
    try:
        config.save({"remote_access": enabled})
    except config.ConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    _log.info("ℹ️ remote access: %s in config, applies at the next server start", "on" if enabled else "off")
    return remote_access.describe()


@app.post("/api/login")
async def api_login(request: Request, response: Response, body: dict) -> dict:
    """Sign a device in with the app password; sets the session cookie and returns the same token."""
    client = request.client.host if request.client else "?"
    exempt = not remote_bind.requires_sign_in(client, request.headers)
    wait = 0.0 if exempt else remote_access.lockout.retry_after(client)
    if wait > 0:
        raise HTTPException(status_code=429, detail="too many attempts", headers=retry_after_header(wait))
    if not password.is_configured():
        raise HTTPException(status_code=503, detail="no app password is set")
    presented = str((body or {}).get("password") or "")
    ok = await asyncio.get_running_loop().run_in_executor(pools.AUTH, password.check_password, presented)
    if not ok:
        if not exempt:
            remote_access.lockout.record_failure(client)
        raise HTTPException(status_code=401, detail="bad password")
    remote_access.lockout.reset(client)
    token = remote_access.issue_session()
    response.set_cookie(
        remote_access.SESSION_COOKIE, token, max_age=remote_access.SESSION_SECS, path="/",
        httponly=True, secure=request.url.scheme == "https", samesite="strict",
    )
    _log.info("✅ a device signed in")
    return {"token": token}


@app.get("/api/models")
async def api_models() -> dict:
    """Every model in the local history as spelled before any alias, for the Settings choices.

    Read before the start date applies, so an alias stays editable whatever date is set.
    """
    records = (await refresh.store.snapshot()).records
    return {"families": model_labels.family_options(), "models": aggregate.labels_for(records).catalog()}


@app.post("/api/alerts/test", dependencies=[_requires("pace_alert")])
async def api_alert_test() -> dict:
    try:
        message_id = await pace_alert.send_telegram(pace_alert.TEST_TEXT)
    except Exception as exc:  # the reason goes back to the settings dialog
        _log.warning("⚠️ pace alert test failed: %s", exc)
        return {"ok": False, "reason": str(exc), "message_id": None}
    _log.info("✅ pace alert test delivered (message %d)", message_id)
    return {"ok": True, "reason": None, "message_id": message_id}


# ---------------------------------------------------------------------------
# Static dashboard
# ---------------------------------------------------------------------------


@app.get("/")
async def index(request: Request) -> Response:
    return shell_response(request, STATIC_VERSION.shell_html())


app.mount("/", CachingStaticFiles(directory=STATIC_DIR, version=STATIC_VERSION), name="static")
