"""Starting the configured tunnel: from the API and, when enabled, when the server boots.

The tunnel exposes one local port on a public address. Caddy (path-based routing) has
its own settings and lifecycle (`athena.caddy`); the tunnel only points at it.
"""

import logging

from fastapi import FastAPI

from athena import system_settings
from athena.jobs import Job
from athena.system_settings import SystemSettings
from athena.tunnel import get_provider
from athena.tunnel.base import TunnelConfig, TunnelProvider

log = logging.getLogger(__name__)


def local_ports(app: FastAPI, settings: SystemSettings) -> dict[str, int]:
    """What the tunnel exposes: the configured ports, else Caddy when the admin chose to
    publish the apps too (`caddy.tunnel`), else Athena itself.

    Athena's port may be Caddy's, which serves the apps, so Athena alone is its loopback
    listener: also for a configured port that names Athena's."""
    caddy = app.state.caddy
    settings_now = caddy.settings
    publish = settings_now.enabled and settings_now.tunnel and caddy.process.installed
    http_port = app.state.settings.port
    athena = http_port if publish else caddy.front.inside_port or http_port
    if settings.tunnel_ports:
        return {
            name: athena if port == http_port else port
            for name, port in settings.tunnel_ports.items()
        }
    return {"": caddy.port if publish else athena}


def start_job(app: FastAPI, provider: TunnelProvider, settings: SystemSettings) -> Job:
    """Start `provider` as a job. Raises `athena.crypto.SecretError` if a secret won't
    decrypt."""
    provider_config = system_settings.provider_config(settings, app.state.secret_box)
    config = TunnelConfig(ports=local_ports(app, settings), provider_config=provider_config)

    async def body(job: Job) -> None:
        url = await provider.start(job, config)
        await job.log(f"Tunnel started: {url}")
        await job.log(f"RESULT: {url}")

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
