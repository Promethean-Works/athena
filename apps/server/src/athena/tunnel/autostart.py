"""Starting the configured tunnel: from the API and, when enabled, when the server boots."""

import logging

from fastapi import FastAPI
from sqlmodel import select

from athena import system_settings
from athena.db import Database
from athena.db.models import App
from athena.jobs import Job
from athena.system_settings import SystemSettings
from athena.tunnel import get_provider
from athena.tunnel.base import TunnelConfig, TunnelProvider
from athena.tunnel.proxy import CaddyProxy

log = logging.getLogger(__name__)


class _NoopJob:
    """A job whose logs go nowhere: used when applying Caddy outside a real job."""

    async def log(self, msg: str) -> None:
        pass


def _path_routing_on(settings: SystemSettings) -> bool:
    """Whether path-based routing (Caddy reverse proxy) is configured."""
    return bool(settings.athena_path or settings.tunnel_paths or settings.caddyfile_custom)


def _build_routes(app: FastAPI, settings: SystemSettings) -> tuple[list[dict[str, str]], str]:
    """Build Caddy routes from settings: athena_path -> Athena, app tunnel_paths,
    and custom tunnel_paths. Returns (routes, athena_path)."""
    routes: list[dict[str, str]] = []
    athena_path = settings.athena_path or "/"
    if athena_path and athena_path != "/":
        routes.append({"path": athena_path, "target": "athena"})

    # Installed apps with a tunnel path expose at that path.
    data_dir = app.state.settings.data_dir
    db_path = data_dir / "athena.db"
    db = Database(db_path)
    for session in db.session():
        apps = session.exec(select(App).where(App.tunnel_path.is_not(None))).all()
        for a in apps:
            routes.append({"path": a.tunnel_path, "target": f"app:{a.name}"})

    # Custom path -> target mappings.
    for path, target in settings.tunnel_paths.items():
        routes.append({"path": path, "target": target})

    return routes, athena_path


async def _start_caddy(app: FastAPI, settings: SystemSettings, job: Job) -> None:
    """Install (if needed) and start Caddy, keeping it on
    ``app.state.caddy_proxy`` so later requests can reach the running proxy.

    When the admin is in custom mode (direct Caddyfile edit), the on-disk
    Caddyfile is used as-is instead of being regenerated from structured settings.
    """
    caddy = app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(app.state.settings.data_dir, app.state.settings.port)
        app.state.caddy_proxy = caddy
    if caddy.binary() is None:
        await job.log("Installing Caddy reverse proxy for path-based routing")
        await caddy.install(job)
    if settings.caddyfile_custom:
        await job.log(
            f"Starting Caddy reverse proxy on port {caddy.listen_port} (custom Caddyfile)"
        )
        proxy_url = await caddy.start_file(job)
    else:
        routes, athena_path = _build_routes(app, settings)
        await job.log(
            f"Starting Caddy reverse proxy on port {caddy.listen_port} ({len(routes)} route(s))"
        )
        proxy_url = await caddy.start(job, routes, athena_path)
    await job.log(f"Caddy proxy listening at {proxy_url}")


async def apply_caddy_routes(
    app: FastAPI, settings: SystemSettings, job: Job | None = None
) -> None:
    """Make the running Caddy match the desired path-routing state when settings are
    saved, without starting a proxy that isn't already running (starting is the tunnel
    start flow's job).

    Reloads Caddy with the new routes when it's running and path routing is on; stops
    it when path routing is off. `job` is used for progress logging (a no-op job when
    none is given). The running proxy is kept on ``app.state.caddy_proxy`` so later
    requests can reach it."""
    on = _path_routing_on(settings)
    logger = job or _NoopJob()
    caddy = app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(app.state.settings.data_dir, app.state.settings.port)
        app.state.caddy_proxy = caddy
    if on:
        if caddy.status():
            if settings.caddyfile_custom:
                await caddy.reload_file()
                await logger.log("Caddy proxy reloaded from custom Caddyfile")
            else:
                routes, athena_path = _build_routes(app, settings)
                await caddy.reload(routes, athena_path)
                await logger.log(f"Caddy proxy reloaded ({len(routes)} route(s))")
        # Not running: leave it to the tunnel start flow; don't auto-start here.
    elif caddy.status():
        await caddy.stop()
        app.state.caddy_proxy = None
        await logger.log("Caddy reverse proxy stopped")


def start_job(app: FastAPI, provider: TunnelProvider, settings: SystemSettings) -> Job:
    """Start `provider` as a job. Raises `athena.crypto.SecretError` if a secret won't decrypt.

    When path-based routing is on (athena_path, tunnel_paths, or any app has a
    tunnel_path), Caddy is installed and started first, listening on
    `proxy_port(http_port)`. The provider then funnels Caddy's port so all path
    prefixes share one public address.
    """
    provider_config = system_settings.provider_config(settings, app.state.secret_box)
    proxy_port = system_settings.proxy_port(app.state.settings.port)
    ports = dict(settings.tunnel_ports)
    if _path_routing_on(settings):
        ports = {h: proxy_port for h in ports} or {"": proxy_port}
    config = TunnelConfig(ports=ports, provider_config=provider_config, proxy_port=proxy_port)

    async def body(job: Job) -> None:
        if _path_routing_on(settings):
            await _start_caddy(app, settings, job)
        try:
            url = await provider.start(job, config)
            await job.log(f"Tunnel started: {url}")
            await job.log(f"RESULT: {url}")
        except Exception as e:
            await job.log(f"Tunnel start failed: {e}")
            caddy = app.state.caddy_proxy
            if caddy is not None and caddy.status():
                await caddy.stop()
                app.state.caddy_proxy = None
            raise

    return app.state.jobs.start(f"Start {provider.label} tunnel", body)


def auto_start(app: FastAPI) -> Job | None:
    """Start the tunnel at boot when it's enabled, has a provider and `tunnel_auto_start`
    is on. Never raises: a broken tunnel must not stop the server. Returns the job, if any."""
    try:
        settings = system_settings.load(app.state.settings_file)
        if not (settings.tunnel_enabled and settings.tunnel_auto_start):
            return None
        provider = get_provider(f"tunnel.{settings.tunnel_provider}")
        if provider is None:
            return None
        if provider.status().running:
            return None
        log.info("Starting the %s tunnel (auto-start is on)", provider.label)
        return start_job(app, provider, settings)
    except Exception:
        log.exception("Tunnel auto-start failed")
        return None
