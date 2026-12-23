"""Remote-control security contract for this app: redirect, replay and ticket.

The app has none of the three surfaces, so each control carries a reasoned exempt marker that the
security ratchet reads, and `test_the_exempt_surfaces_stay_absent` fails the day one appears: the
marker is then stale, and the control's check from `fleet_ratchets.security_contract` is wired
in here instead. Contract: docs/ratchets/safety/security-ratchet.md ("Safe remote control").
"""

from __future__ import annotations

from starlette.routing import Mount, WebSocketRoute

# security-contract-exempt: redirect: the app fetches no URL a request, a payload or a stored setting names; its only outbound calls go to constant hosts (api.github.com in src/billing/billing.py, api.telegram.org in src/billing/pace_alert.py) over httpx, which does not follow redirects by default
# security-contract-exempt: replay: the app serves no webhook route and receives no signed delivery; src/webhook_replay.py is vendored for the contract but nothing mounts it
# security-contract-exempt: ticket: the app serves no WebSocket route, so there is no socket ticket to mint or redeem; the page reads over plain HTTP polls

_SURFACE_WORDS = ("webhook", "ticket", "websocket")


def _routes(routes: list) -> list:
    flat = []
    for route in routes:
        flat.append(route)
        if isinstance(route, Mount):
            flat.extend(_routes(list(route.routes)))
    return flat


def test_the_exempt_surfaces_stay_absent() -> None:
    from app.server import app

    routes = _routes(list(app.routes))
    sockets = [r for r in routes if isinstance(r, WebSocketRoute)]
    named = [r.path for r in routes if any(w in getattr(r, "path", "").lower() for w in _SURFACE_WORDS)]
    assert not sockets, "a WebSocket route exists: wire assert_ticket_single_use and drop the ticket marker"
    assert not named, f"a webhook, ticket or socket route exists: wire its contract check ({named})"
