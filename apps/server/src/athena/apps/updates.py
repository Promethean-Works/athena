"""Detect whether an installed app has a newer version available in its catalog."""

from __future__ import annotations

from athena.apps.store import parse_compose
from athena.catalog.model import CatalogApp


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
    catalog = catalog_app.images  # declared image refs
    if not installed or not catalog:
        return False
    # Compare as sets of image refs; any difference means an update is available.
    return set(installed) != set(catalog)
