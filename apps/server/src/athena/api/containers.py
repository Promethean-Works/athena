"""Containers on the detected runtime. All routes need a session (see main.py)."""

import asyncio
import contextlib
import json
import os
import signal
import subprocess
import sys
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, status
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from athena import audit
from athena.api.jobs import SSE_HEADERS
from athena.auth.deps import Authed, DbSession
from athena.containers import service
from athena.containers.installers import RuntimeOption, options_for, plan_install, run_plan
from athena.containers.runtime import (
    Runtime,
    RuntimeUnavailableError,
    runtime_from,
    start_command,
)
from athena.containers.service import (
    CONTAINER_REF,
    NETWORK_REF,
    VOLUME_REF,
    ContainerError,
    ContainerNotFoundError,
    ContainerOut,
<<<<<<< HEAD
    NETWORK_REF,
    NetworkOut,
    VOLUME_REF,
=======
    ContainerStatsOut,
    NetworkOut,
>>>>>>> origin/main
    VolumeOut,
)
from athena.jobs import Job, JobManager, JobOut, run_or_fail
from athena.packages.base import command_env, resolve
from athena.platform.store import CapabilityStore

router = APIRouter(prefix="/containers", tags=["containers"])

ContainerRef = Annotated[str, Path(pattern=CONTAINER_REF, max_length=255)]
NetworkRef = Annotated[str, Path(pattern=NETWORK_REF, max_length=255)]


def _require_admin(user: Authed) -> None:
    if not user.user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only admins can do this")


async def get_runtime(request: Request) -> Runtime:
    store: CapabilityStore = request.app.state.capabilities
    manifest = await store.get()
    try:
        return runtime_from(manifest.get("containers"))
    except RuntimeUnavailableError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


RuntimeDep = Annotated[Runtime, Depends(get_runtime)]


async def _call(fn, *args):
    """Run a blocking container call in a thread, mapping errors to HTTP."""
    try:
        return await asyncio.to_thread(fn, *args)
    except ContainerNotFoundError as exc:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(exc)) from exc
    except ContainerError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(exc)) from exc


@router.get("", operation_id="listContainers")
async def list_containers(runtime: RuntimeDep) -> list[ContainerOut]:
    return await _call(service.list_containers, runtime)


# ---------------------------------------------------------------- stats


@router.get("/stats", operation_id="listContainerStats")
async def list_container_stats(runtime: RuntimeDep) -> list[ContainerStatsOut]:
    return await _call(service.container_stats, runtime)


@router.get("/{ref}", operation_id="getContainer")
async def get_container(ref: ContainerRef, runtime: RuntimeDep) -> ContainerOut:
    return await _call(service.get_container, runtime, ref)


@router.get("/{ref}/stats", operation_id="getContainerStats")
async def get_container_stats(ref: ContainerRef, runtime: RuntimeDep) -> list[ContainerStatsOut]:
    return await _call(service.container_stats, runtime, ref)


async def _act(
    ref: str, action: service.Action, runtime: Runtime, user: Authed, db: DbSession
) -> ContainerOut:
    result = await _call(service.act, runtime, ref, action)
    audit.record(db, user.user.username, f"container.{action}", result.name)
    return result


