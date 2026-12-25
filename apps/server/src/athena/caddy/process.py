"""The Caddy binary Athena downloads, and the `caddy run` process it owns.

Caddy (Apache-2.0) is one static binary from a pinned release, checked against the
SHA-256 GitHub records for it. A `caddy` on PATH isn't used: distributions ship versions
too old for the Caddyfile Athena writes, usually with a system service of their own.
"""

import asyncio
import contextlib
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import tempfile
import zipfile
from collections.abc import Awaitable, Callable
from pathlib import Path

import psutil

from athena.tunnel.process import TunnelProcess
from athena.tunnel.verify import download_verified

CADDY_VERSION = "2.11.9"
CADDY_REPO = "caddyserver/caddy"

_SYSTEMS = {"linux": "linux", "darwin": "mac", "windows": "windows"}
_ARCHES = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "armv7",
    "armv6l": "armv6",
}
_NEVER = re.compile(r"(?!)")  # readiness is the port answering, not a line of output
_SOCKET_MAX = 100  # bytes; the OS limit for a Unix socket path is 104 (macOS) or 108

Log = Callable[[str], Awaitable[None]]


class CaddyError(RuntimeError):
    """Caddy can't be installed, started or reloaded. The message is for the admin."""


def release_asset(system: str, machine: str) -> str | None:
    """Name of the release file for an OS and CPU, or None when Caddy has none."""
    os_name, arch = _SYSTEMS.get(system.lower()), _ARCHES.get(machine.lower())
    if os_name is None or arch is None or (arch.startswith("armv") and os_name != "linux"):
        return None
    suffix = "zip" if os_name == "windows" else "tar.gz"
    return f"caddy_{CADDY_VERSION}_{os_name}_{arch}.{suffix}"


