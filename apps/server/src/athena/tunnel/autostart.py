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


def _path_routing_on(settings: SystemSettings) -> bool:
    """Whether path-based routing (Caddy reverse proxy) is configured."""
    return bool(settings.athena_path or settings.tunnel_paths)


def _build_routes(
    app: FastAPI, settings: SystemSettings
) -> tuple[list[dict[str, str]], str]:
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
    with db.session() as session:
        apps = session.exec(select(App).where(App.tunnel_path.is_not(None))).all()
        for a in apps:
            routes.append({"path": a.tunnel_path, "target": f"app:{a.name}"})

    # Custom path -> target mappings.
    for path, target in settings.tunnel_paths.items():
        routes.append({"path": path, "target": target})

    return routes, athena_path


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
        caddy = CaddyProxy(app.state.settings.data_dir, app.state.settings.port)
        if _path_routing_on(settings):
            # Install Caddy if needed, then start it with the path routes.
            if caddy.binary() is None:
                await job.log("Installing Caddy reverse proxy for path-based routing")
                await caddy.install(job)
            routes, athena_path = _build_routes(app, settings)
            await job.log(
                f"Starting Caddy reverse proxy on port {caddy.listen_port} "
                f"({len(routes)} route(s))"
            )
            proxy_url = await caddy.start(job, routes, athena_path)
            await job.log(f"Caddy proxy listening at {proxy_url}")
        try:
            url = await provider.start(job, config)
            await job.log(f"Tunnel started: {url}")
            await job.log(f"RESULT: {url}")
        except Exception as e:
            await job.log(f"Tunnel start failed: {e}")
            if _path_routing_on(settings):
                await caddy.stop()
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