@router.post("/{ref}/start", operation_id="startContainer")
async def start_container(
    ref: ContainerRef, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    return await _act(ref, "start", runtime, user, db)


@router.post("/{ref}/stop", operation_id="stopContainer")
async def stop_container(
    ref: ContainerRef, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    return await _act(ref, "stop", runtime, user, db)


@router.post("/{ref}/restart", operation_id="restartContainer")
async def restart_container(
    ref: ContainerRef, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    return await _act(ref, "restart", runtime, user, db)


@router.delete("/{ref}", operation_id="removeContainer", status_code=status.HTTP_204_NO_CONTENT)
async def remove_container(
    ref: ContainerRef,
    runtime: RuntimeDep,
    user: Authed,
    db: DbSession,
    force: bool = False,
) -> None:
    name = (await _call(service.get_container, runtime, ref)).name
    await _call(service.remove, runtime, ref, force)
    audit.record(db, user.user.username, "container.remove", name, "forced" if force else None)


class LogsOut(BaseModel):
    lines: list[str]


@router.get("/{ref}/logs", operation_id="getContainerLogs")
async def get_logs(
    ref: ContainerRef,
    runtime: RuntimeDep,
    tail: Annotated[int, Query(ge=1, le=10_000)] = 200,
) -> LogsOut:
    return LogsOut(lines=await _call(service.logs, runtime, ref, tail))


@router.get(
    "/{ref}/logs/download",
    operation_id="downloadContainerLogs",
    response_class=Response,
    responses={200: {"content": {"text/plain": {}}}},
)
async def download_logs(
    ref: ContainerRef,
    runtime: RuntimeDep,
) -> Response:
    """The container's complete log as a downloadable text file."""
    text = await _call(service.full_logs, runtime, ref)
    return Response(
        text,
        media_type="text/plain",
        headers={"Content-Disposition": f'attachment; filename="{ref}.log"'},
    )


@router.get(
    "/{ref}/logs/stream",
    operation_id="streamContainerLogs",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}}},
)
async def stream_logs(
    ref: ContainerRef,
    runtime: RuntimeDep,
    tail: Annotated[int, Query(ge=0, le=10_000)] = 200,
) -> StreamingResponse:
    """Server-Sent Events: one `log` event per line, following new output until disconnect."""
    await _call(service.get_container, runtime, ref)  # 404 before opening the stream
    argv = service.follow_logs_command(runtime, ref, tail)

    async def events() -> AsyncIterator[str]:
        proc = await asyncio.create_subprocess_exec(
            *argv,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
            stdin=asyncio.subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            # POSIX: give `docker logs -f` its own process group so killing it doesn't
            # leave orphaned child processes behind (and won't affect the server).
            start_new_session=sys.platform != "win32",
        )
        try:
            assert proc.stdout is not None
            async for raw in proc.stdout:
                line = raw.decode(errors="replace").rstrip("\r\n")
                yield f"event: log\ndata: {json.dumps(line)}\n\n"
            yield "event: end\ndata: {}\n\n"
        finally:
            # The client went away (or the container stopped): kill the whole process group
            # so `docker logs -f` leaves no orphaned children behind.
            if proc.returncode is None:
                if sys.platform == "win32":
                    with contextlib.suppress(ProcessLookupError):
                        proc.kill()
                else:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
                await proc.wait()

    return StreamingResponse(events(), media_type="text/event-stream", headers=SSE_HEADERS)


# ---------------------------------------------------------------- networks


class NetworkCreateIn(BaseModel):
    name: Annotated[str, Field(pattern=NETWORK_REF, min_length=1, max_length=255)]
    driver: str = "bridge"
    subnet: str | None = None


@router.get("/networks", operation_id="listContainerNetworks")
async def list_container_networks(runtime: RuntimeDep) -> list[NetworkOut]:
    return await _call(service.list_networks, runtime)


<<<<<<< HEAD
@router.post("/networks", operation_id="createContainerNetwork", status_code=status.HTTP_201_CREATED)
=======
@router.post(
    "/networks", operation_id="createContainerNetwork", status_code=status.HTTP_201_CREATED
)
>>>>>>> origin/main
async def create_container_network(
    body: NetworkCreateIn, runtime: RuntimeDep, user: Authed, db: DbSession
) -> NetworkOut:
    _require_admin(user)
    result = await _call(service.create_network, runtime, body.name, body.driver, body.subnet)
    audit.record(db, user.user.username, "container.network.create", result.name)
    return result


<<<<<<< HEAD
@router.delete("/networks/{name}", operation_id="deleteContainerNetwork", status_code=status.HTTP_204_NO_CONTENT)
=======
@router.delete(
    "/networks/{name}",
    operation_id="deleteContainerNetwork",
    status_code=status.HTTP_204_NO_CONTENT,
)
>>>>>>> origin/main
async def delete_container_network(
    name: Annotated[str, Path(pattern=NETWORK_REF, max_length=255)],
    runtime: RuntimeDep,
    user: Authed,
    db: DbSession,
) -> None:
    _require_admin(user)
    await _call(service.remove_network, runtime, name)
    audit.record(db, user.user.username, "container.network.delete", name)


class ContainerNetworksOut(BaseModel):
    networks: list[NetworkOut]
    attached: list[str]


@router.get("/{ref}/networks", operation_id="getContainerNetworks")
async def get_container_networks(ref: ContainerRef, runtime: RuntimeDep) -> ContainerNetworksOut:
    all_nets, attached = await _call(service.container_networks, runtime, ref)
    return ContainerNetworksOut(networks=all_nets, attached=attached)


