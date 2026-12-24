"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import Link from "next/link"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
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
import { Button } from "@workspace/ui/components/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import { Skeleton } from "@workspace/ui/components/skeleton"

import i18n from "@/lib/i18n"

/** Loads a container's settings, or says why they can't be changed here. */
export function SettingsGate({
  id,
  project,
  children,
}: {
  id: string
  project: string | null
  children: (saved: Schemas["ContainerSettings"]) => React.ReactNode
}) {
  const { t } = useTranslation("containers")
  const [out, setOut] = React.useState<Schemas["ContainerSettingsOut"] | null>(
    null
  )
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    let stale = false
    void api
      .GET("/api/containers/{ref}/settings", { params: { path: { ref: id } } })
      .then(({ data, error: err }) => {
        if (stale) return
        if (data) setOut(data)
        else
          setError(errorMessage(err, i18n.t("containers:settings.loadFailed")))
      })
    return () => {
      stale = true
    }
  }, [id])

  if (error || (out && !out.settings)) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>
            {error ? t("settings.loadFailed") : t("settings.notEditable")}
          </EmptyTitle>
          <EmptyDescription>{error ?? out?.reason}</EmptyDescription>
        </EmptyHeader>
        {project && (
          <Button
            variant="outline"
            nativeButton={false}
            render={
              <Link href={`/apps/view/?name=${encodeURIComponent(project)}`} />
            }
          >
            {t("settings.openApp")}
          </Button>
        )}
      </Empty>
    )
  }
  if (!out?.settings) return <Skeleton className="h-64 w-full" />
  return <>{children(out.settings)}</>
}

/** A form with its save button, asking first when saving recreates the container. */
export function ApplyForm({
  name,
  recreates,
  disabled,
  warning,
  onApply,
  children,
}: {
  name: string
  recreates: boolean
  disabled: boolean
  /** An extra risk to name before applying. */
  warning?: string
  onApply: () => void
  children: React.ReactNode
}) {
  const { t } = useTranslation("containers")
  const [confirming, setConfirming] = React.useState(false)

  return (
    <>
      <form
        className="flex flex-col gap-6"
        onSubmit={(e) => {
          e.preventDefault()
          if (recreates) setConfirming(true)
          else onApply()
        }}
      >
        {children}
        <Button type="submit" className="self-start" disabled={disabled}>
          {t("settings.save")}
        </Button>
      </form>

      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("settings.confirmTitle", { name })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("settings.confirmDescription")}
              {warning ? ` ${warning}` : null}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setConfirming(false)
                onApply()
              }}
            >
              {t("settings.apply")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}
