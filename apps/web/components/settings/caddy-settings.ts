import { api, type Schemas } from "@workspace/api-client"

type CaddySettings = Schemas["CaddySettingsOut"]

/**
 * Saves some Caddy settings without undoing others. The PUT replaces the whole
 * row, so read the latest row first and change only `changes`.
 */
export async function patchCaddySettings(changes: Partial<CaddySettings>) {
  const latest = await api.GET("/api/caddy/config")
  if (!latest.data) return latest
  return api.PUT("/api/caddy/config", {
    body: { ...latest.data.settings, ...changes },
  })
}
