"""The `caddy` section of `athena.json` (Settings → Caddy)."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

if TYPE_CHECKING:
    from athena.settings_file import SettingsFile


class CaddySettings(BaseModel):
    """One address for Athena (`/`) and its apps (`/apps/<name>/`), served by Caddy."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    """Run Caddy."""

    listen_port: int | None = Field(default=None, ge=1, le=65535)
    """Port Caddy listens on. null means Athena's own port: Caddy takes it over and serves
    Athena there."""

    tunnel: bool = False
    """Point remote access at Caddy, which puts every served app on the public address.
    Athena's sign-in doesn't protect them. Off: the tunnel reaches Athena only."""

    paths: dict[str, str] = {}
    """Deprecated: path -> local URL. Entries become custom apps (served under `/apps/`)
    the next time Athena starts, and this goes back to empty."""

    caddyfile_custom: bool = False
    """The admin edits `<data-dir>/caddy/Caddyfile`; Athena runs it as it is and doesn't
    write routes to it."""

    @model_validator(mode="before")
    @classmethod
    def _drop_athena_path(cls, data: Any) -> Any:
        """Up to 0.1.0-rc.17 Athena could be given a path of its own. It never worked (the
        UI's links and API calls start at `/`), so files that still have it lose it."""
        if isinstance(data, dict) and "athena_path" in data:
            return {k: v for k, v in data.items() if k != "athena_path"}
        return data


def load(config: SettingsFile) -> CaddySettings:
    """A copy of the Caddy settings this run uses."""
    return config.section("caddy")


def save(config: SettingsFile, settings: CaddySettings) -> None:
    """Store the Caddy settings, keeping the file's other sections as they are on disk."""
    config.save("caddy", settings)


def listen_port(http_port: int, settings: CaddySettings, take_over: bool) -> int:
    """The port Caddy listens on: the configured one, else Athena's own. `take_over` is
    False where Athena can't give its port away (`--reload`): then it's the next one."""
    if settings.listen_port is not None:
        return settings.listen_port
    if take_over:
        return http_port
    return http_port + 1 if http_port < 65535 else http_port - 1
