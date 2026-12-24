"""Serving Athena and its apps on one address with Caddy (docs/design/tunnels.md).

Athena stays at `/`; every app, custom services included, is at `/apps/<name>/`.
`settings.py` is the `caddy` section of athena.json, `routes.py` decides which app goes
where and writes the Caddyfile, `process.py` runs the binary and `manager.py` keeps the
two in step.
"""
