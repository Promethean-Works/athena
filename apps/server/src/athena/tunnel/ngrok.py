"""Ngrok provider implementation."""

import asyncio
import json
import logging
import os
import platform
import re
import shlex
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape

from athena.tunnel import servicefiles
from athena.tunnel.base import TunnelConfig, TunnelProvider, TunnelStatus
from athena.tunnel.process import TunnelProcess, find_binary

log = logging.getLogger(__name__)


# logfmt line: `... msg="started tunnel" obj=tunnels name=command_line addr=... url=https://x`
_STARTED = re.compile(r'msg="started tunnel".*?\burl=(https://\S+)')
_START_TIMEOUT = 60.0


def _config_file(token: str) -> str:
    """ngrok agent config (v3) with the auth token. The token is JSON-quoted, which is
    valid YAML, so odd characters can't break the file."""
    return f"version: 3\nagent:\n  authtoken: {json.dumps(token)}\n"


def _api_url() -> str | None:
    """The HTTPS URL from the local ngrok agent API (port 4040), if one runs."""
    try:
        with urllib.request.urlopen("http://localhost:4040/api/tunnels", timeout=2) as resp:
            data = json.loads(resp.read().decode())
    except Exception:
        return None
    for tunnel in data.get("tunnels", []):
        if tunnel.get("proto") == "https":
            return tunnel.get("public_url")
    return None


def install_command(system: str | None = None) -> list[str] | None:
    """The package-manager command that installs ngrok here, or None if there is none.

    macOS: Homebrew (a cask). Windows: Scoop, or Chocolatey from an elevated service.
    Linux: Snap, only when Athena runs as root (it can't use sudo without a prompt).
    """
    system = (system or platform.system()).lower()
    if system == "darwin" and (brew := shutil.which("brew")):
        return [brew, "install", "--cask", "ngrok"]
    if system == "windows":
        if scoop := shutil.which("scoop"):
            return [scoop, "install", "ngrok"]
        if choco := shutil.which("choco"):
            return [choco, "install", "ngrok", "-y"]
    snap = shutil.which("snap")
    if system == "linux" and snap and hasattr(os, "geteuid") and os.geteuid() == 0:
        return [snap, "install", "ngrok"]
    return None


