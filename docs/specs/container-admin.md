# Spec: Container admin (Cosmos-style)

**Status:** Approved (2026-12-24); all 6 parts done · **Milestone:** new · **Design:** `docs/design/apps.md`

## Goal

An admin can manage any container on the host from the Containers page: see it in detail, change its settings without losing data, create new ones, and tidy networks, volumes and images. Cosmos Server's ServApps screens are the feature reference. No Cosmos code is copied (Apache 2.0 with the Commons Clause).

## Today

The page has Containers, Networks and Volumes tabs: start/stop/restart/remove, logs (live and download), shell. The API also has stats, run, recreate and update, with no UI.

`recreate` and `update` keep only image, ports, env and networks. They drop mounts, restart policy, labels, command, user, devices and limits, and remove the old container before knowing the new one starts. Part 1 fixes this before any UI calls them.

## Non-goals

- Lazy start (stop when idle, wake on request): needs a waking proxy, so it gets its own spec.
- URL editing per container: apps already get routes through Caddy and tunnels.
- Docker event history, stored metrics history, Swarm and overlay networks.
- Scheduled auto-update: see `docs/specs/app-updates.md`.

## Platforms

Linux, macOS and Windows, gated by the `containers` capability. No new capability id. Device mapping is offered only on Linux hosts.

## Design

- **Server:** `containers/service.py` gains a full-fidelity `ContainerSpec` model (read from inspect, used to create and recreate). Recreate renames the old container, creates and starts the new one, and removes the old one only on success; otherwise it restores it. Slow work (pull, recreate) runs as jobs. Every change is audited.
- **Compose ownership:** containers that belong to a compose project are not edited in place, because the next `compose up` would undo it. The page links to the app's compose editor instead. Actions, logs, stats and shell still work.
- **Web:** a detail page (`/containers/view?id=`, same pattern as `/apps/view`) with tabs Overview, Logs, Terminal, Settings, Network, Storage. All strings translated (the current volumes tab has English ones).
- **Assistant / MCP:** no new tools in this spec.
- **Security:** admin only, as today. Env values are hidden until revealed. Bind mounts, devices and host networking give a container control of the host; the UI says so before saving. Every value passed to the CLI is validated so it can't be read as a flag.
- **Dependencies:** none new.

## Parts

One PR each.

1. **Safe recreate:** `ContainerSpec`, rollback, tests against a fake and a real `athena-test-*` container.
2. **Detail page:** overview, live CPU/memory/network, logs with search, terminal, pause/unpause/kill, state and project filters, search on the list.
3. **Settings:** image (pull and recreate), restart policy, user, env, labels, memory and CPU limits, rename.
4. **Network and storage:** port bindings, attach/detach networks, DNS; bind, volume and tmpfs mounts with read-only.
5. **Create and import:** form to create a container; import compose or `docker run` as an app (reuses `/apps/new`).
6. **Cleanup:** stack actions, remove dialog that also offers the container's networks and volumes (unticked), network details, images tab with pull, remove and prune.

## Acceptance checks

- Recreate keeps every `ContainerSpec` field; a failing new container restores the old one with its data.
- Compose-owned containers reject settings changes with a clear message.
- `athena-ui-verify` per part, including phone width and dark mode, using only `athena-test-*` objects.
- Runtime stopped or missing: the existing empty state.

## Decisions (2026-12-24)

- Compose-owned containers, including store apps, can't be edited or recreated in place; the UI links to the app.
- The Images tab is in scope.
- Part 1 keeps `ContainerSpec` as the inspect JSON passed back to the Engine API, not a typed model of every field. Part 3 adds types for what it edits.
- An image that migrates data in a volume and then fails leaves that data migrated: rollback restores the container, not its volumes.
- If Athena stops during a recreate, the old container stays stopped as `<name>-athena-old-<id>`; nothing recovers it at start-up yet.
- A user-set MAC address on a stopped container is lost: the engine doesn't report it.
