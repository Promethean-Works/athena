"""Tunnel API endpoints."""

import asyncio
import logging

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel

from athena import system_settings
from athena.auth.deps import Authed, DbSession, SettingsStore, require_admin, require_user
from athena.crypto import SecretBox, SecretError
from athena.jobs import Job, JobManager
from athena.platform.store import CapabilityStore
from athena.system_settings import SystemSettings, load, save
from athena.tunnel import get_provider
from athena.tunnel.autostart import _build_routes, apply_caddy_routes, start_job
from athena.tunnel.proxy import CaddyProxy

log = logging.getLogger(__name__)

router = APIRouter(prefix="/tunnel", tags=["tunnel"], dependencies=[require_user])


def _jobs(request: Request) -> JobManager:
    return request.app.state.jobs


def _box(request: Request) -> SecretBox:
    return request.app.state.secret_box


class TunnelStatusResponse(BaseModel):
    running: bool
    public_url: str | None = None
    public_urls: dict[str, str] | None = None
    """Public hostname -> public URL. The empty-string key is the default address."""
    provider: str | None = None
    detail: str | None = None
    config: dict | None = None
    capability_status: str | None = None  # ready/stopped/missing
    proxy_url: str | None = None
    """Local URL the reverse proxy listens on, when path routing is on."""


class TunnelConfigRequest(BaseModel):
    provider: str | None = None
    config: dict = {}
    auto_start: bool | None = None
    ports: dict[str, int] | None = None
    """Public hostname -> local port. The empty-string key is the default port."""
    athena_path: str | None = None
    """Base path Athena itself is served under, e.g. "/athena"."""
    proxy_port: int | None = None
    """Local port the reverse proxy (Caddy) listens on."""
    tunnel_paths: dict[str, str] | None = None
    """Public path -> local target for the reverse proxy (Caddy)."""


class TunnelStartResponse(BaseModel):
    job_id: str


class TunnelInstallRequest(BaseModel):
    provider: str


class TunnelConfigResponse(BaseModel):
    ok: bool
    settings: SystemSettings
    """Secrets are never returned; `settings.tunnel_secrets_set` lists the stored ones."""


@router.get("/status", response_model=TunnelStatusResponse)
async def get_tunnel_status(request: Request, settings_file: SettingsStore) -> TunnelStatusResponse:
    """Get current tunnel status."""
    settings = load(settings_file)

    if not settings.tunnel_enabled or not settings.tunnel_provider:
        return TunnelStatusResponse(
            running=False,
            provider=None,
            detail="Tunnel disabled",
            capability_status="missing",
        )

    provider = get_provider(f"tunnel.{settings.tunnel_provider}")
    if not provider:
        return TunnelStatusResponse(
            running=False,
            provider=settings.tunnel_provider,
            detail="Unknown provider",
            capability_status="missing",
        )

    # Check capability manifest for binary installation status
    store: CapabilityStore = request.app.state.capabilities
    caps = {c.id: c for c in (await store.get()).capabilities}
    capability_id = f"tunnel.{settings.tunnel_provider}"
    cap = caps.get(capability_id)

    # Get provider status
    tunnel_status = provider.status()

    # When path-based routing is on, report Caddy's proxy URL.
    proxy_url = tunnel_status.proxy_url
    if settings.athena_path or settings.tunnel_paths:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        if caddy.status():
            proxy_url = f"http://127.0.0.1:{caddy.listen_port}"

    # Determine capability_status based on binary availability and tunnel running state
    if cap and cap.status == "missing":
        capability_status = "not_installed"
    elif tunnel_status.running:
        capability_status = "ready"
    else:
        capability_status = "stopped"

    return TunnelStatusResponse(
        running=tunnel_status.running,
        public_url=tunnel_status.public_url,
        public_urls=tunnel_status.public_urls,
        provider=tunnel_status.provider,
        detail=tunnel_status.detail,
        config=tunnel_status.config,
        capability_status=capability_status,
        proxy_url=proxy_url,
    )


