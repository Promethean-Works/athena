"""Container operations on top of a `Runtime`. Blocking: call from a worker thread."""

import contextlib
import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel
from python_on_whales import Container
from python_on_whales.exceptions import DockerException, NoSuchContainer

from athena.containers.runtime import Runtime

# Container ids and names: never let a value that starts with "-" reach the CLI as a flag.
CONTAINER_REF = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$"
_REF_RE = re.compile(CONTAINER_REF)

PROJECT_LABEL = "com.docker.compose.project"
SERVICE_LABEL = "com.docker.compose.service"

Action = Literal["start", "stop", "restart"]


class ContainerOut(BaseModel):
    id: str
    name: str
    image: str
    state: str
    """running, exited, paused, created, restarting or dead."""
    exit_code: int | None
    created: datetime | None
    started_at: datetime | None
    ports: list[str]
    """Published ports, e.g. "8080→80/tcp"."""
    project: str | None
    """Compose project, if the container belongs to one."""
    service: str | None


class ContainerError(RuntimeError):
    pass


class ContainerNotFoundError(ContainerError):
    pass
class NetworkOut(BaseModel):
    id: str
    name: str
    driver: str
    scope: str
    containers: list[str]
    """Container names attached to this network."""


class NetworkError(RuntimeError):
    pass


class NetworkNotFoundError(NetworkError):
    pass


class NetworkOut(BaseModel):
    id: str
    name: str
    driver: str
    scope: str
    containers: list[str]
    """Container names attached to this network."""


class NetworkError(RuntimeError):
    pass


class NetworkNotFoundError(NetworkError):
    pass


def check_ref(ref: str) -> str:
    if not _REF_RE.match(ref):
        raise ContainerNotFoundError(f"Invalid container reference: {ref!r}")
    return ref


def _ports(container: Container) -> list[str]:
    published: list[str] = []
    for private, bindings in sorted((container.network_settings.ports or {}).items()):
        for binding in bindings or []:
            host_port = binding.get("HostPort")
            if host_port and f"{host_port}→{private}" not in published:
                published.append(f"{host_port}→{private}")
    return published


def to_out(container: Container) -> ContainerOut:
    labels = container.config.labels or {}
    state = container.state
    started = state.started_at if state.running else None
    return ContainerOut(
        id=container.id[:12],
        name=container.name.lstrip("/"),
        image=container.config.image or "",
        state=state.status or "unknown",
        exit_code=None if state.running else state.exit_code,
        created=container.created,
        started_at=started,
        ports=_ports(container),
        project=labels.get(PROJECT_LABEL),
        service=labels.get(SERVICE_LABEL),
    )


def list_containers(runtime: Runtime) -> list[ContainerOut]:
    try:
        containers = runtime.client().container.list(all=True)
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    return sorted((to_out(c) for c in containers), key=lambda c: (c.project or "~", c.name))


def get_container(runtime: Runtime, ref: str) -> ContainerOut:
    try:
        return to_out(runtime.client().container.inspect(check_ref(ref)))
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc


def act(runtime: Runtime, ref: str, action: Action) -> ContainerOut:
    containers = runtime.client().container
    try:
        {"start": containers.start, "stop": containers.stop, "restart": containers.restart}[action](
            check_ref(ref)
        )
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    return get_container(runtime, ref)


def remove(runtime: Runtime, ref: str, force: bool) -> None:
    try:
        runtime.client().container.remove(check_ref(ref), force=force)
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc


NETWORK_REF = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$"
_NETWORK_REF_RE = re.compile(NETWORK_REF)


def check_network(ref: str) -> str:
    if not _NETWORK_REF_RE.match(ref):
        raise NetworkNotFoundError(f"Invalid network reference: {ref!r}")
    return ref


def list_networks(runtime: Runtime) -> list[NetworkOut]:
    try:
        networks = runtime.client().network.list()
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc
    out: list[NetworkOut] = []
    for n in networks:
        try:
            inspected = runtime.client().network.inspect(n.id)
        except DockerException:
            inspected = n
        containers = []
<<<<<<< HEAD
        for c in (getattr(inspected, "containers", None) or {}).values() if isinstance(getattr(inspected, "containers", None), dict) else []:
=======
        for c in (
            (getattr(inspected, "containers", None) or {}).values()
            if isinstance(getattr(inspected, "containers", None), dict)
            else []
        ):
>>>>>>> origin/main
            name = getattr(c, "name", None)
            if name:
                containers.append(name)
        out.append(
            NetworkOut(
                id=n.id[:12],
                name=n.name,
                driver=n.driver or "bridge",
                scope=n.scope or "local",
                containers=sorted(containers),
            )
        )
    return sorted(out, key=lambda n: n.name)


