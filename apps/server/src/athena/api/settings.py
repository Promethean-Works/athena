"""Settings: per-user appearance and dashboard, and host-wide system settings (admins only)."""

import asyncio
import json
import logging
from typing import Annotated, Literal

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field, ValidationError, field_validator

from athena import audit, system_settings
from athena.api.terminal import close_all as close_terminals
from athena.assistant import settings as ai_settings
from athena.assistant.settings import AiSettings
from athena.auth.deps import Authed, DbSession, SettingsStore, require_admin
from athena.db.models import AiProvider
from athena.system_settings import SystemSettings
from athena.tunnel.autostart import apply_caddy_routes

log = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])

# Option ids come from the shadcn preset lists (generated into packages/ui themes.json).
# The server only checks their shape; the UI falls back to the default for an id it
# doesn't know, so a newer or older UI never breaks on stored settings.
OptionId = Annotated[str, Field(pattern=r"^[a-z0-9-]{1,32}$")]


class Appearance(BaseModel):
    mode: Literal["light", "dark", "system"] = "system"
    base_color: OptionId = "neutral"
    theme: OptionId = "neutral"
    """A colored theme, or the base color's own name for its matching accent."""
    chart_color: OptionId = "neutral"
    """"neutral" means the charts follow the theme."""
    font: OptionId = "inter"
    font_heading: OptionId = "inherit"
    """"inherit" means headings use the body font."""
    radius: OptionId = "default"
    language: Annotated[str, Field(pattern=r"^(auto|[a-z]{2,3}(-[A-Z]{2})?)$")] = "auto"
    """"auto" follows the browser. Otherwise a locale code the UI ships (e.g. "pt-BR"); the
    UI falls back to automatic for a code it doesn't know, like the other fields."""


@router.get("/appearance", operation_id="getAppearance")
def get_appearance(user: Authed) -> Appearance:
    stored = user.user.appearance
    if not stored:
        return Appearance()
    try:
        return Appearance.model_validate_json(stored)
    except ValidationError:
        log.warning("ignoring invalid appearance settings for %s", user.user.username)
        return Appearance()


@router.put("/appearance", operation_id="setAppearance")
def set_appearance(body: Appearance, user: Authed, db: DbSession) -> Appearance:
    user.user.appearance = json.dumps(body.model_dump(), separators=(",", ":"))
    db.add(user.user)
    db.commit()
    return body


# Card ids belong to the UI (apps/web/components/dashboard/cards.tsx). The server only
# checks their shape, so adding a card needs no server change; the UI skips ids it
# doesn't know.
CardId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
MAX_DASHBOARD_CARDS = 40


class DashboardCard(BaseModel):
    id: CardId
    size: Literal["half", "full"] = "half"


class DashboardLayout(BaseModel):
    cards: list[DashboardCard] | None = Field(default=None, max_length=MAX_DASHBOARD_CARDS)
    """The cards in order. None means the user never saved one: show the default."""

    @field_validator("cards")
    @classmethod
    def _unique(cls, cards: list[DashboardCard] | None) -> list[DashboardCard] | None:
        if cards is not None and len({c.id for c in cards}) != len(cards):
            raise ValueError("each card can appear only once")
        return cards


@router.get("/dashboard", operation_id="getDashboardLayout")
def get_dashboard(user: Authed) -> DashboardLayout:
    stored = user.user.dashboard
    if not stored:
        return DashboardLayout()
    try:
        return DashboardLayout.model_validate_json(stored)
    except ValidationError:
        log.warning("ignoring invalid dashboard layout for %s", user.user.username)
        return DashboardLayout()


@router.put("/dashboard", operation_id="setDashboardLayout")
def set_dashboard(body: DashboardLayout, user: Authed, db: DbSession) -> DashboardLayout:
    """Each user has their own layout. Saving `{"cards": null}` goes back to the default."""
    user.user.dashboard = None if body.cards is None else body.model_dump_json(exclude_none=True)
    db.add(user.user)
    db.commit()
    return body


@router.get("/system", operation_id="getSystemSettings")
def get_system(settings_file: SettingsStore) -> SystemSettings:
    """Tunnel secrets are never returned; `tunnel_secrets_set` lists the stored ones."""
    return system_settings.public(system_settings.load(settings_file))


