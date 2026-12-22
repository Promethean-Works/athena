"""The web terminal over a WebSocket (docs/design/terminal.md, §7).

    WS /api/terminal/ws?target=host | container:<id or name>

WebSocket routes can't use the `require_user` dependency (it reads an HTTP request) and
browsers can't set headers on a WebSocket, so this route checks for itself:

1. The session cookie must be valid (close 4401).
2. The first message must be `{"type": "auth", "csrf": <token>, "cols", "rows"}` with the
   session's CSRF token. A cross-site page can't read the token, so it can't open a
   shell even if a browser did send the cookie (close 4403).
3. The user must be an admin (4403), the terminal on in system settings (4409), and the
   target's capabilities ready (4404 / 4409).

Then output goes to the browser as binary frames, and the browser sends
`{"type": "input", "data"}` and `{"type": "resize", "cols", "rows"}` as text frames. When
the program exits the server sends `{"type": "exit", "code"}` and closes with 1000.
Signing out (or the session expiring) closes open terminals within a minute; turning
the terminal off in settings closes them at once.
"""

import asyncio
import contextlib
import json
import logging
import os
import sys
import time
from dataclasses import dataclass
from typing import Any

from fastapi import APIRouter, HTTPException, Request, WebSocket, WebSocketDisconnect, status
from pydantic import BaseModel, Field, ValidationError
from sqlmodel import Session

from athena import audit, system_settings
from athena import host_user as host_user_mod
from athena.auth.deps import COOKIE_NAME, Authed, DbSession
from athena.auth.service import session_for_token
from athena.containers.runtime import RuntimeUnavailableError, runtime_from
from athena.containers.service import ContainerNotFoundError, check_ref
from athena.platform.store import CapabilityStore
from athena.terminal import shells
from athena.terminal.pty import PtySession

log = logging.getLogger(__name__)
router = APIRouter(prefix="/terminal", tags=["terminal"])

MAX_SESSIONS = 10
AUTH_TIMEOUT = 10.0
SESSION_CHECK_SECONDS = 60.0
MAX_INPUT = 64 * 1024


class CreateSessionIn(BaseModel):
    target: str = "host"
    cols: int = Field(default=80, ge=1, le=1000)
    rows: int = Field(default=24, ge=1, le=1000)


class SessionOut(BaseModel):
    id: str
    target: str
    created_at: float
    alive: bool


def _require_admin_user(user) -> None:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can open a terminal")


@router.get("/sessions", response_model=list[SessionOut])
async def list_sessions(request: Request, db: DbSession, user: Authed) -> list[SessionOut]:
    _require_admin_user(user.user)
    reg = request.app.state.terminal_sessions
    out = []
    for sess in reg.list_for(user.user.username):
        out.append(
            SessionOut(
                id=sess.id,
                target=sess.target,
                created_at=sess.created_at,
                alive=sess.is_alive(),
            )
        )
    return out


@router.post("/sessions", response_model=SessionOut, status_code=201)
async def create_session(
    request: Request,
    db: DbSession,
    user: Authed,
    body: CreateSessionIn | None = None,
) -> SessionOut:
    _require_admin_user(user.user)
    if body is None:
        body = CreateSessionIn()
    if not system_settings.load(request.app.state.settings_file).terminal_enabled:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "The terminal is turned off in Settings -> System",
        )
    reg = request.app.state.terminal_sessions
    if len(reg) >= MAX_SESSIONS:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            f"Too many terminals open (the limit is {MAX_SESSIONS})",
        )
    plan = await _plan_ws(request, body.target)
    try:
        pty = PtySession(
            plan.argv,
            cols=body.cols,
            rows=body.rows,
            cwd=shells.home(),
            env=plan.env or shells.shell_env(),
            drop_to=plan.drop_to,
        )
    except Exception as exc:
        raise HTTPException(
            status.HTTP_500_INTERNAL_SERVER_ERROR,
            f"Couldn't start {plan.argv[0]}: {exc}",
        ) from exc
    sess = await reg.create(
        target=plan.target,
        username=user.user.username,
        argv=plan.argv,
        pty=pty,
    )
    with Session(request.app.state.db.engine) as s:
        audit.record(s, user.user.username, "terminal.open", plan.target)
    return SessionOut(
        id=sess.id,
        target=sess.target,
        created_at=sess.created_at,
        alive=True,
    )


@router.delete("/sessions/{session_id}", status_code=204)
async def kill_session(session_id: str, request: Request, db: DbSession, user: Authed) -> None:
    _require_admin_user(user.user)
    reg = request.app.state.terminal_sessions
    sess = reg.get(session_id)
    if sess is None or sess.username != user.user.username:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Terminal session not found")
    sess.killed = True
    sess.stop_event.set()
    with contextlib.suppress(Exception):
        sess.pty.terminate()
    await reg.remove(session_id)
    with contextlib.suppress(Exception):
        await sess.pty.close()
    with Session(request.app.state.db.engine) as s:
        audit.record(s, user.user.username, "terminal.close", sess.target, "killed by user")