def port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    """Whether `host:port` accepts a TCP connection right now. Blocking."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


class CaddyProcess:
    def __init__(self, data_dir: Path) -> None:
        self.home = data_dir / "caddy"
        self.file = self.home / "Caddyfile"
        self.path = data_dir / "bin" / ("caddy.exe" if sys.platform == "win32" else "caddy")
        self._process: TunnelProcess | None = None

    # ------------------------------------------------------------ binary

    @property
    def installed(self) -> bool:
        return self.path.is_file()

    @property
    def installable(self) -> bool:
        return release_asset(platform.system(), platform.machine()) is not None

    async def install(self, log: Log) -> None:
        asset = release_asset(platform.system(), platform.machine())
        if asset is None:
            raise CaddyError(f"Caddy has no release for {platform.system()} {platform.machine()}")
        await log(f"Downloading {asset}")
        url = await asyncio.to_thread(self._install, asset)
        await log(f"Downloaded {url} and checked its SHA-256")
        await log(f"Installed Caddy {CADDY_VERSION} in {self.path}")

    def _install(self, asset: str) -> str:
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / asset
            url = download_verified(CADDY_REPO, asset, archive, tag=f"v{CADDY_VERSION}")
            if asset.endswith(".zip"):
                with zipfile.ZipFile(archive) as zf:
                    extracted = Path(zf.extract("caddy.exe", tmp))
            else:
                with tarfile.open(archive, "r:gz") as tar:
                    tar.extract("caddy", tmp, filter="data")
                extracted = Path(tmp) / "caddy"
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # A new file, then a rename: a running caddy can't be written over.
            new = self.path.with_name(self.path.name + ".new")
            shutil.copyfile(extracted, new)
            new.chmod(0o755)
            os.replace(new, self.path)
        return url

    # ------------------------------------------------------------ config

    @property
    def _socket(self) -> Path | None:
        """Where `caddy reload` talks to the running Caddy. A socket only this user can
        open, because containers can reach the host's loopback ports. None on Windows (or
        with a very long data dir): there a change restarts Caddy instead."""
        path = self.home / "admin.sock"
        if sys.platform == "win32" or len(os.fsencode(path)) > _SOCKET_MAX:
            return None
        return path

    @property
    def admin(self) -> str | None:
        """The Caddyfile's `admin` address."""
        return f"unix/{self._socket}|0600" if self._socket else None

    def read(self) -> str:
        try:
            return self.file.read_text(encoding="utf-8")
        except FileNotFoundError:
            return ""

    def write(self, text: str) -> None:
        self.home.mkdir(parents=True, exist_ok=True)
        self.file.write_text(text, encoding="utf-8", newline="\n")

    def _env(self) -> dict[str, str]:
        # Keep Caddy's own files in the data dir, not the service user's home.
        return os.environ | {"XDG_DATA_HOME": str(self.home), "XDG_CONFIG_HOME": str(self.home)}

    def _run(self, *args: str) -> tuple[bool, str]:
        try:
            result = subprocess.run(
                [str(self.path), *args],
                capture_output=True,
                encoding="utf-8",
                errors="replace",
                stdin=subprocess.DEVNULL,
                timeout=30,
                env=self._env(),
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            return False, str(exc)
        return result.returncode == 0, _reason((result.stderr or result.stdout).splitlines())

    async def validate(self, text: str) -> str | None:
        """What's wrong with a Caddyfile, or None. Raises CaddyError without a binary."""
        if not self.installed:
            raise CaddyError("Install Caddy first: it checks the file")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "Caddyfile"
            path.write_text(text, encoding="utf-8", newline="\n")
            args = ("validate", "--config", str(path), "--adapter", "caddyfile")
            ok, reason = await asyncio.to_thread(self._run, *args)
        return None if ok else reason

    # ------------------------------------------------------------ process

    @property
    def running(self) -> bool:
        return self._process is not None and self._process.alive

    @property
    def lines(self) -> list[str]:
        """The last lines Caddy logged."""
        return list(self._process.lines) if self._process else []

    async def start(self, host: str, port: int, *, any_port: bool = False) -> None:
        """Run Caddy on the file and wait until `host:port` answers. With `any_port` (a
        custom Caddyfile may listen elsewhere) staying up for a moment is enough."""
        await self.stop()
        await asyncio.to_thread(self._stop_leftover)
        if not any_port and await asyncio.to_thread(port_open, host, port):
            raise CaddyError(f"Port {port} is already in use by another program")
        args = ["run", "--config", str(self.file), "--adapter", "caddyfile"]
        try:
            self._process = await asyncio.to_thread(
                TunnelProcess, [str(self.path), *args], self._env(), _NEVER
            )
        except OSError as exc:
            raise CaddyError(f"Couldn't start Caddy: {exc}") from exc
        for attempt in range(75):
            await asyncio.sleep(0.2)
            if not self._process.alive:
                raise CaddyError(f"Caddy stopped: {_reason(self.lines)}")
            if await asyncio.to_thread(port_open, host, port):
                return
            if any_port and attempt >= 10:
                return
        await self.stop()
        raise CaddyError(f"Caddy didn't answer on port {port}")

    async def reload(self) -> bool:
        """Apply the file without dropping connections. False when only a restart can."""
        if self._socket is None or not self.running:
            return False
        address = f"unix/{self._socket}"
        args = ("reload", "--config", str(self.file), "--adapter", "caddyfile")
        ok, reason = await asyncio.to_thread(self._run, *args, "--address", address)
        if not ok:
            raise CaddyError(f"Caddy refused the change: {reason}")
        return True

    async def stop(self) -> None:
        if self._process is not None:
            await asyncio.to_thread(self._process.stop)

    def kill_leftovers(self) -> None:
        """Stop a Caddy that outlived a killed Athena. It may hold Athena's own port, so
        this runs before the server binds it. Only the one running this data dir's file."""
        ours = {str(self.path), str(self.file)}
        for process in psutil.process_iter(["cmdline"]):
            if ours <= set(process.info["cmdline"] or []):
                with contextlib.suppress(psutil.Error):
                    process.kill()
                    process.wait(5)

    def _stop_leftover(self) -> None:
        """A Caddy from an Athena that was killed still holds the port and our socket."""
        if self._socket is not None and self._socket.exists():
            self._run("stop", "--address", f"unix/{self._socket}")
            self._socket.unlink(missing_ok=True)


def _reason(lines: list[str]) -> str:
    """The useful part of Caddy's output: its `Error:` line, else the last line."""
    lines = [line.strip() for line in lines if line.strip()]
    errors = [line for line in lines if line.startswith("Error:")]
    text = (errors or lines or ["no output"])[-1].removeprefix("Error:").strip()
    return text[:500]
