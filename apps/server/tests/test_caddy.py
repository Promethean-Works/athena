"""Serving Athena and its apps on one address (Settings → Caddy)."""

import asyncio
import http.client
import http.server
import json
import shutil
import socket
import threading
import time
from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from athena.caddy import process as caddy_process
from athena.caddy import routes
from athena.caddy.process import CaddyError, CaddyProcess, release_asset
from athena.caddy.routes import Route, caddyfile
from athena.caddy.settings import CaddySettings, listen_port
from athena.db.models import App
from athena.settings_file import SettingsFile

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(make_app(tmp_path)) as c:
        yield signed_in(c)


def add_app(client: TestClient, **fields) -> None:
    with Session(client.app.state.db.engine) as session:
        session.add(App(**fields))
        session.commit()


def app_of(body: dict, name: str) -> dict:
    return next(a for a in body["apps"] if a["name"] == name)


class FakeCaddy:
    """Stands in for the process; records what the manager asked of it."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.calls: list[str] = []
        self.up = False
        self.fail: str | None = None
        fake = self

        async def start(self, host, port, *, any_port=False):
            fake.up = False
            if fake.fail:
                raise CaddyError(fake.fail)
            fake.calls.append(f"start {port}")
            fake.up = True

        async def reload(self):
            fake.calls.append("reload")
            return True

        async def stop(self):
            if fake.up:
                fake.calls.append("stop")
            fake.up = False

        async def validate(self, text):
            return "bad directive" if "nonsense" in text else None

        monkeypatch.setattr(CaddyProcess, "installed", True)
        monkeypatch.setattr(CaddyProcess, "running", property(lambda self: fake.up))
        for method in (start, reload, stop, validate):
            monkeypatch.setattr(CaddyProcess, method.__name__, method)


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeCaddy:
    return FakeCaddy(monkeypatch)


# ---------------------------------------------------------------- paths and targets


@pytest.mark.parametrize("raw", ["jellyfin", "/jellyfin", "/apps/jellyfin/", " Apps/Jellyfin "])
def test_every_path_ends_up_under_apps(raw: str) -> None:
    assert routes.normalize_path(raw) == "/apps/jellyfin"


@pytest.mark.parametrize(
    "raw", ["", "/", "/apps/", "a/b", "../x", "a b", "a{", "new", "view", "-a"]
)
def test_bad_and_reserved_paths_are_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        routes.normalize_path(raw)


def test_reserved_names_match_the_pages_of_the_ui() -> None:
    pages = REPO / "apps" / "web" / "app" / "(app)" / "apps"
    assert {p.name for p in pages.iterdir() if p.is_dir()} == routes.RESERVED_NAMES


def test_free_path_avoids_taken_and_reserved_names() -> None:
    assert routes.free_path("wiki", []) == "/apps/wiki"
    assert routes.free_path("wiki", ["/apps/wiki", "/apps/wiki-2"]) == "/apps/wiki-3"
    assert routes.free_path("new", []) == "/apps/new-2"
    assert len(routes.free_path("x" * 63, [])) <= routes.MAX_PATH


@pytest.mark.parametrize(
    ("raw", "out"),
    [
        ("http://localhost:8123", "http://localhost:8123"),
        ("https://192.168.1.4:8006/", "https://192.168.1.4:8006"),
        ("http://[::1]:80", "http://[::1]:80"),
        ("http://nas", "http://nas"),
    ],
)
def test_targets(raw: str, out: str) -> None:
    assert routes.check_target(raw) == out


@pytest.mark.parametrize(
    "raw",
    [
        "localhost:8123",
        "ftp://x",
        "http://",
        "http://a b",
        "http://x:99999",
        "http://x:0",
        "http://x/ui",
        "http://x?a",
        "http://u:p@x",
        "http://x\n}\nrespond pwned",
        "http://{env.HOME}",
    ],
)
def test_targets_that_could_break_the_caddyfile_are_refused(raw: str) -> None:
    with pytest.raises(ValueError):
        routes.check_target(raw)


def test_the_likeliest_web_port_comes_first() -> None:
    ports = ["2222→22/tcp", "9000→8080/tcp", "53→53/udp", "9001→80/tcp"]
    assert routes.published_ports(ports) == [9001, 9000, 2222]


def test_default_port_is_athenas_unless_it_cant_be_given_away() -> None:
    assert listen_port(8420, CaddySettings(), True) == 8420
    assert listen_port(8420, CaddySettings(), False) == 8421
    assert listen_port(8420, CaddySettings(listen_port=9000), True) == 9000


def test_an_app_without_a_port_gets_a_message_not_athenas_ui() -> None:
    text = caddyfile([Route("off", "/apps/off", None)], port=1, athena="127.0.0.1:80")
    assert "respond \"off isn't running" in text
    assert "admin off" in text


# ---------------------------------------------------------------- binary


def test_release_assets_use_caddys_own_names() -> None:
    v = caddy_process.CADDY_VERSION
    assert release_asset("Darwin", "arm64") == f"caddy_{v}_mac_arm64.tar.gz"
    assert release_asset("Linux", "x86_64") == f"caddy_{v}_linux_amd64.tar.gz"
    assert release_asset("Linux", "armv7l") == f"caddy_{v}_linux_armv7.tar.gz"
    assert release_asset("Windows", "AMD64") == f"caddy_{v}_windows_amd64.zip"
    assert release_asset("Linux", "sparc") is None


def test_the_pinned_release_is_looked_up_by_its_tag(monkeypatch: pytest.MonkeyPatch) -> None:
    """The name has the version in it, so asking for the latest release never matched."""
    from athena.tunnel import verify

    asked: list[str] = []

    def fetch(url: str) -> dict:
        asked.append(url)
        asset = {"name": "x", "digest": "sha256:ab", "browser_download_url": "https://e/x"}
        return {"assets": [asset]}

    monkeypatch.setattr(verify, "fetch_json", fetch)
    verify.github_asset("caddyserver/caddy", "x", "v1.2.3")
    verify.github_asset("cloudflare/cloudflared", "x")
    assert asked[0].endswith("/caddyserver/caddy/releases/tags/v1.2.3")
    assert asked[1].endswith("/cloudflare/cloudflared/releases/latest")


# ---------------------------------------------------------------- turning it on and off


def test_turning_it_on_starts_it_and_off_stops_it(client: TestClient, fake: FakeCaddy) -> None:
    port = client.app.state.settings.port + 1
    body = client.put("/api/caddy", json={"enabled": True}).json()
    assert (body["enabled"], body["running"], body["error"]) == (True, True, None)
    assert fake.calls == [f"start {port}"]
    body = client.put("/api/caddy", json={"enabled": False}).json()
    assert body["running"] is False
    assert fake.calls[-1] == "stop"


def test_a_new_port_restarts_it_and_null_puts_the_default_back(
    client: TestClient, fake: FakeCaddy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("athena.api.caddy.port_open", lambda *a: False)  # the host's own ports
    client.put("/api/caddy", json={"enabled": True})
    assert client.put("/api/caddy", json={"listen_port": 9555}).json()["port"] == 9555
    assert fake.calls[-1] == "start 9555"
    body = client.put("/api/caddy", json={"listen_port": None}).json()
    assert body["port"] == body["athena_port"] + 1, body


def test_athenas_own_port_is_refused(client: TestClient, fake: FakeCaddy) -> None:
    port = client.app.state.settings.port
    assert client.put("/api/caddy", json={"listen_port": port}).status_code == 409
    assert client.put("/api/caddy", json={"listen_port": 0}).status_code == 422


def test_a_taken_port_changes_nothing(client: TestClient, fake: FakeCaddy) -> None:
    client.put("/api/caddy", json={"enabled": True})
    calls = list(fake.calls)
    with socket.socket() as busy:
        busy.bind(("127.0.0.1", 0))
        busy.listen()
        port = busy.getsockname()[1]
        assert client.put("/api/caddy", json={"listen_port": port}).status_code == 409
    via = {routes.VIA_HEADER: "1"}
    assert client.put("/api/caddy", json={"listen_port": 9556}, headers=via).status_code == 409
    assert fake.calls == calls
    assert client.get("/api/caddy").json()["listen_port"] is None


def test_it_cant_be_turned_on_before_its_installed(client: TestClient) -> None:
    res = client.put("/api/caddy", json={"enabled": True})
    assert res.status_code == 409
    assert client.get("/api/caddy").json()["enabled"] is False


def test_a_failed_start_is_reported(client: TestClient, fake: FakeCaddy) -> None:
    fake.fail = "Port 81 is already in use by another program"
    body = client.put("/api/caddy", json={"enabled": True}).json()
    assert body["running"] is False
    assert body["error"] == fake.fail


def test_it_starts_with_athena(tmp_path: Path, fake: FakeCaddy) -> None:
    data = tmp_path / "data"
    data.mkdir()
    (data / "athena.json").write_text(json.dumps({"caddy": {"enabled": True}}), encoding="utf-8")
    with TestClient(make_app(tmp_path)):
        deadline = time.monotonic() + 5
        while not fake.up and time.monotonic() < deadline:
            time.sleep(0.02)
        assert fake.up
    assert not fake.up, "it stops with Athena"


def test_a_request_through_caddy_doesnt_wait_for_its_own_reload(
    client: TestClient, fake: FakeCaddy
) -> None:
    client.put("/api/caddy", json={"enabled": True})
    fake.calls.clear()
    res = client.put("/api/caddy", json={"enabled": False}, headers={routes.VIA_HEADER: "1"})
    assert res.json()["via_caddy"] is True
    assert fake.calls == []
    deadline = time.monotonic() + 5
    while fake.up and time.monotonic() < deadline:
        time.sleep(0.05)
    assert fake.calls == ["stop"]


def test_only_admins(client: TestClient) -> None:
    user = {"username": "plain", "password": "correct horse battery", "is_admin": False}
    assert client.post("/api/users", json=user).status_code == 201
    login = {k: user[k] for k in ("username", "password")}
    token = client.post("/api/auth/login", json=login).json()["csrf_token"]
    client.headers["X-CSRF-Token"] = token
    assert client.get("/api/caddy").status_code == 403
    assert client.put("/api/caddy", json={"enabled": True}).status_code == 403


def test_the_tunnel_points_at_caddy_when_its_on(client: TestClient, fake: FakeCaddy) -> None:
    from athena import system_settings
    from athena.tunnel.autostart import local_ports

    app = client.app
    settings = system_settings.load(app.state.settings_file)
    assert local_ports(app, settings) == {"": app.state.settings.port}
    client.put("/api/caddy", json={"enabled": True})
    assert local_ports(app, settings) == {"": app.state.settings.port}, "apps stay private"
    client.put("/api/caddy", json={"tunnel": True})
    assert local_ports(app, settings) == {"": app.state.caddy.port}
    settings.tunnel_ports = {"": 9001}
    assert local_ports(app, settings) == {"": 9001}


# ---------------------------------------------------------------- apps


def test_a_path_change_reloads_caddy(client: TestClient, fake: FakeCaddy) -> None:
    add_app(client, name="ha", source="custom", kind="command", target="http://localhost:1")
    client.put("/api/caddy", json={"enabled": True})
    body = client.put("/api/caddy/apps/ha", json={"path": "home"}).json()
    assert app_of(body, "ha")["path"] == "/apps/home"
    assert fake.calls[-1] == "reload"
    text = client.get("/api/caddy/caddyfile").json()["content"]
    assert "handle_path /apps/home/* {" in text
    assert "reverse_proxy http://localhost:1 {" in text

    body = client.put("/api/caddy/apps/ha", json={"keep_prefix": True}).json()
    assert app_of(body, "ha")["path"] == "/apps/home", "fields left out keep their value"
    assert "handle /apps/home/* {" in client.get("/api/caddy/caddyfile").json()["content"]

    body = client.put("/api/caddy/apps/ha", json={"path": None}).json()
    assert app_of(body, "ha")["state"] == "off"
    assert "/apps/home" not in client.get("/api/caddy/caddyfile").json()["content"]


def test_nothing_reloads_when_nothing_changed(client: TestClient, fake: FakeCaddy) -> None:
    client.put("/api/caddy", json={"enabled": True})
    calls = list(fake.calls)
    client.put("/api/caddy", json={"enabled": True})
    assert fake.calls == calls


def test_app_path_errors(client: TestClient) -> None:
    add_app(client, name="a", caddy_path="/apps/a")
    add_app(client, name="b", target="http://localhost:1")
    put = lambda name, **body: client.put(f"/api/caddy/apps/{name}", json=body).status_code  # noqa: E731
    assert put("b", path="/apps/a") == 409
    assert put("b", path="view") == 422
    assert put("b", target="nope") == 422
    assert put("a", target="http://localhost:1") == 409, "Athena runs it"
    assert put("missing", path="x") == 404


def test_app_ports_come_from_its_containers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_app(client, name="multi", caddy_path="/apps/multi")
    manager = client.app.state.caddy

    async def refresh() -> None:
        manager._ports = {"multi": [9001, 2222]}

    monkeypatch.setattr(manager, "_refresh_ports", refresh)
    app = app_of(client.get("/api/caddy").json(), "multi")
    assert (app["target"], app["ports"]) == ("http://127.0.0.1:9001", [9001, 2222])
    app = app_of(client.put("/api/caddy/apps/multi", json={"port": 2222}).json(), "multi")
    assert app["target"] == "http://127.0.0.1:2222"

    async def stopped() -> None:
        manager._ports = {}

    monkeypatch.setattr(manager, "_refresh_ports", stopped)
    app = app_of(client.get("/api/caddy").json(), "multi")
    assert (app["target"], app["state"]) == (None, "no_port")


# ---------------------------------------------------------------- custom Caddyfile


def test_custom_caddyfile(client: TestClient, fake: FakeCaddy) -> None:
    client.put("/api/caddy", json={"enabled": True})
    res = client.put("/api/caddy/caddyfile", json={"content": "nonsense"})
    assert (res.status_code, res.json()["detail"]) == (422, "bad directive")
    assert client.get("/api/caddy/caddyfile").json()["custom"] is False

    body = client.put("/api/caddy/caddyfile", json={"content": ":9000\n"}).json()
    assert (body["custom"], body["content"]) == (True, ":9000\n")
    assert client.app.state.caddy.serving is False

    fake.calls.clear()
    body = client.delete("/api/caddy/caddyfile").json()
    assert fake.calls == [f"start {client.app.state.caddy.port}"], "a reload can't get there"
    assert body["custom"] is False
    assert "Written by Athena" in Path(body["path"]).read_text(encoding="utf-8")


# ---------------------------------------------------------------- upgrades


def test_settings_from_older_versions_become_custom_apps(tmp_path: Path) -> None:
    data = tmp_path / "data"
    data.mkdir()
    old = {
        "enabled": False,
        "athena_path": "/athena",
        "listen_port": 9000,
        "paths": {
            "/home-assistant": "http://localhost:8123",
            "/tools/wiki": "http://localhost:3000/",
            "/athena2": "athena",
            "/apps/notes": "http://localhost:3001",
            "/bad": "http://x/{evil}",
        },
        "caddyfile_custom": False,
    }
    (data / "athena.json").write_text(json.dumps({"caddy": old}), encoding="utf-8")
    for _ in range(2):  # the second start finds nothing left to do
        app = make_app(tmp_path)
        with Session(app.state.db.engine) as session:
            rows = session.exec(select(App).order_by(App.name)).all()
            assert [(r.name, r.caddy_path, r.target) for r in rows] == [
                ("home-assistant", "/apps/home-assistant", "http://localhost:8123"),
                ("notes", "/apps/notes", "http://localhost:3001"),
                ("tools-wiki", "/apps/tools-wiki", "http://localhost:3000"),
            ]
    saved = json.loads((data / "athena.json").read_text(encoding="utf-8"))["caddy"]
    assert saved["paths"] == {}
    assert saved["listen_port"] == 9000
    assert "athena_path" not in saved


def test_migration_moves_paths_under_apps(tmp_path: Path) -> None:
    import sqlite3

    from alembic import command

    from athena.db.engine import alembic_config

    path = tmp_path / "athena.db"
    config = alembic_config(f"sqlite:///{path}")
    command.upgrade(config, "0027")
    before = {
        "a": "/apps/home",
        "b": "/home",
        "c": "/apps/view",
        "d": "/x/y",
        "e": None,
        "f": "",
    }
    with sqlite3.connect(path) as db:
        for name, value in before.items():
            db.execute(
                "INSERT INTO apps (name, source, kind, caddy_path, created_at, updated_at)"
                " VALUES (?, 'compose', 'compose', ?, '2026-01-01', '2026-01-01')",
                (name, value),
            )
    db.close()
    command.upgrade(config, "head")
    with sqlite3.connect(path) as db:
        after = dict(db.execute("SELECT name, caddy_path FROM apps").fetchall())
    db.close()
    assert after == {
        "a": "/apps/home",
        "b": "/apps/home-2",
        "c": "/apps/view-2",
        "d": "/apps/x-y",
        "e": None,
        "f": "/apps/f",
    }
    command.downgrade(config, "0027")


# ---------------------------------------------------------------- the real Caddy


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Upstream(http.server.BaseHTTPRequestHandler):
    """Answers with what it was asked, or redirects to `?to=`."""

    def do_GET(self) -> None:
        path, _, to = self.path.partition("?to=")
        if to:
            self.send_response(302)
            self.send_header("Location", to.replace("HOST", self.headers["Host"]))
            self.end_headers()
            return
        seen = {k.lower(): v for k, v in self.headers.items()}
        body = json.dumps({"app": self.server.label, "path": path, "headers": seen}).encode()
        self.send_response(200)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args) -> None:
        pass


@pytest.mark.skipif(shutil.which("caddy") is None, reason="needs caddy on PATH")
def test_real_caddy(tmp_path: Path) -> None:
    servers = {}
    for label in ("athena", "wiki", "aware"):
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Upstream)
        server.label = label
        threading.Thread(target=server.serve_forever, daemon=True).start()
        servers[label] = server
    url = {k: f"127.0.0.1:{s.server_address[1]}" for k, s in servers.items()}
    port = free_port()
    caddy = CaddyProcess(tmp_path)
    caddy.path = Path(shutil.which("caddy") or "")

    def write(*extra: Route) -> str:
        apps = [
            Route("wiki", "/apps/wiki", f"http://{url['wiki']}"),
            Route("aware", "/apps/aware", f"http://{url['aware']}", keep_prefix=True),
            Route("off", "/apps/off", None),
            *extra,
        ]
        text = caddyfile(apps, port=port, athena=url["athena"], admin=caddy.admin)
        caddy.write(text)
        return text

    def get(path: str, **headers: str) -> tuple[int, dict | str | None]:
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        conn.request("GET", path, headers={k.replace("_", "-"): v for k, v in headers.items()})
        res = conn.getresponse()
        body = res.read().decode()
        conn.close()
        location = res.getheader("Location")
        return res.status, location if location else (json.loads(body) if body[:1] == "{" else body)

    async def scenario() -> None:
        text = write()
        assert await caddy.validate(text) is None
        assert await caddy.validate("nonsense {") is not None
        await caddy.start("127.0.0.1", port)
        base = f"http://127.0.0.1:{port}"

        # Athena at the root, its pages under /apps/ included.
        for path in ("/", "/api/health", "/apps/", "/apps/view/", "/apps/wikis/"):
            status, seen = get(path)
            assert (status, seen["app"], seen["path"]) == (200, "athena", path)
        assert "x-athena-caddy" in seen["headers"]

        # The app sees its own root, and never Athena's session.
        status, seen = get("/apps/wiki/a/b", Cookie="x=1; athena_session=secret; y=2")
        assert (seen["app"], seen["path"]) == ("wiki", "/a/b")
        assert seen["headers"]["cookie"] == "x=1; y=2"
        assert seen["headers"]["x-forwarded-prefix"] == "/apps/wiki"
        assert get("/apps/wiki?a=1") == (307, "/apps/wiki/?a=1")
        assert get("/apps/aware/a")[1]["path"] == "/apps/aware/a"
        assert get("/apps/off/")[0] == 503

        # Redirects stay under the path; other hosts are left alone.
        for to, want in {
            "/login": "/apps/wiki/login",
            "/apps/wiki/login": "/apps/wiki/login",
            "http://HOST/login": "/apps/wiki/login",
            "https://sso.example.com/x": "https://sso.example.com/x",
            "//cdn.example.com/x": "//cdn.example.com/x",
        }.items():
            assert get(f"/apps/wiki/?to={to}") == (302, want)

        # Absolute links of a page of the app find their way back to it.
        page = f"{base}/apps/wiki/index"
        assert get("/static/x.js?v=1", Referer=page) == (307, "/apps/wiki/static/x.js?v=1")
        assert get("/api/x", Referer=f"{base}/apps/")[1]["app"] == "athena"
        assert get("/apps/aware/", Referer=page)[1]["app"] == "aware"

        # A reload keeps the process.
        pid = caddy._process.proc.pid
        write(Route("more", "/apps/more", f"http://{url['wiki']}"))
        assert await caddy.reload() is (caddy.admin is not None)
        if caddy.admin is not None:
            assert caddy._process.proc.pid == pid
            assert get("/apps/more/z")[1]["path"] == "/z"

            # A Caddy left behind by a killed Athena gives the port back.
            heir = CaddyProcess(tmp_path)
            heir.path = caddy.path
            await heir.start("127.0.0.1", port)
            assert not caddy.running
            assert get("/")[0] == 200
            await heir.stop()

        await caddy.stop()
        servers_port = servers["wiki"].server_address[1]
        with pytest.raises(CaddyError, match="already in use"):
            await caddy.start("127.0.0.1", servers_port)

    try:
        asyncio.run(scenario())
    finally:
        asyncio.run(caddy.stop())
        for server in servers.values():
            server.shutdown()
            server.server_close()


def test_retired_system_settings_dont_stop_athena(tmp_path: Path) -> None:
    """Path routing's settings were under `system` until 0.1.0-rc.12. `athena serve`
    checks the file strictly before starting."""
    old = {"athena_path": "", "tunnel_proxy_port": None, "tunnel_paths": {}}
    path = tmp_path / "athena.json"
    path.write_text(json.dumps({"system": old}), encoding="utf-8")
    assert SettingsFile(tmp_path).read().system.tunnel_enabled is False
