# Spec: Package manager sources (taps, buckets, remotes, repos)

**Status:** Built (2026-12-05) · **Milestone:** M5 follow-up · **Design:** `docs/design/platform.md` (Package managers per OS)

## Goal

Let an admin add and remove the *sources* that a package manager searches — Homebrew taps, Scoop buckets, Flatpak remotes, apt/dnf/pacman/yum repositories, winget sources — from Athena's Packages page, instead of doing it by hand in a terminal. Each manager's available sources are listed, with add (and, where the manager supports it, remove) actions, streamed as jobs like installs.

## Non-goals

- No editing of individual repository definitions (priority, gpgcheck, baseurl edits) beyond add/remove of whole sources.
- No auto-adding sources during setup or manager install.
- No package pinning or version locking.
- Snap (no separate sources) and MacPorts (port selfupdate handles its tree) are read-only/no-op here.

## Platforms

| OS | Managers with sources | Add/remove |
|---|---|---|
| macOS | Homebrew (taps) | `brew tap` / `brew untap` |
| Linux | apt (repos), dnf/yum (repos), pacman (repos), Flatpak (remotes), Homebrew (taps) | distro-specific commands |
| Windows | Scoop (buckets), winget (sources) | `scoop bucket add/remove`, `winget source add/remove` |

## Design

### Server

- New capability-ish list on each manager: `supports_sources: bool` and methods `list_sources()`, `add_source(name, url=None)`, `remove_source(name)` returning argv (run as jobs), mirroring install/uninstall.
- New routes under `/api/packages/{manager}/sources`:
  - `GET` → list of `{name, url, enabled}` (manager-specific).
  - `POST` → add a source (admin, audited as `package.source.add`), returns a job.
  - `DELETE /{name}` → remove (admin, audited).
- Validation: source names/URLs validated with the existing `PACKAGE_NAME`/URL patterns; only https for remote sources where the manager allows it.
- Privilege: apt/dnf/pacman changes need root (Linux service already root); Homebrew on macOS runs as the user.

### Web

- A "Sources" tab/section on each manager panel listing current sources with remove buttons and an "Add source" dialog (name + optional URL), streaming the job.

### Assistant / MCP

- None; source management is admin-only via the UI, not an assistant tool.

### Security

- Admin only; fixed command argv (no shell); names/URLs validated; audited.

## Parts

1. Server: source listing + add/remove argv per manager, routes, validation, tests with fixtures.
2. Web: Sources UI in manager panel, add dialog, job streaming.
3. Docs + handoff.

## Acceptance checks

- Unit: each manager's source parser against fixtures; routes reject non-admin and bad names.
- Browser: sources list, add, remove on a faked host.
- Real host: at least Homebrew tap add/remove on macOS.

## Open questions

- apt repo add needs a .list/.sources file edit + apt update: implement via `add-apt-repository` if present, else manual file write?
- Should removing a source also uninstall packages from it?
