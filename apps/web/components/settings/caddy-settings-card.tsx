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
import { Badge } from "@workspace/ui/components/badge"
import { Input } from "@workspace/ui/components/input"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Switch } from "@workspace/ui/components/switch"
import { toast } from "@workspace/ui/components/toast"

import { useAuth } from "@/components/auth-provider"
import { patchCaddySettings } from "@/components/settings/caddy-settings"

type CaddySettings = Schemas["CaddySettingsOut"]
type TunnelStatus = Schemas["TunnelStatusResponse"]

/** Settings → Caddy: path-based routing served by the local Caddy reverse proxy.
 * Independent of the tunnel providers: Caddy listens locally, the tunnel exposes it. */
export function CaddySettingsCard() {
  const { t } = useTranslation("settings")
  const { user } = useAuth()
  const canEdit = user.is_admin
  const [settings, setSettings] = React.useState<CaddySettings | null>(null)
  const [status, setStatus] = React.useState<TunnelStatus | null>(null)
  const [appsList, setAppsList] = React.useState<Schemas["AppOut"][]>([])
  const [error, setError] = React.useState<string | null>(null)
  const [saving, setSaving] = React.useState(false)
  const [athenaPath, setAthenaPath] = React.useState("")
  const [listenPort, setListenPort] = React.useState("")
  const [paths, setPaths] = React.useState<Record<string, string>>({})
  const [caddyfileCustom, setCaddyfileCustom] = React.useState(false)
  const [caddyfile, setCaddyfile] = React.useState("")
  const [caddyfilePath, setCaddyfilePath] = React.useState("")
  const [caddyfileSaving, setCaddyfileSaving] = React.useState(false)

  React.useEffect(() => {
    void (async () => {
      const { data } = await api.GET("/api/apps")
      if (data) setAppsList(data as Schemas["AppOut"][])
    })()
    let cancelled = false
    async function load() {
      const [settingsRes, statusRes] = await Promise.all([
        api.GET("/api/caddy/config"),
        api.GET("/api/tunnel/status"),
      ])
      if (cancelled) return
      if (settingsRes.data) setSettings(settingsRes.data.settings)
      else setError(errorMessage(settingsRes.error))
      if (statusRes.data) setStatus(statusRes.data)
    }
    load()
    return () => {
      cancelled = true
    }
  }, [])

  const sameJson = (a: unknown, b: unknown) =>
    JSON.stringify(a) === JSON.stringify(b)

  const portNum = Number(listenPort)
  const portValid = listenPort === "" || (Number.isInteger(portNum) && portNum >= 1 && portNum <= 65535)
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
    (athenaPath !== settings.athena_path ||
      portNum !== (settings.listen_port ?? 0) ||
      !sameJson(pathsMap, settings.paths) ||
      caddyfileCustom !== settings.caddyfile_custom)

  async function saveDraft() {
    if (!portValid || !pathsValid) return
    const data = await save(
      {
        enabled: settings?.enabled ?? true,
        athena_path: athenaPath,
        listen_port: listenPort === "" ? null : portNum,
        paths: pathsMap,
        caddyfile_custom: caddyfileCustom,
      },
      t("caddy.saveChanges"),
    )
    if (data) {
      setAthenaPath(data.athena_path ?? "")
      setListenPort(data.listen_port ?? "" ? String(data.listen_port) : "")
      setPaths(
        Object.fromEntries(
          Object.entries(data.paths ?? {}).map(([k, v]) => [k, v]),
        ),
      )
      setCaddyfileCustom(data.caddyfile_custom ?? false)
    }
  }

  async function save(
    next: Partial<CaddySettings>,
    message: string
  ): Promise<CaddySettings | null> {
    if (!settings) return null
    setSaving(true)
    const { data, error } = await patchCaddySettings(next)
    setSaving(false)
    if (!data) {
      toast.add({
        type: "error",
        title: t("caddy.saveFailed"),
        description: errorMessage(error),
      })
      return null
    }
    setSettings(data.settings)
    toast.add({ type: "success", title: message })
    return data.settings
  }

  async function loadDraft() {
    if (!settings) return
    setAthenaPath(settings.athena_path ?? "")
    setListenPort(settings.listen_port ?? "" ? String(settings.listen_port) : "")
    setPaths(
      Object.fromEntries(
        Object.entries(settings.paths ?? {}).map(([k, v]) => [k, v]),
      ),
    )
    setCaddyfileCustom(settings.caddyfile_custom ?? false)
  }

  async function saveCaddyfile() {
    if (!canEdit) return
    setCaddyfileSaving(true)
    const { data, error } = await api.PUT("/api/caddy/caddyfile", {
      body: { content: caddyfile },
    })
    setCaddyfileSaving(false)
    if (!data) {
      toast.add({ type: "error", title: t("caddy.saveFailed"), description: errorMessage(error) })
      return
    }
    setCaddyfile(data.content ?? caddyfile)
    setCaddyfileCustom(data.custom ?? true)
    setCaddyfilePath(data.path ?? caddyfilePath)
    toast.add({ type: "success", title: t("caddy.saveChanges") })
  }

  async function resetCaddyfile() {
    if (!canEdit) return
    setCaddyfileSaving(true)
    const { data, error } = await api.POST("/api/caddy/caddyfile/reset", {})
    setCaddyfileSaving(false)
    if (!data) {
      toast.add({ type: "error", title: t("caddy.saveFailed"), description: errorMessage(error) })
      return
    }
    setCaddyfile(data.content ?? "")
    setCaddyfileCustom(data.custom ?? false)
    setCaddyfilePath(data.path ?? caddyfilePath)
    toast.add({ type: "success", title: t("caddy.saveChanges") })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddy.title")}</CardTitle>
        <CardDescription>{t("caddy.description")}</CardDescription>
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
                <FieldLabel htmlFor="caddy-enabled">
                  {t("caddy.enabled")}
                </FieldLabel>
                <FieldDescription>{t("caddy.enabledHelp")}</FieldDescription>
              </FieldContent>
              <Switch
                id="caddy-enabled"
                checked={settings.enabled}
                disabled={!canEdit || saving}
                onCheckedChange={(checked) => void save({ enabled: checked }, t("caddy.saveChanges"))}
              />
            </Field>

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel htmlFor="caddy-athena-path">
                  {t("caddy.athenaPath")}
                </FieldLabel>
                <FieldDescription>{t("caddy.athenaPathHelp")}</FieldDescription>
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
                <FieldLabel htmlFor="caddy-listen-port">
                  {t("caddy.listenPort")}
                </FieldLabel>
                <FieldDescription>{t("caddy.listenPortHelp")}</FieldDescription>
              </FieldContent>
              <Input
                id="caddy-listen-port"
                inputMode="numeric"
                value={listenPort}
                onChange={(e) => setListenPort(e.target.value)}
                disabled={!canEdit || saving}
                className="w-24"
                aria-invalid={listenPort !== "" && !portValid}
              />
              <FieldDescription className="text-sm">
                {t("caddy.listenPortDescription")}
              </FieldDescription>
            </Field>

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel>{t("caddy.paths.label")}</FieldLabel>
                <FieldDescription>{t("caddy.paths.help")}</FieldDescription>
              </FieldContent>
              <div className="flex flex-col gap-2">
                {Object.entries(paths).map(([path, target], idx) => (
                  <div key={idx} className="flex items-center gap-2 min-w-0">
                    <Input
                      id={`caddy-path-p-${idx}`}
                      placeholder={t("caddy.paths.placeholder")}
                      value={path}
                      onChange={(e) => {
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
                      id={`caddy-path-t-${path}`}
                      placeholder={t("caddy.paths.targetPlaceholder")}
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
                  aria-label={t("caddy.paths.add")}
                >
                  <PlusIcon />
                </Button>
              </div>
              {pathsValid ? null : (
                <FieldDescription className="text-destructive text-sm">
                  {t("caddy.paths.invalid")}
                </FieldDescription>
              )}
            </Field>

            {status.public_url && (
              <Field orientation="horizontal">
                <FieldContent>
                  <FieldLabel htmlFor="caddy-proxy-url">{t("caddy.proxyUrl")}</FieldLabel>
                  <FieldDescription className="font-mono text-sm">
                    {status.public_url}
                  </FieldDescription>
                </FieldContent>
              </Field>
            )}

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel>{t("caddy.caddyfile.label")}</FieldLabel>
                <FieldDescription>{t("caddy.caddyfile.description")}</FieldDescription>
              </FieldContent>
              <Switch
                id="caddy-custom"
                checked={caddyfileCustom}
                disabled={!canEdit || saving}
                onCheckedChange={(checked) => {
                  setCaddyfileCustom(checked)
                  if (!checked) {
                    void save({ caddyfile_custom: false }, t("caddy.saveChanges"))
                  }
                }}
              />
              <div className="flex flex-col gap-2">
                <textarea
                  id="caddy-custom-file"
                  className="flex-1 min-h-[200px] font-mono text-sm border rounded p-2"
                  value={caddyfile}
                  onChange={(e) => setCaddyfile(e.target.value)}
                  disabled={!canEdit || saving || !caddyfileCustom}
                />
                <div className="flex justify-end gap-2">
                  <Button
                    variant="outline"
                    onClick={loadDraft}
                    disabled={!canEdit || caddyfileSaving}
                  >
                    {t("caddy.discard")}
                  </Button>
                  <Button
                    onClick={saveCaddyfile}
                    disabled={!canEdit || caddyfileSaving}
                  >
                    {t("caddy.saveCaddyfile")}
                  </Button>
                  <Button
                    variant="outline"
                    onClick={resetCaddyfile}
                    disabled={!canEdit || caddyfileSaving}
                  >
                    {t("caddy.resetCaddyfile")}
                  </Button>
                </div>
              </div>
              <p className="text-xs text-muted-foreground">
                {t("caddy.caddyfile.path", { path: caddyfilePath || "-" })}
              </p>
            </Field>

            {dirty && canEdit && !saving && (
              <div className="flex justify-end gap-2 mt-2">
                <Button variant="outline" onClick={loadDraft}>
                  {t("caddy.discard")}
                </Button>
                <Button
                  onClick={() => void saveDraft()}
                  disabled={!portValid || !pathsValid}
                >
                  {t("caddy.saveChanges")}
                </Button>
              </div>
            )}
          </>
        )}

            <FieldSeparator />
            <Field orientation="vertical">
              <FieldContent>
                <FieldLabel>{t("tunnel.paths.apps")}</FieldLabel>
                <FieldDescription>{t("tunnel.paths.appsHelp")}</FieldDescription>
              </FieldContent>
              <div className="flex flex-col gap-2">
                {appsList.map((app) => (
                  <div key={app.name} className="flex items-center gap-2 min-w-0">
                    <Badge variant="secondary">{app.name}</Badge>
                    <span className="flex-1 truncate font-mono text-sm text-muted-foreground">
                      {app.caddy_path ?? `/apps/${app.name}`}
                    </span>
                  </div>
                ))}
              </div>
            </Field>
      </CardContent>
    </Card>
  )
}
