"""Athena's own listeners, so Caddy can have the HTTP port (docs/design/tunnels.md).

Besides the public port, Athena listens on a loopback-only one. When Caddy takes the public
port it forwards there, and Athena takes the port back when Caddy stops or can't start.
Tunnels that mustn't publish the apps point there too.

Only `athena serve` has a server whose listener can be given away: in tests and with
`--reload` `available` is False and nothing moves.
"""

import asyncio
import contextlib
import logging

import uvicorn
from fastapi import FastAPI

from athena import restart
from athena.https.manager import SHUTDOWN_GRACE_SECONDS, HttpsError, _Server, bind

log = logging.getLogger(__name__)

INSIDE_HOST = "127.0.0.1"
INSIDE_PORT = 18420
"""Above 1023, so it needs no privileges. A custom Caddyfile forwards here."""
_READY_SECONDS = 30


class Front:
    def __init__(self, app: FastAPI, host: str, port: int) -> None:
        self.app = app
        self.host = host
        self.port = port
        self.inside_port: int | None = None
        """The loopback port Athena also answers on, or None."""
        self.released = False
        """The public port was given away (to Caddy)."""
        self._inside: tuple[uvicorn.Server, asyncio.Task[None]] | None = None
        self._public: tuple[uvicorn.Server, asyncio.Task[None]] | None = None
        """Our listener on the public port, once the one Athena started with is gone."""
        self._stopping: set[asyncio.Task[None]] = set()

    @property
    def available(self) -> bool:
        """Whether the public port can be given away."""
        return self.inside_port is not None

    async def start(self) -> None:
        """Open the loopback listener. Never raises."""
        if restart.server() is None:
            return
        for port in (INSIDE_PORT, 0):  # 0: any free one, if another program has ours
            try:
                sock = bind(INSIDE_HOST, port)
                chosen = sock.getsockname()[1]
                self._inside = self._serve(sock)
                self.inside_port = chosen
                return
            except HttpsError as exc:
                log.warning("Athena's loopback listener: %s", exc)

    async def release(self) -> None:
        """Stop listening on the public port. Open requests finish."""
        if self.released:
            return
        if self._public is not None:
            server, task = self._public
            self._public = None
            _close(server)
            self._finish(server, task)
        else:
            main = restart.server()
            assert main is not None
            # The lifespan (and so the first apply) runs before the server binds.
            deadline = asyncio.get_running_loop().time() + _READY_SECONDS
            while not main.started:
                if asyncio.get_running_loop().time() > deadline:
                    raise HttpsError("Athena's server didn't finish starting")
                await asyncio.sleep(0.05)
            _close(main)
        self.released = True

    async def reclaim(self) -> None:
        """Listen on the public port again. Raises `HttpsError` if it's taken."""
        if not self.released:
            return
        sock = bind(self.host, self.port)
        self._public = self._serve(sock)
        self.released = False

    async def stop(self) -> None:
        for pair in (self._public, self._inside):
            if pair is not None:
                self._finish(*pair)
        self._public = self._inside = None
        self.inside_port = None
        if self._stopping:
            await asyncio.gather(*self._stopping, return_exceptions=True)

    def _serve(self, sock) -> tuple[uvicorn.Server, asyncio.Task[None]]:
        config = uvicorn.Config(
            self.app,
            lifespan="off",
            log_config=None,
            timeout_graceful_shutdown=SHUTDOWN_GRACE_SECONDS,
        )
        server = _Server(config)
        return server, asyncio.create_task(server.serve(sockets=[sock]))

    def _finish(self, server: uvicorn.Server, task: asyncio.Task[None]) -> None:
        """Stop a listener without waiting: the request asking for it may be on it."""
        server.should_exit = True

        async def wait() -> None:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(task, SHUTDOWN_GRACE_SECONDS + 3)

        stopping = asyncio.create_task(wait())
        self._stopping.add(stopping)
        stopping.add_done_callback(self._stopping.discard)


def _close(server: uvicorn.Server) -> None:
    """Close a server's listening sockets now; its connections stay."""
    for listener in getattr(server, "servers", []):
        listener.close()
