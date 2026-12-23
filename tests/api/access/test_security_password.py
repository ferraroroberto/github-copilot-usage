"""Settings, Security: the password set from the page is the one the sign-in accepts, with no restart.

`src/security_routes.py` is vendored verbatim and tested in project-scaffolding; this covers the app-side
wiring: the guard on the write, what counts as needing a restart and the sign-in that follows a save.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Iterator

import pytest
from starlette.testclient import TestClient

from app.server import app
from src import password, remote_bind
from src.login_lockout import LoginLockout
from src.web import remote_access

PHONE = ("203.0.113.7", 50000)
THIS_PC = ("127.0.0.1", 50000)
PATH = "/api/security/password"
FIRST = "correct horse"
SECOND = "battery staple"


@pytest.fixture(autouse=True)
def gated_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """The gate shut over a password file in a temp folder, with no sessions, lock-outs or resolved bind."""
    path = tmp_path / "app_password.json"
    monkeypatch.setenv(password.ENV_VAR, str(path))
    monkeypatch.setattr(remote_access, "gate_on", True)
    monkeypatch.setattr(remote_access, "lockout", LoginLockout())
    monkeypatch.setattr(remote_access, "_sessions", {})
    monkeypatch.setattr(remote_access, "_serving", None)
    yield path


def _client(host_port: tuple) -> TestClient:
    return TestClient(app, client=host_port, base_url="https://testserver")


def _sign_in(secret: str) -> int:
    return _client(PHONE).post("/api/login", json={"password": secret}).status_code


def test_a_password_set_in_settings_signs_a_phone_in_and_a_change_applies_at_once(
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    pc = _client(THIS_PC)
    assert pc.get(PATH).json() == {"configured": False}
    assert pc.post(PATH, json={"password": FIRST}).json() == {"restart_needed": False, "access_token_created": False}
    assert pc.get(PATH).json() == {"configured": True}
    assert _sign_in(FIRST) == 200

    phone = _client(PHONE)
    assert phone.post("/api/login", json={"password": FIRST}).status_code == 200
    assert phone.post(PATH, json={"password": SECOND}).status_code == 200  # a signed-in device may change it
    assert _sign_in(SECOND) == 200 and _sign_in(FIRST) == 401
    assert FIRST not in caplog.text and SECOND not in caplog.text


def test_the_terminal_setter_and_settings_share_one_store(gated_app: Path) -> None:
    password.set_password(FIRST)
    assert _client(THIS_PC).get(PATH).json() == {"configured": True}
    assert _client(THIS_PC).post(PATH, json={"password": SECOND}).status_code == 200
    assert password.check_password(SECOND, path=gated_app)


@pytest.mark.parametrize("state, needed", [
    (remote_bind.STATE_NO_PASSWORD, True),
    (remote_bind.STATE_OFF, False),
    (remote_bind.STATE_SELF_SIGNED, False),
])
def test_only_a_server_held_on_this_pc_for_want_of_a_password_needs_a_restart(
    state: str, needed: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote_access, "_serving", remote_bind.Bind(remote_bind.LOOPBACK, 8377, state))
    assert _client(THIS_PC).post(PATH, json={"password": FIRST}).json() == {"restart_needed": needed, "access_token_created": False}


def test_a_signed_out_device_can_neither_read_nor_set_it(gated_app: Path) -> None:
    phone = _client(PHONE)
    assert phone.get(PATH).status_code == 401
    assert phone.post(PATH, json={"password": FIRST}).status_code == 401
    assert not gated_app.exists()


@pytest.mark.parametrize("origin", ["https://elsewhere.example", "null"])
def test_another_site_open_on_this_pc_cannot_set_it(origin: str, gated_app: Path) -> None:
    # A plain-text body needs no preflight, so only the origin tells this request from the app's own page.
    reply = _client(THIS_PC).post(
        PATH, content='{"password": "%s"}' % FIRST, headers={"Origin": origin, "Content-Type": "text/plain"})
    assert reply.status_code == 403
    assert not gated_app.exists()


def test_the_apps_own_page_passes_the_origin_check() -> None:
    reply = _client(THIS_PC).post(PATH, json={"password": FIRST}, headers={"Origin": "https://testserver"})
    assert reply.status_code == 200


def test_an_empty_password_is_refused_and_stores_nothing(gated_app: Path) -> None:
    assert _client(THIS_PC).post(PATH, json={"password": ""}).status_code == 422
    assert not gated_app.exists()
