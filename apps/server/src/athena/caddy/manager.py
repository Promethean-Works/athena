"""Keeps the running Caddy in step with the settings and the installed apps.

`apply()` is the only thing that starts, reloads or stops it, so every change ends the
same way: compare what should run with what does. It runs after a settings change, after
every app job (a deploy can move a port), and once a minute for what nobody reports: a
container engine that came up late, a Caddy that crashed.
"""

import asyncio
import contextlib
import logging
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from sqlmodel import Session, select

from athena.apps.store import AppStore
from athena.caddy import settings as caddy_settings
from athena.caddy.process import CaddyError, CaddyProcess
from athena.caddy.routes import (
    VIA_HEADER,
    Route,
    caddyfile,
    check_target,
    free_path,
    normalize_path,
    published_ports,
    web_ports,
)
from athena.catalog.model import CatalogApp
from athena.containers import service as containers
from athena.containers.runtime import RuntimeUnavailableError, runtime_from
from athena.db import Database
from athena.db.models import App
from athena.front import INSIDE_HOST, Front
from athena.https.manager import HttpsError
from athena.settings_file import SettingsFile

log = logging.getLogger(__name__)

CHECK_SECONDS = 60
LIVENESS_SECONDS = 2
_EVERY_INTERFACE = ("", "0.0.0.0", "::")


@dataclass(frozen=True)
class AppRoute:
    """An installed app, whether or not it has a path."""

    app: App
    entry: CatalogApp | None
    upstream: str | None
    ports: list[int] = field(default_factory=list)
    """Ports to choose from (empty for a custom app)."""
    web: bool = False
    """The upstream is known to be a web page, not just some published port."""


def via_caddy(request: Request) -> bool:
    """Whether this request came through Athena's Caddy."""
    return VIA_HEADER in request.headers


def catalog_entry(app: FastAPI, row: App) -> CatalogApp | None:
    catalog, _, app_id = (row.catalog_id or "").partition("/")
    return app.state.catalogs.get(catalog, app_id) if app_id else None


def catalog_port(store: AppStore, row: App, entry: CatalogApp | None) -> int | None:
    """The web port a store app declares: a number, or a key of its .env."""
    if entry is None or entry.meta.web_port is None:
        return None
    port = entry.meta.web_port
    if isinstance(port, str):
        port = store.read_env(row.name).get(port, "")
    return int(port) if str(port).isdigit() else None


