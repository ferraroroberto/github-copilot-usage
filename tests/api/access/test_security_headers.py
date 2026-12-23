"""Every response from the app refuses framing, sniffing and the Referer."""

import pytest
from starlette.testclient import TestClient

from app.server import app
from src.web.security_headers import SECURITY_HEADERS


@pytest.mark.parametrize("path", ["/", "/healthz", "/api/no-such-route", "/no-such-asset.js"])
def test_every_response_carries_the_security_headers(path):
    res = TestClient(app).get(path)
    for name, value in SECURITY_HEADERS.items():
        assert res.headers.get(name) == value, "%s missing on %s (%d)" % (name, path, res.status_code)


def test_the_policy_refuses_framing_sniffing_and_the_referer():
    assert SECURITY_HEADERS["X-Frame-Options"] == "DENY"
    assert "frame-ancestors 'none'" in SECURITY_HEADERS["Content-Security-Policy"]
    assert SECURITY_HEADERS["X-Content-Type-Options"] == "nosniff"
    assert SECURITY_HEADERS["Referrer-Policy"] == "no-referrer"
