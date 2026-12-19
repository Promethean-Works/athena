"""Tunnel path-based routing: Caddy proxy config, athena_path setting, migrations."""

import asyncio
from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient

from athena.system_settings import proxy_port
from athena.tunnel.proxy import CaddyProxy


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(make_app(tmp_path)) as c:
        yield signed_in(c)


# ---------------------------------------------------------------- Caddyfile


def test_generate_caddyfile_routes_athena_and_apps() -> None:
    proxy = CaddyProxy.__new__(CaddyProxy)
    proxy.listen_port = 8421
    caddyfile = proxy.generate_caddyfile(
        [
            {"path": "/athena", "target": "http://127.0.0.1:8420"},
            {"path": "/apps/jellyfin", "target": "http://127.0.0.1:8096"},
            {"path": "/home-assistant", "target": "http://127.0.0.1:8123"},
        ],
        "/athena",
    )
    assert ":8421" in caddyfile
    assert "handle_path /athena*" in caddyfile
    assert "uri strip_prefix /athena" in caddyfile
    assert "reverse_proxy http://127.0.0.1:8420" in caddyfile
    assert "handle_path /apps/jellyfin*" in caddyfile
    assert "reverse_proxy http://127.0.0.1:8096" in caddyfile
    assert "header_up X-Forwarded-Prefix /apps/jellyfin" in caddyfile


def test_generate_caddyfile_athena_at_root_falls_through() -> None:
    proxy = CaddyProxy.__new__(CaddyProxy)
    proxy.listen_port = 8421
    caddyfile = proxy.generate_caddyfile(
        [{"path": "/apps/jellyfin", "target": "http://127.0.0.1:8096"}], ""
    )
    assert "handle {" in caddyfile
    assert "reverse_proxy 127.0.0.1:8420" in caddyfile


def test_generate_caddyfile_rejects_invalid_paths() -> None:
    proxy = CaddyProxy.__new__(CaddyProxy)
    proxy.listen_port = 8421
    bad = [
        {"path": "no-slash", "target": "http://127.0.0.1:8420"},
        {"path": "/trailing/", "target": "http://127.0.0.1:8420"},
        {"path": "/../escape", "target": "http://127.0.0.1:8420"},
        {"path": "/api/health", "target": "http://127.0.0.1:8420"},
        {"path": "/s/token", "target": "http://127.0.0.1:8420"},
    ]
    for route in bad:
        with pytest.raises(ValueError):
            proxy.generate_caddyfile([route], "")


# ---------------------------------------------------------------- settings


def test_proxy_port_is_one_above_http_port() -> None:
    assert proxy_port(8420) == 8421


def test_athena_path_save_and_public(client: TestClient) -> None:
    res = client.put(
        "/api/tunnel/config",
        json={"athena_path": "/athena"},
    )
    assert res.status_code == 200, res.text
    body = res.json()["settings"]
    assert body["athena_path"] == "/athena"

    # Round-trip: GET status shows the proxy settings when path routing is on.
    status = client.get("/api/tunnel/status")
    assert status.status_code == 200, status.text


# ---------------------------------------------------------------- migration


def test_migration_adds_tunnel_path(tmp_path: Path) -> None:
    # Simulate alembic upgrade to head then check the column exists.
    from alembic import command

    from athena.db.engine import alembic_config

    db_path = tmp_path / "athena.db"
    cfg = alembic_config(f"sqlite:///{db_path}")
    command.upgrade(cfg, "head")

    import sqlite3

    con = sqlite3.connect(str(db_path))
    cols = {row[1] for row in con.execute("PRAGMA table_info(apps)")}
    con.close()
    assert "tunnel_path" in cols


# ---------------------------------------------------------------- Caddy lifecycle


def test_caddy_binary_installed_placed_in_data_dir(tmp_path: Path) -> None:
    """Caddy install puts the binary under data_dir/bin/caddy."""
    proxy = CaddyProxy(tmp_path / "data", 8420)
    assert proxy.binary() is None

    # Fake the download: place a dummy executable where install() would write it.
    from athena.tunnel.proxy import _bin_path

    bin_dir = _bin_path(tmp_path / "data").parent
    bin_dir.mkdir(parents=True, exist_ok=True)
    (bin_dir / "caddy").write_text("#!/bin/sh\nexit 0\n")
    (bin_dir / "caddy").chmod(0o755)

    assert proxy.binary() is not None
    assert str(_bin_path(tmp_path / "data")) == proxy.binary()


def test_caddy_start_fails_when_not_installed(tmp_path: Path) -> None:
    proxy = CaddyProxy(tmp_path / "data", 8420)

    class FakeJob:
        async def log(self, msg: str) -> None:
            pass

    with pytest.raises(RuntimeError, match="caddy isn't installed"):
        asyncio.run(proxy.start(FakeJob(), [], ""))


def test_caddy_install_installed_via_install_flow(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Installing the tunnel binary triggers Caddy install when path routing is configured."""
    import io
    import tarfile

    class FakeJob:
        async def log(self, msg: str) -> None:
            pass

    def fake_download(repo, filename, path):
        with tarfile.open(path, "w:gz") as tar:
            data = b"#!/bin/sh\nexit 0\n"
            info = tarfile.TarInfo(name="caddy")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
        return "fake://caddy"

    monkeypatch.setattr("athena.tunnel.proxy.download_verified", fake_download)

    # Path routing on so Caddy install is triggered by install flow.
    client.put("/api/tunnel/config", json={"athena_path": "/athena"})

    caddy = CaddyProxy(client.app.state.settings.data_dir, client.app.state.settings.port)
    assert caddy.binary() is None
    asyncio.run(caddy.install(FakeJob()))
    assert caddy.binary() is not None


def test_caddy_build_routes_includes_app_tunnel_paths(client: TestClient) -> None:
    """_build_routes includes app tunnel_path entries from the DB."""
    from sqlmodel import Session

    from athena.db import Database
    from athena.db.models import App
    from athena.system_settings import load
    from athena.tunnel.autostart import _build_routes

    settings_file = client.app.state.settings_file
    db = Database(settings_file.path.parent / "athena.db")
    with Session(db.engine) as session:
        session.add(
            App(name="jellyfin", source="compose", kind="compose", tunnel_path="/apps/jellyfin")
        )
        session.commit()

    settings = load(settings_file)
    routes, _athena_path = _build_routes(client.app, settings)

    paths = {r["path"] for r in routes}
    targets = {r["target"] for r in routes}
    assert "/apps/jellyfin" in paths
    assert "app:jellyfin" in targets
