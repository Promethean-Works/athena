"""On-disk layout and checks for apps.

<data-dir>/apps/<name>/compose.yaml       the app definition
<data-dir>/apps/<name>/compose.prev.yaml  the previous version, kept on every edit
<data-dir>/apps/<name>/data/              exposed to compose as ${ATHENA_APP_DATA}
<data-dir>/apps/<name>/files/             config files a catalog app ships (./files/... in compose)
<data-dir>/apps/<name>/.env               install-form values (catalog apps), mode 600
"""

import contextlib
import os
import re
import shutil
from pathlib import Path
from typing import Any

import yaml

from athena.containers.runtime import Runtime
from athena.host_user import ensure_owner, make_shared

# Compose project names: lowercase letters, digits, dash and underscore; start alnum.
APP_NAME = r"^[a-z0-9][a-z0-9_-]{0,62}$"
_NAME_RE = re.compile(APP_NAME)
MAX_COMPOSE_BYTES = 256 * 1024


class InvalidComposeError(ValueError):
    pass


def check_name(name: str) -> str:
    if not _NAME_RE.match(name):
        raise ValueError(
            "Use 1 to 63 lowercase letters, digits, dashes or underscores, starting with a "
            "letter or digit"
        )
    return name


def parse_compose(text: str) -> dict[str, Any]:
    """Structural checks before handing the file to `docker compose config`."""
    if len(text.encode()) > MAX_COMPOSE_BYTES:
        raise InvalidComposeError("The compose file is larger than 256 KB")
    try:
        doc = yaml.safe_load(text)
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        where = f" (line {mark.line + 1}, column {mark.column + 1})" if mark else ""
        raise InvalidComposeError(f"Invalid YAML{where}: {getattr(exc, 'problem', exc)}") from exc
    if not isinstance(doc, dict):
        raise InvalidComposeError("The compose file must be a YAML mapping")
    services = doc.get("services")
    if not isinstance(services, dict) or not services:
        raise InvalidComposeError("The compose file needs at least one service under `services`")
    for name, service in services.items():
        if not isinstance(service, dict) or not (service.get("image") or service.get("build")):
            raise InvalidComposeError(f"Service `{name}` needs an `image`")
    return doc


def seed_files(app_dir: Path, files: dict[str, bytes]) -> None:
    """Write an app's shipped config files into ``<app_dir>/files/``.

    A file that already exists is left alone, so the user's edits survive a reinstall
    or a later update.
    """
    root = (app_dir / "files").resolve()
    for rel, data in files.items():
        target = (root / rel).resolve()
        if root not in target.parents:
            raise ValueError(f"Unsafe file path: {rel}")
        if target.exists():
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)


class AppStore:
    def __init__(self, data_dir: Path) -> None:
        self.root = data_dir / "apps"

    def dir(self, name: str) -> Path:
        return self.root / check_name(name)

    def compose_path(self, name: str) -> Path:
        return self.dir(name) / "compose.yaml"

    def read(self, name: str) -> str:
        path = self.compose_path(name)
        return path.read_text(encoding="utf-8") if path.is_file() else ""

    def write(self, name: str, text: str) -> Path:
        path = self.compose_path(name)
        data_dir = path.parent / "data"
        data_dir.mkdir(parents=True, exist_ok=True)
        # The container mounts this dir (e.g. /app/data). It must be usable by the
        # container's user (often UID 1000) and open to every local user, so chown it
        # to the installing user when Athena runs as root and make it world-writable.
        ensure_owner(data_dir)
        make_shared(data_dir)
        if path.is_file():
            shutil.copyfile(path, path.with_name("compose.prev.yaml"))
        path.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
        return path

    def write_files(self, name: str, files: dict[str, bytes]) -> None:
        seed_files(self.dir(name), files)

    def read_env_text(self, name: str) -> str | None:
        path = self.dir(name) / ".env"
        return path.read_text(encoding="utf-8") if path.is_file() else None

    def read_env(self, name: str) -> dict[str, str]:
        """Values from the app's .env (as written by Athena: KEY='v' or KEY="v")."""
        path = self.dir(name) / ".env"
        values: dict[str, str] = {}
        if not path.is_file():
            return values
        for line in path.read_text(encoding="utf-8").splitlines():
            key, sep, raw = line.partition("=")
            if not sep or key.startswith("#"):
                continue
            raw = raw.strip()
            if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
                raw = raw[1:-1]
                if line.partition("=")[2].strip().startswith('"'):
                    raw = raw.replace('\\"', '"').replace("\\\\", "\\").replace("$$", "$")
            values[key.strip()] = raw
        return values

    def write_env(self, name: str, text: str) -> None:
        path = self.dir(name) / ".env"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        with contextlib.suppress(OSError):
            path.chmod(0o600)  # may hold generated passwords

    def remove(self, name: str, delete_data: bool) -> None:
        directory = self.dir(name)
        if delete_data:
            shutil.rmtree(directory, ignore_errors=True)
            return
        for file in ("compose.yaml", "compose.prev.yaml", ".env"):
            (directory / file).unlink(missing_ok=True)
        # Keep data/, files/ and anything else the user put there; only tidy up empty dirs.
        for path in (directory / "data", directory / "files", directory):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()

    def env(self, name: str) -> dict[str, str]:
        return {**os.environ, "ATHENA_APP_DATA": str(self.dir(name) / "data")}


def compose(runtime: Runtime, name: str, path: Path, *args: str) -> list[str]:
    return runtime.command("compose", "--project-name", name, "--file", str(path), *args)


def compose(runtime: Runtime, name: str, path: Path, *args: str) -> list[str]:
    return runtime.command("compose", "--project-name", name, "--file", str(path), *args)


def _chown_to_current(path: Path) -> None:
    """Best-effort: make ``path`` owned by the user Athena runs as.

    Containers mount app data dirs (e.g. ``/app/data``). A container running as a
    non-root user (UID 1000) can only write to a bind-mounted directory owned by
    that user, so the host-side dir must match the user Athena runs as. On Windows
    there's no ``chown``; it's wrapped so a permission problem never fails a
    deploy.

    The Linux service runs as root (no ``User=`` in the systemd unit). A root-owned
    data dir can't be written by containers that drop to a regular user, so match
    ``resolve_default``'s convention: when root, use the usual first user (1000:1000),
    the same UID/GID PUID/PGID resolves to.
    """
    getuid = getattr(os, "getuid", None)
    getgid = getattr(os, "getgid", None)
    chown = getattr(os, "chown", None)
    if not (getuid and getgid and chown):
        return
    try:
        uid, gid = getuid(), getgid()
        if uid == 0:
            uid, gid = 1000, 1000
        chown(path, uid, gid)
    except OSError:
        pass
