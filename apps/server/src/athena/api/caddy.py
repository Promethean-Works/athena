"""Caddy API endpoints: path-based routing served by the local Caddy reverse proxy.

Caddy is independent of the tunnel providers. Saving Caddy settings applies them to the
running Caddy on the spot: start it when enabled, reload it when routes change, stop it
when disabled.
"""

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from athena import caddy as caddy_mod
from athena.auth.deps import Authed, SettingsStore, require_admin, require_user
from athena.caddy import apply_caddy_routes, build_routes
from athena.tunnel.proxy import CaddyProxy

log = logging.getLogger(__name__)

router = APIRouter(prefix="/caddy", tags=["caddy"], dependencies=[require_user])


class CaddySettingsOut(BaseModel):
    enabled: bool
    athena_path: str
    listen_port: int | None
    paths: dict[str, str]
    caddyfile_custom: bool


class CaddyConfigResponse(BaseModel):
    ok: bool
    settings: CaddySettingsOut


class CaddyConfigIn(BaseModel):
    enabled: bool | None = None
    athena_path: str | None = None
    listen_port: int | None = None
    paths: dict[str, str] | None = None
    caddyfile_custom: bool | None = None


@router.get("/config", response_model=CaddyConfigResponse, operation_id="getCaddyConfig")
async def get_caddy_config(
    request: Request,
    settings_file: SettingsStore,
    current_user: Authed,
) -> CaddyConfigResponse:
    """Get current Caddy settings."""
    settings = caddy_mod.load(settings_file)
    return CaddyConfigResponse(
        ok=True,
        settings=CaddySettingsOut(
            enabled=settings.enabled,
            athena_path=settings.athena_path,
            listen_port=settings.listen_port,
            paths=dict(settings.paths),
            caddyfile_custom=settings.caddyfile_custom,
        ),
    )


@router.put("/config", response_model=CaddyConfigResponse, operation_id="setCaddyConfig")
async def set_caddy_config(
    request: Request,
    body: CaddyConfigIn,
    settings_file: SettingsStore,
    current_user: Authed,
) -> CaddyConfigResponse:
    """Update Caddy settings and apply them to the running proxy on the spot."""
    settings = caddy_mod.load(settings_file)

    if body.enabled is not None:
        settings.enabled = body.enabled
    if body.athena_path is not None:
        settings.athena_path = body.athena_path
    if body.listen_port is not None:
        settings.listen_port = body.listen_port
    if body.paths is not None:
        settings.paths = body.paths
    if body.caddyfile_custom is not None:
        settings.caddyfile_custom = body.caddyfile_custom

    await asyncio.to_thread(caddy_mod.save, settings_file, settings)

    # Apply to the running Caddy immediately: start/reload/stop as needed.
    await apply_caddy_routes(request.app, settings)

    return CaddyConfigResponse(
        ok=True,
        settings=CaddySettingsOut(
            enabled=settings.enabled,
            athena_path=settings.athena_path,
            listen_port=settings.listen_port,
            paths=dict(settings.paths),
            caddyfile_custom=settings.caddyfile_custom,
        ),
    )


class CaddyfileResponse(BaseModel):
    content: str
    path: str
    custom: bool


class CaddyfileRequest(BaseModel):
    content: str


@router.get("/caddyfile", response_model=CaddyfileResponse, dependencies=[require_admin])
async def get_caddyfile(request: Request, settings_file: SettingsStore) -> CaddyfileResponse:
    """Read the Caddyfile Athena uses (custom mode edits this file)."""
    settings = caddy_mod.load(settings_file)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    content = caddy.read_caddyfile()
    if not content and not settings.caddyfile_custom:
        try:
            routes, athena_path = build_routes(request.app, settings)
            content = caddy.generate_caddyfile(routes, athena_path)
        except Exception:
            content = ""
    return CaddyfileResponse(
        content=content,
        path=str(caddy.caddyfile_path()),
        custom=settings.caddyfile_custom,
    )


@router.put("/caddyfile", response_model=CaddyfileResponse, dependencies=[require_admin])
async def put_caddyfile(
    request: Request, body: CaddyfileRequest, settings_file: SettingsStore
) -> CaddyfileResponse:
    """Validate and write a custom Caddyfile, then reload if Caddy is running."""
    settings = caddy_mod.load(settings_file)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    ok, msg = caddy.validate_caddyfile(body.content)
    if not ok:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg or "invalid Caddyfile",
        )
    caddy.write_caddyfile(body.content)
    settings.caddyfile_custom = True
    await asyncio.to_thread(caddy_mod.save, settings_file, settings)
    if caddy.status():
        try:
            await caddy.reload_file()
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return CaddyfileResponse(content=body.content, path=str(caddy.caddyfile_path()), custom=True)


@router.post("/caddyfile/reset", response_model=CaddyfileResponse, dependencies=[require_admin])
async def reset_caddyfile(request: Request, settings_file: SettingsStore) -> CaddyfileResponse:
    """Discard the custom Caddyfile and regenerate from structured settings."""
    settings = caddy_mod.load(settings_file)
    settings.caddyfile_custom = False
    await asyncio.to_thread(caddy_mod.save, settings_file, settings)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    if caddy.status():
        routes, athena_path = build_routes(request.app, settings)
        await caddy.reload(routes, athena_path)
    content = caddy.read_caddyfile()
    return CaddyfileResponse(content=content, path=str(caddy.caddyfile_path()), custom=False)



class _NoopJob:
    async def log(self, msg: str) -> None:
        pass


@router.post("/restart", response_model=CaddyConfigResponse, dependencies=[require_admin])
async def restart_caddy(request: Request, settings_file: SettingsStore) -> CaddyConfigResponse:
    settings = caddy_mod.load(settings_file)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    if caddy.status():
        await caddy.stop()
    routes, athena_path = build_routes(request.app, settings)
    await caddy.start(_NoopJob(), routes, athena_path)
    return CaddyConfigResponse(
        ok=True,
        settings=CaddySettingsOut(
            enabled=settings.enabled,
            athena_path=settings.athena_path,
            listen_port=settings.listen_port,
            paths=dict(settings.paths),
            caddyfile_custom=settings.caddyfile_custom,
        ),
    )


@router.get("/logs", dependencies=[require_admin])
async def caddy_logs(request: Request) -> dict:
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        return {"lines": []}
    proc = getattr(caddy, "_process", None)
    return {"lines": list(getattr(proc, "lines", []) or [])}
