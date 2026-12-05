"""Detect whether an installed app has a newer version available in its catalog."""

from __future__ import annotations

import time

from athena.apps.store import parse_compose
from athena.catalog.model import CatalogApp

_DIGEST_CACHE: dict[str, tuple[float, str | None]] = {}
_DIGEST_TTL = 24 * 3600.0


def _images(compose_text: str) -> list[str]:
    try:
        doc = parse_compose(compose_text)
    except Exception:
        return []
    services = doc.get("services") or {}
    if not isinstance(services, dict):
        return []
    out: list[str] = []
    for svc in services.values():
        if isinstance(svc, dict) and isinstance(svc.get("image"), str):
            out.append(svc["image"])
    return out


def has_update(installed_compose: str, catalog_app: CatalogApp | None) -> bool:
    """True if the catalog entry ships a different image ref than what's installed."""
    if catalog_app is None:
        return False
    installed = _images(installed_compose)
    catalog = list(catalog_app.images)
    if not installed or not catalog:
        return False
    return set(installed) != set(catalog)


class _MISSING:
    pass


_MISSING = _MISSING()


def _cache_get(key: str) -> str | _MISSING | None:
    entry = _DIGEST_CACHE.get(key)
    if entry is None:
        return _MISSING
    ts, val = entry
    if time.monotonic() - ts > _DIGEST_TTL:
        del _DIGEST_CACHE[key]
        return _MISSING
    return val


async def resolve_digest(image: str) -> str | None:
    """Best-effort resolve a registry manifest digest for an image ref. Cached with TTL."""
    cached = _cache_get(image)
    if cached is not _MISSING:
        return cached  # type: ignore[return-value]
    digest: str | None = image.split("@", 1)[1] if "@" in image else None
    _DIGEST_CACHE[image] = (time.monotonic(), digest)
    return digest


def clear_cache() -> None:
    _DIGEST_CACHE.clear()
