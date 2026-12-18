"""This app's half of the fleet remote-access rule: where it listens, who must sign in, the Settings view.

``src/remote_bind.py`` (vendored) decides the bind; this module remembers what the running server resolved
so Settings can report it, keeps the signed-in sessions of other devices, and answers whether a request may
pass. Loopback is never asked to sign in; every other caller is. The gate is on until the listener has proven
the server is bound to loopback only, so a server started any other way fails closed.
"""

from __future__ import annotations

import ipaddress
import logging
import secrets
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Mapping
from pathlib import Path
from typing import Any, Dict, List, Optional

from src import config, password, remote_bind
from src.login_lockout import LoginLockout
from src.no_window import NO_WINDOW

_log = logging.getLogger(__name__)

SESSION_COOKIE = "copilot_usage_session"
# A phone stays signed in for a month; the sessions live in memory, so a server restart signs it out sooner.
SESSION_SECS = 30 * 24 * 3600
# Many devices never sign in at once; the cap only stops a guessing client from growing the table.
_MAX_SESSIONS = 256
# The private IPv4 ranges (RFC 1918): the address a phone on the same network reaches this PC by.
_PRIVATE_RANGES = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

# A wedged tailscaled must not hold the start back for long; a healthy issue or renewal finishes in seconds.
_CERT_SCRIPT_TIMEOUT_S = 90
_CERT_SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "gen_tailscale_cert.py"

lockout = LoginLockout()

_lock = threading.Lock()
_sessions: Dict[str, float] = {}
_serving: Optional[remote_bind.Bind] = None
# Closed until a listener says the bind is loopback only (Listeners.start), and closed again on a remote bind.
gate_on = True


def _tailnet_cert_args(cert_dir: Path) -> Optional[List[str]]:
    """What to ask the scaffold's certificate script for, or None when there is nothing to do.

    A PC with the ``tailscale`` command gets the trusted tailnet certificate: issued when the folder has no
    pair or only the self-signed one this app made, renewed (``--check``) when it holds a pair this app did
    not make. A PC without the command keeps the self-signed fallback and runs nothing.
    """
    if shutil.which("tailscale") is None:
        return None
    cert = cert_dir / remote_bind.CERT_NAME
    key = cert_dir / remote_bind.KEY_NAME
    if not cert.exists() and not key.exists():
        return []
    if not (cert.is_file() and key.is_file()):
        return None  # half a pair is left as it is; remote_bind reports it as its own state
    try:
        whose, _ = remote_bind.read_leaf(cert)
    except ImportError:
        return None
    if whose == remote_bind.OWN:
        return []
    return ["--check"] if whose == remote_bind.OTHER else None


