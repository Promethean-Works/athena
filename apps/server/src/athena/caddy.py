"""Caddy reverse proxy settings: path-based routing that serves Athena itself.

Stored as the `caddy` section of `athena.json`. Unknown or invalid stored values fall
back to the defaults, so an older or newer server never fails on them.

Caddy is independent of the tunnel providers: it listens on a local port and strips
path prefixes before forwarding to Athena or an app's container port. The tunnel, when
enabled, exposes that local port on one public address.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlmodel import select

from athena.crypto import SecretBox
from athena.db import Database
from athena.db.models import App
from athena.tunnel.proxy import CaddyProxy

if TYPE_CHECKING:
    from athena.jobs import Job
    from athena.settings_file import SettingsFile


class CaddySettings(BaseModel):
    """Path-based routing served by the local Caddy reverse proxy."""

    enabled: bool = False
    """Run Caddy and serve Athena through it on its local port."""

    athena_path: str = ""
    """Base path Athena itself is served under, e.g. "/athena". Empty means Athena is at
    the root ("/"). When set, Caddy strips this prefix and forwards to Athena on its
    normal port. Only one path may target Athena."""

    listen_port: int | None = None
    """Local port Caddy listens on. None means the default (Athena's port + 1)."""

    paths: dict[str, str] = {}
    """Public path -> local target for Caddy. Targets are "athena", "app:<name>" (an
    installed app's container web port), or "http://<host>:<port>" (an arbitrary local
    service). Keys are path prefixes like "/apps/jellyfin" or "/home-assistant"."""

    caddyfile_custom: bool = False
    """When true, Athena does not regenerate the Caddyfile from the structured settings
    above; the admin edits `<data-dir>/caddy/Caddyfile` directly (escape hatch).
    Structured saves are ignored for routing until reset."""


def load(config: SettingsFile) -> CaddySettings:
    """A copy of the Caddy settings this run uses (athena.json, read at startup)."""
    return config.section("caddy")


def save(config: SettingsFile, settings: CaddySettings) -> None:
    """Store the Caddy settings, keeping the file's other sections as they are on disk."""
    config.save("caddy", settings)


def listen_port(http_port: int, settings: CaddySettings) -> int:
    """Local port Caddy listens on: the configured port, else Athena's port + 1."""
    return settings.listen_port if settings.listen_port is not None else http_port + 1


def path_routing_on(settings: CaddySettings) -> bool:
    """Whether Caddy path-based routing is configured and enabled."""
    return bool(
        settings.enabled and (settings.athena_path or settings.paths or settings.caddyfile_custom)
    )


def build_routes(app: Any, settings: CaddySettings) -> tuple[list[dict[str, str]], str]:
    """Build Caddy routes from Caddy settings: athena_path -> Athena, app tunnel_paths,
    and custom paths. Returns (routes, athena_path)."""
    routes: list[dict[str, str]] = []
    athena_path = settings.athena_path or "/"
    if athena_path and athena_path != "/":
        routes.append({"path": athena_path, "target": "athena"})

    data_dir = app.state.settings.data_dir
    db_path = data_dir / "athena.db"
    db = Database(db_path)
    for session in db.session():
        apps = session.exec(select(App).where(App.tunnel_path.is_not(None))).all()
        for a in apps:
            routes.append({"path": a.tunnel_path, "target": f"app:{a.name}"})

    for path, target in settings.paths.items():
        routes.append({"path": path, "target": target})

    return routes, athena_path


# Re-exported so callers that imported it from system_settings keep working.
def proxy_port(http_port: int) -> int:
    """Default local port Caddy listens on: Athena's port + 1.

    Kept for backwards compatibility; prefer `listen_port(http_port, settings)` which
    respects a configured port.
    """
    return http_port + 1


ENCRYPTED = "enc:"
"""Prefix of an encrypted secret in `tunnel_config`."""


_SECRET_SUFFIXES = ("token", "secret", "password", "key")


def is_secret(key: str) -> bool:
    """Whether a config key holds a secret (`api_token`, `auth_token`, ...)."""
    return key.lower().endswith(_SECRET_SUFFIXES)


def merge_tunnel_config(
    stored: dict[str, Any], incoming: dict[str, Any], box: SecretBox
) -> dict[str, Any]:
    """The config to store: plain keys from `incoming`, secrets encrypted.

    A secret that's missing or empty in `incoming` keeps its stored value (the UI never
    gets it back to send), `null` clears it. Stored plain-text secrets get encrypted.
    """
    merged = {k: v for k, v in incoming.items() if not is_secret(k)}
    for key in {k for k in (*stored, *incoming) if is_secret(k)}:
        if key in incoming and incoming[key] is None:
            continue
        new = incoming.get(key)
        if isinstance(new, str) and new:
            merged[key] = ENCRYPTED + box.encrypt(new)
            continue
        old = stored.get(key)
        if isinstance(old, str) and old:
            merged[key] = old if old.startswith(ENCRYPTED) else ENCRYPTED + box.encrypt(old)
    return merged


def provider_config(settings: Any, box: SecretBox) -> dict[str, Any]:
    """The tunnel config with secrets decrypted, for the tunnel provider only.

    Raises `athena.crypto.SecretError` if a secret can't be decrypted.
    """
    config = dict(settings.tunnel_config)
    for key, value in config.items():
        if is_secret(key) and isinstance(value, str) and value.startswith(ENCRYPTED):
            config[key] = box.decrypt(value.removeprefix(ENCRYPTED))
    return config


class _NoopJob:
    """A job whose logs go nowhere: used when applying Caddy outside a real job."""

    async def log(self, msg: str) -> None:
        pass


async def apply_caddy_routes(app: Any, settings: CaddySettings, job: Job | None = None) -> None:
    """Make the running Caddy match the desired path-routing state when settings are
    saved, without starting a proxy that isn't already running (starting is the boot
    flow's job).

    Reloads Caddy with the new routes when it's running and path routing is on; stops
    it when path routing is off. `job` is used for progress logging (a no-op job when
    none is given). The running proxy is kept on ``app.state.caddy_proxy`` so later
    requests can reach it."""
    on = path_routing_on(settings)
    logger = job or _NoopJob()
    caddy = app.state.caddy_proxy
    if caddy is None:
        caddy = CaddyProxy(
            app.state.settings.data_dir, listen_port(app.state.settings.port, settings)
        )
        app.state.caddy_proxy = caddy
    if on:
        if caddy.status():
            if settings.caddyfile_custom:
                await caddy.reload_file()
                await logger.log("Caddy proxy reloaded from custom Caddyfile")
            else:
                routes, athena_path = build_routes(app, settings)
                await caddy.reload(routes, athena_path)
                await logger.log(f"Caddy proxy reloaded ({len(routes)} route(s))")
        # Not running: leave it to the boot flow; don't auto-start here.
    elif caddy.status():
        await caddy.stop()
        app.state.caddy_proxy = None
        await logger.log("Caddy reverse proxy stopped")
