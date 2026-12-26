"""Settings → Caddy: one address for Athena and its apps. Admins only (see main.py)."""

import asyncio
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlmodel import select

from athena import audit
from athena.api.apps import AppName, check_path_free
from athena.auth.deps import Authed, DbSession, SettingsStore
from athena.caddy import settings as caddy_settings
from athena.caddy.manager import AppRoute, CaddyManager, via_caddy
from athena.caddy.process import CADDY_VERSION, CaddyError, port_open
from athena.caddy.routes import check_target, normalize_path
from athena.db.models import App
from athena.jobs import Job, JobOut

router = APIRouter(prefix="/caddy", tags=["caddy"])


class CaddyAppOut(BaseModel):
    name: str
    title: str | None
    icon: str | None
    path: str | None
    """`/apps/<name>`, or None when it isn't served through Caddy."""
    target: str | None
    """Where requests go. None when no port is known (stopped, or none published)."""
    custom: bool
    """A service Athena doesn't run, so its address can be edited."""
    ports: list[int]
    """The published ports to choose from, the likeliest web page first."""
    port: int | None
    """The port an admin chose, if they did."""
    keep_prefix: bool
    state: Literal["ok", "unreachable", "no_port", "off"]
    """`ok`: something answers at `target`. `off`: no path."""


class CaddyOut(BaseModel):
    enabled: bool
    installed: bool
    installable: bool
    """Whether Caddy has a release for this OS and CPU."""
    version: str
    running: bool
    port: int
    """The port in use: the chosen one, or Athena's."""
    listen_port: int | None
    athena_port: int
    caddyfile_custom: bool
    tunnel: bool
    via_caddy: bool
    """This request came through Caddy, so turning it off cuts the page off."""
    error: str | None
    apps: list[CaddyAppOut]


class CaddyIn(BaseModel):
    """Fields left out keep their value."""

    enabled: bool | None = None
    listen_port: int | None = Field(default=None, ge=1, le=65535)
    """null puts back the default."""
    tunnel: bool | None = None
    """Publish the served apps through remote access."""


class CaddyAppIn(BaseModel):
    """Fields left out keep their value."""

    path: str | None = Field(default=None, max_length=100)
    """null stops serving the app through Caddy."""
    keep_prefix: bool | None = None
    port: int | None = Field(default=None, ge=1, le=65535)
    """null goes back to the likeliest port."""
    target: str | None = Field(default=None, max_length=2048)
    """Custom apps only."""


class CaddyfileOut(BaseModel):
    content: str
    path: str
    custom: bool


class CaddyfileIn(BaseModel):
    content: str = Field(min_length=1, max_length=256 * 1024)


def _manager(request: Request) -> CaddyManager:
    return request.app.state.caddy


async def _apply(request: Request, *, restart: bool = False) -> None:
    """Apply now, so the response tells how it went. A request that came through Caddy
    can't wait for that (Caddy waits for open requests), so there it happens right after."""
    manager = _manager(request)
    if via_caddy(request):
        asyncio.get_running_loop().call_later(0.5, lambda: manager.poke(restart=restart))
    else:
        await manager.apply(restart=restart)


async def _app_out(route: AppRoute) -> CaddyAppOut:
    app = route.app
    if app.caddy_path is None:
        state = "off"
    elif route.upstream is None:
        state = "no_port"
    else:
        url = urlsplit(route.upstream)
        port = url.port or (443 if url.scheme == "https" else 80)
        ok = await asyncio.to_thread(port_open, url.hostname or "", port)
        state = "ok" if ok else "unreachable"
    return CaddyAppOut(
        name=app.name,
        title=route.entry.meta.title if route.entry else None,
        icon=route.entry.meta.icon if route.entry else None,
        path=app.caddy_path,
        # A custom address that no longer passes the checks is shown so it can be fixed.
        target=route.upstream or app.target,
        custom=app.target is not None,
        ports=route.ports,
        port=app.caddy_port,
        keep_prefix=app.caddy_keep_prefix,
        state=state,
    )