class Closed(Exception):  # a control-flow signal for closing the socket
    def __init__(self, code: int, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


class AuthMessage(BaseModel):
    type: str = Field(pattern=r"^auth$")
    csrf: str = Field(max_length=256)
    cols: int = Field(default=80, ge=1, le=1000)
    rows: int = Field(default=24, ge=1, le=1000)


@dataclass
class Plan:
    argv: list[str]
    target: str
    """For the audit log: "host" or "container:<ref>"."""
    env: dict[str, str] | None = None
    drop_to: Any = None


async def _plan(ws: WebSocket, target: str) -> Plan:
    store: CapabilityStore = ws.app.state.capabilities
    caps = {c.id: c for c in (await store.get()).capabilities}
    term = caps.get("terminal.host")
    if term is None or not term.available:
        raise Closed(
            4409,
            (term.detail if term else None) or "This host has no terminal support",
        )
    if target == "host":
        user = host_user_mod.resolve_host_user()
        euid = os.geteuid() if hasattr(os, "geteuid") else 0
        if sys.platform != "win32" and euid == 0 and user is None:
            raise Closed(
                4409,
                "Athena is running as root but no installing user is recorded. "
                "Re-run the installer as your normal user (it elevates per step) so "
                "Athena runs as you, then restart.",
            )
        if sys.platform != "win32" and euid == 0 and user is not None:
            drop_to = user
            run_user = user
        else:
            drop_to = None
            run_user = host_user_mod.current_user() if sys.platform != "win32" else None
        return Plan(
            ws.app.state.terminal_shell(),
            "host",
            env=shells.shell_env(run_user),
            drop_to=drop_to,
        )
    if target.startswith("container:"):
        try:
            ref = check_ref(target.removeprefix("container:"))
            runtime = runtime_from(caps.get("containers"))
        except ContainerNotFoundError as exc:
            raise Closed(4404, str(exc)) from exc
        except RuntimeUnavailableError as exc:
            raise Closed(4409, str(exc)) from exc
        return Plan(shells.container_shell(runtime, ref), f"container:{ref}")
    raise Closed(4404, f"Unknown terminal target: {target[:64]!r}")


async def _plan_ws(request: Request, target: str) -> Plan:
    # adapter: build a fake-ish plan using request instead of ws
    store: CapabilityStore = request.app.state.capabilities
    caps = {c.id: c for c in (await store.get()).capabilities}
    term = caps.get("terminal.host")
    if term is None or not term.available:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            (term.detail if term else None) or "This host has no terminal support",
        )
    if target == "host":
        user = host_user_mod.resolve_host_user()
        euid = os.geteuid() if hasattr(os, "geteuid") else 0
        if sys.platform != "win32" and euid == 0 and user is None:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                "Athena is running as root but no installing user is recorded. "
                "Re-run the installer as your normal user so Athena runs as you.",
            )
        if sys.platform != "win32" and euid == 0 and user is not None:
            drop_to = user
            run_user = user
        else:
            drop_to = None
            run_user = host_user_mod.current_user() if sys.platform != "win32" else None
        return Plan(
            request.app.state.terminal_shell(),
            "host",
            env=shells.shell_env(run_user),
            drop_to=drop_to,
        )
    if target.startswith("container:"):
        try:
            ref = check_ref(target.removeprefix("container:"))
            runtime = runtime_from(caps.get("containers"))
        except ContainerNotFoundError as exc:
            raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
        except RuntimeUnavailableError as exc:
            raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
        return Plan(shells.container_shell(runtime, ref), f"container:{ref}")
    raise HTTPException(status.HTTP_404_NOT_FOUND, f"Unknown terminal target: {target[:64]!r}")


def _signed_in(db: Session, token: str | None) -> bool:
    return bool(token) and session_for_token(db, token) is not None


