"""The Engine HTTP API, reached through `docker system dial-stdio`.

The CLI prefix already knows how to reach the daemon (socket, named pipe, WSL), so this
works wherever `docker` does. Used where CLI flags can't carry everything inspect returns.
Blocking: call from a worker thread.
"""

import json
import subprocess
import threading
from http.client import HTTPException, HTTPResponse
from typing import Any

from athena.containers.runtime import Runtime
from athena.containers.service import ContainerError

TIMEOUT_SECONDS = 600.0


class EngineError(ContainerError):
    def __init__(self, message: str, status: int = 0) -> None:
        super().__init__(message)
        self.status = status


class _Reply:
    """Just enough of a socket for `HTTPResponse`."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def makefile(self, *_args: object, **_kwargs: object) -> Any:
        return self._stream


class Engine:
    def __init__(self, runtime: Runtime) -> None:
        self._argv = runtime.command("system", "dial-stdio")

    def request(self, method: str, path: str, body: object = None) -> Any:
        """Send one request and return the decoded JSON reply (None if it has no body).

        `path` must already be URL-quoted. Raises `EngineError` for any status >= 400.
        """
        try:
            status, payload = self._exchange(method, path, body)
        except OSError as exc:
            # A missing CLI, or a broken pipe flushed when the process is closed.
            raise EngineError(f"Couldn't talk to the container engine: {exc}") from exc

        try:
            decoded = json.loads(payload) if payload else None
        except ValueError:
            decoded = None
        if status >= 400:
            message = decoded.get("message") if isinstance(decoded, dict) else None
            raise EngineError(message or f"Container engine returned {status}", status)
        return decoded

    def _exchange(self, method: str, path: str, body: object) -> tuple[int, bytes]:
        data = b"" if body is None else json.dumps(body).encode()
        head = (
            f"{method} {path} HTTP/1.1\r\nHost: docker\r\nConnection: close\r\n"
            f"Content-Type: application/json\r\nContent-Length: {len(data)}\r\n\r\n"
        )
        with subprocess.Popen(
            self._argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ) as proc:
            assert proc.stdin and proc.stdout and proc.stderr
            timer = threading.Timer(TIMEOUT_SECONDS, proc.kill)
            timer.start()
            try:
                # stdin stays open until the reply is read: a half-close makes the daemon
                # cancel the request.
                proc.stdin.write(head.encode("ascii") + data)
                proc.stdin.flush()
                response = HTTPResponse(_Reply(proc.stdout), method=method)  # pyright: ignore[reportArgumentType]
                response.begin()
                payload = response.read()
                status = response.status
            except (OSError, HTTPException) as exc:
                proc.kill()
                detail = proc.stderr.read().decode(errors="replace").strip()
                raise EngineError(detail or f"No reply from the container engine: {exc}") from exc
            finally:
                timer.cancel()
                proc.kill()
        return status, payload