class NgrokTunnelProvider(TunnelProvider):
    """Ngrok tunnel provider."""

    @property
    def capability_id(self) -> str:
        return "tunnel.ngrok"

    @property
    def label(self) -> str:
        return "Ngrok"

    def __init__(self) -> None:
        self._process: TunnelProcess | None = None
        self._urls: dict[str, str] = {}

    def _first_port(self, ports: dict[str, int]) -> tuple[str, int]:
        """ngrok free tier serves one tunnel: the default-hostname port, else the first."""
        if "" in ports:
            return "", ports[""]
        return next(iter(ports.items()))

    async def start(self, job: Any, config: TunnelConfig) -> str:
        """Run ngrok and wait until it reports its public URL.

        ngrok's free tier serves one tunnel at a time, so the first mapped port
        (default-hostname first) is exposed; additional mappings are ignored.
        """
        provider_config = config.provider_config or {}
        auth_token = provider_config.get("auth_token")
        domain = provider_config.get("domain")
        subdomain = provider_config.get("subdomain")
        if not auth_token:
            raise ValueError("Ngrok auth token required")
        binary = find_binary("ngrok")
        if binary is None:
            raise RuntimeError("ngrok isn't installed")

        ports = dict(config.ports or {})
        hostname, port = self._first_port(ports) if ports else ("", 80)

        argv = [binary, "http", str(port), "--log", "stdout", "--log-format", "logfmt"]
        if domain:
            argv += ["--domain", domain]
        elif subdomain:
            argv += ["--subdomain", subdomain]
        env = os.environ.copy()
        env["NGROK_AUTHTOKEN"] = auth_token

        await job.log(f"Starting ngrok for http://localhost:{port}")
        process = TunnelProcess(argv, env, _STARTED)
        match = await process.wait_ready(_START_TIMEOUT)
        self._process = process
        self._urls = {hostname: match.group(1)}
        return self._urls[hostname]

    async def stop(self, job: Any) -> None:
        """Stop the ngrok that Athena started."""
        process = self._process
        self._process = None
        self._urls = {}
        if process is None or not process.alive:
            if _api_url() is not None:
                raise RuntimeError(
                    "ngrok is running but Athena didn't start it "
                    "(an auto-start service or another program); stop it there"
                )
            await job.log("The tunnel wasn't running")
            return
        await asyncio.to_thread(process.stop)

    def shutdown(self) -> None:
        if self._process is not None:
            self._process.stop()
            self._process = None
            self._urls = {}

    def status(self) -> TunnelStatus:
        """Athena's own ngrok, else one found through ngrok's local API."""
        if self._process is not None and self._process.alive:
            url = self._urls.get("") or next(iter(self._urls.values()), None)
            return TunnelStatus(
                running=True,
                public_url=url,
                public_urls=self._urls,
                provider="ngrok",
                detail=f"Ngrok tunnel active: {url}",
            )
        public_url = _api_url()
        if public_url is not None:
            return TunnelStatus(
                running=True,
                public_url=public_url,
                public_urls={"": public_url},
                provider="ngrok",
                detail=f"Ngrok tunnel active (started outside Athena): {public_url}",
            )
        if self._process is not None:
            detail = f"ngrok exited (code {self._process.proc.returncode})"
        else:
            detail = "Ngrok not running"
        return TunnelStatus(running=False, provider="ngrok", detail=detail)

    def get_config_schema(self) -> dict:
        """Return JSON schema for Ngrok configuration."""
        return {
            "type": "object",
            "properties": {
                "auth_token": {
                    "type": "string",
                    "title": "Auth Token",
                    "description": "Your ngrok auth token (required)",
                    "format": "password",
                },
                "domain": {
                    "type": "string",
                    "title": "Custom Domain",
                    "description": "Custom domain (requires paid plan)",
                },
                "subdomain": {
                    "type": "string",
                    "title": "Subdomain",
                    "description": "Custom subdomain (requires paid plan)",
                },
            },
            "required": ["auth_token"],
        }

    async def install(self, job: Any) -> None:
        """Install ngrok with the host's package manager.

        ngrok publishes no checksum or signature for its direct downloads, so Athena
        doesn't fetch the binary itself: the package managers check what they install.
        """
        from athena.jobs import run_or_fail

        argv = install_command()
        if argv is None:
            raise RuntimeError(
                "Athena can't install ngrok on this host automatically (no supported package "
                "manager). Install it from https://ngrok.com/download, which has signed "
                "packages, then try again."
            )
        await job.log(f"Installing ngrok with {Path(argv[0]).stem}")
        await run_or_fail(job, argv, "Installing ngrok")

    async def configure_service(
        self,
        job: Any,
        enabled: bool,
        ports: dict[str, int] | None = None,
        provider_config: dict | None = None,
    ) -> None:
        """Configure systemd/launchd/Task Scheduler for auto-start.

        The service runs `ngrok http <port> --config <file>`; the file holds the auth
        token and is readable by its owner only. The free tier exposes one tunnel:
        the default-hostname port, else the first mapping. Enabling needs the saved
        auth token."""

        system = platform.system().lower()
        config_path = servicefiles.private_dir() / "ngrok.yml"
        if enabled:
            token = (provider_config or {}).get("auth_token")
            if not token:
                raise ValueError("Save the ngrok auth token before enabling auto-start")
            binary = find_binary("ngrok")
            if binary is None:
                raise RuntimeError("ngrok isn't installed")
            servicefiles.write_private(config_path, _config_file(token))
            service_ports = dict(ports or {})
            service_port = (
                service_ports.get("", next(iter(service_ports.values()))) if service_ports else 80
            )
            argv = [binary, "http", str(service_port), "--config", str(config_path)]
        else:
            argv = []

        if system == "linux":
            await self._configure_systemd(job, enabled, argv)
        elif system == "darwin":
            await self._configure_launchd(job, enabled, argv)
        elif system == "windows":
            await self._configure_windows_task(job, enabled, argv)
        if not enabled:
            servicefiles.remove_private(config_path)

    async def _configure_systemd(self, job: Any, enabled: bool, argv: list[str]) -> None:
        """Configure systemd service."""
        service_content = f"""[Unit]
Description=Ngrok Tunnel
After=network.target

[Service]
Type=simple
ExecStart={shlex.join(argv)}
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
"""
        service_path = Path("/etc/systemd/system/ngrok.service")
        if enabled:
            service_path.write_text(service_content)
            subprocess.run(["systemctl", "daemon-reload"], check=False)
            subprocess.run(["systemctl", "enable", "ngrok"], check=False)
            subprocess.run(["systemctl", "start", "ngrok"], check=False)
            await job.log("Enabled ngrok systemd service")
        else:
            subprocess.run(["systemctl", "stop", "ngrok"], check=False)
            subprocess.run(["systemctl", "disable", "ngrok"], check=False)
            if service_path.exists():
                service_path.unlink()
            subprocess.run(["systemctl", "daemon-reload"], check=False)
            await job.log("Disabled ngrok systemd service")

    async def _configure_launchd(self, job: Any, enabled: bool, argv: list[str]) -> None:
        """Configure launchd agent."""
        args = "\n".join(f"        <string>{escape(a)}</string>" for a in argv)
        plist_content = f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.athena.tunnel.ngrok</string>
    <key>ProgramArguments</key>
    <array>
{args}
    </array>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
</dict>
</plist>
"""
        plist_path = Path.home() / "Library" / "LaunchAgents" / "com.athena.tunnel.ngrok.plist"
        if enabled:
            plist_path.parent.mkdir(parents=True, exist_ok=True)
            plist_path.write_text(plist_content)
            subprocess.run(["launchctl", "load", str(plist_path)], check=False)
            await job.log("Enabled ngrok launchd agent")
        else:
            subprocess.run(["launchctl", "unload", str(plist_path)], check=False)
            if plist_path.exists():
                plist_path.unlink()
            await job.log("Disabled ngrok launchd agent")

    async def _configure_windows_task(self, job: Any, enabled: bool, argv: list[str]) -> None:
        """Configure Windows Task Scheduler."""
        if enabled:
            cmd = [
                "schtasks",
                "/Create",
                "/TN",
                "Athena Ngrok Tunnel",
                "/TR",
                servicefiles.windows_command(argv),
                "/SC",
                "ONLOGON",
                "/RL",
                "HIGHEST",
                "/F",
            ]
            subprocess.run(cmd, check=False)
            await job.log("Enabled ngrok Windows scheduled task")
        else:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", "Athena Ngrok Tunnel", "/F"],
                check=False,
            )
            await job.log("Disabled ngrok Windows scheduled task")
