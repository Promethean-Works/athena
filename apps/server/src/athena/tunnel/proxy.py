"""Caddy reverse proxy for tunnel path-based routing.

Tunnel providers (Tailscale Funnel, Cloudflare quick, ngrok) expose a single
*port* on one public address. When the admin wants path-based routing — Athena on
``/athena``, installed apps on ``/apps/<name>``, custom targets on ``/home-assistant``
— Caddy listens on a local port and strips the path prefix before forwarding to
Athena or an app's container port.

Caddy is a single static binary (Apache-2.0) downloaded from a pinned release,
SHA-256 verified like cloudflared, and run as its own ``caddy run`` process that
Athena starts/stops/reloads alongside the tunnel. It speaks plain HTTP locally;
the tunnel terminates TLS.
"""

from __future__ import annotations

import asyncio
import logging
import os
import platform
import re
import shutil
import subprocess
import tarfile
import zipfile
from pathlib import Path
from typing import Any

from athena.tunnel.process import TunnelProcess, find_binary
from athena.tunnel.verify import download, download_verified

log = logging.getLogger(__name__)

# Pinned Caddy release. Bump with a release note when a new version is wanted.
CADDY_VERSION = "2.9.1"
CADDY_REPO = "caddyserver/caddy"

_ARCH_ALIASES = {
    "x86_64": "amd64",
    "amd64": "amd64",
    "aarch64": "arm64",
    "arm64": "arm64",
    "armv7l": "armv7",
    "armv6l": "armv6",
    "armv5l": "armv5",
    "armv5tel": "armv5",
    "i386": "386",
    "i686": "386",
}

_OS_ALIASES = {
    "darwin": "mac",
    "linux": "linux",
    "windows": "windows",
    "freebsd": "freebsd",
}

# Paths Athena reserves: these stay at root so links and the CLI keep working.
RESERVED_PREFIXES = ("/api", "/s", "/dav", "/mcp", "/api/health")


def _is_windows() -> bool:
    return platform.system().lower() == "windows"


def release_asset(system: str, machine: str) -> str:
    """Name of the Caddy release asset for this OS and CPU."""
    arch = _ARCH_ALIASES.get(machine.lower())
    system = _OS_ALIASES.get(system.lower())
    if arch is None or system is None:
        raise ValueError(f"caddy has no release for {system} on {machine}")
    suffix = ".zip" if system == "windows" else ".tar.gz"
    return f"caddy_{CADDY_VERSION}_{system}_{arch}{suffix}"


def _bin_path(data_dir: Path) -> Path:
    name = "caddy.exe" if _is_windows() else "caddy"
    return data_dir / "bin" / name


def _caddyfile_path(data_dir: Path) -> Path:
    return data_dir / "caddy" / "Caddyfile"


