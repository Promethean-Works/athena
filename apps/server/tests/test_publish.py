"""A Cloudflare subdomain per app, against a faked Cloudflare API."""

import asyncio
import time
from pathlib import Path

import pytest
from conftest import make_app, signed_in
from fastapi.testclient import TestClient
from sqlmodel import Session

from athena.api import publish as api_publish
from athena.db.models import App, PublicHostname
from athena.tunnel import cloudflare_api, get_provider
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
        self.tunnels = {"home": "t"}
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
            zones = [{"id": "z", "name": "example.com"}, {"id": "z2", "name": "other.org"}]
            found = [z for z in zones if query.get("name", z["name"]) == z["name"]]
            return [{**z, "account": {"id": "a"}} for z in found]
        if kind == "cfd_tunnel":
            if path.endswith("/token"):
                return "run-token"
            if method == "POST":
                self.tunnels[body["name"]] = f"t{len(self.tunnels)}"
                return {"id": self.tunnels[body["name"]]}
            found = self.tunnels.get(query["name"])
            return [{"id": found}] if found else []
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
        if method in ("PUT", "PATCH"):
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
    system = client.get("/api/settings/system").json()
    system["tunnel_enabled"] = True
    assert client.put("/api/settings/system", json=system).status_code == 200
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


def set_up_from_athena(client: TestClient, **body) -> None:
    body = {"domain": "example.com", "api_token": "cf-api-secret", **body}
    res = client.put("/api/publish", json=body)
    assert res.status_code == 200, res.text


def create_tunnel(client: TestClient, name: str = "athena-mac") -> dict:
    res = client.post("/api/publish/tunnel", json={"name": name})
    assert res.status_code == 202, res.text
    for _ in range(100):
        job = client.get(f"/api/jobs/{res.json()['id']}").json()
        if job["status"] != "running":
            return job
        time.sleep(0.05)
    raise AssertionError("job didn't finish")


@pytest.fixture
def cloudflared(monkeypatch: pytest.MonkeyPatch) -> list[dict]:
    """The provider without a binary: what it was started with."""
    started: list[dict] = []
    provider = get_provider("tunnel.cloudflare")

    async def start(job, config):
        started.append(config.provider_config)
        return f"https://{config.provider_config['domain']}"

    monkeypatch.setattr(api_publish, "find_binary", lambda name: "/bin/cloudflared")
    monkeypatch.setattr(provider, "start", start)
    return started


def test_lists_the_domains(client: TestClient, cf: FakeCloudflare) -> None:
    assert client.get("/api/publish/zones").status_code == 409, "no token yet"
    set_up_from_athena(client)
    assert client.get("/api/publish/zones").json() == ["example.com", "other.org"]


@pytest.mark.parametrize(
    ("fmt", "athena", "app"),
    [
        ("dot", "athena.mac.example.com", "hermes.mac.example.com"),
        ("dash", "athena-mac.example.com", "hermes-mac.example.com"),
    ],
)
def test_base_domain_formats(
    client: TestClient, cf: FakeCloudflare, cloudflared: list, fmt: str, athena: str, app: str
) -> None:
    set_up_from_athena(client, base="Mac", format=fmt, emails=["me@x.io"])
    job = create_tunnel(client)
    assert job["status"] == "succeeded", job
    assert "run-token" not in str(job)
    assert cf.tunnels["athena-mac"] == "t1"
    assert cloudflared[0]["api_token"] == "run-token"
    assert cloudflared[0]["domain"] == athena

    out = client.get("/api/publish").json()
    assert (out["athena_url"], out["apps"], out["missing"]) == (f"https://{athena}", [], [])
    rule = next(r for r in cf.config["ingress"] if r.get("hostname") == athena)
    assert rule["service"].startswith("http://127.0.0.1:")
    assert cf.access == {}, "Athena signs people in itself"

    assert publish(client).json()["apps"][0]["hostname"] == app
    assert publish(client, "athena").status_code == 409


