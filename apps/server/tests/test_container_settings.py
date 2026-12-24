"""Changing a container's settings touches only what was changed."""

import os
import shutil
import subprocess
import uuid
from pathlib import Path
from typing import Any

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient
from pydantic import ValidationError
from test_recreate import OLD, FakeEngine, inspected

from athena.api import containers as api_containers
from athena.containers import recreate, settings
from athena.containers.engine import Engine
from athena.containers.runtime import Runtime, RuntimeUnavailableError, runtime_from
from athena.platform.detect import detect


def spec_of(data: dict[str, Any]) -> recreate.ContainerSpec:
    return recreate.read_spec(FakeEngine(data), "web")  # pyright: ignore[reportArgumentType]


def test_read_lists_what_was_set_on_the_container() -> None:
    read = settings.read(spec_of(inspected()))
    assert read.restart_policy == "unless-stopped"
    assert [(e.key, e.value) for e in read.env] == [("TOKEN", "abc")]  # not the image's PATH
    assert read.labels == {"mine": "yes"}
    assert (read.memory, read.cpus, read.user) == (268435456, 0, "1000")


def test_unchanged_values_are_not_applied() -> None:
    spec = spec_of(inspected())
    wanted = settings.ContainerSettingsIn(**settings.read(spec).model_dump())
    assert settings.changed(spec, wanted).model_fields_set == set()


def test_apply_writes_changes_and_clears_conflicting_limits() -> None:
    data = inspected()
    data["HostConfig"].update(MemorySwap=536870912, MemoryReservation=200_000_000, CpuQuota=5000)
    spec = spec_of(data)
    settings.apply(
        spec,
        settings.ContainerSettingsIn(
            env=[settings.EnvVar(key="A", value="b=c")],
            labels={},
            memory=64 * 1024 * 1024,
            cpus=1.5,
            user="",
        ),
    )
    host = spec.host_config
    assert spec.config["Env"] == ["A=b=c"] and spec.config["Labels"] == {}
    assert "User" not in spec.config
    assert (host["Memory"], host["MemorySwap"], host["MemoryReservation"]) == (67108864, 0, 0)
    assert (host["NanoCpus"], host["CpuQuota"]) == (1_500_000_000, 0)
    assert host["Binds"] and host["CapAdd"] == ["NET_ADMIN"]  # everything else stays


@pytest.mark.parametrize(
    "bad",
    [
        {"image": "-x"},
        {"name": "a b"},
        {"memory": 1024},
        {"cpus": -1},
        {"env": [{"key": "A=B", "value": ""}]},
        {"env": [{"key": "A", "value": "1"}, {"key": "A", "value": "2"}]},
        {"labels": {"com.docker.compose.project": "x"}},
    ],
)
def test_invalid_changes_are_rejected(bad: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        settings.ContainerSettingsIn(**bad)


@pytest.fixture
def web(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[TestClient, FakeEngine]:
    app = make_app(tmp_path)
    app.dependency_overrides[api_containers.get_runtime] = lambda: Runtime("docker", ("docker",))
    engine = FakeEngine(inspected())
    monkeypatch.setattr(api_containers, "Engine", lambda runtime: engine)
    monkeypatch.setattr(recreate, "SETTLE_SECONDS", 0)
    return signed_in(TestClient(app)), engine


def test_routes(web: tuple[TestClient, FakeEngine]) -> None:
    client, _ = web
    out = client.get("/api/containers/web/settings").json()
    assert out["editable"] and out["settings"]["name"] == "web"

    assert client.patch("/api/containers/web/settings", json={}).status_code == 400
    taken = client.patch("/api/containers/web/settings", json={"name": OLD})
    assert taken.status_code == 409

    response = client.patch("/api/containers/web/settings", json={"env": []})
    assert response.status_code == 202, response.text
    with client.app.state.db.engine.connect() as conn:
        row = conn.exec_driver_sql(
            "SELECT target, detail FROM audit_log WHERE action='container.settings'"
        ).one()
    assert tuple(row) == ("web", "env")  # names of the fields, never values


def test_compose_containers_are_not_editable(web: tuple[TestClient, FakeEngine]) -> None:
    client, engine = web
    engine.data = inspected(Config={"Labels": {"com.docker.compose.project": "blog"}})
    out = client.get("/api/containers/web/settings").json()
    assert out["editable"] is False and "blog" in out["reason"] and out["settings"] is None
    assert client.patch("/api/containers/web/settings", json={"user": "1"}).status_code == 409


# ---------------------------------------------------------------- real engine (opt-in)


def _real_runtime() -> Runtime | None:
    if os.environ.get("ATHENA_DOCKER_TESTS") != "1" or not shutil.which("docker"):
        return None
    try:
        return runtime_from(detect().get("containers"))
    except RuntimeUnavailableError:
        return None


@pytest.mark.skipif(
    _real_runtime() is None, reason="set ATHENA_DOCKER_TESTS=1 with a running engine"
)
def test_real_settings_change() -> None:
    rt = _real_runtime()
    assert rt is not None
    engine = Engine(rt)
    name = f"athena-test-{uuid.uuid4().hex[:8]}"
    subprocess.run(
        rt.command(
            "run",
            "-d",
            "--name",
            name,
            "--memory",
            "64m",
            "--env",
            "A=1",
            "busybox:1.37",
            "sleep",
            "300",
        ),
        check=True,
        capture_output=True,
    )
    try:
        change = settings.ContainerSettingsIn(
            env=[settings.EnvVar(key="B", value="2")],
            labels={"mine": "yes"},
            memory=128 * 1024 * 1024,
            cpus=0.5,
            user="1000",
            restart_policy="on-failure",
        )
        recreate.recreate(engine, name, change=lambda spec: settings.apply(spec, change))
        after = settings.read(recreate.read_spec(engine, name))
        assert [(e.key, e.value) for e in after.env] == [("B", "2")]
        assert after.labels == {"mine": "yes"}
        assert (after.memory, after.cpus, after.user) == (134217728, 0.5, "1000")
        assert after.restart_policy == "on-failure"
    finally:
        subprocess.run(rt.command("rm", "-f", name), capture_output=True)


@pytest.mark.parametrize(("swap", "expected"), [(-1, -1), (268435456, 67108864), (536870912, 0)])
def test_a_new_memory_limit_keeps_the_swap_choice(swap: int, expected: int) -> None:
    data = inspected()
    data["HostConfig"]["MemorySwap"] = swap
    spec = spec_of(data)
    settings.apply(spec, settings.ContainerSettingsIn(memory=64 * 1024 * 1024))
    assert spec.host_config["MemorySwap"] == expected


def test_bare_env_entries_and_other_docker_labels_survive() -> None:
    data = inspected()
    data["Config"]["Env"] = ["PATH=/bin", "UNSET_ME"]
    spec = spec_of(data)
    settings.apply(
        spec,
        settings.ContainerSettingsIn(
            env=[settings.EnvVar(key="UNSET_ME", value=""), settings.EnvVar(key="A", value="")],
            labels={"com.docker.desktop.x": "1"},
        ),
    )
    assert spec.config["Env"] == ["UNSET_ME", "A="]
    assert spec.config["Labels"] == {"com.docker.desktop.x": "1"}
