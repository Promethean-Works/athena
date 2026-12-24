"""The settings an admin can change on a container, read from and applied to its spec.

A change carries only what differs: an omitted field keeps whatever inspect said, so
nothing is rounded or rewritten by being read and saved again.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, Field, field_validator

from athena.containers.recreate import ContainerSpec
from athena.containers.service import CONTAINER_REF

# No leading "-": the image reaches `docker pull` as an argument.
IMAGE_REF = r"^[A-Za-z0-9][A-Za-z0-9._/:@-]{0,510}$"
MIN_MEMORY = 6 * 1024 * 1024  # the engine's own minimum

RestartPolicy = Literal["no", "always", "unless-stopped", "on-failure"]


class EnvVar(BaseModel):
    key: Annotated[str, Field(pattern=r"^[^=\x00\s][^=\x00]*$", max_length=1024)]
    value: Annotated[str, Field(pattern=r"^[^\x00]*$", max_length=65_536)]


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


class ContainerSettingsOut(BaseModel):
    editable: bool
    reason: str | None = None
    """Why the settings can't be changed, when they can't."""
    settings: ContainerSettings | None = None


class ContainerSettingsIn(BaseModel):
    name: Annotated[str, Field(pattern=CONTAINER_REF, min_length=2)] | None = None
    image: Annotated[str, Field(pattern=IMAGE_REF)] | None = None
    restart_policy: RestartPolicy | None = None
    user: Annotated[str, Field(pattern=r"^[A-Za-z0-9_.:-]*$", max_length=256)] | None = None
    env: list[EnvVar] | None = None
    labels: dict[str, str] | None = None
    memory: Annotated[int, Field(ge=0)] | None = None
    cpus: Annotated[float, Field(ge=0, le=1024)] | None = None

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


def apply(spec: ContainerSpec, change: ContainerSettingsIn) -> None:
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