def test_changing_the_domain_moves_athena(
    client: TestClient, cf: FakeCloudflare, cloudflared: list
) -> None:
    set_up_from_athena(client)
    assert create_tunnel(client)["status"] == "succeeded"
    set_up_from_athena(client, domain="other.org")
    assert create_tunnel(client)["status"] == "succeeded", "the same tunnel is reused"
    both = ["mine.example.com", "athena.example.com", "athena.other.org", None]
    assert cf.hosts() == both, "the old address works until it's removed"
    out = client.get("/api/publish").json()
    assert out["athena_url"] == "https://athena.other.org"
    assert out["old_athena_urls"] == ["https://athena.example.com"]
    assert client.delete("/api/publish/athena/athena.other.org").status_code == 409, "in use"
    assert client.delete("/api/publish/athena/mine.example.com").status_code == 404
    assert client.delete("/api/publish/athena/athena.example.com").status_code == 200
    names = sorted(r["name"] for r in cf.records.values())
    assert names == ["athena.other.org", "taken.example.com"]


def test_setup_leaves_other_peoples_things_alone(
    client: TestClient, cf: FakeCloudflare, cloudflared: list
) -> None:
    set_up_from_athena(client)
    job = create_tunnel(client, "home")
    assert job["status"] == "failed" and "already has a tunnel" in str(job)
    cf.records["r1"] = {"id": "r1", "name": "athena.example.com"}
    job = create_tunnel(client)
    assert job["status"] == "failed" and "didn't make it" in str(job)
    assert list(cf.records) == ["r0", "r1"] and cloudflared == []


def test_a_new_tunnel_takes_the_record_with_it(
    client: TestClient, cf: FakeCloudflare, cloudflared: list
) -> None:
    set_up_from_athena(client)
    assert create_tunnel(client, "one")["status"] == "succeeded"
    assert create_tunnel(client, "two")["status"] == "succeeded"
    record = next(r for r in cf.records.values() if r["name"] == "athena.example.com")
    assert record["content"] == f"{cf.tunnels['two']}.cfargotunnel.com"
    assert create_tunnel(client, "one")["status"] == "succeeded", "both are Athena's"


def test_a_failed_setup_keeps_the_working_tunnel(
    client: TestClient, cf: FakeCloudflare, cloudflared: list
) -> None:
    set_up(client)
    cf.records["r1"] = {"id": "r1", "name": "athena.example.com"}
    before = client.get("/api/settings/system").json()["tunnel_config"]
    assert create_tunnel(client, "new")["status"] == "failed"
    after = client.get("/api/settings/system").json()["tunnel_config"]
    assert after == {**before, "tunnel_ids": cf.tunnels["new"]}
    del cf.records["r1"]
    assert create_tunnel(client, "new")["status"] == "succeeded", "its own tunnel, again"


