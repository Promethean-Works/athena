# Spec: Caddy escape hatch (direct Caddyfile edit)

**Status:** Implemented · **Design:** `docs/design/tunnels.md`

## Goal

The admin can edit the Caddyfile Athena runs directly (advanced), instead of only
the structured path mappings. Athena still installs Caddy and validates the file
before writing it.

## Design

- `SystemSettings.caddyfile_custom: bool` (default false). When true, Athena uses
  the on-disk Caddyfile as-is and ignores structured `athena_path`/`tunnel_paths`
  for routing until reset.
- `CaddyProxy` gains `read_caddyfile`, `validate_caddyfile` (runs `caddy validate`),
  `write_caddyfile`, `reload_file`, `start_file`.
- API: `GET/PUT /api/tunnel/caddyfile`, `POST /api/tunnel/caddyfile/reset` (admin).
- UI: advanced textarea in the Caddy routes card.
- Autostart honors custom mode.