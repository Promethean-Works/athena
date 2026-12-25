"""Settings for public addresses, and publishing one app. Admins only (see main.py)."""

import re

from fastapi import APIRouter, HTTPException, Request, status
from pydantic import BaseModel, Field
from sqlmodel import select

from athena import audit, system_settings
from athena.api.apps import AppName
from athena.auth.deps import Authed, DbSession, SettingsStore
from athena.crypto import SecretError
from athena.db.models import App
from athena.tunnel import publish
from athena.tunnel.cloudflare_api import CloudflareError

router = APIRouter(prefix="/publish", tags=["publish"])

_EMAIL = r"^[^@\s,]+@[^@\s,]+\.[^@\s,]+$"


class PublishedOut(BaseModel):
    app: str
    hostname: str
    url: str
    protected: bool


class PublishingOut(BaseModel):
    missing: list[str]
    """What's still needed before an app can be published: "tunnel", "domain", "token"."""
    domain: str
    emails: list[str]
    token_set: bool
    error: str | None
    """Why the last background update of the addresses failed."""
    apps: list[PublishedOut]


class PublishingIn(BaseModel):
    """Fields left out keep their value."""

    domain: str | None = Field(default=None, max_length=253)
    emails: list[str] | None = Field(default=None, max_length=50)
    api_token: str | None = Field(default=None, max_length=512)


class PublishIn(BaseModel):
    subdomain: str = Field(min_length=1, max_length=63)
    protect: bool = True
    """Ask for an allowed email first (Cloudflare Access)."""


def _publisher(request: Request) -> publish.Publisher:
    return request.app.state.publisher


def _out(request: Request) -> PublishingOut:
    try:
        settings = publish.settings_of(request.app)
    except SecretError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc
    return PublishingOut(
        missing=settings.missing,
        domain=settings.domain,
        emails=settings.emails,
        token_set=bool(settings.token),
        error=_publisher(request).error,
        apps=[
            PublishedOut(
                app=r.app_name,
                hostname=r.hostname,
                url=f"https://{r.hostname}",
                protected=r.protected,
            )
            for r in _publisher(request).rows()
        ],
    )


def _failed(exc: Exception) -> HTTPException:
    code = (
        status.HTTP_502_BAD_GATEWAY
        if isinstance(exc, CloudflareError)
        else status.HTTP_409_CONFLICT
    )
    return HTTPException(code, str(exc))


@router.get("", operation_id="getPublishing")
async def get_publishing(request: Request) -> PublishingOut:
    return _out(request)


@router.put("", operation_id="setPublishing")
async def set_publishing(
    body: PublishingIn, request: Request, store: SettingsStore, user: Authed, db: DbSession
) -> PublishingOut:
    settings = system_settings.load(store)
    plain = {k: v for k, v in settings.tunnel_config.items() if not system_settings.is_secret(k)}
    if body.domain is not None:
        domain = body.domain.strip().lower().strip(".")
        if domain and not publish.DOMAIN.fullmatch(domain):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_CONTENT, "Enter a domain such as example.com"
            )
        if domain != plain.get("publish_domain", "") and _publisher(request).rows():
            raise HTTPException(
                status.HTTP_409_CONFLICT, "Remove the public addresses before changing the domain"
            )
        plain["publish_domain"] = domain
    if body.emails is not None:
        emails = [e.strip().lower() for e in body.emails if e.strip()]
        if any(not re.match(_EMAIL, e) for e in emails):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Enter valid emails")
        plain["access_emails"] = ",".join(emails)
    if body.api_token:
        plain[publish.TOKEN_KEY] = body.api_token.strip()
    merged = system_settings.merge_tunnel_config(
        settings.tunnel_config, plain, request.app.state.secret_box
    )
    owned = {k: plain[k] for k in system_settings.PUBLISH_KEYS if k in plain}
    settings.tunnel_config = {**merged, **owned}
    system_settings.save(store, settings)
    audit.record(db, user.user.username, "publish.settings", "cloudflare")
    if body.emails is not None:
        try:
            await _publisher(request).set_emails()
        except (CloudflareError, publish.PublishError) as exc:
            raise _failed(exc) from exc
    return _out(request)


@router.put("/apps/{name}", operation_id="publishApp")
async def publish_app(
    name: AppName, body: PublishIn, request: Request, user: Authed, db: DbSession
) -> PublishingOut:
    """Give an app its own address on the internet."""
    if db.exec(select(App).where(App.name == name)).first() is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"No app named {name!r}")
    try:
        row = await _publisher(request).publish(name, body.subdomain, protect=body.protect)
    except (CloudflareError, publish.PublishError, SecretError) as exc:
        raise _failed(exc) from exc
    detail = f"{row.hostname}, {'protected' if row.protected else 'open'}"
    audit.record(db, user.user.username, "publish.add", name, detail)
    return _out(request)


@router.delete("/apps/{name}", operation_id="unpublishApp")
async def unpublish_app(
    name: AppName, request: Request, user: Authed, db: DbSession
) -> PublishingOut:
    try:
        removed = await _publisher(request).unpublish(name)
    except (CloudflareError, publish.PublishError, SecretError) as exc:
        raise _failed(exc) from exc
    if not removed:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"{name} has no public address")
    audit.record(db, user.user.username, "publish.remove", name)
    return _out(request)
