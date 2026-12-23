"""Host-wide settings that only admins change (docs/design/security.md).

Stored as the `system` section of `athena.json` (settings_file.py). Unknown or invalid
stored values fall back to the defaults, so an older or newer server never fails on them.

Secret values in `tunnel_config` (API and auth tokens) are encrypted with `SecretBox`
before they're stored, and never leave the server: `public()` drops them and lists the
ones that are set in `tunnel_secrets_set`. Values stored in plain text by an older
server still work and are encrypted on the next save.
"""

import logging
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel

from athena.crypto import SecretBox

if TYPE_CHECKING:
    from athena.settings_file import SettingsFile

log = logging.getLogger(__name__)


class SystemSettings(BaseModel):
    terminal_enabled: bool = True
    """The web terminal (host shell and container shells). Admins can turn it off."""

    update_check: bool = True
    """Look for a newer Athena release once a day (a plain request to GitHub, nothing
    about this host is sent). The UI shows a notice when one is out."""

    tunnel_enabled: bool = False
    """Master toggle for tunnel feature."""

    tunnel_provider: str | None = None
    """Active tunnel provider: 'cloudflare' | 'tailscale' | 'ngrok'."""

    tunnel_config: dict = {}
    """Provider-specific configuration. Secret keys (see `is_secret`) are stored encrypted
    and never returned; on save, an empty or missing secret keeps the stored value and
    `null` clears it."""

    tunnel_auto_start: bool = True
    """Auto-start tunnel on boot when enabled."""

    tunnel_ports: dict[str, int] = {}
    """Public hostname -> local port to expose via the tunnel. An empty hostname
    means the provider's default/ephemeral address. Defaults to exposing Athena's
    own port (80) when empty and the tunnel is enabled."""

    athena_path: str = ""
    """Base path Athena itself is served under through the tunnel, e.g. "/athena".
    Empty means Athena is at the root ("/"). When set, the reverse proxy (Caddy)
    strips this prefix and forwards to Athena on its normal port. Only one path
    may target Athena."""

    tunnel_proxy_port: int | None = None
    """Local port the reverse proxy (Caddy) listens on when path routing is on.
    None means the default (Athena's port + 1)."""

    tunnel_paths: dict[str, str] = {}
    """Public path -> local target for the reverse proxy (Caddy). Targets are
    "athena", "app:<name>" (an installed app's container web port), or
    "http://<host>:<port>" (an arbitrary local service). Keys are path prefixes
    like "/apps/jellyfin" or "/home-assistant"."""
    caddyfile_custom: bool = False
    """When true, Athena does not regenerate the Caddyfile from the structured
    settings above; the admin edits `<data-dir>/caddy/Caddyfile` directly
    (escape hatch). Structured saves are ignored for routing until reset."""

    tunnel_secrets_set: list[str] = []
    """Which secret keys of `tunnel_config` have a stored value. Read only: ignored on save."""


def load(config: "SettingsFile") -> SystemSettings:
    """A copy of the system settings this run uses (athena.json, read at startup)."""
    return config.section("system")


def save(config: "SettingsFile", settings: SystemSettings) -> None:
    config.save("system", settings)


def proxy_port(http_port: int) -> int:
    """Local port the reverse proxy (Caddy) listens on when path routing is on.

    One above Athena's HTTP port so it never collides with Athena or the HTTPS
    listener (8443 = 8420 + 23, not adjacent).
    """
    return http_port + 1


ENCRYPTED = "enc:"
"""Prefix of an encrypted secret in `tunnel_config`. Values without it are plain text
written by an older server."""

_SECRET_SUFFIXES = ("token", "secret", "password", "key")


def is_secret(key: str) -> bool:
    """Whether a `tunnel_config` key holds a secret (`api_token`, `auth_token`, ...)."""
    return key.lower().endswith(_SECRET_SUFFIXES)


def public(settings: SystemSettings) -> SystemSettings:
    """The settings as the API returns them: secrets dropped, the stored ones listed."""
    config = settings.tunnel_config
    return settings.model_copy(
        update={
            "tunnel_config": {k: v for k, v in config.items() if not is_secret(k)},
            "tunnel_secrets_set": sorted(k for k, v in config.items() if is_secret(k) and v),
        }
    )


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


def provider_config(settings: SystemSettings, box: SecretBox) -> dict[str, Any]:
    """The tunnel config with secrets decrypted, for the tunnel provider only.

    Raises `athena.crypto.SecretError` if a secret can't be decrypted.
    """
    config = dict(settings.tunnel_config)
    for key, value in config.items():
        if is_secret(key) and isinstance(value, str) and value.startswith(ENCRYPTED):
            config[key] = box.decrypt(value.removeprefix(ENCRYPTED))
    return config
