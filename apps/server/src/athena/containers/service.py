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


class ImageOut(BaseModel):
    id: str
    repo_tags: list[str]
    size: int
    created: datetime | None


class ImageError(RuntimeError):
    pass


class ImageNotFoundError(ImageError):
    pass


IMAGE_REF = r"^[A-Za-z0-9][A-Za-z0-9_.:/-]{0,254}$"
_IMAGE_REF_RE = re.compile(IMAGE_REF)


def check_image(ref: str) -> str:
    if not _IMAGE_REF_RE.match(ref):
        raise ImageNotFoundError(f"Invalid image reference: {ref!r}")
    return ref


def list_images(runtime: Runtime) -> list[ImageOut]:
    try:
        images = runtime.client().image.list()
    except DockerException as exc:
        raise ImageError(_message(exc)) from exc
    out: list[ImageOut] = []
    for img in images:
        out.append(
            ImageOut(
                id=img.id[:12],
                repo_tags=img.repo_tags or [],
                size=img.size or 0,
                created=img.created,
            )
        )
    return sorted(out, key=lambda i: (i.repo_tags[0] if i.repo_tags else "~",))


def pull_image(runtime: Runtime, ref: str) -> ImageOut:
    try:
        img = runtime.client().image.pull(ref)
    except DockerException as exc:
        raise ImageError(_message(exc)) from exc
    return ImageOut(
        id=img.id[:12],
        repo_tags=img.repo_tags or [ref],
        size=img.size or 0,
        created=img.created,
    )


def remove_image(runtime: Runtime, ref: str, force: bool = False) -> None:
    try:
        runtime.client().image.remove(check_image(ref), force=force)
    except DockerException as exc:
        raise ImageError(_message(exc)) from exc


def prune_images(runtime: Runtime) -> int:
    try:
        return runtime.client().image.prune()
    except DockerException as exc:
        raise ImageError(_message(exc)) from exc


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


class ContainerError(RuntimeError):
    pass


class ContainerNotFoundError(ContainerError):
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
        {
            "start": containers.start,
            "stop": containers.stop,
            "restart": containers.restart,
            "pause": containers.pause,
            "unpause": containers.unpause,
            "kill": containers.kill,
        }[action](check_ref(ref))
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
    return VolumeOut(
        name=v.name,
        driver=v.driver or driver,
        mountpoint=v.mountpoint or "",
        scope=v.scope or "local",
    )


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
