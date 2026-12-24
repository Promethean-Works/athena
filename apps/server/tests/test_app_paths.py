"""Where apps are served by Caddy: a path on install, and custom apps."""

import sys
import time
from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fake_probe import FakeProbe
from fastapi.testclient import TestClient
from sqlmodel import Session

from athena.api import apps as apps_api
from athena.api.containers import ContainerOut
from athena.api.containers import service as containers_service
from athena.caddy.manager import CaddyManager
from athena.caddy.routes import VIA_HEADER
from athena.db.models import App
from athena.platform.detect import detect
from athena.platform.store import CapabilityStore

COMPOSE = 'services:\n  web:\n    image: nginx:1.29\n    ports:\n      - "8080:80"\n'


def wait(client: TestClient, job_id: str) -> dict:
    for _ in range(100):
        job = client.get(f"/api/jobs/{job_id}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("job didn't finish")


SAMPLE = ContainerOut(
    id="abc123def456",
    name="web",
    image="nginx:1.29",
    state="running",
    exit_code=None,
    created=None,
    started_at=None,
    ports=[],
    project=None,
    service=None,
)


@pytest.fixture
def client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setattr("athena.containers.runtime.shutil.which", lambda b: f"/usr/bin/{b}")
    monkeypatch.setattr(containers_service, "list_containers", lambda rt: [])
    probe = FakeProbe(
        os="darwin",
        home_dir=Path("/Users/me"),
        binaries={"colima": "/opt/homebrew/bin/colima"},
        engines={"unix:///Users/me/.colima/default/docker.sock": "29.5.2"},
    )
    store = CapabilityStore(detector=lambda: detect(probe))
    monkeypatch.setattr(
        apps_api,
        "compose",
        lambda runtime, name, path, *args: [sys.executable, "-c", f"print('compose {args[0]}')"],
    )
    with TestClient(make_app(tmp_path, store=store)) as c:
        yield signed_in(c)


def test_new_app_gets_a_path(client: TestClient) -> None:
    """Every new app (not just catalog apps) gets /apps/<name>."""
    res = client.post("/api/apps", json={"name": "transmission", "compose": COMPOSE})
    assert res.status_code == 202, res.text
    wait(client, res.json()["id"])
    app = client.get("/api/apps/transmission").json()
    assert app["caddy_path"] == "/apps/transmission"
    assert app["open_path"] is None, "Caddy isn't running, so there's nothing to open there"


def test_new_app_gets_the_next_free_path(client: TestClient) -> None:
    with Session(client.app.state.db.engine) as session:
        session.add(App(name="other", caddy_path="/apps/transmission"))
        session.commit()
    client.post("/api/apps", json={"name": "transmission", "compose": COMPOSE})
    app = client.get("/api/apps/transmission").json()
    assert app["caddy_path"] == "/apps/transmission-2"


def test_open_path_while_caddy_runs(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    client.post("/api/apps/custom", json={"name": "ha", "target": "http://localhost:1"})
    monkeypatch.setattr(CaddyManager, "serving", True)
    app = client.get("/api/apps").json()[0]
    assert app["open_path"] == "/apps/ha/"
    assert app["open_port"] == client.app.state.settings.port + 1
    app = client.get("/api/apps", headers={VIA_HEADER: "1"}).json()[0]
    assert (app["open_path"], app["open_port"]) == ("/apps/ha/", None)


CUSTOM = {"name": "home-assistant", "path": "/home", "target": "http://localhost:8123/"}


def test_custom_app(client: TestClient) -> None:
    """A service Athena doesn't run is served under /apps/ like any other."""
    res = client.post("/api/apps/custom", json=CUSTOM)
    assert res.status_code == 201, res.text
    body = res.json()
    assert (body["source"], body["status"]) == ("custom", "external")
    assert body["caddy_path"] == "/apps/home"
    assert body["target"] == "http://localhost:8123"
    assert client.get("/api/apps/home-assistant").json()["compose"] == ""
    assert client.post("/api/apps/home-assistant/start").status_code == 409


def test_custom_app_rejects_invalid(client: TestClient) -> None:
    client.post("/api/apps/custom", json=CUSTOM)
    for change, code in [
        ({}, 409),  # the name is taken
        ({"name": "b"}, 409),  # so is the path
        ({"name": "b", "path": "view"}, 422),
        ({"name": "b", "path": "b", "target": "not-a-url"}, 422),
        ({"name": "b", "path": "b", "target": "http://x\n}"}, 422),
    ]:
        assert client.post("/api/apps/custom", json=CUSTOM | change).status_code == code, change


def test_custom_app_can_be_removed(client: TestClient) -> None:
    """There's no compose project to take down, which made removing one fail."""
    client.post("/api/apps/custom", json=CUSTOM)
    assert client.delete("/api/apps/custom/home-assistant").status_code == 204
    client.post("/api/apps/custom", json=CUSTOM)
    job = wait(client, client.delete("/api/apps/home-assistant").json()["id"])
    assert job["status"] == "succeeded"
    assert client.get("/api/apps").json() == []


def test_custom_delete_refuses_apps_athena_runs(client: TestClient) -> None:
    with Session(client.app.state.db.engine) as session:
        session.add(App(name="mine"))
        session.commit()
    assert client.delete("/api/apps/custom/mine").status_code == 409
