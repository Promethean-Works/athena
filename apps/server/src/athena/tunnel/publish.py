"""A Cloudflare subdomain per app (docs/design/tunnels.md).

Athena changes only what it made, which the `public_hostnames` table records: the DNS
record, the Access application and the tunnel's rule for that hostname. An app is made
private first (Access), then routed, then named in DNS; it's taken down the other way
round, so a failure half way never leaves it open.
"""

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Any

from fastapi import FastAPI
from sqlmodel import Session, select

from athena import system_settings
from athena.db.models import PublicHostname
from athena.tunnel import cloudflare_api
from athena.tunnel.cloudflare_api import CloudflareError

log = logging.getLogger(__name__)

LABEL = re.compile(r"[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?")
DOMAIN = re.compile(r"([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}")
CATCH_ALL = {"service": "http_status:404"}
TOKEN_KEY = "management_token"
"""In `tunnel_config`: the API token. The suffix makes it a stored-encrypted secret."""


class PublishError(Exception):
    """It can't be done as asked. The message is for the admin."""


@dataclass(frozen=True)
class Settings:
    domain: str
    emails: list[str]
    token: str
    tunnel_name: str
    athena_host: str
    missing: list[str]
    """What still has to be set up: "tunnel", "domain", "token"."""


def settings_of(app: FastAPI) -> Settings:
    system = system_settings.load(app.state.settings_file)
    config = system_settings.provider_config(system, app.state.secret_box)
    named = (
        system.tunnel_provider == "cloudflare"
        and not config.get("quick_tunnel", True)
        and bool(config.get("tunnel_name"))
    )
    domain = str(config.get("publish_domain") or "")
    token = str(config.get(TOKEN_KEY) or "")
    needed = (("tunnel", named), ("domain", bool(domain)), ("token", bool(token)))
    return Settings(
        domain=domain,
        emails=[e for e in str(config.get("access_emails") or "").split(",") if e],
        token=token,
        tunnel_name=str(config.get("tunnel_name") or ""),
        athena_host=str(config.get("domain") or "").lower(),
        missing=[name for name, there in needed if not there],
    )


@dataclass(frozen=True)
class Account:
    """Where the API calls go."""

    token: str
    zone: str
    account: str
    tunnel: str

    def call(self, method: str, path: str, body: dict | None = None, **query: str) -> Any:
        return cloudflare_api.call(self.token, method, path, body, **query)

    @property
    def target(self) -> str:
        return f"{self.tunnel}.cfargotunnel.com"

    def records(self, hostname: str) -> list[dict]:
        return self.call("GET", f"/zones/{self.zone}/dns_records", name=hostname) or []

    def rules(self) -> tuple[dict, list[dict]]:
        """The tunnel's configuration and its ingress rules."""
        path = f"/accounts/{self.account}/cfd_tunnel/{self.tunnel}/configurations"
        result = self.call("GET", path) or {}
        if result.get("source") == "local":
            raise PublishError(
                "This tunnel is configured by a file on this computer. Use one made in the "
                "Cloudflare dashboard"
            )
        config = result.get("config") or {}
        return config, list(config.get("ingress") or [])

    def set_rule(self, hostname: str, service: str | None) -> None:
        """Route `hostname` to `service`, or drop its rule. Other rules are kept."""
        config, rules = self.rules()
        old = [r for r in rules if r.get("hostname") == hostname]
        if (service is None and not old) or (len(old) == 1 and old[0].get("service") == service):
            return
        rest = [r for r in rules if r.get("hostname") != hostname]
        last = rest.pop() if rest and not rest[-1].get("hostname") else CATCH_ALL
        if service is not None:
            rest.append({"hostname": hostname, "service": service})
        path = f"/accounts/{self.account}/cfd_tunnel/{self.tunnel}/configurations"
        self.call("PUT", path, {"config": {**config, "ingress": [*rest, last]}})


def connect(settings: Settings) -> Account:
    if settings.missing:
        raise PublishError(f"Set up first: {', '.join(settings.missing)}")
    zones = cloudflare_api.call(settings.token, "GET", "/zones", name=settings.domain)
    if not zones:
        raise PublishError(f"The API token can't see the domain {settings.domain}")
    zone, account = zones[0]["id"], zones[0]["account"]["id"]
    tunnels = cloudflare_api.call(
        settings.token,
        "GET",
        f"/accounts/{account}/cfd_tunnel",
        name=settings.tunnel_name,
        is_deleted="false",
    )
    if not tunnels:
        raise PublishError(f"There is no tunnel named {settings.tunnel_name}")
    return Account(settings.token, zone, account, tunnels[0]["id"])


def _access_body(hostname: str, emails: list[str]) -> dict:
    return {
        "name": f"Athena: {hostname}",
        "type": "self_hosted",
        "domain": hostname,
        "policies": [
            {
                "name": "Athena: allowed emails",
                "decision": "allow",
                "include": [{"email": {"email": email}} for email in emails],
            }
        ],
    }