<<<<<<< HEAD
@router.post("/{ref}/networks/{name}", operation_id="attachContainerNetwork", status_code=status.HTTP_204_NO_CONTENT)
=======
@router.post(
    "/{ref}/networks/{name}",
    operation_id="attachContainerNetwork",
    status_code=status.HTTP_204_NO_CONTENT,
)
>>>>>>> origin/main
async def attach_container_network(
    ref: ContainerRef,
    name: Annotated[str, Path(pattern=NETWORK_REF, max_length=255)],
    runtime: RuntimeDep,
    user: Authed,
    db: DbSession,
) -> None:
    _require_admin(user)
    await _call(service.attach_network, runtime, ref, name)
    audit.record(db, user.user.username, "container.network.attach", f"{ref}->{name}")


<<<<<<< HEAD
@router.delete("/{ref}/networks/{name}", operation_id="detachContainerNetwork", status_code=status.HTTP_204_NO_CONTENT)
=======
@router.delete(
    "/{ref}/networks/{name}",
    operation_id="detachContainerNetwork",
    status_code=status.HTTP_204_NO_CONTENT,
)
>>>>>>> origin/main
async def detach_container_network(
    ref: ContainerRef,
    name: Annotated[str, Path(pattern=NETWORK_REF, max_length=255)],
    runtime: RuntimeDep,
    user: Authed,
    db: DbSession,
) -> None:
    _require_admin(user)
    await _call(service.detach_network, runtime, ref, name)
    audit.record(db, user.user.username, "container.network.detach", f"{ref}->{name}")
<<<<<<< HEAD
=======


>>>>>>> origin/main
# ---------------------------------------------------------------- volumes


class VolumeCreateIn(BaseModel):
    name: Annotated[str, Field(pattern=VOLUME_REF, min_length=1, max_length=255)]
    driver: str = "local"


@router.get("/volumes", operation_id="listContainerVolumes")
async def list_container_volumes(runtime: RuntimeDep) -> list[VolumeOut]:
    return await _call(service.list_volumes, runtime)


@router.post("/volumes", operation_id="createContainerVolume", status_code=status.HTTP_201_CREATED)
async def create_container_volume(
    body: VolumeCreateIn, runtime: RuntimeDep, user: Authed, db: DbSession
) -> VolumeOut:
    _require_admin(user)
    result = await _call(service.create_volume, runtime, body.name, body.driver)
    audit.record(db, user.user.username, "container.volume.create", result.name)
    return result


<<<<<<< HEAD
@router.delete("/volumes/{name}", operation_id="deleteContainerVolume", status_code=status.HTTP_204_NO_CONTENT)
=======
@router.delete(
    "/volumes/{name}", operation_id="deleteContainerVolume", status_code=status.HTTP_204_NO_CONTENT
)
>>>>>>> origin/main
async def delete_container_volume(
    name: Annotated[str, Path(pattern=VOLUME_REF, max_length=255)],
    runtime: RuntimeDep,
    user: Authed,
    db: DbSession,
    force: bool = False,
) -> None:
    _require_admin(user)
    await _call(service.remove_volume, runtime, name, force)
    audit.record(db, user.user.username, "container.volume.delete", name)


@router.post("/volumes/prune", operation_id="pruneContainerVolumes")
async def prune_container_volumes(runtime: RuntimeDep, user: Authed, db: DbSession) -> dict:
    _require_admin(user)
    count = await _call(service.prune_volumes, runtime)
    audit.record(db, user.user.username, "container.volume.prune", str(count))
    return {"removed": count}
<<<<<<< HEAD
=======


# ---------------------------------------------------------------- run


class RunContainerIn(BaseModel):
    image: str
    name: str | None = None
    ports: dict[str, str] | None = None
    env: dict[str, str] | None = None
    networks: list[str] | None = None