<<<<<<< HEAD
def create_network(runtime: Runtime, name: str, driver: str = "bridge", subnet: str | None = None) -> NetworkOut:
    from python_on_whales import utils as whales_utils
=======
def create_network(
    runtime: Runtime, name: str, driver: str = "bridge", subnet: str | None = None
) -> NetworkOut:
>>>>>>> origin/main

    kwargs = {"driver": driver, "check_duplicate": True}
    if subnet:
        kwargs["ipam"] = {"Config": [{"Subnet": subnet}]}
    try:
        resp = runtime.client().network.create(name, **kwargs)
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc
    return NetworkOut(id=resp.id[:12], name=name, driver=driver, scope="local", containers=[])


def remove_network(runtime: Runtime, ref: str) -> None:
    try:
        net = runtime.client().network.inspect(check_network(ref))
    except DockerException as exc:
        raise NetworkNotFoundError(f"No network {ref!r}") from exc
    # Cosmos behavior: detach a single attached container before removing.
    containers = getattr(net, "containers", None)
    if isinstance(containers, dict) and len(containers) == 1:
        for cid in containers:
<<<<<<< HEAD
            try:
                runtime.client().network.disconnect(ref, cid, force=True)
            except DockerException:
                pass
=======
            with contextlib.suppress(DockerException):
                runtime.client().network.disconnect(ref, cid, force=True)
>>>>>>> origin/main
    try:
        runtime.client().network.remove(check_network(ref))
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc


def container_networks(runtime: Runtime, ref: str) -> tuple[list[NetworkOut], list[str]]:
    all_nets = list_networks(runtime)
    try:
        c = runtime.client().container.inspect(check_ref(ref))
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    attached = list((c.network_settings.networks or {}).keys())
    return all_nets, attached


def attach_network(runtime: Runtime, container_ref: str, network_ref: str) -> None:
    try:
        runtime.client().network.connect(check_network(network_ref), check_ref(container_ref))
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc


def detach_network(runtime: Runtime, container_ref: str, network_ref: str) -> None:
    try:
<<<<<<< HEAD
        runtime.client().network.disconnect(check_network(network_ref), check_ref(container_ref), force=True)
=======
        runtime.client().network.disconnect(
            check_network(network_ref), check_ref(container_ref), force=True
        )
>>>>>>> origin/main
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc


class VolumeOut(BaseModel):
    name: str
    driver: str
    mountpoint: str
    scope: str


class VolumeError(RuntimeError):
    pass


class VolumeNotFoundError(VolumeError):
    pass


VOLUME_REF = r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,254}$"
_VOLUME_REF_RE = re.compile(VOLUME_REF)


def check_volume(ref: str) -> str:
    if not _VOLUME_REF_RE.match(ref):
        raise VolumeNotFoundError(f"Invalid volume reference: {ref!r}")
    return ref


def list_volumes(runtime: Runtime) -> list[VolumeOut]:
    try:
        volumes = runtime.client().volume.list()
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc
    out: list[VolumeOut] = []
    for v in volumes:
        out.append(
            VolumeOut(
                name=v.name,
                driver=v.driver or "local",
                mountpoint=v.mountpoint or "",
                scope=v.scope or "local",
            )
        )
    return sorted(out, key=lambda v: v.name)


def create_volume(runtime: Runtime, name: str, driver: str = "local") -> VolumeOut:
    try:
        v = runtime.client().volume.create(name, driver=driver)
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc
<<<<<<< HEAD
    return VolumeOut(name=v.name, driver=v.driver or driver, mountpoint=v.mountpoint or "", scope=v.scope or "local")
=======
    return VolumeOut(
        name=v.name,
        driver=v.driver or driver,
        mountpoint=v.mountpoint or "",
        scope=v.scope or "local",
    )
>>>>>>> origin/main


def remove_volume(runtime: Runtime, ref: str, force: bool = False) -> None:
    try:
        runtime.client().volume.remove(check_volume(ref), force=force)
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc


def prune_volumes(runtime: Runtime) -> int:
    try:
        return runtime.client().volume.prune()
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc


class StackOut(BaseModel):
    name: str
    containers: list[ContainerOut]
    """All containers belonging to this compose project."""
    status: str
    """running if any container is running, stopped if all stopped, mixed otherwise."""


<<<<<<< HEAD
=======
class ContainerStatsOut(BaseModel):
    name: str
    cpu_percentage: float
    memory_used: int
    memory_limit: int
    memory_percentage: float
    net_download: int
    net_upload: int
    block_read: int
    block_write: int


