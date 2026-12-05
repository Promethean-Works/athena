# Spec: App updates (image version checks, one-click update, prune)

**Status:** Draft · **Milestone:** 0.2.0 (post-release) · **Design:** `docs/design/apps.md` (to add §)

## Goal

An installed app whose catalog entry now ships a newer image tag, or whose image has a newer digest, is flagged "update available" on the Apps grid and dashboard, and an admin can update it in one click (bump the compose tag → pull → up). Optional pruning of old images. Automatic/scheduled updates are a later part.

## Non-goals

- No automatic or scheduled updates in part 1 (manual only; automation triggers can call the existing `update` verb).
- No in-place app config migration between versions (compose/env edits stay manual).
- No cross-app dependency ordering beyond what compose already expresses.
- No registry auth beyond what Docker already has configured on the host.

## Platforms

All platforms where containers are supported (capability `containers`). No new capability id. Image pulls use the existing container runtime; pruning uses `docker image prune`. Works on Linux/macOS/Windows since it's just compose + docker CLI.

## Design

### Detection

- Store the installed app's `catalog_id` (already there) so we can re-read the current catalog entry's compose and compare image references.
- A new service `athena/apps/updates.py` compares, for each installed catalog app, the image strings in the installed `compose.yaml` vs the current catalog entry's compose. Flag `update_available` when any image ref differs (tag or digest) **or** when the catalog entry's resolved digest differs from the local image's repo digest (registry query, best-effort).
- Registry digest check is optional and network-gated: skip on failure, fall back to tag/digest string comparison only. Cache results with a TTL (default 24h) to avoid hammering registries; manual "check now" bypasses cache.
- For plain (non-catalog) compose apps there is no catalog reference: only expose "check image for newer tag" via registry lookup of the image's `:latest` vs pinned tag — best-effort, opt-in.

### Server

- `AppOut` gains `update_available: bool` (STATUS already notes this missing field).
- New route `POST /api/apps/{name}/update-version` (operation_id `updateAppVersion`): admin only. Accepts optional `{ image: str, tag: str }` override; default pulls the catalog's current image ref. Writes the new compose (keeping `compose.prev.yaml`), then runs the existing `_deploy_body(..., pull=True)`. Audited as `app.update_version`.
- New route `POST /api/apps/check-updates` (operation_id `checkAppUpdates`): admin only, runs detection for all apps (or one via query), returns counts. Also runs lazily on the apps list with cached results.
- Prune: `POST /api/apps/prune-images` (operation_id `pruneImages`): admin only, runs `docker image prune -f` (optionally `--filter dangling=false`? keep dangling-only by default to be safe), returns reclaimed bytes. Audited.
- Assistant: add `update_app_version` and `prune_images` actions mirroring the routes, both approval-gated.

### Web

- Apps grid tile and dashboard tile: "update available" badge when `update_available`.
- App detail: an "Update to <tag>" button next to "Update images" when available, showing the from→to image ref; confirmation dialog.
- Apps page header: "Check for updates" action; prune images in Settings → System or Apps.
- Empty/error states: registry unreachable → keep last known, show "couldn't check" tooltip.

### Security

- Admin only (matches existing app edit/update). Compose written goes through `parse_compose` validation. Audit entries for version bumps and prunes. No new secrets.

### Dependencies

None new. Reuses docker CLI, existing catalog registry, httpx (already present) for registry queries.

## Parts

1. **Badge plumbing** — `AppOut.update_available`, detection service with tag/digest string comparison only (no registry calls), cached. Catalog apps only. PR: server + tests.
2. **One-click version bump** — `updateAppVersion` route + UI button + compose.prev.yaml. PR.
3. **Registry digest checks** — optional, network-gated, TTL cache, manual refresh. PR.
4. **Prune images** — route + UI. PR.
5. **Plain-compose image checks + assistant actions** — best-effort. PR.

## Acceptance checks

- Unit tests: detection compares image refs, handles missing catalog entry (no flag), handles digest equality.
- Browser (athena-ui-verify): badge appears after bumping a catalog compose fixture; one-click updates and container recreates on new tag; prune frees space.
- Failure cases: registry 401/404 → graceful, no crash; no catalog entry → no badge; admin-only routes 403 for users.

## Open questions

- Should "update available" also trigger on digest change for `:latest`-pinned apps, or only on tag change? Recommendation: tag change only for `:latest` (digest churn would be noisy); digest change for pinned tags.
- Prune scope: dangling only (safe default) vs all unused. Recommendation: dangling only by default, with an explicit "prune all unused" admin toggle.
- Auto-update: defer to automation triggers (already can call `update`); a dedicated scheduler is a separate spec. Recommendation: keep manual + triggers for now.