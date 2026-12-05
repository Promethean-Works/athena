"""In-process registry of live terminal sessions.

A session is independent of any WebSocket: it owns a `PtySession` plus a bounded
scrollback buffer, and WebSockets attach/detach to it. Sessions are not persisted
across a server restart.
"""

from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field

from athena.terminal.pty import PtySession

SCROLLBACK_BYTES = 256 * 1024
IDLE_TIMEOUT = 30 * 60
EXITED_RETAIN = 5 * 60


@dataclass
class TerminalSession:
    id: str
    target: str
    username: str
    argv: list[str]
    pty: PtySession
    created_at: float = field(default_factory=time.monotonic)
    scrollback: bytearray = field(default_factory=bytearray)
    scrollback_truncated: bool = False
    attached: set[int] = field(default_factory=set)
    stop_event: asyncio.Event = field(default_factory=asyncio.Event, init=False)
    last_activity: float = field(default_factory=time.monotonic)
    exited_code: int | None = None
    exited_at: float | None = None
    killed: bool = False

    def append_scrollback(self, chunk: bytes) -> None:
        if not chunk:
            return
        self.scrollback.extend(chunk)
        if len(self.scrollback) > SCROLLBACK_BYTES:
            del self.scrollback[: len(self.scrollback) - SCROLLBACK_BYTES]
            self.scrollback_truncated = True

    def is_alive(self) -> bool:
        if self.killed or self.exited_code is not None:
            return False
        try:
            return self.pty.isalive()
        except Exception:
            return False


class TerminalSessionRegistry:
    def __init__(self) -> None:
        self._sessions: dict[str, TerminalSession] = {}
        self._lock = asyncio.Lock()

    def get(self, sid: str) -> TerminalSession | None:
        return self._sessions.get(sid)

    async def create(
        self,
        *,
        sid: str | None = None,
        target: str,
        username: str,
        argv: list[str],
        pty: PtySession,
    ) -> TerminalSession:
        async with self._lock:
            if sid is None:
                sid = "ts_" + uuid.uuid4().hex[:12]
            sess = TerminalSession(id=sid, target=target, username=username, argv=argv, pty=pty)
            self._sessions[sid] = sess
            return sess

    async def remove(self, sid: str) -> TerminalSession | None:
        async with self._lock:
            return self._sessions.pop(sid, None)

    def list_for(self, username: str) -> list[TerminalSession]:
        return [s for s in self._sessions.values() if s.username == username]

    def all(self) -> list[TerminalSession]:
        return list(self._sessions.values())

    def __len__(self) -> int:
        return len(self._sessions)

    def __setitem__(self, sid, value) -> None:
        self._sessions[sid] = value
