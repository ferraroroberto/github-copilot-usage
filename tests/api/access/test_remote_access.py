"""Remote access: the bind the app resolves, the sign-in gate for every caller but this PC, and the login route."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Iterator

import pytest
from starlette.testclient import TestClient

from src import config, password, remote_bind
from src.login_lockout import FREE_ATTEMPTS, LoginLockout
from src.web import remote_access

PHONE = ("203.0.113.7", 50000)
THIS_PC = ("127.0.0.1", 50000)
SECRET = "correct horse"


@pytest.fixture
def password_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The app password's own file in a temp folder, so a run never reads or writes the live one."""
    path = tmp_path / "app_password.json"
    monkeypatch.setenv(password.ENV_VAR, str(path))
    return path


@pytest.fixture
def gated(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The gate shut, as a server bound to every interface runs it, with a fresh lock-out table."""
    monkeypatch.setattr(remote_access, "gate_on", True)
    monkeypatch.setattr(remote_access, "lockout", LoginLockout())
    monkeypatch.setattr(remote_access, "_sessions", {})
    yield


def _client(host_port: tuple) -> TestClient:
    from app.server import app

    return TestClient(app, client=host_port, base_url="https://testserver")


def test_remote_access_is_on_by_default(settings_file: Path) -> None:
    assert config.load()["remote_access"] is True
    assert remote_bind.remote_access_enabled(config.load()) is True


def test_a_malformed_switch_falls_back_to_on(settings_file: Path) -> None:
    settings_file.write_text(json.dumps({"remote_access": "yes"}), encoding="utf-8")
    assert config.load()["remote_access"] is True


def test_bind_stays_on_loopback_until_a_password_is_set(settings_file: Path, password_file: Path) -> None:
    bind = remote_access.resolve(8377)
    assert (bind.host, bind.state, bind.cert) == (remote_bind.LOOPBACK, remote_bind.STATE_NO_PASSWORD, None)


def test_bind_is_loopback_when_the_switch_is_off(settings_file: Path, password_file: Path) -> None:
    password.set_password(SECRET, password_file)
    settings_file.write_text(json.dumps({"remote_access": False}), encoding="utf-8")
    assert remote_access.resolve(8377).state == remote_bind.STATE_OFF


def test_bind_serves_every_interface_over_https_with_a_password(
    settings_file: Path, password_file: Path, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    password.set_password(SECRET, password_file)
    monkeypatch.setattr(remote_bind, "CERT_DIR", tmp_path / "certs")
    monkeypatch.setattr(remote_bind, "resolve_bind", _resolve_into(tmp_path / "certs", remote_bind.resolve_bind))
    bind = remote_access.resolve(8377)
    assert (bind.host, bind.scheme, bind.state) == (remote_bind.EVERY_INTERFACE, "https", remote_bind.STATE_SELF_SIGNED)
    assert bind.cert is not None and bind.cert.is_file()
    assert bind.serve_args()[:2] == ["--host", remote_bind.EVERY_INTERFACE]


def _resolve_into(cert_dir: Path, real):
    def resolve(port, **kwargs):
        return real(port, cert_dir=cert_dir, **kwargs)

    return resolve


def test_serving_a_remote_bind_shuts_the_gate_and_a_loopback_one_opens_it(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote_access, "gate_on", False)
    monkeypatch.setattr(remote_access, "_serving", None)  # restored after, so no later test sees this bind
    remote_access.set_serving(remote_bind.Bind(remote_bind.EVERY_INTERFACE, 8377, remote_bind.STATE_SELF_SIGNED))
    assert remote_access.gate_on is True
    remote_access.set_serving(remote_bind.Bind(remote_bind.LOOPBACK, 8377, remote_bind.STATE_NO_PASSWORD))
    assert remote_access.gate_on is False


def test_describe_says_why_the_server_is_on_this_pc_only(
    settings_file: Path, password_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(remote_access, "_serving", remote_bind.Bind(remote_bind.LOOPBACK, 8377, remote_bind.STATE_NO_PASSWORD))
    view = remote_access.describe()
    assert view["live"] is False and view["url"] is None
    assert view["hint"] == remote_bind.hint(remote_bind.STATE_NO_PASSWORD)
    assert view["restart_needed"] is False
    password.set_password(SECRET, password_file)
    assert remote_access.describe()["restart_needed"] is True


def test_describe_names_the_address_to_open_when_live(settings_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote_bind, "machine_names", lambda extra=(): ["pc", "192.0.2.1", "198.51.100.4", "localhost"])
    bind = remote_bind.Bind(remote_bind.EVERY_INTERFACE, 9100, remote_bind.STATE_SELF_SIGNED, Path("c.pem"), Path("k.pem"))
    monkeypatch.setattr(remote_access, "_serving", bind)
    # Neither address is in a private range, so the PC's name is what a phone is told to open.
    assert remote_access.describe()["url"] == "https://pc:9100/"
    monkeypatch.setattr(remote_bind, "machine_names", lambda extra=(): ["pc", "192.168.1.20", "localhost"])
    assert remote_access.describe()["url"] == "https://192.168.1.20:9100/"


def test_a_caller_that_is_not_this_pc_needs_a_session(gated: None) -> None:
    phone = _client(PHONE)
    for path in ("/api/summary", "/api/version", "/api/remote", "/health", "/openapi.json"):
        assert phone.get(path).status_code == 401, path
    assert phone.put("/api/config", json={}).status_code == 401


def test_the_shell_the_login_and_the_wedge_probe_stay_open(gated: None) -> None:
    phone = _client(PHONE)
    assert phone.get("/").status_code == 200
    assert phone.get("/healthz").status_code == 200
    assert phone.post("/api/login", json={"password": "x"}).status_code in (401, 503)


def test_this_pc_is_never_asked_to_sign_in(gated: None) -> None:
    pc = _client(THIS_PC)
    assert pc.get("/api/remote").status_code == 200
    assert pc.get("/health").status_code == 200


@pytest.mark.parametrize("header", ["x-forwarded-for", "forwarded", "x-real-ip", "tailscale-funnel-request"])
def test_a_proxied_request_from_loopback_is_not_this_pc(gated: None, header: str) -> None:
    # A local proxy or tunnel connects from loopback too, so only the forwarding header tells its callers from this PC.
    proxied = _client(THIS_PC)
    for path in ("/api/summary", "/api/remote", "/health"):
        assert proxied.get(path, headers={header: "203.0.113.7"}).status_code == 401, path


def test_a_proxied_request_from_loopback_is_locked_out_like_any_remote_caller(gated: None, password_file: Path) -> None:
    password.set_password(SECRET, password_file)
    proxied = _client(THIS_PC)
    headers = {"x-forwarded-for": "203.0.113.7"}
    for _ in range(FREE_ATTEMPTS + 1):  # the first one past the free ones is answered, then the wait starts
        assert proxied.post("/api/login", json={"password": "wrong"}, headers=headers).status_code == 401
    assert proxied.post("/api/login", json={"password": "wrong"}, headers=headers).status_code == 429


def test_login_is_refused_while_no_password_is_set(gated: None, password_file: Path) -> None:
    assert _client(PHONE).post("/api/login", json={"password": SECRET}).status_code == 503


def test_login_opens_the_api_with_a_cookie_or_the_token(gated: None, password_file: Path) -> None:
    password.set_password(SECRET, password_file)
    phone = _client(PHONE)
    assert phone.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert phone.get("/api/remote").status_code == 401
    reply = phone.post("/api/login", json={"password": SECRET})
    assert reply.status_code == 200
    token = reply.json()["token"]
    cookie = reply.headers["set-cookie"].lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert phone.get("/api/remote").status_code == 200  # the cookie the client kept
    other = _client(PHONE)
    assert other.get("/api/remote").status_code == 401
    assert other.get("/api/remote", headers={"Authorization": "Bearer " + token}).status_code == 200
    assert other.get("/api/remote", headers={"Authorization": "Bearer nope"}).status_code == 401


def test_repeated_wrong_passwords_are_locked_out(gated: None, password_file: Path) -> None:
    password.set_password(SECRET, password_file)
    phone = _client(PHONE)
    # Five wrong passwords are free; the sixth is answered, then the client waits.
    for _ in range(6):
        assert phone.post("/api/login", json={"password": "wrong"}).status_code == 401
    blocked = phone.post("/api/login", json={"password": "wrong"})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) > 0
    # A locked client is refused before its password is read, the right one included.
    assert phone.post("/api/login", json={"password": SECRET}).status_code == 429


def test_this_pc_is_never_locked_out(gated: None, password_file: Path) -> None:
    password.set_password(SECRET, password_file)
    pc = _client(THIS_PC)
    for _ in range(8):
        assert pc.post("/api/login", json={"password": "wrong"}).status_code == 401
    assert pc.post("/api/login", json={"password": SECRET}).status_code == 200


def test_the_switch_saves_and_reports_a_restart(settings_file: Path, password_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(remote_access, "_serving", remote_bind.Bind(remote_bind.LOOPBACK, 8377, remote_bind.STATE_NO_PASSWORD))
    pc = _client(THIS_PC)
    reply = pc.put("/api/remote", json={"enabled": False})
    assert reply.status_code == 200 and reply.json()["enabled"] is False and reply.json()["restart_needed"] is True
    assert json.loads(settings_file.read_text(encoding="utf-8"))["remote_access"] is False
    assert pc.put("/api/remote", json={"enabled": "no"}).status_code == 400


class _Ran:
    """A stand-in for ``subprocess.run`` that records what the certificate step asked for."""

    def __init__(self, returncode: int = 0, stdout: str = "[OK] done") -> None:
        self.calls: list = []
        self.returncode, self.stdout = returncode, stdout

    def __call__(self, argv, **kwargs):  # noqa: ANN001, ANN003, ANN202
        self.calls.append(argv[1:])
        assert kwargs["timeout"] > 0 and "creationflags" in kwargs
        return type("Done", (), {"returncode": self.returncode, "stdout": self.stdout, "stderr": ""})()


@pytest.fixture
def cert_step(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> _Ran:
    ran = _Ran()
    monkeypatch.setattr(remote_access.subprocess, "run", ran)
    monkeypatch.setattr(remote_access.shutil, "which", lambda name: "tailscale" if name == "tailscale" else None)
    monkeypatch.setattr(remote_bind, "CERT_DIR", tmp_path / "certs")
    return ran


def test_a_pc_with_tailscale_and_no_pair_asks_for_the_tailnet_certificate(cert_step: _Ran, tmp_path: Path) -> None:
    remote_access.ensure_tailnet_cert(tmp_path / "certs")
    assert cert_step.calls == [[str(remote_access._CERT_SCRIPT)]]


def test_a_pc_without_tailscale_runs_nothing_and_keeps_the_self_signed_fallback(
    cert_step: _Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(remote_access.shutil, "which", lambda name: None)
    remote_access.ensure_tailnet_cert(tmp_path / "certs")
    assert cert_step.calls == []


def test_a_pair_this_app_did_not_make_is_only_renewed(cert_step: _Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    folder = tmp_path / "certs"
    folder.mkdir()
    (folder / remote_bind.CERT_NAME).write_text("x", encoding="utf-8")
    (folder / remote_bind.KEY_NAME).write_text("y", encoding="utf-8")
    monkeypatch.setattr(remote_bind, "read_leaf", lambda path: (remote_bind.OTHER, None))
    remote_access.ensure_tailnet_cert(folder)
    assert cert_step.calls == [[str(remote_access._CERT_SCRIPT), "--check"]]


def test_the_self_signed_pair_this_app_made_is_upgraded_to_the_tailnet_one(
    cert_step: _Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    folder = tmp_path / "certs"
    folder.mkdir()
    (folder / remote_bind.CERT_NAME).write_text("x", encoding="utf-8")
    (folder / remote_bind.KEY_NAME).write_text("y", encoding="utf-8")
    monkeypatch.setattr(remote_bind, "read_leaf", lambda path: (remote_bind.OWN, None))
    remote_access.ensure_tailnet_cert(folder)
    assert cert_step.calls == [[str(remote_access._CERT_SCRIPT)]]


def test_half_a_pair_is_left_alone(cert_step: _Ran, tmp_path: Path) -> None:
    folder = tmp_path / "certs"
    folder.mkdir()
    (folder / remote_bind.CERT_NAME).write_text("x", encoding="utf-8")
    remote_access.ensure_tailnet_cert(folder)
    assert cert_step.calls == []


def test_a_failed_certificate_step_never_stops_the_start(
    cert_step: _Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    monkeypatch.setattr(remote_access.subprocess, "run", _Ran(returncode=1, stdout="tailscale cert failed."))
    remote_access.ensure_tailnet_cert(tmp_path / "certs")
    assert "tailnet certificate step" in caplog.text


def test_resolve_asks_for_the_certificate_only_with_remote_access_on_and_a_password(
    settings_file: Path, password_file: Path, cert_step: _Ran, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setattr(remote_bind, "resolve_bind", lambda port, **kw: remote_bind.Bind(remote_bind.LOOPBACK, port, "x"))
    remote_access.resolve(8377)
    assert cert_step.calls == []  # no password yet
    password.set_password(SECRET, password_file)
    remote_access.resolve(8377)
    assert len(cert_step.calls) == 1
    settings_file.write_text(json.dumps({"remote_access": False}), encoding="utf-8")
    config._loaded = False
    remote_access.resolve(8377)
    assert len(cert_step.calls) == 1  # switched off: nothing more


def test_the_settings_url_uses_the_tailnet_certificates_own_name(settings_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import datetime

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(x509.oid.NameOID.COMMON_NAME, "pc.example.ts.net")])
    now = datetime.datetime.now(datetime.timezone.utc)
    cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(1).not_valid_before(now).not_valid_after(now + datetime.timedelta(days=30))
            .add_extension(x509.SubjectAlternativeName([x509.DNSName("pc.example.ts.net")]), critical=False)
            .sign(key, hashes.SHA256()))
    path = settings_file.parent / "tailnet.pem"
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))
    bind = remote_bind.Bind(remote_bind.EVERY_INTERFACE, 9100, remote_bind.STATE_TAILNET, path, path)
    monkeypatch.setattr(remote_access, "_serving", bind)
    assert remote_access.describe()["url"] == "https://pc.example.ts.net:9100/"
