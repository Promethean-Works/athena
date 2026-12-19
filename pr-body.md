Adds OmniRoute (unified AI router) to the built-in catalog.

- Image: `diegosouzapw/omniroute:3.8.55` (linux/amd64 + linux/arm64)
- Bundled Redis sidecar (`redis:7-alpine`) for rate limiter/cache
- Dashboard port default `20128`
- WebSocket bridge secret generated per install

Verified: `tests/test_catalog.py` (58 passed), smoke test passes (web port answers).