class CaddyManager:
    def __init__(self, app: FastAPI) -> None:
        self._app = app
        config = app.state.settings
        self.http_port: int = config.port
        """Athena's port: Caddy takes it over unless the admin chose another one."""
        self.front = Front(app, config.host, config.port)
        self.host: str | None = None if config.host in _EVERY_INTERFACE else config.host
        self.process = CaddyProcess(config.data_dir)
        self.error: str | None = None
        self._store = AppStore(config.data_dir)
        self.lock = asyncio.Lock()
        """Held while Caddy or its file changes."""
        self._running_custom = False
        self._wake = asyncio.Event()
        self._restart = False
        self._running_text: str | None = None
        self._running_port: int | None = None
        # The last ports seen per app: a container engine that's briefly away doesn't
        # take the routes down with it.
        self._ports: dict[str, list[int]] = {}
        self._web_ports: dict[str, set[int]] = {}

    # ------------------------------------------------------------ state

    @property
    def settings(self) -> caddy_settings.CaddySettings:
        return caddy_settings.load(self._app.state.settings_file)

    @property
    def port(self) -> int:
        return self.port_for(self.settings)

    def port_for(self, settings: caddy_settings.CaddySettings) -> int:
        return caddy_settings.listen_port(self.http_port, settings, self.front.available)

    @property
    def takes_over(self) -> bool:
        """Whether Caddy is to listen on Athena's own port."""
        return self.port == self.http_port

    @property
    def athena_address(self) -> str:
        """Where Caddy reaches Athena."""
        if self.front.available and self.takes_over:
            return f"{INSIDE_HOST}:{self.front.inside_port}"
        host = f"[{self.host}]" if self.host and ":" in self.host else self.host
        return f"{host or INSIDE_HOST}:{self.http_port}"

    @property
    def serving(self) -> bool:
        """Whether apps can be opened at their path (a custom Caddyfile may not do that)."""
        return self.process.running and not self.settings.caddyfile_custom

    async def app_routes(self) -> list[AppRoute]:
        await self._refresh_ports()
        with Session(self._app.state.db.engine) as session:
            rows = session.exec(select(App).order_by(App.name)).all()
        return [self._route(row) for row in rows]

    def _route(self, row: App) -> AppRoute:
        entry = catalog_entry(self._app, row)
        if row.target is not None:
            try:
                return AppRoute(row, entry, check_target(row.target), web=True)
            except ValueError:
                return AppRoute(row, entry, None)
        ports = list(self._ports.get(row.name, []))
        declared = catalog_port(self._store, row, entry)
        if declared is not None:
            ports = [declared, *(p for p in ports if p != declared)]
        port = row.caddy_port if row.caddy_port in ports else next(iter(ports), None)
        web = port is not None and (
            port in (declared, row.caddy_port) or port in self._web_ports.get(row.name, set())
        )
        upstream = f"http://127.0.0.1:{port}" if port else None
        return AppRoute(row, entry, upstream, ports, web)

    async def _refresh_ports(self) -> None:
        try:
            runtime = runtime_from((await self._app.state.capabilities.get()).get("containers"))
            found = await asyncio.to_thread(containers.list_containers, runtime)
        except (RuntimeUnavailableError, containers.ContainerError):
            return
        published: dict[str, list[str]] = {}
        for container in found:
            if container.project:
                published.setdefault(container.project, []).extend(container.ports)
        self._ports = {name: published_ports(ports) for name, ports in published.items()}
        self._web_ports = {name: web_ports(ports) for name, ports in published.items()}

    async def generated(self) -> str:
        """The Caddyfile Athena would run for the apps as they are now."""
        routes = [
            Route(r.app.name, r.app.caddy_path, r.upstream, r.app.caddy_keep_prefix)
            for r in await self.app_routes()
            if r.app.caddy_path
        ]
        return caddyfile(
            routes,
            port=self.port,
            athena=self.athena_address,
            bind=self.host,
            admin=self.process.admin,
        )

    # ------------------------------------------------------------ lifecycle

    def poke(self, *, restart: bool = False) -> None:
        """Apply soon, without waiting for it."""
        self._restart = self._restart or restart
        self._wake.set()

    async def run(self) -> None:
        """Background loop, from the app's lifespan."""
        while True:
            self._wake.clear()
            restart, self._restart = self._restart, False
            await self.apply(restart=restart)
            await self._sleep()

    async def _sleep(self) -> None:
        """Until the next check, or sooner when poked, or when a Caddy that has Athena's
        port dies: nothing answers there until it's started again or the port taken back."""
        for _ in range(CHECK_SECONDS // LIVENESS_SECONDS):
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), LIVENESS_SECONDS)
                return
            if self.front.released and not self.process.running:
                return

    async def apply(self, *, restart: bool = False) -> None:
        """Start, reload or stop Caddy as needed. Never raises: `error` says what's wrong.

        Don't await this from a request that came through Caddy: a reload lets open
        requests finish first, so it would wait for itself. Use `poke()` there."""
        async with self.lock:
            try:
                await self._apply(restart)
                self.error = None
            except CaddyError as exc:
                if str(exc) != self.error:
                    log.warning("Caddy: %s", exc)
                self.error = str(exc)
            except Exception as exc:
                log.exception("Couldn't apply the Caddy settings")
                self.error = str(exc) or type(exc).__name__

    async def _apply(self, restart: bool) -> None:
        settings = self.settings
        if not settings.enabled:
            await self.process.stop()
            await self._reclaim()
            return
        if not self.process.installed:
            raise CaddyError("Caddy isn't installed")
        custom = settings.caddyfile_custom
        text = self.process.read() if custom else await self.generated()
        if not text.strip():
            raise CaddyError(f"{self.process.file} is empty")
        port = self.port
        # A custom file gets Athena's port only if it forwards to where Athena then is.
        take = (
            self.front.available
            and port == self.http_port
            and (not custom or f":{self.front.inside_port}" in text)
        )
        if custom and self.front.available and port == self.http_port and not take:
            port = caddy_settings.listen_port(self.http_port, settings, False)
        running = self.process.running and self._running_port == port
        if running and text == self._running_text and not restart:
            return
        if not custom:
            self.process.write(text)
        # A custom file can move or drop the admin socket, so it always restarts, and so
        # does going back from one.
        custom_involved = custom or self._running_custom
        if not (running and not custom_involved and not restart and await self.process.reload()):
            await self._start(port, take=take, any_port=custom and not take)
        self._running_text, self._running_port = text, port
        self._running_custom = custom

    async def _start(self, port: int, *, take: bool, any_port: bool) -> None:
        try:
            if take:
                await self.front.release()
            elif self.front.released:
                await self.process.stop()  # it holds the port
                await self.front.reclaim()
            await self.process.start(self.host or "127.0.0.1", port, any_port=any_port)
        except (CaddyError, HttpsError) as exc:
            # Athena stays reachable where it was.
            self._running_text = self._running_port = None
            await self._reclaim()
            raise CaddyError(str(exc)) from exc

    async def _reclaim(self) -> None:
        try:
            await self.front.reclaim()
        except HttpsError as exc:
            raise CaddyError(str(exc)) from exc

    async def stop(self) -> None:
        async with self.lock:
            await self.process.stop()


def adopt_legacy_paths(db: Database, settings_file: SettingsFile) -> None:
    """Up to 0.1.0-rc.17 other services were a `paths` map in athena.json. Make each one a
    custom app, which has a page, a path under /apps/ and an Open button."""
    settings = caddy_settings.load(settings_file)
    if not settings.paths:
        return
    with Session(db.engine) as session:
        rows = {row.name: row for row in session.exec(select(App)).all()}
        for old, target in settings.paths.items():
            taken = {row.caddy_path for row in rows.values() if row.caddy_path}
            if target.startswith("app:"):
                row = rows.get(target.removeprefix("app:"))
                if row is not None and row.caddy_path is None:
                    row.caddy_path = free_path(row.name, taken)
                    session.add(row)
                continue
            if target == "athena" or any(row.target == target for row in rows.values()):
                continue
            try:
                # `/tools/wiki` was allowed; it becomes `/apps/tools-wiki`.
                path = normalize_path(old.strip("/").removeprefix("apps/").replace("/", "-"))
                target = check_target(target)
            except ValueError as exc:
                log.warning("Dropped the Caddy path %s -> %s: %s", old, target, exc)
                continue
            name = path = free_path(path.removeprefix("/apps/"), taken)
            name = name.removeprefix("/apps/")
            while name in rows:
                name += "-path"
            row = App(name=name, source="custom", kind="command", caddy_path=path, target=target)
            rows[name] = row
            session.add(row)
        session.commit()
    settings.paths = {}
    caddy_settings.save(settings_file, settings)
