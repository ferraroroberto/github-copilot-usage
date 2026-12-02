"""The opt-in local network access: off by default, a live plan only on a private address, a reason (never a
crash, never a wider bind) when there is none, and the settings API and listeners that carry it.

Every address here is made up; the real one is read at runtime."""

from __future__ import annotations

import json
import time
from typing import List, Optional

import httpx
import pytest
from starlette.testclient import TestClient

from app.listeners import Listeners
from src import aggregate, config, lan, refresh

HOST = "192.168.50.20"


@pytest.fixture
def on(settings_file):
    settings_file.write_text(json.dumps({"lan_access": True}), encoding="utf-8")


def _addresses(monkeypatch, route: Optional[str], names: Optional[List[str]] = None) -> None:
    monkeypatch.setattr(lan, "_route_address", lambda: route)
    monkeypatch.setattr(lan, "_host_addresses", lambda: names or [])


def test_off_by_default_without_looking_up_an_address(settings_file, monkeypatch):
    def boom(*args, **kwargs):
        raise AssertionError("the address must not be read while the option is off")

    monkeypatch.setattr(lan, "_route_address", boom)
    monkeypatch.setattr(lan, "_host_addresses", boom)
    assert config.load()["lan_access"] is False
    plan = lan.resolve()
    assert plan.enabled is False and plan.live is False and plan.host is None


def test_only_a_boolean_true_turns_it_on(settings_file):
    settings_file.write_text(json.dumps({"lan_access": "yes"}), encoding="utf-8")
    assert lan.enabled() is False


def test_on_binds_the_private_address_of_the_default_route(on, monkeypatch):
    _addresses(monkeypatch, HOST, ["10.1.2.3"])
    plan = lan.resolve()
    assert plan.live and plan.host == HOST
    assert plan.url(8377) == "http://%s:8377/" % HOST


def test_on_falls_back_to_a_private_address_the_machine_name_gives(on, monkeypatch):
    _addresses(monkeypatch, None, ["169.254.3.4", "127.0.0.1", HOST])
    assert lan.resolve().host == HOST


@pytest.mark.parametrize("route, names", [
    (None, []),
    ("0.0.0.0", []),
    ("127.0.0.1", ["127.0.1.1"]),
    ("100.64.0.7", ["169.254.3.4"]),  # a tailnet or link-local address is not a local network address
    ("8.8.8.8", ["not-an-ip"]),
])
def test_no_private_address_falls_back_with_a_reason_and_never_widens_the_bind(on, monkeypatch, route, names):
    _addresses(monkeypatch, route, names)
    plan = lan.resolve()
    assert plan.enabled and not plan.live and plan.host is None and plan.url(8377) is None
    assert "no private network address" in str(plan.reason)


@pytest.mark.parametrize("address, private", [
    ("10.0.0.1", True), ("172.16.5.5", True), ("172.31.255.1", True), ("192.168.1.1", True),
    ("172.32.0.1", False), ("100.64.0.7", False), ("169.254.1.1", False), ("127.0.0.1", False),
    ("0.0.0.0", False), ("fe80::1", False), ("junk", False),
])
def test_only_the_private_ranges_count(address, private):
    assert lan.is_private(address) is private


@pytest.fixture
def client(monkeypatch, settings_file):
    monkeypatch.setattr(aggregate, "gather_records", lambda: ([], []))
    monkeypatch.setattr(refresh, "store", refresh.SnapshotStore())
    monkeypatch.setattr(lan, "_serving", lan.Plan(enabled=False))
    from app.server import app

    with TestClient(app) as c:
        yield c


def test_api_reports_off_then_saves_the_switch_for_the_next_start(client, settings_file):
    assert client.get("/api/lan").json() == {
        "enabled": False, "live": False, "url": None, "reason": None, "restart_needed": False}
    saved = client.put("/api/lan", json={"enabled": True}).json()
    assert saved["enabled"] is True and saved["live"] is False and saved["restart_needed"] is True
    assert json.loads(settings_file.read_text(encoding="utf-8"))["lan_access"] is True
    assert client.put("/api/lan", json={"enabled": "yes"}).status_code == 400


