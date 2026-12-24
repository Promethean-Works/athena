"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import {
  ExternalLinkIcon,
  RefreshCcwIcon,
} from "lucide-react"

import type { Schemas } from "@workspace/api-client"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Field, FieldLabel } from "@workspace/ui/components/field"

type AppOut = Schemas["AppOut"]

export function AppStatusBadge({ app }: { app: AppOut }) {
  const { t } = useTranslation("apps")
  switch (app.status) {
    case "running":
      return <Badge variant="secondary">{t("status.running")}</Badge>
    case "partial":
      return (
        <Badge variant="outline">
          {t("status.partial", { running: app.running, total: app.total })}
        </Badge>
      )
    case "stopped":
      return <Badge variant="outline">{t("status.stopped")}</Badge>
    case "external":
      return <Badge variant="outline">{t("status.external")}</Badge>
    default:
      return <Badge variant="outline">{t("status.notDeployed")}</Badge>
  }
}

/** Shown on catalog apps when the catalog now ships a newer image than installed. */
export function UpdateBadge({ app }: { app: AppOut }) {
  const { t } = useTranslation("apps")
  if (!app.update_available) return null
  return (
    <Badge variant="outline" title={t("grid.updateAvailable")}>
      <RefreshCcwIcon className="size-3 mr-1" />
      {t("grid.updateAvailable")}
    </Badge>
  )
}

/**
 * Ports to offer as "Open" links: the catalog's declared web port when known,
 * otherwise every published TCP port (deduplicated).
 */
export function webPorts(app: AppOut): string[] {
  if (app.web_port) return [String(app.web_port)]
  const ports = app.ports
    .filter((p) => p.endsWith("/tcp"))
    .map((p) => p.split("→")[0] ?? "")
  return [...new Set(ports)].filter(Boolean)
}

export type AppLink = {
  href: string
  /** Set for a published port; unset for the app's main link. */
  port?: string
}

/** Where an app can be opened: its path on Athena's address first, then its ports. */
export function appLinks(app: AppOut): AppLink[] {
  const external = app.status === "external"
  const up = external || app.status === "running" || app.status === "partial"
  if (!up) return []
  const host = window.location.hostname
  const links: AppLink[] = []
  if (app.open_path) {
    // Caddy speaks plain HTTP. Without a port, this page came through it.
    const base = app.open_port ? `http://${host}:${app.open_port}` : ""
    links.push({ href: `${base}${app.open_path}` })
  } else if (external && app.target) {
    // "localhost" means the server, which isn't where this browser is.
    links.push({
      href: app.target.replace(/\/\/(localhost|127\.0\.0\.1)(?=[:/]|$)/, `//${host}`),
    })
  }
  if (app.status === "running") {
    for (const port of webPorts(app)) {
      links.push({ href: `${window.location.protocol}//${host}:${port}`, port })
    }
  }
  return links
}

/** "Open" buttons for an app's links. */
export function OpenLinks({ app }: { app: AppOut }) {
  const { t } = useTranslation("apps")
  const links = appLinks(app)
  return links.map((link) => (
    <Button
      key={link.href}
      variant="outline"
      size="sm"
      nativeButton={false}
      render={<a href={link.href} target="_blank" rel="noreferrer" />}
    >
      <ExternalLinkIcon data-icon="inline-start" />
      {link.port && links.length > 1 ? `:${link.port}` : t("open")}
    </Button>
  ))
}

export function DeleteAppDialog({
  name,
  onCancel,
  onConfirm,
}: {
  name: string | null
  onCancel: () => void
  onConfirm: (deleteData: boolean) => void
}) {
  const { t } = useTranslation("apps")
  const [deleteData, setDeleteData] = React.useState(false)
  React.useEffect(() => setDeleteData(false), [name])

  return (
    <AlertDialog
      open={name !== null}
      onOpenChange={(open) => !open && onCancel()}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t("delete.title", { name: name ?? "" })}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {t("delete.description")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <Field orientation="horizontal">
          <Checkbox
            id="delete-data"
            checked={deleteData}
            onCheckedChange={(checked) => setDeleteData(checked === true)}
          />
          <FieldLabel htmlFor="delete-data" className="font-normal">
            {t("delete.deleteData")}
          </FieldLabel>
        </Field>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("delete.cancel")}</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            onClick={() => name && onConfirm(deleteData)}
          >
            {t("delete.confirm")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
