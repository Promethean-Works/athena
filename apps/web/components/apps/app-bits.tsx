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

/** "Open" links to the app's published ports on the host Athena is served from. */
export function OpenLinks({ app }: { app: AppOut }) {
  const { t } = useTranslation("apps")
  const ports = webPorts(app)
  const running = app.status === "running"
  return (
    <>
      {running &&
        ports.map((port) => (
          <Button
            key={port}
            variant="outline"
            size="sm"
            nativeButton={false}
            render={
              <a
                href={`${window.location.protocol}//${window.location.hostname}:${port}`}
                target="_blank"
                rel="noreferrer"
              />
            }
          >
            <ExternalLinkIcon data-icon="inline-start" />
            {ports.length > 1 ? `:${port}` : t("open")}
          </Button>
        ))}
      {app.tunnel_path && (
        <Button
          variant="outline"
          size="sm"
          nativeButton={false}
          render={
            <a
              href={`${window.location.origin}${app.tunnel_path}`}
              target="_blank"
              rel="noreferrer"
            />
          }
        >
          <ExternalLinkIcon data-icon="inline-start" />
          {t("openAtPath", { path: app.tunnel_path })}
        </Button>
      )}
    </>
  )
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
