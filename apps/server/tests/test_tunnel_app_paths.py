"""Tunnel path-based routing for apps: auto-create on install, set via API."""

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
from athena.db import Database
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


def test_set_and_remove_app_tunnel_path(client: TestClient) -> None:
    settings_file = client.app.state.settings_file
    db = Database(settings_file.path.parent / "athena.db")

    with Session(db.engine) as session:
        session.add(App(name="home-assistant", source="compose", kind="compose"))
        session.commit()

    res = client.put("/api/apps/home-assistant/tunnel-path", json={"path": "/home-assistant"})
    assert res.status_code == 200, res.text
    assert res.json()["tunnel_path"] == "/home-assistant"

    res = client.put("/api/apps/home-assistant/tunnel-path", json={"path": None})
    assert res.status_code == 200, res.text
    assert res.json()["tunnel_path"] is None


def test_app_tunnel_path_rejects_collisions(client: TestClient) -> None:
    settings_file = client.app.state.settings_file
    db = Database(settings_file.path.parent / "athena.db")

    with Session(db.engine) as session:
        session.add(App(name="app-a", source="compose", kind="compose"))
        session.add(App(name="app-b", source="compose", kind="compose"))
        session.commit()

    res = client.put("/api/apps/app-a/tunnel-path", json={"path": "/shared"})
    assert res.status_code == 200, res.text
    res = client.put("/api/apps/app-b/tunnel-path", json={"path": "/shared"})
    assert res.status_code == 409, res.text


def test_auto_assign_tunnel_path_for_compose_app(client: TestClient) -> None:
    """Every new app (not just catalog apps) gets /apps/<name> auto-assigned."""
    res = client.post("/api/apps", json={"name": "transmission", "compose": COMPOSE})
    assert res.status_code == 202, res.text
    wait(client, res.json()["id"])

    app = client.get("/api/apps/transmission").json()
    assert app["tunnel_path"] == "/apps/transmission"


def test_auto_assign_skips_on_collision(client: TestClient) -> None:
    """An app whose /apps/<name> path is already used keeps no auto-assigned path."""
    settings_file = client.app.state.settings_file
    db = Database(settings_file.path.parent / "athena.db")
    with Session(db.engine) as session:
        session.add(
            App(name="other", source="compose", kind="compose", tunnel_path="/apps/transmission")
        )
        session.commit()

    client.post("/api/apps", json={"name": "transmission", "compose": COMPOSE})
    app = client.get("/api/apps/transmission").json()
    assert app["tunnel_path"] is None


def test_custom_app_create(client: TestClient) -> None:
    """A local service Athena doesn't control can be registered at a path."""
    res = client.post(
        "/api/apps/custom",
        json={
            "name": "home-assistant",
            "path": "/home-assistant",
            "target": "http://localhost:8123",
        },
    )
    assert res.status_code == 201, res.text
    body = res.json()
    assert body["name"] == "home-assistant"
    assert body["source"] == "custom"
    assert body["kind"] == "command"
    assert body["tunnel_path"] == "/home-assistant"
    assert body["target"] == "http://localhost:8123"

    apps = client.get("/api/apps").json()
    assert any(a["name"] == "home-assistant" for a in apps)


def test_custom_app_rejects_invalid(client: TestClient) -> None:
    """Duplicate names, reserved/colliding paths and bad targets are rejected."""
    client.post(
        "/api/apps/custom",
        json={
            "name": "home-assistant",
            "path": "/home-assistant",
            "target": "http://localhost:8123",
        },
    )

    res = client.post(
        "/api/apps/custom",
        json={"name": "home-assistant", "path": "/other", "target": "http://localhost:8124"},
    )
    assert res.status_code == 409, res.text  # duplicate name

    res = client.post(
        "/api/apps/custom", json={"name": "x", "path": "/api", "target": "http://localhost:1"}
    )
    assert res.status_code == 409, res.text  # reserved path

    res = client.post(
        "/api/apps/custom",
        json={"name": "app-b", "path": "/home-assistant", "target": "http://localhost:2"},
    )
    assert res.status_code == 409, res.text  # path collision with home-assistant

    res = client.post("/api/apps/custom", json={"name": "x", "path": "/x", "target": "not-a-url"})
    assert res.status_code == 422, res.text  # bad target
