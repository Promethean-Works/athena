"""Port mappings on the Tailscale address: `<node>.ts.net:<port>` -> `localhost:<port>`.

Tailscale keeps them (`serve`/`funnel --bg` outlive Athena and reboots), so nothing is
stored here: the list is read back from Tailscale. Port 443 is Athena's own remote
access (`tailscale.py`) and is left out. Funnel (public) allows only `FUNNEL_PORTS`,
over HTTPS; any other port is reachable from the tailnet only.
"""

import json
import subprocess
from dataclasses import dataclass

from athena.tunnel import tailscale

FUNNEL_PORTS = (8443, 10000)
ATHENA_PORT = 443


@dataclass(frozen=True)
class Mapping:
    port: int
    kind: str
    """`https`, `http` or `tcp`: the flag that turns it off again."""
    public: bool
    target: str
    url: str | None


class PortMappingError(Exception):
    """Tailscale couldn't do it. The message is for the admin."""


def mappings_from(serve_config: dict) -> list[Mapping]:
    """The mappings in `tailscale serve status --json`."""
    web = serve_config.get("Web") or {}
    funnel = serve_config.get("AllowFunnel") or {}
    found = []
    for text, tcp in (serve_config.get("TCP") or {}).items():
        port = int(text)
        if port == ATHENA_PORT:
            continue
        host_port = next((k for k in web if k.rpartition(":")[2] == text), None)
        public = any(on and k.rpartition(":")[2] == text for k, on in funnel.items())
        if tcp.get("HTTPS") or tcp.get("HTTP"):
            kind = "https" if tcp.get("HTTPS") else "http"
            handler = ((web.get(host_port) or {}).get("Handlers") or {}).get("/") or {}
            target = handler.get("Proxy") or ""
            url = f"{kind}://{host_port}" if host_port else None
        else:
            kind, target, url = "tcp", tcp.get("TCPForward") or "", None
        found.append(Mapping(port, kind, public, target, url))
    return sorted(found, key=lambda m: m.port)


def _run(args: list[str]) -> str:
    try:
        result = tailscale._run(args, tailscale._TIMEOUT)
    except FileNotFoundError:
        raise PortMappingError("Tailscale isn't installed") from None
    except subprocess.TimeoutExpired as exc:
        # It waits for the admin to allow the feature, and prints the link to do that.
        out = exc.stdout or b""
        said = out.decode(errors="replace") if isinstance(out, bytes) else out
        raise PortMappingError(said.strip() or "Tailscale didn't answer in time") from None
    if result.returncode != 0:
        raise PortMappingError((result.stderr or result.stdout).strip())
    return result.stdout


def list_mappings() -> list[Mapping]:
    out = _run(["serve", "status", "--json"])
    return mappings_from(json.loads(out) if out.strip() else {})


def add(port: int, local_port: int, *, public: bool) -> None:
    command, scheme = ("funnel", "https") if public else ("serve", "http")
    _run([command, "--bg", f"--{scheme}={port}", f"http://127.0.0.1:{local_port}"])


def remove(mapping: Mapping) -> None:
    command = "funnel" if mapping.public else "serve"
    _run([command, f"--{mapping.kind}={mapping.port}", "off"])
