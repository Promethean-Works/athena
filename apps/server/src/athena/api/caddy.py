"""Caddy API endpoints: path-based routing served by the local Caddy reverse proxy.

Caddy is independent of the tunnel providers. Saving Caddy settings applies them to the
running Caddy on the spot: start it when enabled, reload it when routes change, stop it
when disabled.
"""

import asyncio
import logging

from fastapi import APIRouter, Request
from pydantic import BaseModel

from athena import caddy as caddy_mod
from athena.auth.deps import Authed, SettingsStore, require_user
from athena.caddy import apply_caddy_routes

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