>>>>>>> origin/main
def list_stacks(runtime: Runtime) -> list[StackOut]:
    all_containers = list_containers(runtime)
    by_project: dict[str, list[ContainerOut]] = {}
    for c in all_containers:
        if c.project:
            by_project.setdefault(c.project, []).append(c)
    out: list[StackOut] = []
    for name, containers in by_project.items():
        running = any(c.state == "running" for c in containers)
        stopped = all(c.state in ("exited", "dead", "created") for c in containers)
        status = "running" if running else ("stopped" if stopped else "mixed")
        out.append(StackOut(name=name, containers=containers, status=status))
    return sorted(out, key=lambda s: s.name)


def stack_action(runtime: Runtime, project: str, action: Action) -> list[ContainerOut]:
    """Start/stop/restart all containers in a compose project."""
    out: list[ContainerOut] = []
    for c in list_containers(runtime):
        if c.project == project:
            out.append(act(runtime, c.id, action))
    return out


<<<<<<< HEAD
=======
def container_stats(runtime: Runtime, ref: str | None = None) -> list[ContainerStatsOut]:
    try:
        stats = (
            runtime.client().container.stats(all=True)
            if ref is None
            else runtime.client().container.stats(ref)
        )
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    out: list[ContainerStatsOut] = []
    for s in stats:
        if ref is not None and s.container_name.lstrip("/") != ref and s.container_id[:12] != ref:
            continue
        out.append(
            ContainerStatsOut(
                name=s.container_name.lstrip("/"),
                cpu_percentage=s.cpu_percentage,
                memory_used=s.memory_used,
                memory_limit=s.memory_limit,
                memory_percentage=s.memory_percentage,
                net_download=s.net_download,
                net_upload=s.net_upload,
                block_read=s.block_read,
                block_write=s.block_write,
            )
        )
    return out


def run_container(
    runtime: Runtime,
    image: str,
    name: str | None = None,
    ports: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
    networks: list[str] | None = None,
    detach: bool = True,
) -> ContainerOut:
    kwargs = {"detach": detach}
    if name:
        kwargs["name"] = name
    if ports:
        kwargs["publish"] = [(h, c) for c, h in ports.items()]
    if env:
        kwargs["envs"] = env
    if networks:
        kwargs["networks"] = networks
    try:
        container = runtime.client().container.run(image, **kwargs)
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    return to_out(container)


def recreate_container(runtime: Runtime, ref: str, image: str | None = None) -> ContainerOut:
    """Stop, remove and recreate a container (Cosmos recreate/update)."""
    try:
        c = runtime.client().container.inspect(check_ref(ref))
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    name = c.name.lstrip("/")
    img = image or c.config.image
    # extract ports
    ports: dict[str, str] = {}
    for priv, bindings in (c.network_settings.ports or {}).items():
        for b in bindings or []:
            hp = b.get("HostPort")
            if hp:
                ports[priv] = hp
    # extract env
    env: dict[str, str] = {}
    for e in c.config.env or []:
        if "=" in e:
            k, v = e.split("=", 1)
            env[k] = v
    # extract networks
    networks = list((c.network_settings.networks or {}).keys())
    # remove old
    with contextlib.suppress(DockerException):
        runtime.client().container.remove(check_ref(ref), force=True)
    return run_container(runtime, img, name=name, ports=ports, env=env, networks=networks)


def update_container(runtime: Runtime, ref: str) -> ContainerOut:
    """Pull the latest image and recreate the container (Cosmos update)."""
    try:
        c = runtime.client().container.inspect(check_ref(ref))
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    image = c.config.image
    # pull latest
    with contextlib.suppress(DockerException):
        runtime.client().image.pull(image)
    return recreate_container(runtime, ref, image=image)


>>>>>>> origin/main
def _logs_text(runtime: Runtime, ref: str, tail: int | None) -> str:
    try:
        text = runtime.client().container.logs(check_ref(ref), tail=tail, timestamps=False)
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    return str(text)


def logs(runtime: Runtime, ref: str, tail: int) -> list[str]:
    return _logs_text(runtime, ref, tail).splitlines()


def full_logs(runtime: Runtime, ref: str) -> str:
    """The container's complete log output (no tail limit)."""
    return _logs_text(runtime, ref, None)


def follow_logs_command(runtime: Runtime, ref: str, tail: int) -> list[str]:
    return runtime.command("logs", "--follow", "--tail", str(tail), check_ref(ref))


def _message(exc: DockerException) -> str:
    stderr = (getattr(exc, "stderr", None) or "").strip()
    return stderr.splitlines()[-1] if stderr else str(exc).strip().splitlines()[0]
