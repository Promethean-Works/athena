"""Recreate a container without losing its settings or data.

The new container is created from the old one's inspect JSON. The old one is renamed and
stopped, never removed, until the new one is up; any failure puts it back.
Blocking: call from a worker thread.
"""

import contextlib
import copy
import posixpath
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote

from athena.containers.engine import Engine, EngineError
from athena.containers.service import (
    PROJECT_LABEL,
    ContainerError,
    ContainerNotFoundError,
    check_ref,
)

SWARM_LABEL = "com.docker.swarm.service.id"
SETTLE_SECONDS = 3.0

# Inspect's `Config` holds the image's defaults too. These are dropped when they match the
# old image, so that a new image brings its own.
_FROM_IMAGE = (
    "Cmd",
    "Entrypoint",
    "WorkingDir",
    "User",
    "ExposedPorts",
    "Volumes",
    "Healthcheck",
    "StopSignal",
)
_ENDPOINT_KEYS = ("IPAMConfig", "Links", "Aliases", "DriverOpts", "GwPriority", "MacAddress")


def _derived_mac(endpoint: dict[str, Any]) -> bool:
    """Engines before 28 build the MAC from the IP; keeping it could duplicate it later."""
    ip, mac = endpoint.get("IPAddress"), (endpoint.get("MacAddress") or "").lower()
    if not ip or not mac:
        return False
    return mac == "02:42:" + ":".join(f"{int(part):02x}" for part in ip.split("."))


class RecreateRefusedError(ContainerError):
    """This container can't be recreated safely. Nothing was changed."""


@dataclass
class ContainerSpec:
    """Everything needed to create a container again, as the Engine API spells it."""

    id: str
    name: str
    image: str
    config: dict[str, Any]
    host_config: dict[str, Any]
    networks: dict[str, dict[str, Any]]
    """Endpoint settings by network name, the primary network first."""
    running: bool
    platform: str
    """The current image's platform ("linux/amd64"), so a pull doesn't switch it."""


def _inspect(engine: Engine, ref: str) -> dict[str, Any]:
    try:
        return engine.request("GET", f"/containers/{quote(check_ref(ref), safe='')}/json")
    except EngineError as exc:
        if exc.status == 404:
            raise ContainerNotFoundError(f"No container {ref!r}") from exc
        raise ContainerError(str(exc)) from exc


def image_exists(engine: Engine, image: str) -> bool:
    try:
        engine.request("GET", f"/images/{quote(image, safe='/:@')}/json")
    except EngineError as exc:
        if exc.status == 404:
            return False
        raise ContainerError(str(exc)) from exc
    return True


def _without_image_defaults(config: dict[str, Any], image: dict[str, Any]) -> None:
    # The daemon doesn't add the image's Cmd to an entrypoint the user set, so keep both.
    own_entrypoint = bool(config.get("Entrypoint")) and config["Entrypoint"] != image.get(
        "Entrypoint"
    )
    for key in _FROM_IMAGE:
        if key == "Cmd" and own_entrypoint:
            continue
        if key in config and config[key] == image.get(key):
            del config[key]
    defaults = set(image.get("Env") or [])
    config["Env"] = [e for e in config.get("Env") or [] if e not in defaults]
    labels = image.get("Labels") or {}
    config["Labels"] = {
        k: v for k, v in (config.get("Labels") or {}).items() if k not in labels or labels[k] != v
    }


def split_bind(bind: str) -> tuple[str, str, str]:
    """(source, target, options) of "source:target[:options]".

    A Windows source has its own colon ("C:\\data").
    """
    parts = bind.split(":")
    options = ""
    if len(parts) > 2 and not parts[-1].startswith("/"):
        options = parts.pop()
    return ":".join(parts[:-1]), parts[-1], options


def _keep_volumes(host_config: dict[str, Any], mounts: list[dict[str, Any]]) -> None:
    """Name every volume, or anonymous ones would be replaced by new, empty volumes."""
    binds: list[str] = list(host_config.get("Binds") or [])
    covered: set[str] = set()
    for bind in binds:
        covered.add(posixpath.normpath(split_bind(bind)[1]))
    by_target = {
        posixpath.normpath(m["Destination"]): m for m in mounts if m.get("Type") == "volume"
    }
    for mount in host_config.get("Mounts") or []:
        target = posixpath.normpath(mount.get("Target") or "/")
        covered.add(target)
        if mount.get("Type") == "volume" and not mount.get("Source") and target in by_target:
            mount["Source"] = by_target[target]["Name"]
    for target, mount in by_target.items():
        if target not in covered:
            binds.append(f"{mount['Name']}:{target}" + ("" if mount.get("RW", True) else ":ro"))
    # A folder inherited with --volumes-from is listed nowhere else.
    if host_config.get("VolumesFrom"):
        for mount in mounts:
            target = posixpath.normpath(mount["Destination"])
            if mount.get("Type") == "bind" and target not in covered:
                options = [] if mount.get("RW", True) else ["ro"]
                if mount.get("Propagation") not in (None, "", "rprivate"):
                    options.append(mount["Propagation"])
                suffix = f":{','.join(options)}" if options else ""
                binds.append(f"{mount['Source']}:{target}{suffix}")
    host_config["Binds"] = binds


