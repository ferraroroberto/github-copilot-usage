"""The socket the dashboard answers on: the one bind ``src/remote_bind.py`` resolves.

With remote access on and an app password set that is HTTPS on every interface (so a phone opens it by this
PC's address); otherwise it is loopback over HTTP. The server runs on one event loop in one thread, because
the app keeps loop-bound state (the shared refresh future, the billing client) that two loops would each half
own.
"""

from __future__ import annotations

import asyncio
import logging
import threading
from typing import Optional

import uvicorn

from src import remote_bind
from src.web import remote_access

_log = logging.getLogger(__name__)

APP_IMPORT = "app.server:app"
# How long stop() waits for the serving thread; a stated guess for an idle local server.
_STOP_JOIN_SECS = 5


class Listeners:
    """Resolve the bind, then start and stop the one server that serves it."""

    def __init__(self, port: int, log_level: str = "warning") -> None:
        self.port = port
        self.log_level = log_level
        self.bind = remote_bind.Bind(remote_bind.LOOPBACK, port, remote_bind.STATE_OFF)
        self._thread: Optional[threading.Thread] = None
        self._server: Optional[uvicorn.Server] = None

    @property
    def local_url(self) -> str:
        """Where this PC opens the dashboard: loopback, over the scheme the bind chose."""
        return self.bind.local_url + "/"

    @property
    def remote_url(self) -> Optional[str]:
        """Where another device opens it, or None while the bind is loopback only."""
        return remote_access.describe()["url"]

    def start(self) -> None:
        self.bind = remote_access.resolve(self.port)
        remote_access.set_serving(self.bind)
        kwargs = {}
        if self.bind.cert and self.bind.key:
            kwargs = {"ssl_certfile": str(self.bind.cert), "ssl_keyfile": str(self.bind.key)}
        self._server = uvicorn.Server(uvicorn.Config(
            APP_IMPORT, host=self.bind.host, port=self.port, log_level=self.log_level, **kwargs))
        self._thread = threading.Thread(target=self._run, name="listeners", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        assert self._server is not None
        try:
            asyncio.run(self._server.serve())
        except SystemExit:  # uvicorn exits the process when it cannot bind; here that only ends this thread
            _log.error("❌ the dashboard listener could not start on %s:%d", self.bind.host, self.port)

    def stop(self) -> None:
        if self._server is not None:
            self._server.should_exit = True
        if self._thread is not None:
            self._thread.join(timeout=_STOP_JOIN_SECS)

    def wait(self) -> None:
        """Block until the server ends, waking often enough for Ctrl-C to be heard."""
        while self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=0.5)