@router.post("/start", response_model=TunnelStartResponse, dependencies=[require_admin])
async def start_tunnel(
    request: Request,
    settings_file: SettingsStore,
    current_user: Authed,
) -> TunnelStartResponse:
    """Start the tunnel (admin only)."""
    settings = load(settings_file)

    if not settings.tunnel_enabled:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Tunnel not enabled")

    if not settings.tunnel_provider:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No tunnel provider configured"
        )

    provider = get_provider(f"tunnel.{settings.tunnel_provider}")
    if not provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown provider")

    try:
        job = start_job(request.app, provider, settings)
    except SecretError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc

    return TunnelStartResponse(job_id=job.id)


@router.post("/stop", response_model=TunnelStartResponse, dependencies=[require_admin])
async def stop_tunnel(
    request: Request,
    settings_file: SettingsStore,
    current_user: Authed,
) -> TunnelStartResponse:
    """Stop the tunnel (admin only)."""
    settings = load(settings_file)

    if not settings.tunnel_provider:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No tunnel provider configured"
        )

    provider = get_provider(f"tunnel.{settings.tunnel_provider}")
    if not provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown provider")

    jobs = _jobs(request)
    path_routing = bool(settings.athena_path or settings.tunnel_paths)

    async def stop_job(job: Job) -> None:
        try:
            await provider.stop(job)
            await job.log("Tunnel stopped")
        except Exception as e:
            await job.log(f"Tunnel stop failed: {e}")
            raise
        finally:
            if path_routing:
                caddy = request.app.state.caddy_proxy
                if caddy is not None and caddy.status():
                    await caddy.stop()
                    request.app.state.caddy_proxy = None
                    await job.log("Caddy reverse proxy stopped")

    job = jobs.start(
        f"Stop {provider.label} tunnel",
        stop_job,
    )

    return TunnelStartResponse(job_id=job.id)


@router.put("/config", response_model=TunnelConfigResponse, dependencies=[require_admin])
async def update_tunnel_config(
    request: Request,
    body: TunnelConfigRequest,
    settings_file: SettingsStore,
    current_user: Authed,
) -> TunnelConfigResponse:
    """Update tunnel configuration (admin only).

    Secrets left empty or out of `config` keep their stored value; `null` clears one."""
    settings = load(settings_file)
    before = settings.model_copy()

    if body.provider is not None:
        settings.tunnel_provider = body.provider
    if body.config:
        settings.tunnel_config = system_settings.merge_tunnel_config(
            settings.tunnel_config, body.config, _box(request)
        )
    if body.auto_start is not None:
        settings.tunnel_auto_start = body.auto_start
    if body.ports is not None:
        settings.tunnel_ports = body.ports
    if body.athena_path is not None:
        settings.athena_path = body.athena_path
    if body.proxy_port is not None:
        settings.tunnel_proxy_port = body.proxy_port
    if body.tunnel_paths is not None:
        settings.tunnel_paths = body.tunnel_paths

    await asyncio.to_thread(save, settings_file, settings)

    # Applying path-based routing is part of saving: reload/start/stop Caddy so the new
    # paths take effect on the spot instead of being silently ignored.
    path_changed = (
        before.athena_path != settings.athena_path
        or before.tunnel_paths != settings.tunnel_paths
        or before.tunnel_ports != settings.tunnel_ports
        or before.tunnel_proxy_port != settings.tunnel_proxy_port
    )
    if path_changed:
        await apply_caddy_routes(request.app, settings)

    return TunnelConfigResponse(ok=True, settings=system_settings.public(settings))


