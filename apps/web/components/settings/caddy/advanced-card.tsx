"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { CodeEditor } from "@workspace/ui/components/athena/code-editor"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import { FieldDescription, FieldError } from "@workspace/ui/components/field"
import { toast } from "@workspace/ui/components/toast"

import { LogView } from "@/components/log-view"
import type { Caddy } from "@/components/settings/caddy/caddy-settings"

type Caddyfile = Schemas["CaddyfileOut"]

/** The Caddyfile and Caddy's log, closed until asked for. */
export function AdvancedCard({
  caddy,
  reload,
}: {
  caddy: Caddy
  reload: () => Promise<void>
}) {
  const { t } = useTranslation("settings")
  const [open, setOpen] = React.useState(false)
  const [file, setFile] = React.useState<Caddyfile | null>(null)
  const [draft, setDraft] = React.useState<string | null>(null)
  const [logs, setLogs] = React.useState<string[]>([])
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  React.useEffect(() => {
    if (!open) return
    // Again whenever the routes change, so the generated file shown stays true.
    void api.GET("/api/caddy/caddyfile").then(({ data }) => data && setFile(data))
    void api.GET("/api/caddy/logs").then(({ data }) => data && setLogs(data))
  }, [open, caddy])

  async function store(
    request: Promise<{ data?: Caddyfile; error?: unknown }>
  ) {
    setBusy(true)
    const { data, error: err } = await request
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setError(null)
    setDraft(null)
    setFile(data)
    toast.add({ type: "success", title: t("caddy.saved") })
    void reload()
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddy.advanced.title")}</CardTitle>
        <CardDescription>{t("caddy.advanced.description")}</CardDescription>
        <CardAction>
          <Button
            variant="outline"
            size="sm"
            aria-expanded={open}
            onClick={() => setOpen(!open)}
          >
            {open ? t("caddy.advanced.hide") : t("caddy.advanced.show")}
          </Button>
        </CardAction>
      </CardHeader>
      {open && file ? (
        <CardContent className="flex flex-col gap-3">
          <CodeEditor
            language="text"
            value={draft ?? file.content}
            onChange={setDraft}
            aria-label="Caddyfile"
            aria-invalid={error ? true : undefined}
            minHeight="16rem"
            maxHeight="28rem"
          />
          <FieldDescription className="break-all">
            {file.custom
              ? t("caddy.advanced.custom", { path: file.path })
              : t("caddy.advanced.generated", { path: file.path })}
          </FieldDescription>
          {error ? (
            <FieldError className="whitespace-pre-wrap">{error}</FieldError>
          ) : null}
          <div className="flex flex-wrap gap-2">
            <Button
              disabled={busy || draft === null || !caddy.installed}
              onClick={() =>
                void store(
                  api.PUT("/api/caddy/caddyfile", {
                    body: { content: draft ?? "" },
                  })
                )
              }
            >
              {t("caddy.advanced.save")}
            </Button>
            <Button
              variant="outline"
              disabled={busy || draft === null}
              onClick={() => {
                setDraft(null)
                setError(null)
              }}
            >
              {t("caddy.advanced.discard")}
            </Button>
            {file.custom ? (
              <Button
                variant="outline"
                disabled={busy}
                onClick={() => void store(api.DELETE("/api/caddy/caddyfile"))}
              >
                {t("caddy.advanced.reset")}
              </Button>
            ) : null}
          </div>
          {logs.length > 0 ? (
            <>
              <h3 className="text-sm font-medium">{t("caddy.advanced.log")}</h3>
              <LogView lines={logs} className="h-48" />
            </>
          ) : null}
        </CardContent>
      ) : null}
    </Card>
  )
}
