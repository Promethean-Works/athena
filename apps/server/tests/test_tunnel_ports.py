"""Port mappings on the Tailscale address, against a faked `tailscale`."""

import json
import subprocess
from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient

from athena.tunnel import tailscale

HOST = "box.tail1234.ts.net"


class FakeTailscale:
    """Keeps a serve config the way the CLI does, and records the commands."""

    def __init__(self) -> None:
        self.config: dict = {
            "TCP": {"443": {"HTTPS": True}},
            "Web": {f"{HOST}:443": {"Handlers": {"/": {"Proxy": "http://127.0.0.1:80"}}}},
            "AllowFunnel": {f"{HOST}:443": True},
        }
        self.commands: list[list[str]] = []
        self.fail: str | None = None

    def run(self, args: list[str], timeout: float) -> subprocess.CompletedProcess[str]:
        if args == ["serve", "status", "--json"]:
            return subprocess.CompletedProcess(args, 0, json.dumps(self.config), "")
        self.commands.append(args)
        if self.fail:
            return subprocess.CompletedProcess(args, 1, "", self.fail)
        flag = next(a for a in args if a.startswith(("--http", "--tcp")))
        kind, port = flag[2:].split("=")
        key = f"{HOST}:{port}"
        if args[-1] == "off":
            del self.config["TCP"][port]
            self.config["Web"].pop(key, None)
            self.config["AllowFunnel"].pop(key, None)
        else:
            self.config["TCP"][port] = {kind.upper(): True}
            self.config["Web"][key] = {"Handlers": {"/": {"Proxy": args[-1]}}}
            if args[0] == "funnel":
                self.config["AllowFunnel"][key] = True
        return subprocess.CompletedProcess(args, 0, "", "")


@pytest.fixture
def fake(monkeypatch: pytest.MonkeyPatch) -> FakeTailscale:
    fake = FakeTailscale()
    monkeypatch.setattr(tailscale, "_run", fake.run)
    return fake


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(make_app(tmp_path)) as c:
        yield signed_in(c)


def add(client: TestClient, port: int, local_port: int, public: bool = False):
    body = {"port": port, "local_port": local_port, "public": public}
    return client.post("/api/tunnel/ports", json=body)


def test_a_tailnet_port_and_a_public_one(client: TestClient, fake: FakeTailscale) -> None:
    assert client.get("/api/tunnel/ports").json() == [], "Athena's own 443 isn't listed"
    assert add(client, 9120, 9120).status_code == 200
    body = add(client, 8443, 9120, public=True).json()
    assert fake.commands == [
        ["serve", "--bg", "--http=9120", "http://127.0.0.1:9120"],
        ["funnel", "--bg", "--https=8443", "http://127.0.0.1:9120"],
    ]
    assert [(m["port"], m["public"], m["url"]) for m in body] == [
        (8443, True, f"https://{HOST}:8443"),
        (9120, False, f"http://{HOST}:9120"),
    ]

    assert client.delete("/api/tunnel/ports/8443").status_code == 200
    assert client.delete("/api/tunnel/ports/9120").json() == []
    assert fake.commands[-2:] == [
        ["funnel", "--https=8443", "off"],
        ["serve", "--http=9120", "off"],
    ]


def test_ports_that_are_refused(client: TestClient, fake: FakeTailscale) -> None:
    assert add(client, 9120, 9120, public=True).status_code == 422, "Funnel can't"
    assert add(client, 443, 9120).status_code == 409
    assert add(client, client.app.state.settings.port, 9120).status_code == 409
    add(client, 9000, 1)
    assert add(client, 9000, 2).status_code == 409, "not overwritten"
    assert client.delete("/api/tunnel/ports/443").status_code == 404
    assert len(fake.commands) == 1


def test_tailscales_answer_is_shown(client: TestClient, fake: FakeTailscale) -> None:
    fake.fail = "Access denied: serve config denied"
    res = add(client, 9120, 9120)
    assert (res.status_code, res.json()["detail"]) == (502, fake.fail)


def test_only_admins(client: TestClient, fake: FakeTailscale) -> None:
    with client.app.state.db.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE users SET is_admin = 0")
    assert client.get("/api/tunnel/ports").status_code == 403
    assert add(client, 9120, 9120).status_code == 403
    assert client.delete("/api/tunnel/ports/9120").status_code == 403
    assert fake.commands == []