def read_spec(engine: Engine, ref: str) -> ContainerSpec:
    """The container's full settings. Raises if recreating it wouldn't be safe."""
    data = _inspect(engine, ref)
    name = data["Name"].lstrip("/")
    config = copy.deepcopy(data["Config"])
    host_config = copy.deepcopy(data["HostConfig"])
    labels = config.get("Labels") or {}

    if project := labels.get(PROJECT_LABEL):
        raise RecreateRefusedError(
            f"{name} belongs to the compose project {project}. Change it in the app's "
            "compose file instead."
        )
    if SWARM_LABEL in labels:
        raise RecreateRefusedError(f"{name} is managed by Docker Swarm")
    if host_config.get("AutoRemove"):
        raise RecreateRefusedError(
            f"{name} removes itself when it stops (--rm), so it can't be restored on failure"
        )
    refs = (f"container:{data['Id']}", f"container:{name}")
    for other in engine.request("GET", "/containers/json?all=1"):
        if other["Id"] == data["Id"]:
            continue
        # Only inspect says who shares a PID or IPC namespace.
        try:
            theirs = _inspect(engine, other["Id"])["HostConfig"]
        except ContainerNotFoundError:
            continue  # gone since the list, so it shares nothing
        if any(theirs.get(k) in refs for k in ("NetworkMode", "PidMode", "IpcMode")):
            user = other["Names"][0].lstrip("/")
            raise RecreateRefusedError(f"{user} shares {name}'s network or processes")

    short_id = data["Id"][:12]
    mode = host_config.get("NetworkMode") or ""
    if config.get("Hostname") == short_id:
        del config["Hostname"]
    if mode == "host" or mode.startswith("container:"):
        for key in ("Hostname", "Domainname", "MacAddress"):
            config.pop(key, None)
    if mode.startswith("container:"):
        config.pop("ExposedPorts", None)

    try:
        image = engine.request("GET", f"/images/{quote(data['Image'], safe=':')}/json")
    except EngineError as exc:
        raise RecreateRefusedError(
            f"Can't read {name}'s current image, so its own settings can't be told apart: {exc}"
        ) from exc
    _without_image_defaults(config, image.get("Config") or {})
    platform = "/".join(p for p in (image.get("Os"), image.get("Architecture")) if p)
    if platform and image.get("Variant"):
        platform += f"/{image['Variant']}"

    _keep_volumes(host_config, data.get("Mounts") or [])
    if links := host_config.get("Links"):
        # Inspect says "/db:/web/alias"; create wants "db:alias".
        host_config["Links"] = [
            f"{source.lstrip('/')}:{alias.rsplit('/', 1)[-1]}"
            for source, alias in (link.split(":", 1) for link in links)
        ]

    networks: dict[str, dict[str, Any]] = {}
    if mode != "host" and not mode.startswith("container:"):
        attached = (data.get("NetworkSettings") or {}).get("Networks") or {}
        attached = {n: e for n, e in attached.items() if n != "none"}
        primary = "bridge" if mode in ("", "default") else mode
        # NetworkMode still names a network that was detached later: don't reattach it.
        if primary not in attached:
            primary = next(iter(sorted(attached)), "none")
            host_config["NetworkMode"] = primary
        for network in sorted(attached, key=lambda n: n != primary):
            current = attached[network] or {}
            endpoint = {k: v for k, v in current.items() if k in _ENDPOINT_KEYS and v}
            if "Aliases" in endpoint:
                endpoint["Aliases"] = [a for a in endpoint["Aliases"] if a != short_id]
            if _derived_mac(current):
                endpoint.pop("MacAddress", None)
            if network == "bridge":
                endpoint = {}  # the default bridge accepts no endpoint settings
            networks[network] = endpoint

    state = data.get("State") or {}
    return ContainerSpec(
        id=data["Id"],
        name=name,
        image=config.get("Image") or data["Image"],
        config=config,
        host_config=host_config,
        networks=networks,
        running=bool(state.get("Running")),
        platform=platform,
    )


