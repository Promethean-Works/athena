# Container networks

**Status:** Draft · **Milestone:** M9 (containers) · **Design:** `docs/design/platform.md`

## Goal

Manage Docker networks from the UI, and let containers (and Athena itself) reach each other by name (`http://transmission`) on a shared user-defined bridge network. Mirrors Cosmos Server's network model (`src/docker/api_networks.go`).

## Background

Athena today only manages container lifecycle. Networks are whatever compose creates. Containers cannot resolve each other by name unless they share a user-defined bridge network (Docker's default bridge has no DNS). CasaOS/Cosmos expose network CRUD + attach/detach to solve this.

## API (server)

Runtime capability gated, admin-only, under `/api/containers`.

- `GET /networks` → list networks (id, name, driver, scope, containers count).
- `POST /networks` body `{ name, driver?, subnet?, parent? }` → create; `CheckDuplicate`.
- `DELETE /networks/{id}` → remove; auto-detach if a single container attached (Cosmos behavior).
- `GET /containers/{ref}/networks` → `{ networks: [...all], containerNetworks: {...attached} }`.
- `POST /containers/{ref}/networks/{name}` → attach.
- `DELETE /containers/{ref}/networks/{name}` → detach (block detaching self from bridge when Athena runs in-container, like Cosmos).

Service layer in `athena/containers/service.py` wraps `runtime.client().network`.

## UI

- New "Networks" tab on `/containers`: list, create dialog, delete.
- Per-container: list attached networks + attach/detach dialog.
- Optional: "attach Athena" toggle on create (Cosmos `attachCosmos`), so the panel can reach containers by name.

## App install integration (later part)

- When installing an app, optional picker to attach its containers to an existing network instead of only its own.

## Out of scope (v1)

- macvlan/overlay drivers beyond bridge + host + none.
- Network-scoped env injection into apps.

## Parts

- Part 1: service + API + tests.
- Part 2: UI.
- Part 3: app-install attach picker.