class Publisher:
    def __init__(self, app: FastAPI) -> None:
        self._app = app
        self.lock = asyncio.Lock()
        self.error: str | None = None
        self._tasks: set[asyncio.Task] = set()

    # ------------------------------------------------------------ rows

    def rows(self) -> list[PublicHostname]:
        with Session(self._app.state.db.engine) as session:
            return list(session.exec(select(PublicHostname).order_by(PublicHostname.app_name)))

    def _save(self, row: PublicHostname) -> None:
        with Session(self._app.state.db.engine, expire_on_commit=False) as session:
            session.merge(row)
            session.commit()

    def _delete(self, hostname: str) -> None:
        with Session(self._app.state.db.engine) as session:
            if row := session.get(PublicHostname, hostname):
                session.delete(row)
                session.commit()

    async def _upstream(self, name: str) -> str | None:
        routes = await self._app.state.caddy.app_routes()
        return next((r.upstream for r in routes if r.app.name == name), None)

    # ------------------------------------------------------------ changes

    async def publish(self, name: str, subdomain: str, *, protect: bool) -> PublicHostname:
        settings = settings_of(self._app)
        label = subdomain.strip().lower()
        if not LABEL.fullmatch(label):
            raise PublishError("Use one name: letters, digits and dashes")
        hostname = f"{label}.{settings.domain}"
        if hostname == settings.athena_host:
            raise PublishError(f"{hostname} is Athena's own address")
        if protect and not settings.emails:
            raise PublishError("Add the emails that may sign in, or turn protection off")
        async with self.lock:
            rows = self.rows()
            if any(r.hostname == hostname for r in rows):
                raise PublishError(f"{hostname} is already in use")
            if any(r.app_name == name for r in rows):
                raise PublishError(f"{name} already has a public address. Remove it first")
            upstream = await self._upstream(name)
            if upstream is None:
                raise PublishError(f"{name} isn't running, or has no web port")
            account = await asyncio.to_thread(connect, settings)
            await asyncio.to_thread(self._check_free, account, hostname)
            row = PublicHostname(hostname=hostname, app_name=name, protected=protect)
            self._save(row)  # before anything is made, so a failure can be undone
            try:
                await asyncio.to_thread(self._create, account, row, upstream, settings.emails)
            except (CloudflareError, PublishError):
                try:
                    await asyncio.to_thread(self._remove, account, row)
                except (CloudflareError, PublishError):
                    log.warning("Couldn't undo publishing %s", hostname, exc_info=True)
                raise
            return row

    def _check_free(self, account: Account, hostname: str) -> None:
        _, rules = account.rules()
        if account.records(hostname) or any(r.get("hostname") == hostname for r in rules):
            raise PublishError(
                f"{hostname} already exists in Cloudflare, and Athena didn't make it"
            )

    def _create(
        self, account: Account, row: PublicHostname, upstream: str, emails: list[str]
    ) -> None:
        if row.protected:
            made = account.call(
                "POST",
                f"/accounts/{account.account}/access/apps",
                _access_body(row.hostname, emails),
            )
            row.access_id = made["id"]
            self._save(row)
        account.set_rule(row.hostname, upstream)
        record = account.call(
            "POST",
            f"/zones/{account.zone}/dns_records",
            {"type": "CNAME", "proxied": True, "name": row.hostname, "content": account.target},
        )
        row.record_id = record["id"]
        self._save(row)

    def _remove(self, account: Account, row: PublicHostname) -> None:
        """Take it down: the name, then the route, and the protection last."""
        if row.record_id and any(r["id"] == row.record_id for r in account.records(row.hostname)):
            account.call("DELETE", f"/zones/{account.zone}/dns_records/{row.record_id}")
        account.set_rule(row.hostname, None)
        if row.access_id:
            path = f"/accounts/{account.account}/access/apps"
            if any(a["id"] == row.access_id for a in account.call("GET", path) or []):
                account.call("DELETE", f"{path}/{row.access_id}")
        self._delete(row.hostname)

    async def unpublish(self, name: str) -> bool:
        settings = settings_of(self._app)
        async with self.lock:
            row = next((r for r in self.rows() if r.app_name == name), None)
            if row is None:
                return False
            account = await asyncio.to_thread(connect, settings)
            await asyncio.to_thread(self._remove, account, row)
            return True

    async def set_emails(self) -> None:
        """Give the protected apps the emails as they are now."""
        settings = settings_of(self._app)
        rows = [r for r in self.rows() if r.access_id]
        if not rows or not settings.emails or settings.missing:
            return
        async with self.lock:
            account = await asyncio.to_thread(connect, settings)
            for row in rows:
                await asyncio.to_thread(
                    account.call,
                    "PUT",
                    f"/accounts/{account.account}/access/apps/{row.access_id}",
                    _access_body(row.hostname, settings.emails),
                )

    async def sync(self) -> None:
        """Take down the addresses of apps that are gone, and follow ports that moved.
        Never raises: `error` says what's wrong."""
        if not self.rows():
            self.error = None
            return
        try:
            settings = settings_of(self._app)
            async with self.lock:
                routes = {r.app.name: r.upstream for r in await self._app.state.caddy.app_routes()}
                account = await asyncio.to_thread(connect, settings)
                for row in self.rows():
                    if row.app_name not in routes:
                        await asyncio.to_thread(self._remove, account, row)
                    elif upstream := routes[row.app_name]:
                        await asyncio.to_thread(account.set_rule, row.hostname, upstream)
            self.error = None
        except Exception as exc:
            log.warning("Couldn't update the public addresses: %s", exc)
            self.error = str(exc)

    def poke(self) -> None:
        """Sync soon, without waiting for it."""
        task = asyncio.get_running_loop().create_task(self.sync())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