def _create(engine: Engine, spec: ContainerSpec, image: str) -> str:
    body: dict[str, Any] = {**spec.config, "Image": image, "HostConfig": spec.host_config}
    # One network at create time and the rest afterwards: engines before API 1.44
    # (Docker 24 and older) accept only one.
    networks = list(spec.networks.items())
    if networks:
        body["NetworkingConfig"] = {"EndpointsConfig": dict(networks[:1])}
    return engine.request("POST", f"/containers/create?name={quote(spec.name, safe='')}", body)[
        "Id"
    ]


def _start_and_check(engine: Engine, new_id: str, sleep: Callable[[float], None]) -> None:
    engine.request("POST", f"/containers/{new_id}/start")
    sleep(SETTLE_SECONDS)
    data = _inspect(engine, new_id)
    state = data["State"]
    # A restart policy can show "running" between two crashes, hence the count.
    if not state.get("Running") or state.get("Restarting") or data.get("RestartCount"):
        raise EngineError(f"The new container stopped (exit code {state.get('ExitCode')})")


def _restore(engine: Engine, spec: ContainerSpec, new_id: str | None) -> list[str]:
    """Put the old container back. Every step is tried; returns what failed."""
    failures: list[str] = []

    def step(method: str, path: str) -> None:
        try:
            engine.request(method, path)
        except EngineError as exc:
            failures.append(str(exc))

    if new_id is None:
        # The daemon may have created it even though the reply was lost.
        with contextlib.suppress(ContainerError):
            found = _inspect(engine, spec.name)["Id"]
            new_id = found if found != spec.id else None
    if new_id:
        step("DELETE", f"/containers/{new_id}?force=1")
    with contextlib.suppress(ContainerError):
        if _inspect(engine, spec.id)["Name"].lstrip("/") != spec.name:
            step("POST", f"/containers/{spec.id}/rename?name={quote(spec.name, safe='')}")
    if spec.running:
        step("POST", f"/containers/{spec.id}/start")  # 304 if it never stopped
    return failures


def recreate(
    engine: Engine,
    ref: str,
    image: str | None = None,
    log: Callable[[str], None] = lambda _: None,
    sleep: Callable[[float], None] = time.sleep,
    change: Callable[[ContainerSpec], None] | None = None,
) -> str:
    """Replace a container with a new one with the same settings. Returns the new id.

    The image must already be present. If anything fails, the old container is put back
    under its name, running if it was, and `ContainerError` is raised.
    """
    spec = read_spec(engine, ref)
    if change:
        change(spec)
    old = spec.id
    spare = f"{spec.name}-athena-old-{old[:6]}"
    new_id: str | None = None
    try:
        engine.request("POST", f"/containers/{old}/rename?name={quote(spare, safe='')}")
        if spec.running:
            log(f"Stopping {spec.name}")
            engine.request("POST", f"/containers/{old}/stop")
        log(f"Creating the new {spec.name}")
        new_id = _create(engine, spec, image or spec.image)
        for network, endpoint in list(spec.networks.items())[1:]:
            engine.request(
                "POST",
                f"/networks/{quote(network, safe='')}/connect",
                {"Container": new_id, "EndpointConfig": endpoint},
            )
        if spec.running:
            log(f"Starting {spec.name}")
            _start_and_check(engine, new_id, sleep)
    except Exception as exc:
        log(f"Failed, restoring the old container: {exc}")
        if failures := _restore(engine, spec, new_id):
            raise ContainerError(
                f"{exc}. Restoring also failed ({'; '.join(failures)}); the old container "
                f"still exists, look for {spare} or {spec.name}."
            ) from exc
        raise ContainerError(f"{exc}. {spec.name} was left as it was.") from exc

    try:
        # Never `v=1`: the new container uses the same volumes.
        engine.request("DELETE", f"/containers/{old}")
    except EngineError as exc:
        log(f"Done, but the old container {spare} couldn't be removed: {exc}")
    return new_id


def create(engine: Engine, spec: ContainerSpec, log: Callable[[str], None] = lambda _: None) -> str:
    """Create a container, and start it if `spec.running`. Returns its id.

    One that can't start is removed, so the same name can be tried again.
    """
    log(f"Creating {spec.name}")
    new_id = _create(engine, spec, spec.image)
    if spec.running:
        log(f"Starting {spec.name}")
        try:
            engine.request("POST", f"/containers/{new_id}/start")
        except EngineError:
            # `v=1` drops only the anonymous volumes made just now; named ones stay.
            with contextlib.suppress(EngineError):
                engine.request("DELETE", f"/containers/{new_id}?force=1&v=1")
            raise
    return new_id