def test_api_shows_the_live_url_or_the_reason(client):
    config.save({"lan_access": True})
    lan.set_serving(lan.Plan(enabled=True, host=HOST), 8377)
    live = client.get("/api/lan").json()
    assert live["live"] is True and live["url"] == "http://%s:8377/" % HOST and live["restart_needed"] is False

    lan.set_serving(lan.Plan(enabled=True, reason="no private network address"), 8377)
    down = client.get("/api/lan").json()
    assert down["live"] is False and down["url"] is None and "no private" in down["reason"]


def _sockets(server) -> list:
    return [s.getsockname() for srv in server.servers for s in srv.sockets]


def test_off_serves_loopback_only(settings_file, monkeypatch, free_port, wait_for):
    monkeypatch.setattr(aggregate, "gather_records", lambda: ([], []))
    listeners = Listeners(free_port)
    listeners.start()
    try:
        assert wait_for(listeners.loopback_url + "api/version").status_code == 200
        assert _sockets(listeners._loopback) == [("127.0.0.1", listeners.port)]
        assert listeners._lan is None and listeners.lan_url is None
    finally:
        listeners.stop()


def test_on_serves_the_private_address_and_loopback_keeps_working(settings_file, monkeypatch, free_port, wait_for):
    monkeypatch.setattr(aggregate, "gather_records", lambda: ([], []))
    # A second loopback address stands in for the private one: it binds without a network and is never 0.0.0.0.
    stand_in = "127.0.0.2"
    monkeypatch.setattr(lan, "resolve", lambda: lan.Plan(enabled=True, host=stand_in))
    listeners = Listeners(free_port)
    listeners.start()
    try:
        assert wait_for(listeners.loopback_url + "api/version").status_code == 200
        assert listeners.lan_url == "http://%s:%d/" % (stand_in, listeners.port)
        try:
            assert wait_for(listeners.lan_url + "api/version").status_code == 200
        except httpx.HTTPError:
            pytest.skip("this machine does not route %s" % stand_in)
        assert _sockets(listeners._lan) == [(stand_in, listeners.port)]
        assert _sockets(listeners._loopback) == [("127.0.0.1", listeners.port)]
    finally:
        listeners.stop()


def test_no_private_address_leaves_loopback_serving(settings_file, monkeypatch, free_port, wait_for):
    monkeypatch.setattr(aggregate, "gather_records", lambda: ([], []))
    monkeypatch.setattr(lan, "resolve", lambda: lan.Plan(enabled=True, reason="no private network address"))
    listeners = Listeners(free_port)
    listeners.start()
    try:
        assert wait_for(listeners.loopback_url + "api/version").status_code == 200
        assert listeners.lan_url is None and listeners._lan is None
        assert listeners.lan_plan.reason == "no private network address"
    finally:
        listeners.stop()


def test_an_address_that_cannot_bind_leaves_loopback_serving(settings_file, monkeypatch, free_port, wait_for):
    monkeypatch.setattr(aggregate, "gather_records", lambda: ([], []))
    # 203.0.113.0/24 is documentation space: no interface owns it, so the bind fails like a dropped network.
    monkeypatch.setattr(lan, "resolve", lambda: lan.Plan(enabled=True, host="203.0.113.9"))
    listeners = Listeners(free_port)
    listeners.start()
    try:
        assert wait_for(listeners.loopback_url + "api/version").status_code == 200
        deadline = time.time() + 5
        while listeners.lan_plan.live and time.time() < deadline:
            time.sleep(0.05)
        assert listeners.lan_plan.live is False and "could not be bound" in str(listeners.lan_plan.reason)
        assert listeners.lan_url is None
        assert wait_for(listeners.loopback_url + "health").status_code == 200
    finally:
        listeners.stop()
