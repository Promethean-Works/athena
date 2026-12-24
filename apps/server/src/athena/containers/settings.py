"""The settings an admin can change on a container, read from and applied to its spec.

A change carries only what differs: an omitted field keeps whatever inspect said, so
nothing is rounded or rewritten by being read and saved again.
"""

import ipaddress
import posixpath
import re
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, Field, field_validator, model_validator

from athena.containers.recreate import ContainerSpec, split_bind
from athena.containers.service import CONTAINER_REF, NETWORK_REF, VOLUME_REF

# No leading "-": the image reaches `docker pull` as an argument.
IMAGE_REF = r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,510}$"
MIN_MEMORY = 6 * 1024 * 1024  # the engine's own minimum

RestartPolicy = Literal["no", "always", "unless-stopped", "on-failure"]


class EnvVar(BaseModel):
    key: Annotated[str, Field(pattern=r"^[^=\x00\s][^=\x00]*$", max_length=1024)]
    value: Annotated[str, Field(pattern=r"^[^\x00]*$", max_length=65_536)]


def _is_host_path(source: str) -> bool:
    return source.startswith(("/", "\\")) or bool(re.match(r"^[A-Za-z]:[\\/]", source))


class PortBinding(BaseModel):
    container_port: Annotated[int, Field(ge=1, le=65535)]
    protocol: Literal["tcp", "udp", "sctp"] = "tcp"
    host_ip: str = ""
    """Empty: every address."""
    host_port: Annotated[str, Field(pattern=r"^(\d{1,5}(-\d{1,5})?)?$")] = ""
    """Empty: the engine picks one."""

    @field_validator("host_ip")
    @classmethod
    def _address(cls, value: str) -> str:
        if value:
            ipaddress.ip_address(value)
        return value

    @field_validator("host_port")
    @classmethod
    def _in_range(cls, value: str) -> str:
        if value and not all(0 < int(part) <= 65535 for part in value.split("-")):
            raise ValueError("Ports go from 1 to 65535")
        return value


class Mount(BaseModel):
    type: Literal["bind", "volume", "tmpfs"]
    source: str = ""
    """A host folder (bind) or a volume name; empty for tmpfs."""
    target: str
    read_only: bool = False

    @model_validator(mode="after")
    def _check(self) -> Self:
        if "\x00" in self.source + self.target:
            raise ValueError("Paths can't contain a null character")
        if not self.target.startswith("/") or posixpath.normpath(self.target) == "/":
            raise ValueError("The path in the container must be absolute and not /")
        if self.type == "bind" and not _is_host_path(self.source):
            raise ValueError("The host folder must be an absolute path")
        if self.type == "volume" and not re.match(VOLUME_REF, self.source):
            raise ValueError("Not a volume name")
        if self.type == "tmpfs" and self.source:
            raise ValueError("A tmpfs mount has no source")
        return self


class ContainerSettings(BaseModel):
    name: str
    image: str
    restart_policy: RestartPolicy
    user: str
    """Empty: the image's default."""
    env: list[EnvVar]
    """Set on the container; the image's own variables aren't listed."""
    labels: dict[str, str]
    memory: int
    """Bytes; 0 is unlimited."""
    cpus: float
    """0 is unlimited."""
    ports: list[PortBinding]
    """Published ports."""
    mounts: list[Mount]
    dns: list[str]
    network_mode: str
    """"host", "none" or "container:…" take no ports."""


class ContainerSettingsOut(BaseModel):
    editable: bool
    reason: str | None = None
    """Why the settings can't be changed, when they can't."""
    settings: ContainerSettings | None = None


ContainerName = Annotated[str, Field(pattern=CONTAINER_REF, min_length=2)]
ImageRef = Annotated[str, Field(pattern=IMAGE_REF)]


