"""Caddy takes Athena's port; Athena moves to its loopback listener (athena/front.py)."""

import asyncio
import subprocess
import sys
from pathlib import Path

import httpx2
import pytest
import uvicorn
from conftest import make_app, signed_in
from fastapi.testclient import TestClient
from test_caddy import FakeCaddy

from athena import restart, system_settings
from athena.caddy.process import CaddyProcess
from athena.front import Front
from athena.https.redirect import location
from athena.tunnel.autostart import local_ports


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeCaddy:
    return FakeCaddy(monkeypatch)


@pytest.fixture
def front(monkeypatch: pytest.MonkeyPatch, fake: FakeCaddy) -> None:
    """A Front that can give the port away, recording it next to Caddy's calls."""

    async def start(self):
        self.inside_port = 18420

    async def release(self):
        if not self.released:
            fake.calls.append("release")
        self.released = True

    async def reclaim(self):
        if self.released:
            fake.calls.append("reclaim")
        self.released = False

    for method in (start, release, reclaim):
        monkeypatch.setattr(Front, method.__name__, method)


@pytest.fixture
def client(tmp_path: Path, front: None):
    with TestClient(make_app(tmp_path, port=8431)) as c:
        yield signed_in(c)


def test_caddy_takes_athenas_port_and_gives_it_back(client: TestClient, fake: FakeCaddy) -> None:
    body = client.put("/api/caddy", json={"enabled": True}).json()
    assert (body["port"], body["athena_port"]) == (8431, 8431)
    assert fake.calls == ["release", "start 8431"]
    text = client.get("/api/caddy/caddyfile").json()["content"]
    assert ":8431 {" in text and "reverse_proxy 127.0.0.1:18420" in text

    fake.calls.clear()
    client.put("/api/caddy", json={"enabled": False})
    assert fake.calls == ["stop", "reclaim"]


def test_a_caddy_that_cant_start_leaves_athena_its_port(
    client: TestClient, fake: FakeCaddy
) -> None:
    fake.fail = "boom"
    body = client.put("/api/caddy", json={"enabled": True}).json()
    assert body["error"] == "boom"
    assert fake.calls == ["release", "reclaim"]


def test_another_port_leaves_athena_where_it_is(
    client: TestClient, fake: FakeCaddy, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("athena.api.caddy.port_open", lambda *a: False)
    client.put("/api/caddy", json={"enabled": True})
    fake.calls.clear()
    assert client.put("/api/caddy", json={"listen_port": 9555}).json()["port"] == 9555
    assert fake.calls == ["stop", "reclaim", "start 9555"]
    # Choosing Athena's own port is the same as the default.
    body = client.put("/api/caddy", json={"listen_port": 8431}).json()
    assert (body["port"], body["listen_port"]) == (8431, None)


def test_a_custom_file_gets_the_port_only_if_it_forwards_inside(
    client: TestClient, fake: FakeCaddy
) -> None:
    client.put("/api/caddy", json={"enabled": True})
    fake.calls.clear()
    # Written before Caddy took Athena's port: it forwards to Athena there.
    old = ":8432 {\n\treverse_proxy 127.0.0.1:8431\n}\n"
    client.put("/api/caddy/caddyfile", json={"content": old})
    assert fake.calls == ["stop", "reclaim", "start 8432"]

    fake.calls.clear()
    new = ":8431 {\n\treverse_proxy 127.0.0.1:18420\n}\n"
    client.put("/api/caddy/caddyfile", json={"content": new})
    assert fake.calls == ["release", "start 8431"]


def test_a_tunnel_reaches_athena_alone_unless_apps_are_published(
    client: TestClient, fake: FakeCaddy
) -> None:
    client.put("/api/caddy", json={"enabled": True})
    app = client.app
    settings = system_settings.load(app.state.settings_file)
    assert local_ports(app, settings) == {"": 18420}
    settings.tunnel_ports = {"": 8431, "x.example": 9000}
    assert local_ports(app, settings) == {"": 18420, "x.example": 9000}
    client.put("/api/caddy", json={"tunnel": True})
    assert local_ports(app, settings) == {"": 8431, "x.example": 9000}
    settings.tunnel_ports = {}
    assert local_ports(app, settings) == {"": 8431}


def test_visitors_through_athenas_caddy_are_still_sent_to_https() -> None:
    headers = [
        (b"host", b"nas"),
        (b"accept", b"text/html"),
        (b"x-forwarded-for", b"192.168.1.9"),
    ]
    scope = {"method": "GET", "path": "/", "client": ("192.168.1.9", 1), "headers": headers}
    assert location(scope, 443) is None  # someone else's proxy
    scope["headers"] = [*headers, (b"x-athena-caddy", b"1")]
    assert location(scope, 443) == "https://nas/"


def test_the_public_port_is_given_away_and_taken_back(tmp_path: Path) -> None:
    """With real sockets: what a browser gets on each port."""

    async def answers(port: int) -> bool:
        try:
            async with httpx2.AsyncClient(trust_env=False) as http:
                url = f"http://127.0.0.1:{port}/api/health"
                return (await http.get(url, headers={"Connection": "close"})).status_code == 200
        except httpx2.TransportError:
            return False

    async def scenario() -> None:
        app = make_app(tmp_path)
        config = uvicorn.Config(app, host="127.0.0.1", port=0, lifespan="off", log_config=None)
        main = uvicorn.Server(config)
        task = asyncio.create_task(main.serve())
        while not main.started:
            await asyncio.sleep(0.01)
        port = main.servers[0].sockets[0].getsockname()[1]
        restart.register(main)
        front = Front(app, "127.0.0.1", port)
        try:
            await front.start()
            assert front.inside_port and await answers(front.inside_port)
            for _ in range(2):  # from the first listener, then from our own
                assert await answers(port)
                await front.release()
                assert not await answers(port)
                assert await answers(front.inside_port)
                await front.reclaim()
            assert await answers(port)
        finally:
            await front.stop()
            main.should_exit = True
            await task
            restart.register(None)

    asyncio.run(scenario())


def test_a_caddy_left_by_a_killed_athena_is_stopped(tmp_path: Path) -> None:
    caddy = CaddyProcess(tmp_path)
    sleep = [sys.executable, "-c", "import time; time.sleep(60)"]
    ours = subprocess.Popen([*sleep, str(caddy.path), str(caddy.file)])
    other = subprocess.Popen([*sleep, str(caddy.path)])
    try:
        caddy.kill_leftovers()
        assert ours.wait(5) is not None
        assert other.poll() is None
    finally:
        ours.kill()
        other.kill()
