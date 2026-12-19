"""Tunnel path-based routing for apps: auto-create on install, set via API."""

import sys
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

    res = client.put(
        "/api/apps/home-assistant/tunnel-path", json={"path": "/home-assistant"}
    )
    assert res.status_code == 200, res.text
    assert res.json()["tunnel_path"] == "/home-assistant"

    res = client.put(
        "/api/apps/home-assistant/tunnel-path", json={"path": None}
    )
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
