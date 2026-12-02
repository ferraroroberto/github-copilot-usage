"""Opt-in access from other devices on the machine's own local network.

Off, the server answers on 127.0.0.1 only. On, ``resolve`` reads this machine's private IPv4 address so the
dashboard can also be served over plain HTTP on that one address and the same port. It never produces
``0.0.0.0``, loopback or any address outside the private ranges, and when no private address is found it
comes back with a reason and no address, so the caller stays on loopback and says why.

The address is read at runtime and never stored: nothing here names a machine or a network.
"""

from __future__ import annotations

import ipaddress
import logging
import socket
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from src import config

_log = logging.getLogger(__name__)

# The private IPv4 ranges (RFC 1918). Tailscale's range, link-local and loopback are deliberately outside.
_PRIVATE_RANGES = tuple(ipaddress.ip_network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))

# A documentation-only address (RFC 5737). Connecting a UDP socket to it sends nothing: the system just
# picks the interface it would route through, which is the one on the default route.
_ROUTE_PROBE = "192.0.2.1"


@dataclass(frozen=True)
class Plan:
    """What the local-network bind will be: ``live`` when it has a private address."""

    enabled: bool
    host: Optional[str] = None
    # Why an enabled option is not live; None when it is live or off.
    reason: Optional[str] = None

    @property
    def live(self) -> bool:
        return bool(self.enabled and self.host)

    def url(self, port: int) -> Optional[str]:
        return "http://%s:%d/" % (self.host, port) if self.live else None


def enabled() -> bool:
    """Whether the option is switched on in config.json; off unless it says true."""
    return config.load().get("lan_access") is True


def is_private(address: str) -> bool:
    """True for an IPv4 address in a private range; anything else, including a non-address, is False."""
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    return ip.version == 4 and any(ip in net for net in _PRIVATE_RANGES)


def _route_address() -> Optional[str]:
    """The address of the interface on the default route, or None when there is no route."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect((_ROUTE_PROBE, 9))
            return str(probe.getsockname()[0])
    except OSError:
        return None


def _host_addresses() -> List[str]:
    """The IPv4 addresses this machine's own name resolves to; empty when the name does not resolve."""
    try:
        infos = socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)
    except OSError:
        return []
    return [str(info[4][0]) for info in infos]


def private_address() -> Optional[str]:
    """This machine's private LAN address: the default route's when it is private, else the first the name gives."""
    routed = _route_address()
    if routed is not None and is_private(routed):
        return routed
    for candidate in _host_addresses():
        if is_private(candidate):
            return candidate
    return None


def resolve() -> Plan:
    """The local-network bind for this moment; never raises, and never returns an address it should not serve."""
    if not enabled():
        return Plan(enabled=False)
    host = private_address()
    if host is None:
        return Plan(enabled=True, reason="this machine has no private network address (not connected to a local network?)")
    return Plan(enabled=True, host=host)


# The plan the running server is acting on, for Settings. Set once by whoever starts the listeners.
_serving: Plan = Plan(enabled=False)
_serving_port = 0


def set_serving(plan: Plan, port: int) -> None:
    global _serving, _serving_port
    _serving, _serving_port = plan, port
    if plan.live:
        _log.info("ℹ️ local network access on: http://%s:%d (bound to the private address only)", plan.host, port)
    elif plan.enabled:
        _log.warning("⚠️ local network access is on but not live, staying on loopback: %s", plan.reason)


def describe() -> Dict[str, Any]:
    """The Settings view: the switch, whether this process serves the local network, its URL, why not."""
    now = enabled()
    return {
        "enabled": now,
        "live": _serving.live,
        "url": _serving.url(_serving_port),
        "reason": _serving.reason if now and _serving.enabled else None,
        # The bind is chosen at start, so a switch flipped since then is not in effect yet.
        "restart_needed": now != _serving.enabled,
    }
