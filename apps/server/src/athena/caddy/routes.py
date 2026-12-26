"""Which app is served at which path, and the Caddyfile that does it.

Athena's own UI has pages under `/apps/`, so an app only takes `/apps/<name>` and what's
below it, and never a name one of those pages uses (`RESERVED_NAMES`).

Most apps don't know they live under a path: they answer at `/` and link to `/static/x`.
Three rules make those work without configuring the app:

- the prefix is removed before the request reaches the app;
- a redirect to `/login` is rewritten to `/apps/<name>/login`;
- a request for `/static/x` whose Referer is a page of the app is redirected to
  `/apps/<name>/static/x` (a redirect, so what that file loads has the right Referer too).

Apps with a "base URL" setting of their own want the path left in: `keep_prefix`.
"""

import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from urllib.parse import urlsplit

from athena.auth.deps import COOKIE_NAME

PREFIX = "/apps/"
RESERVED_NAMES = frozenset({"new", "view"})
"""Pages of Athena's UI under /apps/ (apps/web/app/(app)/apps; a test compares them)."""

VIA_HEADER = "X-Athena-Caddy"
"""Set on requests Caddy forwards to Athena, so it knows links to apps can be relative."""

MAX_PATH = 63  # App.caddy_path
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]*")
_HOST = re.compile(r"[A-Za-z0-9]([A-Za-z0-9.-]*[A-Za-z0-9])?|[0-9A-Fa-f:.]+")
# Which of several published ports is the web page: by the port inside the container.
_WEB_PORTS = (80, 8080, 3000, 8000, 5000, 443, 8443)


@dataclass(frozen=True)
class Route:
    """An app's place in the Caddyfile."""

    name: str
    path: str
    upstream: str | None
    """`http://host:port`, or None while the app has no port to forward to."""
    keep_prefix: bool = False


def normalize_path(raw: str) -> str:
    """`/apps/<name>` from what an admin typed (`jellyfin`, `/jellyfin`, `/apps/jellyfin/`).
    Raises ValueError with a message for the admin."""
    name = raw.strip().lower().removeprefix("/").removeprefix("apps/").removesuffix("/")
    if not _NAME.fullmatch(name):
        raise ValueError(
            "Use one name after /apps/: letters, digits, dashes and underscores, "
            "starting with a letter or digit"
        )
    if name in RESERVED_NAMES:
        raise ValueError(f"{PREFIX}{name} is a page of Athena. Pick another name")
    path = PREFIX + name
    if len(path) > MAX_PATH:
        raise ValueError(f"The path is too long (at most {MAX_PATH} characters)")
    return path


def free_path(name: str, taken: Iterable[str]) -> str:
    """The path a new app gets: `/apps/<name>`, or `/apps/<name>-2` and so on."""
    used = set(taken)
    base = name.lower()[: MAX_PATH - len(PREFIX) - 4]
    for n in range(1, 1000):
        candidate = PREFIX + (base if n == 1 else f"{base}-{n}")
        if candidate not in used and candidate.removeprefix(PREFIX) not in RESERVED_NAMES:
            return candidate
    raise ValueError(f"No free path for {name}")


def check_target(raw: str) -> str:
    """A custom app's address as `http(s)://host[:port]`. It goes into the Caddyfile, so
    nothing else is let through. Raises ValueError with a message for the admin."""
    problem = "Enter a local address such as http://localhost:8123"
    try:
        url = urlsplit(raw.strip())
        port = url.port
    except ValueError:
        raise ValueError(problem) from None
    host = url.hostname or ""
    if url.scheme not in ("http", "https") or not _HOST.fullmatch(host) or url.username:
        raise ValueError(problem)
    if url.path not in ("", "/") or url.query or url.fragment:
        raise ValueError("Leave out what comes after the port: Caddy forwards every path")
    if port == 0:
        raise ValueError(problem)
    netloc = f"[{host}]" if ":" in host else host
    return f"{url.scheme}://{netloc}" + (f":{port}" if port else "")


