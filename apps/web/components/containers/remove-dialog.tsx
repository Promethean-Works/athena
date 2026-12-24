"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage } from "@workspace/api-client"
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
import { Checkbox } from "@workspace/ui/components/checkbox"
import { Label } from "@workspace/ui/components/label"
import { toast } from "@workspace/ui/components/toast"

export type Removable = {
  id: string
  name: string
  /** The engine only removes these with `force`. */
  active: boolean
}

type Extra = { kind: "network" | "volume"; name: string }

/** Confirms removing a container, offering what only it uses. */
export function RemoveDialog({
  container,
  onClose,
  onStart,
  onDone,
}: {
  container: Removable | null
  onClose: () => void
  onStart?: (container: Removable) => void
  onDone: (removed: boolean) => void
}) {
  return (
    <AlertDialog
      open={container !== null}
      onOpenChange={(open) => !open && onClose()}
    >
      <AlertDialogContent>
        {container && (
          // Keyed, so ticks never carry over to another container.
          <Confirm
            key={container.id}
            container={container}
            onClose={onClose}
            onStart={onStart}
            onDone={onDone}
          />
        )}
      </AlertDialogContent>
    </AlertDialog>
  )
}

function Confirm({
  container,
  onClose,
  onStart,
  onDone,
}: {
  container: Removable
  onClose: () => void
  onStart?: (container: Removable) => void
  onDone: (removed: boolean) => void
}) {
  const { t } = useTranslation("containers")
  const [extras, setExtras] = React.useState<Extra[]>([])
  const [ticked, setTicked] = React.useState<Extra[]>([])

  React.useEffect(() => {
    let stale = false
    void api
      .GET("/api/containers/{ref}/leftovers", {
        params: { path: { ref: container.id } },
      })
      .then(({ data }) => {
        if (stale || !data) return
        setExtras([
          ...data.networks.map((name) => ({ kind: "network" as const, name })),
          ...data.volumes.map((name) => ({ kind: "volume" as const, name })),
        ])
      })
    return () => {
      stale = true
    }
  }, [container.id])

  function failed(title: string, error: unknown) {
    toast.add({ type: "error", title, description: errorMessage(error) })
  }

  async function remove() {
    const chosen = ticked
    onClose()
    onStart?.(container)
    const { error } = await api.DELETE("/api/containers/{ref}", {
      params: {
        path: { ref: container.id },
        query: { force: container.active },
      },
    })
    if (error) {
      failed(t("table.removeFailed", { name: container.name }), error)
      return onDone(false)
    }
    toast.add({
      type: "success",
      title: t("table.removed", { name: container.name }),
    })
    for (const { kind, name } of chosen) {
      const params = { params: { path: { name } } }
      const { error: left } =
        kind === "network"
          ? await api.DELETE("/api/containers/networks/{name}", params)
          : await api.DELETE("/api/containers/volumes/{name}", params)
      if (left) failed(t("remove.extraFailed", { name }), left)
    }
    onDone(true)
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>
          {t("table.removeTitle", { name: container.name })}
        </AlertDialogTitle>
        <AlertDialogDescription>
          {container.active
            ? t("table.removeRunningDescription")
            : t("table.removeDescription")}
        </AlertDialogDescription>
      </AlertDialogHeader>
      {extras.length > 0 && (
        <div className="flex max-h-60 flex-col gap-3 overflow-y-auto">
          <p className="text-sm text-muted-foreground">{t("remove.also")}</p>
          {extras.map((extra) => (
            <Label
              key={`${extra.kind}:${extra.name}`}
              className="flex items-center gap-2"
            >
              <Checkbox
                checked={ticked.includes(extra)}
                onCheckedChange={(on) =>
                  setTicked((now) =>
                    on === true
                      ? [...now, extra]
                      : now.filter((e) => e !== extra)
                  )
                }
              />
              <span className="min-w-0 break-all">
                {t(`remove.${extra.kind}`, { name: extra.name })}
              </span>
            </Label>
          ))}
          {ticked.some((e) => e.kind === "volume") && (
            <p role="alert" className="text-sm text-destructive">
              {t("remove.dataLost")}
            </p>
          )}
        </div>
      )}
      <AlertDialogFooter>
        <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
        <AlertDialogAction variant="destructive" onClick={() => void remove()}>
          {t("table.remove")}
        </AlertDialogAction>
      </AlertDialogFooter>
    </>
  )
}