async def _out(request: Request) -> CaddyOut:
    manager = _manager(request)
    settings = manager.settings
    apps = await asyncio.gather(*(_app_out(r) for r in await manager.app_routes()))
    return CaddyOut(
        enabled=settings.enabled,
        installed=manager.process.installed,
        installable=manager.process.installable,
        version=CADDY_VERSION,
        running=manager.process.running,
        port=manager.port,
        listen_port=settings.listen_port,
        athena_port=manager.http_port,
        caddyfile_custom=settings.caddyfile_custom,
        tunnel=settings.tunnel,
        via_caddy=via_caddy(request),
        error=manager.error if settings.enabled else None,
        apps=list(apps),
    )


@router.get("", operation_id="getCaddy")
async def get_caddy(request: Request) -> CaddyOut:
    return await _out(request)


@router.put("", operation_id="updateCaddy")
async def update_caddy(
    body: CaddyIn, request: Request, store: SettingsStore, user: Authed, db: DbSession
) -> CaddyOut:
    """Turn Caddy on or off, or change its port. `error` in the answer says why it isn't
    running, if it should be."""
    manager = _manager(request)
    settings = caddy_settings.load(store)
    if "listen_port" in body.model_fields_set:
        https = store.section("https")
        if body.listen_port == manager.http_port and not manager.front.available:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Athena itself is on port {body.listen_port}"
            )
        if https.mode != "off" and body.listen_port == https.port:
            raise HTTPException(
                status.HTTP_409_CONFLICT, f"Athena's HTTPS is on port {body.listen_port}"
            )
        # Athena's own port is the default, so it follows a change of Athena's port.
        chosen = body.listen_port if body.listen_port != manager.http_port else None
        settings.listen_port = chosen
        new_port = manager.port_for(settings)
        if new_port != manager.port:
            # On Athena's port the page keeps its address: Athena or Caddy answers there.
            if via_caddy(request) and not manager.takes_over:
                raise HTTPException(
                    status.HTTP_409_CONFLICT,
                    f"This page came through Caddy. Open Athena on port {manager.http_port}",
                )
            # Checked before the running Caddy is stopped, so a taken port changes nothing.
            if new_port != manager.http_port and await asyncio.to_thread(
                port_open, manager.host or "127.0.0.1", new_port
            ):
                raise HTTPException(status.HTTP_409_CONFLICT, f"Port {new_port} is already in use")
    if body.tunnel is not None:
        settings.tunnel = body.tunnel
    if body.enabled is not None:
        if body.enabled and not manager.process.installed:
            raise HTTPException(status.HTTP_409_CONFLICT, "Caddy isn't installed")
        settings.enabled = body.enabled
    await asyncio.to_thread(caddy_settings.save, store, settings)
    detail = f"{'on' if settings.enabled else 'off'}, port {manager.port}"
    audit.record(db, user.user.username, "caddy.update", "caddy", detail)
    await _apply(request)
    request.app.state.publisher.poke()  # Athena's public address points at Caddy or not
    return await _out(request)


@router.post("/install", operation_id="installCaddy", status_code=status.HTTP_202_ACCEPTED)
async def install_caddy(
    request: Request, store: SettingsStore, user: Authed, db: DbSession
) -> JobOut:
    """Download Caddy, turn it on and start it, as a job."""
    manager = _manager(request)
    if not manager.process.installable:
        raise HTTPException(status.HTTP_409_CONFLICT, "Caddy has no release for this system")

    async def body(job: Job) -> None:
        await manager.process.install(job.log)
        settings = caddy_settings.load(store)
        settings.enabled = True
        await asyncio.to_thread(caddy_settings.save, store, settings)
        await manager.apply(restart=True)
        if manager.error:
            raise CaddyError(manager.error)
        await job.log(f"Caddy is running on port {manager.port}")

    audit.record(db, user.user.username, "caddy.install", CADDY_VERSION)
    return request.app.state.jobs.start("Install Caddy", body).out()