def ensure_tailnet_cert(cert_dir: Path = remote_bind.CERT_DIR) -> None:
    """Best effort, never blocks the start: put the tailnet certificate in place before the bind is resolved."""
    args = _tailnet_cert_args(cert_dir)
    if args is None:
        return
    try:
        done = subprocess.run(
            [sys.executable, str(_CERT_SCRIPT)] + args, cwd=str(_CERT_SCRIPT.parent.parent), capture_output=True,
            text=True, encoding="utf-8", errors="replace", timeout=_CERT_SCRIPT_TIMEOUT_S, creationflags=NO_WINDOW,
            stdin=subprocess.DEVNULL,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _log.warning("⚠️ tailnet certificate step did not run: %s", exc)
        return
    out = (done.stdout or done.stderr or "").strip().splitlines()
    last = out[-1] if out else "no output"
    if done.returncode != 0 or "[WARN]" in (done.stdout or ""):
        _log.warning("⚠️ tailnet certificate step (exit %d), the app keeps what it has: %s", done.returncode, last)
    elif not args:
        _log.info("✅ tailnet certificate issued: %s", last)


def resolve(port: int) -> remote_bind.Bind:
    """The bind for this moment, from config.json and whether an app password is stored."""
    if remote_bind.remote_access_enabled(config.load()) and password.is_configured():
        ensure_tailnet_cert()
    return remote_bind.resolve_bind(
        port,
        remote_access=remote_bind.remote_access_enabled(config.load()),
        password_set=password.is_configured(),
    )


def set_serving(bind: remote_bind.Bind) -> None:
    """Record what this server listens on; the gate stays shut for a bind that other devices can reach."""
    global _serving, gate_on
    _serving = bind
    gate_on = bind.remote or bind.host != remote_bind.LOOPBACK
    _log.info("ℹ️ remote access: %s on %s:%d (%s)", bind.state, bind.host, bind.port, remote_bind.hint(bind.state))


def password_awaits_restart() -> bool:
    """Whether the server stayed on loopback for want of a password, which only a restart changes."""
    return _serving is not None and _serving.state == remote_bind.STATE_NO_PASSWORD


def _reachable_address() -> str:
    """The address a phone should open: this PC's first private IPv4 address, else its name."""
    names = remote_bind.machine_names()
    for name in names:
        try:
            ip = ipaddress.ip_address(name)
        except ValueError:
            continue
        if ip.version == 4 and any(ip in net for net in _PRIVATE_RANGES):
            return name
    return names[0] if names else remote_bind.LOOPBACK


def _cert_host(cert: Optional[Path]) -> Optional[str]:
    """The DNS name a certificate is issued for (the tailnet name), or None when it cannot be read or names none."""
    if cert is None:
        return None
    try:
        from cryptography import x509  # noqa: PLC0415 - only a certificate read needs it
    except ImportError:
        return None
    try:
        parsed = x509.load_pem_x509_certificate(cert.read_bytes())
        names = parsed.extensions.get_extension_for_class(x509.SubjectAlternativeName).value.get_values_for_type(
            x509.DNSName)
    except (OSError, ValueError, x509.ExtensionNotFound):
        return None
    return next((n for n in names if ".ts.net" in n), names[0] if names else None)


def _open_host(bind: remote_bind.Bind) -> str:
    """What a phone types: the tailnet certificate's own name, so the page is trusted, else this PC's address."""
    return (_cert_host(bind.cert) if bind.state == remote_bind.STATE_TAILNET else None) or _reachable_address()


def describe() -> Dict[str, Any]:
    """The Settings view: the saved switch, what this server serves, the address to open, what a restart changes."""
    enabled = remote_bind.remote_access_enabled(config.load())
    bind = _serving
    live = bool(bind and bind.remote)
    state = bind.state if bind else None
    # The bind is made at start: a switch or a first password set since then only applies after a restart.
    restart_needed = bind is not None and (
        enabled != (bind.state != remote_bind.STATE_OFF)
        or (bind.state == remote_bind.STATE_NO_PASSWORD and password.is_configured())
    )
    return {
        "enabled": enabled,
        "live": live,
        "state": state,
        "hint": remote_bind.hint(state) if state else "",
        "url": "%s://%s:%d/" % (bind.scheme, _open_host(bind), bind.port) if live and bind else None,
        "restart_needed": restart_needed,
    }


def issue_session() -> str:
    """A new signed-in session for one device; returns its token."""
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _lock:
        for old in [t for t, expires in _sessions.items() if expires <= now]:
            del _sessions[old]
        while len(_sessions) >= _MAX_SESSIONS:
            del _sessions[min(_sessions, key=_sessions.__getitem__)]
        _sessions[token] = now + SESSION_SECS
    return token


def _valid(token: str) -> bool:
    with _lock:
        expires = _sessions.get(token)
    return expires is not None and expires > time.time()


def allowed(client_host: Optional[str], headers: Mapping[str, str], cookie: Optional[str], authorization: Optional[str]) -> bool:
    """Whether a request may reach the data: this PC always, any other caller with a live session.

    A request a local proxy or tunnel forwards connects from loopback too, so ``headers`` decide: it signs in.
    """
    if not gate_on or not remote_bind.requires_sign_in(client_host, headers):
        return True
    token = cookie or ""
    if not token and authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:].strip()
    return bool(token) and _valid(token)
