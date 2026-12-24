"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@workspace/ui/components/input-group"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Switch } from "@workspace/ui/components/switch"
import { toast } from "@workspace/ui/components/toast"

import type { CaddyApp } from "@/components/settings/caddy/apps-card"
import type { Caddy } from "@/components/settings/caddy/caddy-settings"

type Props = {
  onClose: () => void
  onSaved: (caddy: Caddy) => void
  onRemoved: () => void
}

/** Where one app is served, and (for a custom app) what it points at. */
export function AppPathDialog({
  app,
  ...props
}: Props & { app: CaddyApp | null }) {
  return (
    <Dialog open={app !== null} onOpenChange={(open) => !open && props.onClose()}>
      {app ? (
        <DialogContent>
          <PathForm key={app.name} app={app} {...props} />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

function PathForm({
  app,
  onClose,
  onSaved,
  onRemoved,
}: Props & { app: CaddyApp }) {
  const { t } = useTranslation("settings")
  const [served, setServed] = React.useState(app.path !== null)
  const [slug, setSlug] = React.useState(
    app.path?.replace("/apps/", "") ?? app.name
  )
  const [keepPrefix, setKeepPrefix] = React.useState(app.keep_prefix)
  const [port, setPort] = React.useState(app.port ?? app.ports[0] ?? null)
  const [target, setTarget] = React.useState(app.target ?? "")
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [confirming, setConfirming] = React.useState(false)

  async function save(e: React.FormEvent) {
    e.preventDefault()
    const body: Schemas["CaddyAppIn"] = {
      path: served ? slug : null,
      keep_prefix: keepPrefix,
    }
    if (app.custom) body.target = target
    // The first port is the default: only a different choice is stored.
    else if (app.ports.length > 1) body.port = port === app.ports[0] ? null : port
    setBusy(true)
    const { data, error: err } = await api.PUT("/api/caddy/apps/{name}", {
      params: { path: { name: app.name } },
      body,
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    toast.add({ type: "success", title: t("caddy.saved") })
    onSaved(data)
  }

  async function remove() {
    setBusy(true)
    const { response, error: err } = await api.DELETE("/api/apps/custom/{name}", {
      params: { path: { name: app.name } },
    })
    setBusy(false)
    if (!response.ok) {
      setError(errorMessage(err))
      return
    }
    toast.add({ type: "success", title: t("caddy.apps.removed") })
    onRemoved()
  }

  return (
    <form onSubmit={save} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle>{app.title ?? app.name}</DialogTitle>
        <DialogDescription>{t("caddy.dialog.description")}</DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="path-served">
              {t("caddy.dialog.served")}
            </FieldLabel>
          </FieldContent>
          <Switch id="path-served" checked={served} onCheckedChange={setServed} />
        </Field>
        {served ? (
          <>
            <Field>
              <FieldLabel htmlFor="path-slug">{t("caddy.dialog.path")}</FieldLabel>
              <InputGroup>
                <InputGroupAddon>
                  <InputGroupText>/apps/</InputGroupText>
                </InputGroupAddon>
                <InputGroupInput
                  id="path-slug"
                  value={slug}
                  onChange={(e) => setSlug(e.target.value)}
                  autoComplete="off"
                  required
                />
              </InputGroup>
            </Field>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="path-keep">
                  {t("caddy.dialog.keepPrefix")}
                </FieldLabel>
                <FieldDescription>
                  {t("caddy.dialog.keepPrefixHelp", { path: `/apps/${slug}` })}
                </FieldDescription>
              </FieldContent>
              <Switch
                id="path-keep"
                checked={keepPrefix}
                onCheckedChange={setKeepPrefix}
              />
            </Field>
          </>
        ) : null}
        {app.custom ? (
          <Field>
            <FieldLabel htmlFor="path-target">
              {t("caddy.dialog.target")}
            </FieldLabel>
            <Input
              id="path-target"
              value={target}
              onChange={(e) => setTarget(e.target.value)}
              placeholder="http://localhost:8123"
              required
            />
          </Field>
        ) : app.ports.length > 1 && served ? (
          <Field>
            <FieldLabel htmlFor="path-port">{t("caddy.dialog.port")}</FieldLabel>
            <Select
              items={app.ports.map((p) => ({ value: p, label: String(p) }))}
              value={port}
              onValueChange={(v) => setPort(v as number)}
            >
              <SelectTrigger id="path-port" className="w-32">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                {app.ports.map((p) => (
                  <SelectItem key={p} value={p}>
                    {p}
                  </SelectItem>
                ))}
              </SelectContent>
            </Select>
            <FieldDescription>{t("caddy.dialog.portHelp")}</FieldDescription>
          </Field>
        ) : null}
        {error ? <FieldError>{error}</FieldError> : null}
      </FieldGroup>
      <DialogFooter>
        {app.custom ? (
          <Button
            type="button"
            variant="destructive"
            className="sm:mr-auto"
            disabled={busy}
            onClick={() => (confirming ? void remove() : setConfirming(true))}
          >
            <Trash2Icon data-icon="inline-start" />
            {confirming
              ? t("caddy.dialog.confirmRemove")
              : t("caddy.dialog.remove")}
          </Button>
        ) : null}
        <Button type="button" variant="outline" onClick={onClose}>
          {t("caddy.dialog.cancel")}
        </Button>
        <Button type="submit" disabled={busy}>
          {t("caddy.dialog.save")}
        </Button>
      </DialogFooter>
    </form>
  )
}