@router.post("/run", operation_id="runContainer", status_code=status.HTTP_201_CREATED)
async def run_container_route(
    body: RunContainerIn, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    _require_admin(user)
    result = await _call(
        service.run_container,
        runtime,
        body.image,
        body.name,
        body.ports,
        body.env,
        body.networks,
    )
    audit.record(db, user.user.username, "container.run", result.name)
    return result


# ---------------------------------------------------------------- recreate


class RecreateIn(BaseModel):
    image: str | None = None


@router.post("/{ref}/recreate", operation_id="recreateContainer")
async def recreate_container_route(
    ref: ContainerRef, body: RecreateIn, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    _require_admin(user)
    result = await _call(service.recreate_container, runtime, ref, body.image)
    audit.record(db, user.user.username, "container.recreate", ref)
    return result


# ---------------------------------------------------------------- update


@router.post("/{ref}/update", operation_id="updateContainer")
async def update_container_route(
    ref: ContainerRef, runtime: RuntimeDep, user: Authed, db: DbSession
) -> ContainerOut:
    _require_admin(user)
    result = await _call(service.update_container, runtime, ref)
    audit.record(db, user.user.username, "container.update", ref)
    return result


>>>>>>> origin/main
# ---------------------------------------------------------------- runtime


runtime_router = APIRouter(prefix="/containers/runtime", tags=["containers"])


@runtime_router.post(
    "/start", operation_id="startContainerRuntime", status_code=status.HTTP_202_ACCEPTED
)
async def start_runtime(request: Request, user: Authed, db: DbSession) -> JobOut:
    """Start a stopped runtime (e.g. `colima start`). Follow progress at /api/jobs/{id}/events."""
    store: CapabilityStore = request.app.state.capabilities
    manifest = await store.get()
    capability = manifest.get("containers")
    argv = start_command(capability, manifest.os)
    if argv is None or capability is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "Athena can't start this runtime. "
            + (capability.detail if capability and capability.detail else ""),
        )
    jobs: JobManager = request.app.state.jobs

    async def body(job: Job) -> None:
        await run_or_fail(job, argv, f"Starting {capability.provider}")
        await job.log("Re-detecting capabilities…")
        refreshed = await store.refresh()
        containers = refreshed.get("containers")
        if containers is None or not containers.available:
            raise RuntimeError(
                "The runtime started, but Athena still can't reach it: "
                + (containers.detail if containers and containers.detail else "unknown")
            )
        await job.log(containers.detail or "Container runtime is ready")

    job = jobs.start(f"Start {capability.provider}", body, user_visible=True, user_id=user.user.id)
    audit.record(db, user.user.username, "runtime.start", capability.provider)
    return job.out()


class RuntimeInstallIn(BaseModel):
    id: Annotated[str, Field(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
    """One of `GET /containers/runtime/options`."""


async def _install_context(request: Request) -> tuple[str, str, set[str], str | None]:
    manifest = await request.app.state.capabilities.get()
    managers = {
        c.id.removeprefix("packages.")
        for c in manifest.capabilities
        if c.id.startswith("packages.") and c.available
    }
    containers = manifest.get("containers")
    provider = containers.provider if containers and containers.available else None
    return manifest.os, manifest.arch, managers, provider


@runtime_router.get("/options", operation_id="listContainerRuntimeOptions")
async def runtime_options(request: Request, user: Authed) -> list[RuntimeOption]:
    """The runtimes that make sense on this host, and whether Athena can install each."""
    _require_admin(user)
    os_name, arch, managers, provider = await _install_context(request)
    return options_for(os_name, arch, managers, provider)  # pyright: ignore[reportArgumentType]


@runtime_router.post(
    "/install", operation_id="installContainerRuntime", status_code=status.HTTP_202_ACCEPTED
)
async def install_runtime(
    body: RuntimeInstallIn, request: Request, user: Authed, db: DbSession
) -> JobOut:
    """Install a runtime from `/options`. Follow progress at /api/jobs/{id}/events."""
    _require_admin(user)
    os_name, arch, managers, _ = await _install_context(request)
    plan = plan_install(body.id, os_name, arch, managers)  # pyright: ignore[reportArgumentType]
    if plan is None:
        raise HTTPException(
            status.HTTP_409_CONFLICT, f"Athena can't install {body.id} on this host"
        )
    jobs: JobManager = request.app.state.jobs
    store: CapabilityStore = request.app.state.capabilities

    async def body_fn(job: Job) -> None:
        async def step(argv: list[str]) -> None:
            await run_or_fail(job, resolve(argv), f"{argv[0]}", env=command_env())

        await run_plan(plan, step, job.log)
        await job.log("Re-detecting capabilities…")
        refreshed = await store.refresh()
        containers = refreshed.get("containers")
        if containers is not None and containers.available:
            await job.log(containers.detail or "Container runtime is ready")
        else:
            await job.log(
                (plan.note + " " if plan.note else "")
                + "Installed. Start it from the runtime step, then check again."
            )

    job = jobs.start(f"Install {body.id}", body_fn)
    audit.record(db, user.user.username, "containers.runtime_install", body.id)
    return job.out()