def published_ports(ports: Iterable[str]) -> list[int]:
    """Host ports of an app's containers (`8080→80/tcp`), the likeliest web page first."""
    found: dict[int, tuple[int, int]] = {}
    for text in ports:
        host, _, inner = text.partition("→")
        private, _, protocol = inner.partition("/")
        if protocol != "tcp" or not host.isdigit() or not private.isdigit():
            continue
        inside = int(private)
        rank = _WEB_PORTS.index(inside) if inside in _WEB_PORTS else len(_WEB_PORTS)
        port = int(host)
        found[port] = min(found.get(port, (rank, port)), (rank, port))
    return sorted(found, key=lambda p: found[p])


def web_ports(ports: Iterable[str]) -> set[int]:
    """The published host ports that lead to a usual web port inside the container."""
    found: set[int] = set()
    for text in ports:
        host, _, inner = text.partition("→")
        private, _, protocol = inner.partition("/")
        if (
            protocol == "tcp"
            and host.isdigit()
            and private.isdigit()
            and int(private) in _WEB_PORTS
        ):
            found.add(int(host))
    return found


def _app_block(route: Route) -> list[str]:
    path = route.path
    if route.upstream is None:
        return [
            f"handle {path}/* {{",
            f'\trespond "{route.name} isn\'t running, or has no web port." 503',
            "}",
        ]
    proxy = [
        f"header_up X-Forwarded-Prefix {path}",
        # The app has no business with the visitor's Athena session.
        f'header_up Cookie "{COOKIE_NAME}=[^;]*(; *)?" ""',
        # The Referer rule below needs the page's path, on this origin only.
        "header_down Referrer-Policy same-origin",
        "stream_close_delay 5m",
    ]
    if route.upstream.startswith("https://"):
        proxy.append("header_up Host {upstream_hostport}")
    if not route.keep_prefix:
        proxy += [
            # Same-host absolute, already prefixed and plain redirects, in that order.
            'header_down Location "^https?://{http.request.hostport}/" "/"',
            f'header_down Location "^{path}(/|$)" "/"',
            f'header_down Location "^/([^/].*)?$" "{path}/$1"',
        ]
    return [
        f"{'handle' if route.keep_prefix else 'handle_path'} {path}/* {{",
        f"\treverse_proxy {route.upstream} {{",
        *(f"\t\t{line}" for line in proxy),
        "\t}",
        "}",
    ]


def caddyfile(
    routes: Sequence[Route],
    *,
    port: int,
    athena: str,
    bind: str | None = None,
    admin: str | None = None,
) -> str:
    """The Caddyfile: `routes` under /apps/, everything else to `athena` (`host:port`).

    `bind` limits the address listened on (Athena's own when it isn't every interface).
    `admin` is the address `caddy reload` uses; None turns that off."""
    every_path = " ".join(f"{r.path} {r.path}/*" for r in routes)
    body: list[str] = []
    for route in routes:
        # 307, not 308: browsers remember a 308 after the app moves to another path.
        body += [f"redir {route.path} {route.path}/{{?query}} 307", *_app_block(route), ""]
    for i, route in enumerate(routes):
        body += [
            f"@from_{i} {{",
            f'\theader_regexp Referer "^https?://[^/]+{route.path}([/?#]|$)"',
            f"\tnot path {every_path}",
            "}",
            f"redir @from_{i} {route.path}{{uri}} 307",
            "",
        ]
    body += [
        "handle {",
        f"\treverse_proxy {athena} {{",
        f"\t\theader_up {VIA_HEADER} 1",
        "\t\tstream_close_delay 5m",
        "\t}",
        "}",
    ]
    lines = [
        "# Written by Athena (Settings → Caddy). Edits here are lost unless you turn on",
        "# the custom Caddyfile there.",
        "{",
        f'\tadmin "{admin}"' if admin else "\tadmin off",
        "\tauto_https off",
        "\tpersist_config off",
        "\tgrace_period 3s",
        "\tservers {",
        # A tunnel client connects from this host and says who the visitor really is.
        "\t\ttrusted_proxies static 127.0.0.0/8 ::1",
        "\t\ttrusted_proxies_strict",
        "\t}",
        "}",
        "",
        f":{port} {{",
        *([f"\tbind {bind}"] if bind else []),
        "\troute {",
        *(f"\t\t{line}" if line else "" for line in body),
        "\t}",
        "}",
    ]
    return "\n".join(lines) + "\n"
