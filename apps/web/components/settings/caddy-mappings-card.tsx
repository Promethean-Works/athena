"use client"

import * as React from "react"
import { PlusIcon, Trash2Icon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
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
  FieldLabel,
  FieldSeparator,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

import { useAuth } from "@/components/auth-provider"
import { patchSystemSettings } from "@/components/settings/system-settings"

type SystemSettings = Schemas["SystemSettings"]
type TunnelStatus = Schemas["TunnelStatusResponse"]

/** Settings → Caddy routes: editable view of the routes the local Caddy reverse
 * proxy forwards (path → target). Path-based routing is shared by every tunnel
 * provider, so it's configured here rather than on the Remote access card. */
export function CaddyMappingsCard() {
  const { t } = useTranslation("settings")
  const { user } = useAuth()
  const canEdit = user.is_admin
  const [settings, setSettings] = React.useState<SystemSettings | null>(null)
  const [status, setStatus] = React.useState<TunnelStatus | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [saving, setSaving] = React.useState(false)
  // Typed fields stay a draft until Save: typing used to send a request per
  // keystroke and lock the field while each one ran.
  const [athenaPath, setAthenaPath] = React.useState("")
  const [ports, setPorts] = React.useState<Record<string, string>>({})
  const [paths, setPaths] = React.useState<Record<string, string>>({})
  const [caddyfile, setCaddyfile] = React.useState("")
  const [caddyfileCustom, setCaddyfileCustom] = React.useState(false)
  const [caddyfilePath, setCaddyfilePath] = React.useState("")
  const [caddyfileSaving, setCaddyfileSaving] = React.useState(false)

  React.useEffect(() => {
    let cancelled = false
    async function load() {
    const [settingsRes, statusRes, caddyRes] = await Promise.all([
      api.GET("/api/settings/system"),
      api.GET("/api/tunnel/status"),
      api.GET("/api/tunnel/caddyfile"),
    ])
    if (cancelled) return
    if (settingsRes.data) {
      const data = settingsRes.data
      setSettings(data)
      setAthenaPath(data.athena_path ?? "")
      setPorts(
        Object.fromEntries(
          Object.entries(data.tunnel_ports ?? {}).map(([k, v]) => [k, String(v)]),
        ),
      )
      setPaths(
        Object.fromEntries(
          Object.entries(data.tunnel_paths ?? {}).map(([k, v]) => [k, v]),
        ),
      )
    } else setError(errorMessage(settingsRes.error))
    if (statusRes.data) setStatus(statusRes.data)
    if (caddyRes.data) {
      setCaddyfile(caddyRes.data.content ?? "")
      setCaddyfileCustom(caddyRes.data.custom ?? false)
      setCaddyfilePath(caddyRes.data.path ?? "")
    }
    }
    load()
    return () => {
      cancelled = true
    }
  }, [])

  const sameJson = (a: unknown, b: unknown) =>
    JSON.stringify(a) === JSON.stringify(b)

  const portsMap: Record<string, number> = {}
  let portsValid = true
  for (const [hostname, value] of Object.entries(ports)) {
    const n = Number(value)
    if (!Number.isInteger(n) || n < 1 || n > 65535) {
      portsValid = false
      continue
    }
    portsMap[hostname] = n
  }
  const pathsMap: Record<string, string> = {}
  let pathsValid = true
  for (const [path, target] of Object.entries(paths)) {
    if (!path || !target) {
      pathsValid = false
      continue
    }
    if (!path.startsWith("/") || path.endsWith("/") || path.includes("..")) {
      pathsValid = false
      continue
    }
    pathsMap[path] = target
  }
  const dirty =
    settings !== null &&
    (athenaPath !== (settings.athena_path ?? "") ||
      !sameJson(portsMap, settings.tunnel_ports ?? {}) ||
      !sameJson(pathsMap, settings.tunnel_paths ?? {}))

  async function saveDraft() {
    if (!portsValid || !pathsValid) return
    const data = await save(
      {
        athena_path: athenaPath,
        tunnel_ports: portsMap,
        tunnel_paths: pathsMap,
      },
      t("tunnel.saveChanges"),
    )
    if (data) {
      setAthenaPath(data.athena_path ?? "")
      setPorts(
        Object.fromEntries(
          Object.entries(data.tunnel_ports ?? {}).map(([k, v]) => [k, String(v)]),
        ),
      )
      setPaths(
        Object.fromEntries(
          Object.entries(data.tunnel_paths ?? {}).map(([k, v]) => [k, v]),
        ),
      )
    }
  }

  async function save(
    next: Partial<SystemSettings>,
    message: string
  ): Promise<SystemSettings | null> {
    if (!settings) return null
    setSaving(true)
    const { data, error } = await patchSystemSettings(next)
    setSaving(false)
    if (!data) {
      toast.add({
        type: "error",
        title: t("tunnel.saveFailed"),
        description: errorMessage(error),
      })
      return null
    }
    setSettings(data)
    toast.add({ type: "success", title: message })
    return data
  }

  async function saveCaddyfile() {
    if (!canEdit) return
    setCaddyfileSaving(true)
    const { data, error } = await api.PUT("/api/tunnel/caddyfile", {
      body: { content: caddyfile },
    })
    setCaddyfileSaving(false)
    if (!data) {
      toast.add({ type: "error", title: t("tunnel.saveFailed"), description: errorMessage(error) })
      return
    }
    setCaddyfile(data.content ?? caddyfile)
    setCaddyfileCustom(data.custom ?? true)
    setCaddyfilePath(data.path ?? caddyfilePath)
    toast.add({ type: "success", title: t("tunnel.saveChanges") })
  }

  async function resetCaddyfile() {
    if (!canEdit) return
    setCaddyfileSaving(true)
    const { data, error } = await api.POST("/api/tunnel/caddyfile/reset", {})
    setCaddyfileSaving(false)
    if (!data) {
      toast.add({ type: "error", title: t("tunnel.saveFailed"), description: errorMessage(error) })
      return
    }
    setCaddyfile(data.content ?? "")
    setCaddyfileCustom(data.custom ?? false)
    setCaddyfilePath(data.path ?? caddyfilePath)
    toast.add({ type: "success", title: t("tunnel.saveChanges") })
  }
  function loadDraft() {
    if (!settings) return
    setAthenaPath(settings.athena_path ?? "")
    setPorts(
      Object.fromEntries(
        Object.entries(settings.tunnel_ports ?? {}).map(([k, v]) => [k, String(v)]),
      ),
    )
    setPaths(
      Object.fromEntries(
        Object.entries(settings.tunnel_paths ?? {}).map(([k, v]) => [k, v]),
      ),
    )
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddyMappings.title")}</CardTitle>
        <CardDescription>{t("caddyMappings.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        {settings === null || status === null ? (
          <Skeleton className="h-12 w-full" />
        ) : error !== null ? (
          <FieldDescription className="text-destructive">{error}</FieldDescription>
        ) : (
          <>
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel htmlFor="caddy-athena-path">
                  {t("tunnel.paths.athena")}
                </FieldLabel>
                <FieldDescription>{t("tunnel.paths.athenaHelp")}</FieldDescription>
              </FieldContent>
              <Input
                id="caddy-athena-path"
                placeholder="/athena"
                value={athenaPath}
                onChange={(e) => setAthenaPath(e.target.value)}
                disabled={!canEdit || saving}
                className="w-48"
              />
            </Field>

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel>{t("tunnel.port.label")}</FieldLabel>
                <FieldDescription>{t("tunnel.port.help")}</FieldDescription>
              </FieldContent>
              <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
                {Object.entries(ports).map(([hostname, value], idx) => (
                  <div key={idx} className="flex gap-2 min-w-0">
                    <Input
                      id={`caddy-port-host-${hostname || "default"}`}
                      placeholder={t("tunnel.port.placeholderHost")}
                      value={hostname}
                      onChange={(e) => {
                        // Keep the row in place: rebuilding the object with
                        // spread would append the new hostname last and reorder
                        // the rows, stealing focus while typing.
                        const next: Record<string, string> = {}
                        for (const [k, v] of Object.entries(ports)) {
                          next[k === hostname ? e.target.value : k] = v
                        }
                        setPorts(next)
                      }}
                      disabled={!canEdit || saving}
                      className="flex-1"
                    />
                    <Input
                      id={`caddy-port-port-${hostname || "default"}`}
                      inputMode="numeric"
                      value={value}
                      onChange={(e) =>
                        setPorts({ ...ports, [hostname]: e.target.value })
                      }
                      disabled={!canEdit || saving}
                      aria-invalid={
                        !Number.isInteger(Number(value)) ||
                        Number(value) < 1 ||
                        Number(value) > 65535
                      }
                      className="w-24"
                    />
                    <Button
                      variant="outline"
                      size="icon"
                      onClick={() => {
                        const next = { ...ports }
                        delete next[hostname]
                        setPorts(next)
                      }}
                      disabled={!canEdit || saving || Object.keys(ports).length === 1}
                      aria-label={t("tunnel.port.remove")}
                    >
                      <Trash2Icon />
                    </Button>
                  </div>
                ))}
                <Button
                  variant="outline"
                  size="icon"
                  onClick={() => {
                    const next = { ...ports }
                    next[String(Object.keys(next).length)] = ""
                    setPorts(next)
                  }}
                  disabled={!canEdit || saving}
                  aria-label={t("tunnel.port.add")}
                >
                  <PlusIcon />
                </Button>
              </div>
              <FieldDescription className="text-sm">
                {t("tunnel.port.description")}
              </FieldDescription>
            </Field>

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel>{t("tunnel.paths.custom")}</FieldLabel>
                <FieldDescription>{t("tunnel.paths.customHelp")}</FieldDescription>
              </FieldContent>
              <div className="flex flex-col gap-2">
                {Object.entries(paths).map(([path, target], idx) => (
                  <div key={idx} className="flex items-center gap-2 min-w-0">
                    <Input
                      id={`caddy-custom-path-p-${idx}`}
                      placeholder={t("tunnel.paths.pathPlaceholder")}
                      value={path}
                      onChange={(e) => {
                        // Keep the row in place: delete+add would append the
                        // new path last and reorder the rows, stealing focus
                        // while typing.
                        const next: Record<string, string> = {}
                        for (const [k, v] of Object.entries(paths)) {
                          next[k === path ? e.target.value : k] = v
                        }
                        setPaths(next)
                      }}
                      disabled={!canEdit || saving}
                      className="flex-1 max-w-[160px]"
                    />
                    <Input
                      id={`caddy-custom-path-t-${path}`}
                      placeholder={t("tunnel.paths.targetPlaceholder")}
                      value={target}
                      onChange={(e) =>
                        setPaths({ ...paths, [path]: e.target.value })
                      }
                      disabled={!canEdit || saving}
                      className="flex-1"
                    />
                    <Button
                      variant="outline"
                      size="icon"
                      onClick={() => {
                        const next = { ...paths }
                        delete next[path]
                        setPaths(next)
                      }}
                      disabled={!canEdit || saving}
                      aria-label="Remove path"
                    >
                      <Trash2Icon />
                    </Button>
                  </div>
                ))}
                <Button
                  variant="outline"
                  size="icon"
                  onClick={() => {
                    const next = { ...paths }
                    next[`custom-${Object.keys(next).length}`] = ""
                    setPaths(next)
                  }}
                  disabled={!canEdit || saving}
                  aria-label={t("tunnel.paths.add")}
                >
                  <PlusIcon />
                </Button>
              </div>
            </Field>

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

            {dirty && canEdit && !saving && (
              <div className="flex justify-end gap-2">
                <Button variant="outline" onClick={loadDraft}>
                  {t("tunnel.discard")}
                </Button>
                <Button
                  onClick={() => void saveDraft()}
                  disabled={!portsValid || !pathsValid}
                >
                  {t("tunnel.saveChanges")}
                </Button>
              </div>
            )}
          </>
        )}

        <Field>
          <FieldContent>
            <FieldLabel>{t("caddyMappings.caddyfileAdvanced")}</FieldLabel>
            <FieldDescription>
              {t("caddyMappings.caddyfileAdvancedDescription")} {caddyfilePath && <span className="font-mono text-xs">{caddyfilePath}</span>}
              {caddyfileCustom && <span className="ml-2 text-xs font-medium">(custom)</span>}
            </FieldDescription>
          </FieldContent>
          <textarea
            className="w-full min-h-[200px] font-mono text-xs border rounded-md p-2 bg-background"
            value={caddyfile}
            onChange={(e) => setCaddyfile(e.target.value)}
            disabled={!canEdit || caddyfileSaving}
          />
          <div className="flex justify-end gap-2 mt-2">
            <Button variant="outline" onClick={() => void resetCaddyfile()} disabled={!canEdit || caddyfileSaving}>
              {t("caddyMappings.caddyfileReset")}
            </Button>
            <Button onClick={() => void saveCaddyfile()} disabled={!canEdit || caddyfileSaving}>
              {t("caddyMappings.caddyfileSave")}
            </Button>
          </div>
        </Field>
      </CardContent>
    </Card>
  )
}
