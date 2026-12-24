"""Container operations on top of a `Runtime`. Blocking: call from a worker thread."""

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

Action = Literal["start", "stop", "restart", "pause", "unpause", "kill"]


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


class ContainerNetworkOut(BaseModel):
    name: str
    ip_address: str | None


class ContainerDetailsOut(ContainerOut):
    command: list[str]
    """Entrypoint followed by its arguments."""
    restart_policy: str
    """no, always, unless-stopped or on-failure."""
    restart_count: int
    health: str | None
    """starting, healthy or unhealthy; None without a healthcheck."""
    networks: list[ContainerNetworkOut]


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


def container_details(runtime: Runtime, ref: str) -> ContainerDetailsOut:
    try:
        c = runtime.client().container.inspect(check_ref(ref))
        health = c.state.health
        restart = c.host_config.restart_policy
        return ContainerDetailsOut(
            **to_out(c).model_dump(),
            command=[*(c.config.entrypoint or []), *(c.config.cmd or [])],
            restart_policy=(restart and restart.name) or "no",
            restart_count=c.restart_count or 0,
            health=health.status if health else None,
            networks=[
                ContainerNetworkOut(name=name, ip_address=endpoint.ip_address or None)
                for name, endpoint in sorted((c.network_settings.networks or {}).items())
            ],
        )
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc


def act(runtime: Runtime, ref: str, action: Action) -> ContainerOut:
    containers = runtime.client().container
    run = {
        "start": containers.start,
        "stop": containers.stop,
        "restart": containers.restart,
        "pause": containers.pause,
        "unpause": containers.unpause,
        "kill": containers.kill,
    }[action]
    try:
        run(check_ref(ref))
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


def create_network(
    runtime: Runtime, name: str, driver: str = "bridge", subnet: str | None = None
) -> NetworkOut:
    try:
        resp = runtime.client().network.create(name, driver=driver, subnet=subnet)
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc
    return NetworkOut(id=resp.id[:12], name=name, driver=driver, scope="local", containers=[])


def attached_networks(runtime: Runtime, ref: str) -> list[str]:
    try:
        c = runtime.client().container.inspect(check_ref(ref))
    except NoSuchContainer as exc:
        raise ContainerNotFoundError(f"No container {ref!r}") from exc
    except DockerException as exc:
        raise ContainerError(_message(exc)) from exc
    return list((c.network_settings.networks or {}).keys())


def attach_network(runtime: Runtime, container_ref: str, network_ref: str) -> None:
    try:
        runtime.client().network.connect(check_network(network_ref), check_ref(container_ref))
    except DockerException as exc:
        raise NetworkError(_message(exc)) from exc


def detach_network(runtime: Runtime, container_ref: str, network_ref: str) -> None:
    try:
        runtime.client().network.disconnect(
            check_network(network_ref), check_ref(container_ref), force=True
        )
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
                mountpoint=str(v.mountpoint or ""),
                scope=v.scope or "local",
            )
        )
    return sorted(out, key=lambda v: v.name)


def create_volume(runtime: Runtime, name: str, driver: str = "local") -> VolumeOut:
    try:
        v = runtime.client().volume.create(name, driver=driver)
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc
    return VolumeOut(
        name=v.name,
        driver=v.driver or driver,
        mountpoint=str(v.mountpoint or ""),
        scope=v.scope or "local",
    )


def remove_volume(runtime: Runtime, ref: str) -> None:
    try:
        runtime.client().volume.remove(check_volume(ref))
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc


def prune_volumes(runtime: Runtime) -> int:
    """Remove unused anonymous volumes and return how many went."""
    try:
        volumes = runtime.client().volume
        before = len(volumes.list())
        volumes.prune()
        return max(0, before - len(volumes.list()))
    except DockerException as exc:
        raise VolumeError(_message(exc)) from exc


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


def stack_containers(runtime: Runtime, project: str) -> list[ContainerOut]:
    found = [c for c in list_containers(runtime) if c.project == project]
    if not found:
        raise ContainerNotFoundError(f"No containers in the project {project!r}")
    return found


def stack_action(runtime: Runtime, project: str, action: Action) -> list[ContainerOut]:
    """Start, stop or restart all containers of a compose project.

    One that fails doesn't stop the others; the failures are reported together.
    """
    out: list[ContainerOut] = []
    failed: list[str] = []
    for c in stack_containers(runtime, project):
        try:
            out.append(act(runtime, c.id, action))
        except ContainerError as exc:
            failed.append(f"{c.name}: {exc}")
    if failed:
        raise ContainerError("; ".join(failed))
    return out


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