@router.put("/system", operation_id="setSystemSettings", dependencies=[require_admin])
async def set_system(
    body: SystemSettings,
    request: Request,
    user: Authed,
    db: DbSession,
    settings_file: SettingsStore,
) -> SystemSettings:
    """Turning the terminal off also closes the terminals that are open.

    Tunnel secrets left empty or out of `tunnel_config` keep their stored value.

    Saving path-based routing (`athena_path`, `tunnel_paths`, ports) also reloads or
    stops the Caddy reverse proxy on the spot, so the change takes effect instead of
    being silently ignored. Starting Caddy is the tunnel start flow's job."""
    before = system_settings.load(settings_file)
    body.tunnel_config = system_settings.merge_tunnel_config(
        before.tunnel_config, body.tunnel_config, request.app.state.secret_box
    )
    await asyncio.to_thread(system_settings.save, settings_file, body)
    if before.update_check != body.update_check:
        audit.record(
            db, user.user.username, "settings.update_check", "on" if body.update_check else "off"
        )
        if body.update_check:
            request.app.state.update_event.set()
    if before.terminal_enabled != body.terminal_enabled:
        state = "on" if body.terminal_enabled else "off"
        audit.record(db, user.user.username, "settings.terminal", state)
        if not body.terminal_enabled:
            close_terminals(request.app)
    # Applying path-based routing is part of saving: reload/start/stop Caddy so the new
    # paths take effect on the spot instead of being silently ignored.
    path_changed = (
        before.athena_path != body.athena_path
        or before.tunnel_paths != body.tunnel_paths
        or before.tunnel_ports != body.tunnel_ports
        or before.tunnel_proxy_port != body.tunnel_proxy_port
    )
    if path_changed:
        await apply_caddy_routes(request.app, body)
    return system_settings.public(body)


class SettingsFileOut(BaseModel):
    path: str
    """Where athena.json is on this server."""
    backup_path: str
    """The version before the last save (`athena.json.bak`)."""


@router.get("/file", operation_id="getSettingsFile", dependencies=[require_admin])
def get_settings_file(settings_file: SettingsStore) -> SettingsFileOut:
    """Where the host-wide settings are saved, so an admin can fix them in an editor if
    a change keeps Athena from starting (docs/specs/settings-file.md). Admins only."""
    return SettingsFileOut(path=str(settings_file.path), backup_path=str(settings_file.backup_path))


@router.get("/ai", operation_id="getAiSettings")
def get_ai(settings_file: SettingsStore) -> AiSettings:
    return ai_settings.load(settings_file)


@router.put("/ai", operation_id="setAiSettings", dependencies=[require_admin])
def set_ai(
    body: AiSettings, user: Authed, db: DbSession, settings_file: SettingsStore
) -> AiSettings:
    for ref in (body.default_model, body.title_model, body.advisor_model):
        if ref is not None and db.get(AiProvider, ref.provider_id) is None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "No such provider")
    before = ai_settings.load(settings_file)
    ai_settings.save(settings_file, body)
    if before.shell_enabled != body.shell_enabled:
        state = "on" if body.shell_enabled else "off"
        audit.record(db, user.user.username, "settings.assistant_shell", state)
    if before.memory_enabled != body.memory_enabled:
        state = "on" if body.memory_enabled else "off"
        audit.record(db, user.user.username, "settings.assistant_memory", state)
    if before.refine_answers != body.refine_answers:
        state = "on" if body.refine_answers else "off"
        audit.record(db, user.user.username, "settings.assistant_refine", state)
    if before.advisor_model != body.advisor_model:
        ref = body.advisor_model
        target = f"{ref.provider_id}/{ref.model}" if ref else "off"
        audit.record(db, user.user.username, "settings.assistant_advisor", target)
    if before.mcp_servers != body.mcp_servers:
        audit.record(
            db,
            user.user.username,
            "settings.assistant_mcp",
            ", ".join(s.id for s in body.mcp_servers) or "none",
        )
    if before.web_research_enabled != body.web_research_enabled:
        state = "on" if body.web_research_enabled else "off"
        audit.record(db, user.user.username, "settings.assistant_web_research", state)
    if before.review_model != body.review_model:
        if body.review_model is None:
            target = "off"
        else:
            target = f"{body.review_model.provider_id}/{body.review_model.model}"
        audit.record(db, user.user.username, "settings.assistant_review_model", target)
    if before.review_tool_calls != body.review_tool_calls:
        state = "on" if body.review_tool_calls else "off"
        audit.record(db, user.user.username, "settings.assistant_review_tool_calls", state)
    if before.docker_sandbox_enabled != body.docker_sandbox_enabled:
        state = "on" if body.docker_sandbox_enabled else "off"
        audit.record(db, user.user.username, "settings.assistant_docker_sandbox", state)
    if before.browser_use_enabled != body.browser_use_enabled:
        state = "on" if body.browser_use_enabled else "off"
        audit.record(db, user.user.username, "settings.assistant_browser", state)
    return body