@router.post("/install", dependencies=[require_admin])
async def install_tunnel_binary(
    request: Request,
    body: TunnelInstallRequest,
    settings_file: SettingsStore,
    db: DbSession,
    current_user: Authed,
) -> TunnelStartResponse:
    """Download and install tunnel binary (admin only)."""
    settings = load(settings_file)
    provider = get_provider(f"tunnel.{body.provider}")
    if not provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown provider")

    jobs = _jobs(request)
    store: CapabilityStore = request.app.state.capabilities

    async def install_job(job: Job) -> None:
        try:
            await provider.install(job)
            await job.log(f"{provider.label} installed successfully")
            # Install Caddy reverse proxy when path-based routing is configured.
            if settings.athena_path or settings.tunnel_paths:
                caddy = CaddyProxy(
                    request.app.state.settings.data_dir,
                    request.app.state.settings.port,
                )
                if caddy.binary() is None:
                    await job.log("Installing Caddy reverse proxy for path-based routing")
                    await caddy.install(job)
                    await job.log("Caddy reverse proxy installed")
        except Exception as e:
            await job.log(f"Install failed: {e}")
            raise
        finally:
            # The status route reads the cached manifest, which still says "missing"
            # until detection runs again. Re-run it even after a failure: the tool may
            # be there anyway (a step after the install failed). A detection error
            # must not replace the install's own outcome.
            try:
                await store.refresh()
            except Exception:
                log.exception("capability detection after the tunnel install failed")

    job = jobs.start(
        f"Install {provider.label}",
        install_job,
    )

    return TunnelStartResponse(job_id=job.id)


@router.put("/service", dependencies=[require_admin])
async def configure_tunnel_service(
    request: Request,
    enabled: bool,
    settings_file: SettingsStore,
    current_user: Authed,
) -> TunnelStartResponse:
    """Enable/disable auto-start service (admin only)."""
    settings = load(settings_file)

    if not settings.tunnel_provider:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="No tunnel provider configured"
        )

    provider = get_provider(f"tunnel.{settings.tunnel_provider}")
    if not provider:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Unknown provider")

    jobs = _jobs(request)
    try:
        provider_config = system_settings.provider_config(settings, _box(request))
    except SecretError as e:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(e)) from e

    # Persist the auto-start flag synchronously so the PUT response reflects it
    # (the provider's configure_service runs in a background job).
    settings.tunnel_auto_start = enabled
    await asyncio.to_thread(save, settings_file, settings)

    async def service_job(job: Job) -> None:
        try:
            await provider.configure_service(
                job, enabled, ports=settings.tunnel_ports, provider_config=provider_config
            )
            await job.log(f"Auto-start service {'enabled' if enabled else 'disabled'}")
        except Exception as e:
            await job.log(f"Service config failed: {e}")
            raise

    job = jobs.start(
        f"{'Enable' if enabled else 'Disable'} auto-start for {provider.label}",
        service_job,
    )

    return TunnelStartResponse(job_id=job.id)


class CaddyfileResponse(BaseModel):
    content: str
    path: str
    custom: bool


class CaddyfileRequest(BaseModel):
    content: str


@router.get("/caddyfile", response_model=CaddyfileResponse, dependencies=[require_admin])
async def get_caddyfile(request: Request, settings_file: SettingsStore) -> CaddyfileResponse:
    """Read the Caddyfile Athena uses (custom mode edits this file)."""
    settings = load(settings_file)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    content = caddy.read_caddyfile()
    if not content and not settings.caddyfile_custom:
        try:
            routes, athena_path = _build_routes(request.app, settings)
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
    settings = load(settings_file)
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
    await asyncio.to_thread(save, settings_file, settings)
    if caddy.status():
        try:
            await caddy.reload_file()
        except Exception as e:
            raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e)) from e
    return CaddyfileResponse(content=body.content, path=str(caddy.caddyfile_path()), custom=True)


@router.post("/caddyfile/reset", response_model=CaddyfileResponse, dependencies=[require_admin])
async def reset_caddyfile(request: Request, settings_file: SettingsStore) -> CaddyfileResponse:
    """Discard the custom Caddyfile and regenerate from structured settings."""
    settings = load(settings_file)
    settings.caddyfile_custom = False
    await asyncio.to_thread(save, settings_file, settings)
    caddy = request.app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(request.app.state.settings.data_dir, request.app.state.settings.port)
        request.app.state.caddy_proxy = caddy
    if caddy.status():
        routes, athena_path = _build_routes(request.app, settings)
        await caddy.reload(routes, athena_path)
    content = caddy.read_caddyfile()
    return CaddyfileResponse(content=content, path=str(caddy.caddyfile_path()), custom=False)