class CaddyProxy:
    """Downloads, configures and runs a local Caddy reverse proxy."""

    def __init__(self, data_dir: Path, http_port: int) -> None:
        self.data_dir = data_dir
        self.http_port = http_port
        self.listen_port = http_port + 1
        self._process: TunnelProcess | None = None
        _caddyfile_path(data_dir).parent.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- binary

    def binary(self) -> str | None:
        """The caddy binary: on PATH, or where :meth:`install` put it."""
        if found := find_binary("caddy"):
            return found
        path = _bin_path(self.data_dir)
        return str(path) if path.is_file() else None

    async def install(self, job: Any) -> None:
        """Download and install the pinned Caddy release (verified SHA-256)."""
        import tempfile

        system = platform.system().lower()
        filename = release_asset(system, platform.machine())

        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir_path = Path(tmpdir)
            download_path = tmpdir_path / filename

            await job.log(f"Downloading {filename} from the caddy release")
            # Caddy's GitHub assets have no per-asset digest, so verify against
            # the release's checksums.txt (same origin, separate file).
            import re as _re

            version = CADDY_VERSION
            checksums_name = f"caddy_{version}_checksums.txt"
            checksums_url = (
                f"https://github.com/{CADDY_REPO}/releases/download/v{version}/{checksums_name}"
            )
            checksums_path = tmpdir_path / checksums_name
            await asyncio.to_thread(download, checksums_url, checksums_path)
            expected = None
            for line in checksums_path.read_text().splitlines():
                parts = line.split()
                if len(parts) >= 2 and parts[1].lstrip("*") == filename:
                    expected = parts[0]
                    break
            if not expected:
                raise RuntimeError(f"no checksum for {filename} in {checksums_name}")

            asset_url = f"https://github.com/{CADDY_REPO}/releases/download/v{version}/{filename}"
            await asyncio.to_thread(download, asset_url, download_path)
            from athena.tunnel.verify import verify_sha256

            import hashlib

            def _verify() -> None:
                algo = hashlib.sha512 if len(expected) == 128 else hashlib.sha256
                h = algo()
                with download_path.open("rb") as fh:
                    for chunk in iter(lambda: fh.read(1024 * 1024), b""):
                        h.update(chunk)
                actual = h.hexdigest()
                if not hmac.compare_digest(actual, expected.lower()):
                    raise ChecksumError(
                        f"{download_path.name} doesn't match its published checksum; not installing it"
                    )

            import hmac

            from athena.tunnel.verify import ChecksumError

            await asyncio.to_thread(_verify)
            await job.log(f"Downloaded {asset_url} and checked its SHA-256")

            _bin_path(self.data_dir).parent.mkdir(parents=True, exist_ok=True)
            dest = _bin_path(self.data_dir)

            if filename.endswith(".zip"):
                with zipfile.ZipFile(download_path) as zf:
                    zf.extract("caddy.exe", tmpdir_path)
                extracted = tmpdir_path / "caddy.exe"
            else:
                with tarfile.open(download_path, "r:gz") as tar:
                    tar.extract("caddy", tmpdir_path, filter="data")
                extracted = tmpdir_path / "caddy"

            shutil.copy2(extracted, dest)
            if not _is_windows():
                dest.chmod(0o755)

            await job.log(f"Installed caddy to {dest}")

    # ---------------------------------------------------------------- config

    @staticmethod
    def _validate_path(path: str) -> str:
        """Normalize and validate a public path prefix; raises ValueError."""
        path = path.strip()
        if not path.startswith("/"):
            raise ValueError(f'path must start with "/": {path!r}')
        if path != "/" and path.endswith("/"):
            raise ValueError(f'path must not end with "/": {path!r}')
        if ".." in path.split("/"):
            raise ValueError(f'path may not contain "..": {path!r}')
        for part in path.split("/"):
            if part and not all(c.isalnum() or c in "-_" for c in part):
                raise ValueError(f'path may only contain letters, digits, "-" and "_": {path!r}')
        for reserved in RESERVED_PREFIXES:
            if path == reserved or path.startswith(reserved + "/"):
                raise ValueError(f"path {path!r} is reserved by Athena ({reserved})")
        return path

    @staticmethod
    def _resolve_target(target: str) -> str:
        """Resolve a route target to an ``http://host:port`` URL."""
        if target == "athena":
            return "http://127.0.0.1:8420"
        if target.startswith("app:"):
            _ = target.split(":", 1)[1]
            raise ValueError(f"app target needs a resolved port: {target!r}")
        if target.startswith("http://") or target.startswith("https://"):
            return target
        raise ValueError(f"unknown target: {target!r}")

    def generate_caddyfile(self, routes: list[dict[str, str]], athena_path: str) -> str:
        """Generate a Caddyfile from `routes` (``{"path":..., "target":...}``).

        `athena_path` is the base path Athena itself is served under; when empty
        Athena is at root and every unmatched request falls through to it.
        """
        lines: list[str] = [f":{self.listen_port}", ""]
        for route in routes:
            path = self._validate_path(route["path"])
            target = self._resolve_target(route["target"])
            prefix = "" if path == "/" else path
            lines.append(f"handle_path {prefix}* {{")
            lines.append(f"    uri strip_prefix {prefix}")
            lines.append(f"    reverse_proxy {target} {{")
            lines.append(f"        header_up X-Forwarded-Prefix {prefix}")
            lines.append("    }")
            lines.append("}")
            lines.append("")
        if athena_path == "":
            # Athena is at root: everything not matched above goes to Athena.
            lines.append("handle {")
            lines.append("    reverse_proxy 127.0.0.1:8420")
            lines.append("}")
        return "\n".join(lines) + "\n"

    # ---------------------------------------------------------------- custom (escape hatch)

    def caddyfile_path(self) -> Path:
        return _caddyfile_path(self.data_dir)

    def read_caddyfile(self) -> str:
        path = _caddyfile_path(self.data_dir)
        if path.is_file():
            return path.read_text()
        return ""

    def validate_caddyfile(self, content: str) -> tuple[bool, str]:
        """Validate `content` with `caddy validate`. Returns (ok, message)."""
        binary = self.binary()
        if binary is None:
            return False, "caddy isn't installed"
        import tempfile

        with tempfile.NamedTemporaryFile("w", suffix=".Caddyfile", delete=False) as f:
            f.write(content)
            tmp = f.name
        try:
            result = subprocess.run(
                [binary, "validate", "--config", tmp],
                capture_output=True,
                text=True,
                timeout=30,
            )
            ok = result.returncode == 0
            msg = (result.stdout or "") + (result.stderr or "")
            return ok, msg.strip()
        finally:
            Path(tmp).unlink(missing_ok=True)

    def write_caddyfile(self, content: str) -> None:
        path = _caddyfile_path(self.data_dir)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content)

    async def reload_file(self) -> None:
        """Reload the running Caddy from the on-disk Caddyfile."""
        path = _caddyfile_path(self.data_dir)
        binary = self.binary()
        if binary is None:
            raise RuntimeError("caddy isn't installed")
        if self._process is None or not self._process.alive:
            raise RuntimeError("Caddy proxy isn't running; start it first")
        result = await asyncio.to_thread(
            subprocess.run,
            [binary, "reload", "--config", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise RuntimeError(f"caddy reload failed: {result.stderr or result.stdout}")

    async def start_file(self, job: Any) -> str:
        """Start Caddy using the on-disk Caddyfile (custom mode)."""
        if self._process is not None and self._process.alive:
            raise RuntimeError("Caddy proxy is already running")
        path = _caddyfile_path(self.data_dir)
        if not path.is_file():
            raise RuntimeError("Caddyfile doesn't exist")
        binary = self.binary()
        if binary is None:
            raise RuntimeError("caddy isn't installed")
        env = os.environ.copy()
        process = TunnelProcess(
            [binary, "run", "--config", str(path)],
            env,
            re.compile(r"__caddy_never_ready__"),
        )
        self._process = process
        for _ in range(50):
            if not process.alive:
                raise RuntimeError(f"caddy exited (code {process.proc.returncode}); check {path}")
            if await asyncio.to_thread(_port_open, "127.0.0.1", self.listen_port):
                break
            await asyncio.sleep(0.2)
        else:
            raise RuntimeError("caddy didn't start listening in time")
        return f"http://127.0.0.1:{self.listen_port}"

    # ---------------------------------------------------------------- process

    async def start(self, job: Any, routes: list[dict[str, str]], athena_path: str) -> str:
        """Write the Caddyfile and start ``caddy run``. Returns the local proxy URL."""
        if self._process is not None and self._process.alive:
            raise RuntimeError("Caddy proxy is already running")
        caddyfile = self.generate_caddyfile(routes, athena_path)
        path = _caddyfile_path(self.data_dir)
        path.write_text(caddyfile)
        await job.log(f"Wrote Caddyfile ({len(routes)} routes) to {path}")

        binary = self.binary()
        if binary is None:
            raise RuntimeError("caddy isn't installed")
        env = os.environ.copy()
        process = TunnelProcess(
            [binary, "run", "--config", str(path)],
            env,
            # Readiness is detected by the listen port accepting connections, not a
            # startup line; any pattern that never matches keeps wait_ready unused.
            re.compile(r"__caddy_never_ready__"),
        )
        self._process = process
        # Wait until the listen port accepts connections.
        for _ in range(50):
            if not process.alive:
                raise RuntimeError(f"caddy exited (code {process.proc.returncode}); check {path}")
            if await asyncio.to_thread(_port_open, "127.0.0.1", self.listen_port):
                break
            await asyncio.sleep(0.2)
        else:
            raise RuntimeError("caddy didn't start listening in time")
        return f"http://127.0.0.1:{self.listen_port}"

    async def reload(self, routes: list[dict[str, str]], athena_path: str) -> None:
        """Rewrite the Caddyfile and tell the running Caddy to reload it."""
        caddyfile = self.generate_caddyfile(routes, athena_path)
        path = _caddyfile_path(self.data_dir)
        path.write_text(caddyfile)
        binary = self.binary()
        if binary is None:
            raise RuntimeError("caddy isn't installed")
        if self._process is None or not self._process.alive:
            raise RuntimeError("Caddy proxy isn't running; start it first")
        result = await asyncio.to_thread(
            subprocess.run,
            [binary, "reload", "--config", str(path)],
            capture_output=True,
            text=True,
            timeout=30,
        )
        if result.returncode != 0:
            raise RuntimeError(f"caddy reload failed: {result.stderr or result.stdout}")

    async def stop(self) -> None:
        """Stop the Caddy process Athena owns."""
        if self._process is not None and self._process.alive:
            self._process.stop()
        self._process = None

    def status(self) -> bool:
        """Whether the Caddy process Athena owns is running."""
        return self._process is not None and self._process.alive


def _port_open(host: str, port: int, timeout: float = 1.0) -> bool:
    """Whether `host:port` accepts a TCP connection right now."""
    import socket

    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False
