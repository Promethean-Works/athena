"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@workspace/ui/components/field"
import { Skeleton } from "@workspace/ui/components/skeleton"

type SystemSettings = Schemas["SystemSettings"]
type TunnelStatus = Schemas["TunnelStatusResponse"]

/** Settings → System: read-only view of the routes Caddy serves (path → target). */
export function CaddyMappingsCard() {
  const { t } = useTranslation("settings")
  const [settings, setSettings] = React.useState<SystemSettings | null>(null)
  const [status, setStatus] = React.useState<TunnelStatus | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    let cancelled = false
    async function load() {
      const [settingsRes, statusRes] = await Promise.all([
        api.GET("/api/settings/system"),
        api.GET("/api/tunnel/status"),
      ])
      if (cancelled) return
      if (settingsRes.data) setSettings(settingsRes.data)
      else setError(errorMessage(settingsRes.error))
      if (statusRes.data) setStatus(statusRes.data)
    }
    load()
    return () => {
      cancelled = true
    }
  }, [])

  if (settings === null || status === null) {
    return (
      <Card>
        <CardHeader>
          <CardTitle>{t("caddyMappings.title")}</CardTitle>
          <CardDescription>{t("caddyMappings.description")}</CardDescription>
        </CardHeader>
        <CardContent>
          <Skeleton className="h-12 w-full" />
        </CardContent>
      </Card>
    )
  }

  const routes: { path: string; target: string }[] = []
  if (settings.athena_path) {
    routes.push({
      path: settings.athena_path,
      target: t("caddyMappings.target.athena"),
    })
  }
  for (const [path, target] of Object.entries(settings.tunnel_paths)) {
    routes.push({ path, target: resolveTarget(target) })
  }
  for (const [hostname, port] of Object.entries(settings.tunnel_ports)) {
    routes.push({
      path: hostname || t("caddyMappings.path.default"),
      target: t("caddyMappings.target.port", { port }),
    })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddyMappings.title")}</CardTitle>
        <CardDescription>{t("caddyMappings.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        {error !== null ? (
          <FieldDescription className="text-destructive">{error}</FieldDescription>
        ) : routes.length === 0 ? (
          <p className="text-muted-foreground text-sm">
            {t("caddyMappings.none")}
          </p>
        ) : (
          <FieldGroup>
            {routes.map((route, idx) => (
              <Field key={idx} orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor={`caddy-path-${idx}`}>
                    {route.path}
                  </FieldLabel>
                  <FieldDescription className="font-mono text-sm">
                    {route.target}
                  </FieldDescription>
                </FieldContent>
              </Field>
            ))}
            {status.proxy_url && (
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="caddy-proxy-url">
                    {t("caddyMappings.proxyUrl")}
                  </FieldLabel>
                  <FieldDescription className="font-mono text-sm">
                    {status.proxy_url}
                  </FieldDescription>
                </FieldContent>
              </Field>
            )}
          </FieldGroup>
        )}
      </CardContent>
    </Card>
  )
}

function resolveTarget(target: string): string {
  if (target === "athena") return "Athena"
  if (target.startsWith("app:")) return `App: ${target.slice(4)}`
  return target
}
