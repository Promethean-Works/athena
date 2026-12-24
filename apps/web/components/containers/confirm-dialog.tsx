"use client"

import { useTranslation } from "react-i18next"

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

export type Confirmation = {
  title: string
  description: string
  action: string
  run: () => void
}

/** Asks before something that can't be undone. */
export function ConfirmDialog({
  ask,
  onClose,
}: {
  ask: Confirmation | null
  onClose: () => void
}) {
  const { t } = useTranslation("containers")
  return (
    <AlertDialog
      open={ask !== null}
      onOpenChange={(open) => !open && onClose()}
    >
      <AlertDialogContent>
        <AlertDialogHeader>
          <AlertDialogTitle className="break-all">
            {ask?.title}
          </AlertDialogTitle>
          <AlertDialogDescription>{ask?.description}</AlertDialogDescription>
        </AlertDialogHeader>
        <AlertDialogFooter>
          <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
          <AlertDialogAction
            variant="destructive"
            onClick={() => {
              onClose()
              ask?.run()
            }}
          >
            {ask?.action}
          </AlertDialogAction>
        </AlertDialogFooter>
      </AlertDialogContent>
    </AlertDialog>
  )
}
