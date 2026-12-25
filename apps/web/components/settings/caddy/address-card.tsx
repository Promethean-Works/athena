"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import {
  DownloadIcon,
  RotateCwIcon,
  TriangleAlertIcon,
} from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import {
  Alert,
  AlertDescription,
  AlertTitle,
} from "@workspace/ui/components/alert"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardAction,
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
import { Input } from "@workspace/ui/components/input"
import { Spinner } from "@workspace/ui/components/spinner"
import { Switch } from "@workspace/ui/components/switch"
import { toast } from "@workspace/ui/components/toast"

import { JobDialog } from "@/components/job-dialog"
import type { Caddy } from "@/components/settings/caddy/caddy-settings"
import { CopyField } from "@/components/settings/copy-field"

export function AddressCard({
  caddy,
  onChange,
  reload,
}: {
  caddy: Caddy
  onChange: (caddy: Caddy) => void
  reload: () => Promise<void>
}) {
  const { t } = useTranslation("settings")
  const [saving, setSaving] = React.useState(false)
  const [portDraft, setPort] = React.useState<string | null>(null)
  const [job, setJob] = React.useState<Schemas["JobOut"] | null>(null)

  const portText = portDraft ?? String(caddy.listen_port ?? "")
  const portNumber = Number(portText)
  const portValid =
    portText === "" ||
    (/^\d+$/.test(portText) && portNumber >= 1 && portNumber <= 65535)
  const portDirty = portDraft !== null && portText !== String(caddy.listen_port ?? "")
  // Caddy on Athena's port: turning it off or on keeps this page's address.
  const takesOver = caddy.port === caddy.athena_port
  const cutOff = caddy.via_caddy && !takesOver
  // On a page served by Caddy the visitor's address is the one to show.
  const port = caddy.port === 80 ? "" : `:${caddy.port}`
  const address = caddy.via_caddy
    ? `${window.location.origin}/`
    : `http://${window.location.hostname}${port}/`

  async function update(body: Schemas["CaddyIn"]) {
    setSaving(true)
    const { data, error } = await api.PUT("/api/caddy", { body })
    setSaving(false)
    if (!data) {
      toast.add({
        type: "error",
        title: t("caddy.saveFailed"),
        description: errorMessage(error),
      })
      return
    }
    onChange(data)
    setPort(null)
    toast.add({ type: "success", title: t("caddy.saved") })
  }

  async function install() {
    const { data, error } = await api.POST("/api/caddy/install")
    if (data) setJob(data)
    else
      toast.add({
        type: "error",
        title: t("caddy.installFailed"),
        description: errorMessage(error),
      })
  }

  async function restart() {
    setSaving(true)
    const { data, error } = await api.POST("/api/caddy/restart")
    setSaving(false)
    if (data) onChange(data)
    else
      toast.add({
        type: "error",
        title: t("caddy.saveFailed"),
        description: errorMessage(error),
      })
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddy.title")}</CardTitle>
        <CardDescription>{t("caddy.description")}</CardDescription>
        {caddy.installed ? (
          <CardAction>
            <Badge variant={caddy.running ? "default" : "outline"}>
              {caddy.running ? t("caddy.running") : t("caddy.stopped")}
            </Badge>
          </CardAction>
        ) : null}
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {!caddy.installed ? (
          <>
            <p className="text-sm text-muted-foreground">
              {caddy.installable
                ? t("caddy.installHelp", { version: caddy.version })
                : t("caddy.unsupported")}
            </p>
            {caddy.installable ? (
              <div>
                <Button onClick={() => void install()}>
                  <DownloadIcon data-icon="inline-start" />
                  {t("caddy.install")}
                </Button>
              </div>
            ) : null}
          </>
        ) : (
          <FieldGroup>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="caddy-enabled">
                  {t("caddy.enabled")}
                </FieldLabel>
                <FieldDescription>
                  {t(
                    takesOver
                      ? "caddy.takeoverHelp"
                      : caddy.via_caddy
                        ? "caddy.viaCaddy"
                        : "caddy.enabledHelp",
                    { port: caddy.athena_port }
                  )}
                </FieldDescription>
              </FieldContent>
              <Switch
                id="caddy-enabled"
                checked={caddy.enabled}
                disabled={saving}
                onCheckedChange={(enabled) => void update({ enabled })}
              />
            </Field>

            {caddy.error ? (
              <Alert variant="destructive">
                <TriangleAlertIcon />
                <AlertTitle>{t("caddy.notRunning")}</AlertTitle>
                <AlertDescription>{caddy.error}</AlertDescription>
              </Alert>
            ) : null}

            {caddy.running && !caddy.caddyfile_custom ? (
              <CopyField
                id="caddy-address"
                label={t("caddy.address")}
                value={address}
              />
            ) : null}

            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="caddy-tunnel">
                  {t("caddy.tunnel")}
                </FieldLabel>
                <FieldDescription>{t("caddy.tunnelHelp")}</FieldDescription>
              </FieldContent>
              <Switch
                id="caddy-tunnel"
                checked={caddy.tunnel}
                disabled={saving}
                onCheckedChange={(tunnel) => void update({ tunnel })}
              />
            </Field>

            <Field data-invalid={portValid ? undefined : true}>
              <FieldLabel htmlFor="caddy-port">{t("caddy.port")}</FieldLabel>
              <form
                className="flex flex-wrap gap-2"
                onSubmit={(e) => {
                  e.preventDefault()
                  if (portValid && portDirty)
                    void update({
                      listen_port: portText === "" ? null : portNumber,
                    })
                }}
              >
                <Input
                  id="caddy-port"
                  inputMode="numeric"
                  className="w-32"
                  value={portText}
                  placeholder={String(caddy.port)}
                  disabled={saving || caddy.caddyfile_custom || cutOff}
                  aria-invalid={!portValid}
                  onChange={(e) => setPort(e.target.value)}
                />
                <Button
                  type="submit"
                  variant="outline"
                  disabled={!portDirty || !portValid || saving}
                >
                  {t("caddy.savePort")}
                </Button>
                {caddy.enabled && !cutOff ? (
                  <Button
                    type="button"
                    variant="ghost"
                    disabled={saving}
                    onClick={() => void restart()}
                  >
                    {saving ? (
                      <Spinner data-icon="inline-start" />
                    ) : (
                      <RotateCwIcon data-icon="inline-start" />
                    )}
                    {t("caddy.restart")}
                  </Button>
                ) : null}
              </form>
              <FieldDescription>
                {portValid
                  ? t("caddy.portHelp", { port: caddy.athena_port })
                  : t("caddy.portInvalid")}
              </FieldDescription>
            </Field>
          </FieldGroup>
        )}

        <Alert>
          <TriangleAlertIcon />
          <AlertTitle>{t("caddy.trustTitle")}</AlertTitle>
          <AlertDescription>{t("caddy.trust")}</AlertDescription>
        </Alert>
      </CardContent>
      <JobDialog
        job={job}
        onClose={() => setJob(null)}
        onFinished={() => void reload()}
      />
    </Card>
  )
}
