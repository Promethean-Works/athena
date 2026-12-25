"""A Cloudflare subdomain per app, against a faked Cloudflare API."""

from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient
from sqlmodel import Session

from athena.db.models import App
from athena.tunnel import cloudflare_api
from athena.tunnel.cloudflare_api import CloudflareError


class FakeCloudflare:
    def __init__(self) -> None:
        self.records = {"r0": {"id": "r0", "name": "taken.example.com"}}
        self.access: dict[str, dict] = {}
        self.config = {
            "warp-routing": {"enabled": False},
            "ingress": [
                {"hostname": "mine.example.com", "service": "http://localhost:5"},
                {"service": "http_status:404"},
            ],
        }
        self.writes: list[str] = []
        self.fail: str | None = None
        self.next = 0

    def call(self, token, method, path, body=None, **query):
        assert token == "cf-api-secret"
        kind = next(
            k
            for k in ("dns_records", "configurations", "access/apps", "cfd_tunnel", "zones")
            if k in path
        )
        if method != "GET":
            if self.fail == kind and method == "POST":
                raise CloudflareError("Cloudflare: not allowed")
            self.writes.append(f"{method} {kind}")
        if kind == "zones":
            return [{"id": "z", "account": {"id": "a"}}]
        if kind == "cfd_tunnel":
            return [{"id": "t"}]
        if kind == "configurations":
            if method == "PUT":
                self.config = body["config"]
            return {"source": "cloudflare", "config": self.config}
        store = self.records if kind == "dns_records" else self.access
        if method == "GET":
            return [v for v in store.values() if not query or v["name"] == query["name"]]
        if method == "DELETE":
            del store[path.rsplit("/", 1)[1]]
            return {}
        if method == "PUT":
            store[path.rsplit("/", 1)[1]].update(body)
            return {}
        self.next += 1
        store[f"id{self.next}"] = {**body, "id": f"id{self.next}"}
        return store[f"id{self.next}"]

    def hosts(self) -> list[str | None]:
        return [r.get("hostname") for r in self.config["ingress"]]


@pytest.fixture
def cf(monkeypatch: pytest.MonkeyPatch) -> FakeCloudflare:
    fake = FakeCloudflare()
    monkeypatch.setattr(cloudflare_api, "call", fake.call)
    return fake


@pytest.fixture
def client(tmp_path: Path):
    with TestClient(make_app(tmp_path)) as c:
        signed_in(c)
        with Session(c.app.state.db.engine) as session:
            session.add(App(name="hermes", target="http://localhost:9120"))
            session.commit()
        yield c


def set_up(client: TestClient) -> None:
    config = {"quick_tunnel": False, "tunnel_name": "home", "domain": "athena.example.com"}
    body = {"provider": "cloudflare", "config": config}
    assert client.put("/api/tunnel/config", json=body).status_code == 200
    body = {"domain": "Example.com", "emails": ["me@x.io"], "api_token": "cf-api-secret"}
    res = client.put("/api/publish", json=body)
    assert res.status_code == 200, res.text
    assert "cf-api-secret" not in res.text
    assert res.json()["missing"] == []


def publish(client: TestClient, subdomain: str = "hermes", **extra):
    return client.put("/api/publish/apps/hermes", json={"subdomain": subdomain, **extra})


def test_publish_then_remove(client: TestClient, cf: FakeCloudflare) -> None:
    set_up(client)
    body = publish(client).json()
    assert body["apps"] == [
        {
            "app": "hermes",
            "hostname": "hermes.example.com",
            "url": "https://hermes.example.com",
            "protected": True,
        }
    ]
    assert cf.writes == ["POST access/apps", "PUT configurations", "POST dns_records"]
    assert cf.hosts() == ["mine.example.com", "hermes.example.com", None]
    assert cf.config["warp-routing"] == {"enabled": False}
    record = next(r for r in cf.records.values() if r["name"] == "hermes.example.com")
    assert record["content"] == "t.cfargotunnel.com" and record["proxied"]

    cf.writes.clear()
    assert client.delete("/api/publish/apps/hermes").json()["apps"] == []
    assert cf.writes == ["DELETE dns_records", "PUT configurations", "DELETE access/apps"]
    assert cf.hosts() == ["mine.example.com", None]
    assert list(cf.records) == ["r0"] and cf.access == {}


def test_a_failure_half_way_leaves_nothing(client: TestClient, cf: FakeCloudflare) -> None:
    set_up(client)
    cf.fail = "dns_records"
    res = publish(client)
    assert (res.status_code, res.json()["detail"]) == (502, "Cloudflare: not allowed")
    assert cf.access == {} and cf.hosts() == ["mine.example.com", None]
    assert client.get("/api/publish").json()["apps"] == []


def test_saving_the_tunnel_form_keeps_the_domain(client: TestClient, cf: FakeCloudflare) -> None:
    set_up(client)
    body = {"config": {"quick_tunnel": False, "tunnel_name": "home", "publish_domain": "x.org"}}
    assert client.put("/api/tunnel/config", json=body).status_code == 200
    after = client.get("/api/publish").json()
    assert (after["domain"], after["emails"], after["token_set"]) == (
        "example.com",
        ["me@x.io"],
        True,
    )


def test_refused(client: TestClient, cf: FakeCloudflare) -> None:
    assert publish(client).status_code == 409, "not set up"
    set_up(client)
    for label in ("taken", "mine", "athena", "a.b", "-x", "a b"):
        assert publish(client, label).status_code == 409, label
    assert cf.writes == []
    client.put("/api/publish", json={"emails": []})
    assert publish(client).status_code == 409, "no one could sign in"
    assert publish(client, protect=False).status_code == 200
    assert cf.access == {}
    assert client.put("/api/publish", json={"domain": "other.com"}).status_code == 409


def test_an_uninstalled_app_is_taken_down(client: TestClient, cf: FakeCloudflare) -> None:
    import time

    set_up(client)
    publish(client)
    assert client.delete("/api/apps/custom/hermes").status_code == 204
    deadline = time.monotonic() + 5
    while client.get("/api/publish").json()["apps"] and time.monotonic() < deadline:
        time.sleep(0.02)
    assert client.get("/api/publish").json()["apps"] == []
    assert cf.hosts() == ["mine.example.com", None] and list(cf.records) == ["r0"]


def test_only_admins(client: TestClient, cf: FakeCloudflare) -> None:
    with client.app.state.db.engine.begin() as conn:
        conn.exec_driver_sql("UPDATE users SET is_admin = 0")
    assert client.get("/api/publish").status_code == 403
    assert publish(client).status_code == 403
    assert cf.writes == []
