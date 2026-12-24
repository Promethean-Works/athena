# Spec: Tailscale tunnel path-based routing

**Status:** Superseded by `docs/design/tunnels.md` (one address for Athena and its apps) · **Milestone:** Backlog (tunnel follow-ups, #150) · **Design:** `docs/design/tunnels.md` (new §4.8.1 "Path-based routing")

## Goal

The admin can expose Athena and its installed apps through a single tunnel on path prefixes instead of only one port. After this:

- **Athena on a custom path:** `https://<tailnet>.ts.net/athena/` serves Athena instead of `https://<tailnet>.ts.net/` (root).
- **Auto-created app paths:** installing a store app (e.g. Jellyfin) creates a path like `/apps/jellyfin` that proxies to the app's container web port; the admin can change it.
- **Custom paths for other apps:** any non-Athena app (a container not installed by Athena, or a host service) can be exposed at a custom path like `/home-assistant` → `http://localhost:8123`.

All paths share one tunnel hostname:port (Tailscale Funnel, Cloudflare quick and ngrok all expose a single port on one address), so a reverse proxy in front of Athena does the path-based routing.

## Non-goals

- A domain per app (`jellyfin.home.lan`) — that's the separate HTTPS + reverse proxy item (`docs/plans/improvements.md` Phase 2).
- Athena serving apps' static assets directly — the proxy forwards to each app's own container/port.
- HTTPS termination by the proxy for tunnel traffic (the tunnel terminates TLS; the proxy speaks plain HTTP to Athena and apps locally).
- Running the proxy on macOS/Windows without Docker (the proxy needs a container runtime or a downloadable binary; see Platforms).

## Platforms

Cross-platform: Linux, macOS, Windows. The reverse proxy is **Caddy** (single static binary, Apache-2.0), downloaded per-platform like cloudflared/lego and recorded in `docs/design/licenses.md`. New capability `tunnel.proxy` (always reported when Caddy is available), gating the UI paths section. On hosts where Caddy can't run, the paths UI is hidden and Athena serves at root as today.

Caddy is configured through a generated Caddyfile and runs as its own process (started/stopped/reloaded with the tunnel), not inside Athena's uvicorn process. It listens on a local port; the tunnel exposes that port publicly.

## Design

### Data model

`SystemSettings` (`apps/server/src/athena/system_settings.py`, `system` section of athena.json):

- `athena_path: str = ""` — base path Athena serves itself under. `""` = root (`/`). Set to `"/athena"` so `tunnel.url/athena/` is Athena.
- `tunnel_paths: dict[str, str] = {}` — public path → local target for the reverse proxy:
  - Key: public path prefix (must start with `/`, no trailing slash, e.g. `"/athena"`, `"/apps/jellyfin"`, `"/home-assistant"`).
  - Value: target — `"athena"` (serve Athena here), `"app:<name>"` (proxy to an installed app's container web port), or `"http://<host>:<port>"` (arbitrary local target for non-Athena apps).
  - The empty key `""` means root. Only one entry may target `"athena"`.

`App` DB model (`apps/server/src/athena/db/models.py`) — new column via Alembic migration:

- `tunnel_path: str | None = None` — the path this app is exposed at through the tunnel (e.g. `"/apps/jellyfin"`). Auto-set when a catalog app is installed; editable by the admin; `NULL` means not exposed.

### Server

**Reverse proxy (`athena/tunnel/proxy.py`):**

- `CaddyProxy`: downloads the Caddy binary (pinned release, SHA-256 verified, into `<data-dir>/bin/caddy`), writes a generated Caddyfile to `<data-dir>/caddy/Caddyfile`, and manages a `caddy run` process (start/stop/reload).
- Caddyfile routes (generated from `athena_path` + `tunnel_paths` + app `tunnel_path`s):
  - `<athena_path>` → `http://127.0.0.1:8420` (Athena; Athena created with `root_path=athena_path`)
  - `<app.tunnel_path>` → `http://127.0.0.1:<app web port>` (the app container)
  - `<custom path>` → `<http://host:port>` target
  - `reverse_proxy` with `header_up X-Forwarded-Prefix {path}` so apps know their external prefix.
- Caddy listens on `settings.port` + 1 by default (configurable); the tunnel exposes that port.
- When `athena_path` is non-empty, Athena's FastAPI is created with `root_path=athena_path` so routes (`/api/...`, StaticFiles at `/`) match under the prefix and generated URLs carry it.
- The proxy (re)starts when `athena_path`, `tunnel_paths`, or any app's `tunnel_path` changes, and whenever the tunnel starts.

**Tunnel providers:** unchanged except they now expose the proxy's local port instead of Athena's port:
- `tunnel_ports` maps public hostname → local port. The default (`""`) now points at the Caddy proxy port when path routing is configured, else Athena's port.
- Tailscale: `funnel --bg <proxy-port>` per mapped port (already done for multi-port).

**API (`api/tunnel.py`):**

- `PUT /api/tunnel/config` accepts new fields `athena_path` and `tunnel_paths` on `TunnelConfigRequest`.
- `GET /api/tunnel/status` returns `proxy_url` (the local proxy URL) and `proxy_port` so the UI can show the local address.
- App routes (`api/apps.py`): `PUT /api/apps/{name}/tunnel-path` sets an app's `tunnel_path` (validates no collision with `athena_path` or other paths).

**Apps DB migration:** `0020_app_tunnel_path.py` — add `tunnel_path` column to `apps`, nullable.

### Web

Settings → Tunnel (existing `tunnel-card.tsx`):

- **"Athena path"** text input (default empty = root). Shows the public URL Athena will be at.
- **"App paths"** table: one row per installed app with its `tunnel_path` (auto-created for catalog apps), editable, with a "remove path" option.
- **"Custom paths"** table: path → `http://host:port` for non-Athena apps; add/remove rows.
- Capability-gated: hidden when `tunnel.proxy` capability isn't ready.

Locale keys: `tunnel.path.*` in `apps/web/locales/en/settings.json`.

### Assistant / MCP

None (read-only `tunnel_status` already exists; no new tools).

### Security

- Admin-only routes (same as all tunnel/app routes).
- Path validation: must start with `/`, only `[A-Za-z0-9_-]`, no `..`, no trailing slash, no collision with `/api`, `/s`, `/dav`, or another path.
- Target validation: `"athena"`, `"app:<name>"` (must be an installed app), or `http://<host>:<port>` (host validated, port 1–65535).
- Caddy binary checksum-verified before first run; config generated server-side, never user-written.

### Dependencies

- Caddy (Apache-2.0), downloaded at runtime into `<data-dir>/bin/`, recorded in `docs/design/licenses.md`. No new Python packages.

## Parts

1. **Part 1 — Proxy infra + `athena_path`:** `athena/tunnel/proxy.py` (Caddy download/manage/generate Caddyfile), `athena_path` setting, FastAPI `root_path`, tunnel exposes proxy port, API fields, DB migration, tests.
2. **Part 2 — App paths:** auto-create `tunnel_path` on catalog app install, editable via API + UI, Caddy routes to app containers.
3. **Part 3 — Custom paths:** `tunnel_paths` for arbitrary `http://host:port` targets, UI tables for app + custom paths, locale keys.
4. **Part 4 — Docs + real-host verification:** design section, decision row, `athena-host-test` on Linux/macOS/Windows.

## Acceptance checks

- `athena_path="/athena"`: `http://127.0.0.1:<proxy-port>/athena/` serves Athena's UI; `http://127.0.0.1:<proxy-port>/api/health` still works at root (API not under the path — only the UI path is prefixed) — clarify: with `root_path`, ALL of Athena is under `/athena`, so `/athena/api/health`.
- Install Jellyfin → `/apps/jellyfin` auto-created → proxies to Jellyfin's container web port.
- Custom path `/home-assistant` → `http://localhost:8123` serves Home Assistant (not installed by Athena).
- No two paths collide; invalid paths rejected with 400 at save time.
- Changing `athena_path` or a path reloads Caddy without restarting Athena.
- Tunnel (Tailscale) exposes the proxy port; public URL serves paths correctly.
- Tests: proxy Caddyfile generation, path validation, `root_path` routing, migration up/down; UI: path editor add/remove/edit verified via `athena-ui-verify`.

## Open questions

- **Does `root_path` break the API?** With `root_path="/athena"`, ALL routes including `/api/...` move under `/athena/api/...`. Is that intended (Athena entirely under one path) or should only the UI be prefixed? **Recommendation:** prefix all of Athena — simpler, one prefix, tunnel.url/athena/api/... works. The static web mount and `/s/{token}` share page stay at root? No — `/s` is a public share page; it should probably stay at root. Need to decide which routes are under `root_path` vs root. I'll proxy `/athena` to Athena-with-root_path and keep `/s` at root through Caddy.
- **Caddy on macOS without Homebrew:** Caddy binary download covers it; no package manager needed.
- **Port for Caddy:** default `settings.port + 1`; configurable? **Recommendation:** fixed offset +1, not user-configurable in v1 (keeps it simple; the tunnel maps whatever port Caddy listens on).
- **Who restarts Caddy when an app's web port changes?** Caddy reloads on any `tunnel_paths` change; app start/stop events trigger a reload too.
