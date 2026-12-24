# Spec: Caddy escape hatch (direct Caddyfile edit)

**Status:** Implemented · **Design:** `docs/design/tunnels.md`

## Goal

The admin can edit the Caddyfile Athena runs directly (advanced), instead of only
the structured path mappings. Athena still installs Caddy and validates the file
before writing it.

## Design

- `CaddySettings.caddyfile_custom: bool` (default false). When true, Athena uses
  the on-disk Caddyfile as-is and adds no app paths
  to it until reset.
- `CaddyProcess` gains `read_caddyfile`, `validate_caddyfile` (runs `caddy validate`),
  `write_caddyfile`, `reload_file`, `start_file`.
- API: `GET/PUT/DELETE /api/caddy/caddyfile` (admin).
- UI: Settings → Caddy → Advanced.
- Autostart honors custom mode.