@router.websocket("/ws")
async def terminal_ws(ws: WebSocket, target: str = "host") -> None:
    await ws.accept()
    registry = ws.app.state.terminal_sessions
    token = ws.cookies.get(COOKIE_NAME)
    pty: PtySession | None = None
    try:
        with Session(ws.app.state.db.engine) as db:
            found = session_for_token(db, token) if token else None
            if found is None:
                raise Closed(4401, "Not signed in")
            auth_session, user = found
            hello = await _hello(ws)
            if hello.csrf != auth_session.csrf_token:
                raise Closed(4403, "Missing or invalid CSRF token")
            if not user.is_admin:
                raise Closed(4403, "Only admins can open a terminal")
            if not system_settings.load(ws.app.state.settings_file).terminal_enabled:
                raise Closed(4409, "The terminal is turned off in Settings → System")
            plan = await _plan(ws, target)
            if len(registry) >= MAX_SESSIONS:
                raise Closed(4429, f"Too many terminals open (the limit is {MAX_SESSIONS})")
            username = user.username

        try:
            pty = PtySession(
                plan.argv,
                cols=hello.cols,
                rows=hello.rows,
                cwd=shells.home(),
                env=plan.env or shells.shell_env(),
                drop_to=plan.drop_to,
            )
        except Exception as exc:  # OSError, or pywinpty's own error on Windows
            raise Closed(4500, f"Couldn't start {plan.argv[0]}: {exc}") from exc
        sess = await registry.create(target=plan.target, username=username, argv=plan.argv, pty=pty)
        stop = sess.stop_event
        with Session(ws.app.state.db.engine) as db:
            audit.record(db, username, "terminal.open", plan.target)
        started = time.monotonic()
        await ws.send_text(
            json.dumps(
                {
                    "type": "ready",
                    "command": plan.argv[0],
                    "session": sess.id,
                }
            )
        )
        detail = "closed by the browser"
        try:
            code = await _bridge(ws, pty, token, stop)
            if code is not None:
                detail = f"exit {code}"
                sess.exited_code = code
                sess.exited_at = time.monotonic()
        except Closed as closed:
            detail = closed.reason
            raise
        finally:
            elapsed = int(time.monotonic() - started)
            with Session(ws.app.state.db.engine) as db:
                audit.record(db, username, "terminal.close", plan.target, f"{detail}, {elapsed}s")
    except Closed as closed:
        with contextlib.suppress(Exception):
            await ws.close(closed.code, closed.reason)
    except WebSocketDisconnect:
        pass
    finally:
        if pty is not None:
            await registry.remove(sess.id) if "sess" in locals() else None
            await pty.close()


async def _hello(ws: WebSocket) -> AuthMessage:
    try:
        raw = await asyncio.wait_for(ws.receive_text(), AUTH_TIMEOUT)
        return AuthMessage.model_validate_json(raw)
    except TimeoutError as exc:
        raise Closed(4403, "No auth message") from exc
    except ValidationError as exc:
        raise Closed(4403, "Missing or invalid CSRF token") from exc


def close_all(app) -> None:
    """End every open terminal (the terminal was just turned off)."""
    for sess in app.state.terminal_sessions.all():
        sess.killed = True
        sess.stop_event.set()
        with contextlib.suppress(Exception):
            sess.pty.terminate()


async def _bridge(
    ws: WebSocket, pty: PtySession, token: str | None, stop: asyncio.Event
) -> int | None:
    """Pump both ways until the program exits (its code) or the browser leaves (None)."""

    async def output() -> int:
        while (chunk := await pty.read()) is not None:
            await ws.send_bytes(chunk)
        code = await pty.wait()
        await ws.send_text(json.dumps({"type": "exit", "code": code}))
        await ws.close(1000, f"exited with code {code}")
        return code

    async def browser() -> None:
        while True:
            message = await ws.receive()
            if message["type"] == "websocket.disconnect":
                return
            text = message.get("text")
            if not text or len(text) > MAX_INPUT:
                continue
            try:
                event = json.loads(text)
            except ValueError:
                continue
            if event.get("type") == "input" and isinstance(event.get("data"), str):
                await pty.write(event["data"])
            elif event.get("type") == "resize":
                cols, rows = event.get("cols"), event.get("rows")
                if isinstance(cols, int) and isinstance(rows, int):
                    pty.resize(max(1, min(cols, 1000)), max(1, min(rows, 1000)))

    async def still_signed_in() -> None:
        while True:
            await asyncio.sleep(ws.app.state.terminal_session_check)
            with Session(ws.app.state.db.engine) as db:
                if not _signed_in(db, token):
                    raise Closed(4401, "Signed out")

    async def turned_off() -> None:
        await stop.wait()
        raise Closed(4409, "The terminal was turned off in Settings")

    out_task = asyncio.create_task(output())
    tasks = {
        out_task,
        asyncio.create_task(browser()),
        asyncio.create_task(still_signed_in()),
        asyncio.create_task(turned_off()),
    }
    try:
        done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    for task in done:
        exc = task.exception() if not task.cancelled() else None
        if isinstance(exc, Closed):
            raise exc
        if exc is not None and not isinstance(exc, WebSocketDisconnect):
            log.warning("terminal session ended with an error: %s", exc)
    if out_task in done and not out_task.cancelled() and out_task.exception() is None:
        return out_task.result()
    return None