class _Options(BaseModel):
    """What a new container and a changed one can both set."""

    restart_policy: RestartPolicy | None = None
    user: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]*$", max_length=256)] | None = None
    env: list[EnvVar] | None = None
    labels: dict[str, str] | None = None
    memory: Annotated[int, Field(ge=0)] | None = None
    cpus: Annotated[float, Field(ge=0, le=1024)] | None = None
    ports: list[PortBinding] | None = None
    mounts: list[Mount] | None = None
    dns: list[str] | None = None

    @field_validator("ports")
    @classmethod
    def _free_ports(cls, ports: list[PortBinding] | None) -> list[PortBinding] | None:
        # A range may repeat: the engine picks a free port from it for each.
        taken = [
            (p.host_ip, p.host_port, p.protocol)
            for p in ports or []
            if p.host_port and "-" not in p.host_port
        ]
        if len(set(taken)) != len(taken):
            raise ValueError("A host port can be used only once")
        return ports

    @field_validator("mounts")
    @classmethod
    def _unique_targets(cls, mounts: list[Mount] | None) -> list[Mount] | None:
        targets = [posixpath.normpath(m.target) for m in mounts or []]
        if len(set(targets)) != len(targets):
            raise ValueError("Each path in the container can be mounted only once")
        return mounts

    @field_validator("dns")
    @classmethod
    def _addresses(cls, dns: list[str] | None) -> list[str] | None:
        for address in dns or []:
            ipaddress.ip_address(address)
        return dns

    @field_validator("env")
    @classmethod
    def _unique_keys(cls, env: list[EnvVar] | None) -> list[EnvVar] | None:
        if env is not None and len({e.key for e in env}) != len(env):
            raise ValueError("Each variable can be set only once")
        return env

    @field_validator("labels")
    @classmethod
    def _valid_labels(cls, labels: dict[str, str] | None) -> dict[str, str] | None:
        for key in labels or {}:
            # A compose or swarm label would make Athena treat the container as theirs.
            reserved = key.startswith(("com.docker.compose.", "com.docker.swarm."))
            if not key.strip() or "=" in key or reserved:
                raise ValueError(f"Label name not allowed: {key!r}")
        return labels

    @field_validator("memory")
    @classmethod
    def _enough_memory(cls, memory: int | None) -> int | None:
        if memory and memory < MIN_MEMORY:
            raise ValueError("The memory limit must be at least 6 MB, or 0 for none")
        return memory


class ContainerSettingsIn(_Options):
    """Changes to a container. What's left out stays as it is."""

    name: ContainerName | None = None
    image: ImageRef | None = None


class CreateContainerIn(_Options):
    name: ContainerName
    image: ImageRef
    network: Annotated[str, Field(pattern=NETWORK_REF, max_length=255)] = "bridge"
    start: bool = True

    @model_validator(mode="after")
    def _ports_need_a_network(self) -> Self:
        if self.ports and self.network in ("host", "none"):
            raise ValueError(f"Ports can't be published with the {self.network} network")
        return self


def new_spec(wanted: CreateContainerIn) -> ContainerSpec:
    """The spec of a container that doesn't exist yet."""
    networks = {} if wanted.network in ("host", "none") else {wanted.network: {}}
    spec = ContainerSpec(
        id="",
        name=wanted.name,
        image=wanted.image,
        config={},
        host_config={"NetworkMode": wanted.network},
        networks=networks,
        running=wanted.start,
        platform="",
    )
    apply(spec, wanted)
    return spec


def _read_ports(host: dict[str, Any]) -> list[PortBinding]:
    ports = []
    for private, bindings in sorted((host.get("PortBindings") or {}).items()):
        number, _, protocol = private.partition("/")
        for binding in bindings or []:
            ports.append(
                PortBinding.model_construct(
                    container_port=int(number),
                    protocol=protocol or "tcp",
                    host_ip=binding.get("HostIp") or "",
                    host_port=binding.get("HostPort") or "",
                )
            )
    return ports


Entry = tuple[Mount, str, Any]
"""A mount, the `HostConfig` key it came from, and its entry there, options and all."""


def _mount_entries(host: dict[str, Any]) -> list[Entry]:
    entries: list[Entry] = []
    for bind in host.get("Binds") or []:
        source, target, options = split_bind(bind)
        mount = Mount.model_construct(
            type="bind" if _is_host_path(source) else "volume",
            source=source,
            target=target,
            read_only="ro" in options.split(","),
        )
        entries.append((mount, "Binds", bind))
    for raw in host.get("Mounts") or []:
        if raw.get("Type") not in ("bind", "volume", "tmpfs"):
            continue  # not listed, so never touched
        mount = Mount.model_construct(
            type=raw["Type"],
            source=raw.get("Source") or "",
            target=raw.get("Target") or "",
            read_only=bool(raw.get("ReadOnly")),
        )
        entries.append((mount, "Mounts", raw))
    for target, options in (host.get("Tmpfs") or {}).items():
        mount = Mount.model_construct(
            type="tmpfs", source="", target=target, read_only="ro" in options.split(",")
        )
        entries.append((mount, "Tmpfs", options))
    return entries


def _set_read_only(key: str, raw: Any, read_only: bool) -> Any:
    """The same entry with only its read-only flag changed: its other options stay."""
    if key == "Mounts":
        return {**raw, "ReadOnly": read_only}
    if key == "Binds":
        source, target, options = split_bind(raw)
    else:
        options = raw
    kept = [o for o in options.split(",") if o not in ("", "ro", "rw")]
    joined = ",".join([*kept, *(["ro"] if read_only else [])])
    if key == "Tmpfs":
        return joined
    return f"{source}:{target}" + (f":{joined}" if joined else "")