def test_an_address_can_be_removed_with_remote_access_elsewhere(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    assert publish(client).status_code == 200
    res = client.put("/api/tunnel/config", json={"provider": "tailscale"})
    assert res.status_code == 200
    assert publish(client).status_code == 409
    assert client.delete("/api/publish/apps/hermes").status_code == 200
    assert cf.access == {} and list(cf.records) == ["r0"]


def switch(client: TestClient, on: bool, **extra):
    return client.put("/api/publish", json={"publish_all": on, **extra})


def add_app(client: TestClient, name: str, port: int = 9121) -> None:
    body = {"name": name, "target": f"http://localhost:{port}"}
    assert client.post("/api/apps/custom", json=body).status_code in (200, 201)


def published(client: TestClient) -> dict[str, tuple[str, bool]]:
    apps = client.get("/api/publish").json()["apps"]
    return {a["app"]: (a["hostname"], a["protected"]) for a in apps}


def test_publish_every_app(client: TestClient, cf: FakeCloudflare) -> None:
    set_up(client)
    add_app(client, "my_wiki")
    assert published(client) == {}, "off by default"
    assert switch(client, True).status_code == 200
    assert published(client) == {
        "hermes": ("hermes.example.com", True),
        "my_wiki": ("my-wiki.example.com", True),
    }

    # Protection applies to what the switch made.
    assert switch(client, True, protect_all=False).status_code == 200
    assert {p for _, p in published(client).values()} == {False}
    assert cf.access == {}

    # One removed by hand stays out, until it's published by hand again.
    assert client.delete("/api/publish/apps/hermes").status_code == 200
    assert switch(client, True).status_code == 200
    assert list(published(client)) == ["my_wiki"]
    assert publish(client, protect=False).status_code == 200

    # Off: only what the switch made goes.
    assert switch(client, False).status_code == 200
    assert list(published(client)) == ["hermes"]
    assert cf.hosts() == ["mine.example.com", "hermes.example.com", None]


def test_publish_every_app_reports_what_it_could_not(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    cf.records["r1"] = {"id": "r1", "name": "hermes.example.com"}
    add_app(client, "wiki")
    error = switch(client, True).json()["error"]
    assert error.startswith("hermes:") and "didn't make it" in error
    assert list(published(client)) == ["wiki"]


def test_publish_every_app_needs_someone_who_may_sign_in(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    client.put("/api/publish", json={"emails": []})
    assert switch(client, True).status_code == 409
    assert switch(client, True, protect_all=False).status_code == 200
    assert client.put("/api/publish", json={"protect_all": True}).status_code == 409


def test_setting_up_the_tunnel_publishes_the_apps_at_once(
    client: TestClient, cf: FakeCloudflare, cloudflared: list
) -> None:
    set_up_from_athena(client, emails=["me@x.io"])
    system = client.get("/api/settings/system").json()
    system["tunnel_enabled"] = True
    assert client.put("/api/settings/system", json=system).status_code == 200
    assert switch(client, True).status_code == 200
    assert published(client) == {}, "no tunnel yet"
    assert create_tunnel(client)["status"] == "succeeded"
    assert list(published(client)) == ["hermes"]


def test_apps_left_out_beforehand_are_never_published(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    add_app(client, "wiki")
    assert switch(client, True, excluded=["hermes"]).status_code == 200
    assert list(published(client)) == ["wiki"]
    assert not any("hermes" in str(w) for w in cf.records.values())


def test_an_email_update_that_fails_does_not_keep_apps_public(
    client: TestClient, cf: FakeCloudflare, monkeypatch: pytest.MonkeyPatch
) -> None:
    set_up(client)
    assert switch(client, True).status_code == 200
    publisher = client.app.state.publisher

    async def broken() -> None:
        raise CloudflareError("Cloudflare: gone")

    monkeypatch.setattr(publisher, "set_emails", broken)
    assert switch(client, False, emails=["other@x.io"]).status_code == 502
    assert published(client) == {}


def test_a_removal_that_fails_is_retried_and_does_not_stop_the_others(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    add_app(client, "wiki")
    assert switch(client, True, protect_all=False).status_code == 200
    stuck = next(r for r in cf.records.values() if r["name"] == "hermes.example.com")
    real = cf.call

    def call(token, method, path, body=None, **query):
        if method == "DELETE" and path.endswith(stuck["id"]):
            raise CloudflareError("Cloudflare: busy")
        return real(token, method, path, body, **query)

    cf_patch = pytest.MonkeyPatch()
    cf_patch.setattr(cloudflare_api, "call", call)
    res = switch(client, False)
    assert "busy" in res.json()["error"]
    assert list(published(client)) == ["hermes"], "the other one is down"
    assert asyncio.run(client.app.state.publisher.needs_sync())
    cf_patch.undo()
    asyncio.run(client.app.state.publisher.sync())
    assert published(client) == {}


def test_a_half_made_address_is_never_routed(client: TestClient, cf: FakeCloudflare) -> None:
    set_up(client)
    with Session(client.app.state.db.engine) as session:
        session.add(PublicHostname(hostname="hermes.example.com", app_name="hermes"))
        session.commit()
    asyncio.run(client.app.state.publisher.sync())
    assert cf.hosts() == ["mine.example.com", None]
    assert published(client) == {}


def test_nothing_is_published_with_remote_access_off(
    client: TestClient, cf: FakeCloudflare
) -> None:
    set_up(client)
    system = client.get("/api/settings/system").json()
    system["tunnel_enabled"] = False
    assert client.put("/api/settings/system", json=system).status_code == 200
    assert switch(client, True).status_code == 200
    assert published(client) == {}
