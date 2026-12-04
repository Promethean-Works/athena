# Spec: Unified app manager

**Status:** Draft · **Milestone:** new (after 0.1.0) · **Design:** `docs/design/apps.md`, `docs/design/platform.md`

## Goal

One place to find, install, and remove everything that can be installed on this server — Docker Compose apps, command-line tools, and host packages — with each entry showing how it will be installed (Docker, package manager, vendor installer, `install.sh`, …). The built-in catalog becomes the fallback for apps that no other catalog lists, and apps can declare a command-line installer (e.g. a pinned `install.sh` from a project's releases) instead of a compose file.

## Non-goals

- No new package manager implementations (reuse `athena/packages/`).
- No auto-install of anything; every install is an explicit admin action.
- No replacing the package-manager UI outright — it becomes a filtered view of the unified manager.
- No shell strings for installs: argv only, as already enforced for packages.

## Platforms

Capability-gated per OS. A host that can't run Docker shows only command/package apps; a host with no detected package manager shows only its installable managers and container apps. The manifest already drives this (`containers`, `packages.*`).

## Design

- **Catalog schema:** add `kind` to `x-athena`: `compose` (default), `command`, `package`. Compose apps keep working unchanged. Command apps declare `install.argv`, `detect.argv` (is it installed?), `uninstall.argv`, `update.argv` (optional), and `platforms`. Package apps reference a manager + package name and delegate to `athena/packages/`. An app may declare multiple install methods and the UI picks the best available one for the host, showing the chosen method.
- **Server:** `athena/apps/manager.py` unifies lifecycle over the three kinds, dispatching to compose runtime, the job runner (argv), or a package manager. One SQLite table for "installed software" with a `kind` column; migrations via Alembic. Detect-installed probes run on demand and are cached.
- **Web:** Store page gains a kind filter and a "How it's installed" badge per card and on the install page (Docker / Homebrew / apt / installer script / …). Package-manager tabs become a saved filter view of the same list. Unified details sheet.
- **Assistant / MCP:** one `install_software` / `uninstall_software` tool wrapping the manager, gated by capabilities; approval required for changes, as today.
- **Security:** argv-only installs, allow-listed download hosts for any fetched installer, SHA-256 checks where a vendor publishes one, audit entries `app.install`/`app.uninstall` with kind recorded. Secrets never logged.

## Parts

1. Catalog schema + `kind: command` support (server parsing, validation, tests) — no UI yet.
2. Command-app lifecycle (detect/install/uninstall/update) as jobs, SQLite record, API.
3. Unified manager API + kind-aware app records; migrate existing compose apps to `kind: compose`.
4. Store UI: kind filter, install-method badge, unified details.
5. Package apps surfaced in the store; deprecate the standalone Packages tab (keep as filter).
6. Assistant/MCP tool unification.

## Acceptance checks

- Unit: schema validation rejects shell strings and missing argv; lifecycle dispatch per kind; detect probes.
- Browser: install a command app, see its badge, uninstall it; filter by kind; package app installs via store.
- Real host: `install.sh`-style app on Linux/macOS; package app end to end.
- Failure cases: missing capability → app hidden; detect probe failure → "unknown" state, not crash.

## Open questions

- **Store vs. Packages page:** keep Packages as a filter view or remove it? Recommendation: keep as a filter for one release, then remove — avoids breaking muscle memory.
- **Multiple install methods per app:** allow and auto-pick, or one method per app entry? Recommendation: allow variants (`compose.postgres.yaml`-style) so one app can offer Docker and a native package.
- **Catalog ownership:** command apps in the built-in catalog only, or also remote catalogs? Recommendation: both, same as compose — but command apps need a trust review before a remote catalog is added.
- **Detection freshness:** probe on every page load or cache? Recommendation: cache 5 min, manual refresh button.