def _apply_mounts(spec: ContainerSpec, wanted: list[Mount]) -> None:
    """Keep the original entry of every unchanged mount; write the others anew."""
    host = spec.host_config
    entries = _mount_entries(host)
    binds: list[str] = []
    mounts: list[Any] = [
        m for m in host.get("Mounts") or [] if m.get("Type") not in ("bind", "volume", "tmpfs")
    ]
    tmpfs: dict[str, str] = {}
    for mount in wanted:
        for original, key, raw in entries:
            same = (original.type, original.source, original.target)
            if same == (mount.type, mount.source, mount.target):
                if original.read_only != mount.read_only:
                    raw = _set_read_only(key, raw, mount.read_only)
                if key == "Binds":
                    binds.append(raw)
                elif key == "Mounts":
                    mounts.append(raw)
                else:
                    tmpfs[mount.target] = raw
                break
        else:
            entry = {"Type": mount.type, "Target": mount.target, "ReadOnly": mount.read_only}
            if mount.source:
                entry["Source"] = mount.source
            mounts.append(entry)
    host["Binds"], host["Mounts"], host["Tmpfs"] = binds, mounts, tmpfs
    # Inherited mounts are now listed themselves, or were removed on purpose.
    host["VolumesFrom"] = None
    # `-v /path` also lists the path here, which would recreate a removed mount.
    kept = {posixpath.normpath(m.target) for m in wanted}
    removed = {posixpath.normpath(m.target) for m, _, _ in entries} - kept
    if volumes := spec.config.get("Volumes"):
        spec.config["Volumes"] = {
            k: v for k, v in volumes.items() if posixpath.normpath(k) not in removed
        }


def read(spec: ContainerSpec) -> ContainerSettings:
    host = spec.host_config
    pairs = (entry.partition("=") for entry in spec.config.get("Env") or [])
    return ContainerSettings(
        name=spec.name,
        image=spec.image,
        restart_policy=(host.get("RestartPolicy") or {}).get("Name") or "no",
        user=spec.config.get("User") or "",
        env=[EnvVar.model_construct(key=key, value=value) for key, _, value in pairs],
        labels=spec.config.get("Labels") or {},
        memory=host.get("Memory") or 0,
        cpus=(host.get("NanoCpus") or 0) / 1e9,
        ports=_read_ports(host),
        mounts=[mount for mount, _, _ in _mount_entries(host)],
        dns=host.get("Dns") or [],
        network_mode=host.get("NetworkMode") or "default",
    )


def changed(spec: ContainerSpec, wanted: ContainerSettingsIn) -> ContainerSettingsIn:
    """Only the fields that differ from the container's current settings."""
    current = read(spec)
    return ContainerSettingsIn.model_construct(
        **{
            key: value
            for key in wanted.model_fields_set
            if (value := getattr(wanted, key)) is not None and value != getattr(current, key)
        }
    )


def restart_policy(name: str) -> dict[str, object]:
    return {"Name": name, "MaximumRetryCount": 0}


def apply(spec: ContainerSpec, change: ContainerSettingsIn | CreateContainerIn) -> None:
    """Write the changed fields into the spec. The name and image are handled by the caller."""
    config, host = spec.config, spec.host_config
    if change.restart_policy is not None:
        host["RestartPolicy"] = restart_policy(change.restart_policy)
    if change.user is not None:
        if change.user:
            config["User"] = change.user
        else:
            config.pop("User", None)
    if change.env is not None:
        # "FOO" with no "=" unsets an image variable, which "FOO=" doesn't.
        bare = {entry for entry in config.get("Env") or [] if "=" not in entry}
        config["Env"] = [
            e.key if e.key in bare and not e.value else f"{e.key}={e.value}" for e in change.env
        ]
    if change.labels is not None:
        config["Labels"] = change.labels
    if change.memory is not None:
        swap, old = host.get("MemorySwap") or 0, host.get("Memory") or 0
        host["Memory"] = change.memory
        # Keep "unlimited swap" and "no swap"; anything else could be invalid with the new
        # limit, so the engine's default applies.
        if swap != -1:
            host["MemorySwap"] = change.memory if old and swap == old else 0
        if change.memory and (host.get("MemoryReservation") or 0) > change.memory:
            host["MemoryReservation"] = 0
    if change.cpus is not None:
        host["NanoCpus"] = round(change.cpus * 1e9)
        # The engine refuses NanoCpus together with a quota.
        host["CpuQuota"] = host["CpuPeriod"] = 0
    if change.ports is not None:
        bindings: dict[str, list[dict[str, str]]] = {}
        for port in change.ports:
            key = f"{port.container_port}/{port.protocol}"
            bindings.setdefault(key, []).append(
                {"HostIp": port.host_ip, "HostPort": port.host_port}
            )
        host["PortBindings"] = bindings
        if bindings:
            config["ExposedPorts"] = {
                **(config.get("ExposedPorts") or {}),
                **{key: {} for key in bindings},
            }
    if change.dns is not None:
        host["Dns"] = change.dns
    if change.mounts is not None:
        _apply_mounts(spec, change.mounts)