@router.post("/restart", operation_id="restartCaddy")
async def restart_caddy(request: Request, user: Authed, db: DbSession) -> CaddyOut:
    if via_caddy(request) and not _manager(request).takes_over:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            f"This page came through Caddy. Open Athena on port {_manager(request).http_port}",
        )
    if not _manager(request).settings.enabled:
        raise HTTPException(status.HTTP_409_CONFLICT, "Caddy is turned off")
    audit.record(db, user.user.username, "caddy.restart", "caddy")
    await _apply(request, restart=True)
    return await _out(request)


@router.get("/logs", operation_id="getCaddyLogs")
async def caddy_logs(request: Request) -> list[str]:
    """The last lines Caddy logged."""
    return _manager(request).process.lines


@router.put("/apps/{name}", operation_id="updateCaddyApp")
async def update_caddy_app(
    name: AppName, body: CaddyAppIn, request: Request, user: Authed, db: DbSession
) -> CaddyOut:
    """Change where an app is served, or stop serving it."""
    app = db.exec(select(App).where(App.name == name)).first()
    if app is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No app named {name!r}")
    sent = body.model_fields_set
    try:
        if "path" in sent:
            app.caddy_path = normalize_path(body.path) if body.path is not None else None
        if body.target is not None:
            if app.target is None:
                raise HTTPException(
                    status.HTTP_409_CONFLICT, f"Athena runs {name}: pick one of its ports"
                )
            app.target = check_target(body.target)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if app.caddy_path is not None:
        with db.no_autoflush:
            check_path_free(db, app.caddy_path, name)
    if "port" in sent:
        app.caddy_port = body.port
    if body.keep_prefix is not None:
        app.caddy_keep_prefix = body.keep_prefix
    db.add(app)
    db.commit()
    audit.record(db, user.user.username, "app.path", name, app.caddy_path or "none")
    await _apply(request)
    return await _out(request)


@router.get("/caddyfile", operation_id="getCaddyfile")
async def get_caddyfile(request: Request) -> CaddyfileOut:
    """The admin's own Caddyfile, or the one Athena generates."""
    manager = _manager(request)
    custom = manager.settings.caddyfile_custom
    content = manager.process.read() if custom else await manager.generated()
    return CaddyfileOut(content=content, path=str(manager.process.file), custom=custom)


@router.put("/caddyfile", operation_id="setCaddyfile")
async def set_caddyfile(
    body: CaddyfileIn, request: Request, store: SettingsStore, user: Authed, db: DbSession
) -> CaddyfileOut:
    """Use this Caddyfile instead of the generated one, once Caddy says it's valid."""
    manager = _manager(request)
    try:
        problem = await manager.process.validate(body.content)
    except CaddyError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    if problem:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, problem)
    async with manager.lock:  # or an apply in progress writes over the file
        settings = caddy_settings.load(store)
        settings.caddyfile_custom = True
        await asyncio.to_thread(caddy_settings.save, store, settings)
        await asyncio.to_thread(manager.process.write, body.content)
    audit.record(db, user.user.username, "caddy.caddyfile", "custom")
    await _apply(request)
    return await get_caddyfile(request)


@router.delete("/caddyfile", operation_id="resetCaddyfile")
async def reset_caddyfile(
    request: Request, store: SettingsStore, user: Authed, db: DbSession
) -> CaddyfileOut:
    """Drop the custom Caddyfile and go back to the generated one."""
    async with _manager(request).lock:
        settings = caddy_settings.load(store)
        settings.caddyfile_custom = False
        await asyncio.to_thread(caddy_settings.save, store, settings)
    audit.record(db, user.user.username, "caddy.caddyfile", "generated")
    await _apply(request)
    return await get_caddyfile(request)
