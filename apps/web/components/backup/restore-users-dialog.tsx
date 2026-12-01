"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { type Schemas } from "@workspace/api-client"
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
import { Skeleton } from "@workspace/ui/components/skeleton"

type RestoreUsersDialogProps = {
  version: Schemas["VersionOut"] | null
  onCancel: () => void
  onConfirm: (versionId: string) => void
}

/** Confirms restoring the users' files from a backup version. */
export function RestoreUsersDialog({
  version,
  onCancel,
  onConfirm,
}: RestoreUsersDialogProps) {
  const { t } = useTranslation("backup")

  if (!version) return null

  return (
    <AlertDialog open={true} onOpenChange={(open) => !open && onCancel()}>
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle>
            {t("restoreUsers.title", { time: new Date(version.time).toLocaleString() })}
          </AlertDialogTitle>
          <AlertDialogDescription>
            {t("restoreUsers.description")}
          </AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel onClick={onCancel}>{t("restoreUsers.cancel")}</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            onClick={() => onConfirm(version.id)}
          >
            {t("restoreUsers.confirm")}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}

export function RestoreUsersDialogTrigger({
  version,
  onConfirm,
}: {
  version: Schemas["VersionOut"] | null
  onConfirm: (versionId: string) => void
}) {
  const [open, setOpen] = React.useState(false)

  if (!version) return null

  return (
    <>
      <Button
        variant="outline"
        size="sm"
        onClick={() => setOpen(true)}
      >
        {open && <Skeleton className="h-4 w-16" />}
        {!open && "Restore"}
      </Button>
      <RestoreUsersDialog
        version={open ? version : null}
        onCancel={() => setOpen(false)}
        onConfirm={(id) => {
          setOpen(false)
          onConfirm(id)
        }}
      />
    </>
  )
}