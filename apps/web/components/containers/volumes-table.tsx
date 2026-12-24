"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import { Input } from "@workspace/ui/components/input"
import { Skeleton } from "@workspace/ui/components/skeleton"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@workspace/ui/components/table"
import { toast } from "@workspace/ui/components/toast"

import {
  ConfirmDialog,
  type Confirmation,
} from "@/components/containers/confirm-dialog"
import i18n from "@/lib/i18n"

export function VolumesTable() {
  const { t } = useTranslation("containers")
  const [volumes, setVolumes] = React.useState<Schemas["VolumeOut"][] | null>(
    null
  )
  const [error, setError] = React.useState<string | null>(null)
  const [creating, setCreating] = React.useState(false)
  const [name, setName] = React.useState("")
  const [ask, setAsk] = React.useState<Confirmation | null>(null)

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/containers/volumes")
    if (data) {
      setVolumes(data)
      setError(null)
    } else {
      setError(errorMessage(err, i18n.t("containers:volumes.listFailed")))
    }
  }, [])

  React.useEffect(() => {
    void load()
  }, [load])

  async function report(title: string, request: Promise<{ error?: unknown }>) {
    const { error: err } = await request
    if (err) {
      toast.add({ type: "error", title, description: errorMessage(err) })
    }
    await load()
    return !err
  }

  async function create(e: React.FormEvent) {
    e.preventDefault()
    setCreating(true)
    const made = await report(
      t("volumes.createFailed"),
      api.POST("/api/containers/volumes", {
        body: { name: name.trim(), driver: "local" },
      })
    )
    setCreating(false)
    if (made) setName("")
  }

  if (error && !volumes) return <p className="p-4 text-destructive">{error}</p>
  if (!volumes) return <Skeleton className="h-24 w-full" />

  return (
    <div className="flex flex-col gap-3">
      <form className="flex flex-wrap gap-2" onSubmit={create}>
        <Input
          className="w-full sm:w-72"
          aria-label={t("storage.volume")}
          placeholder={t("storage.volume")}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" disabled={creating || !name.trim()}>
          <PlusIcon />
          {t("new.create")}
        </Button>
        <Button
          type="button"
          variant="outline"
          className="sm:ml-auto"
          onClick={() =>
            setAsk({
              title: t("volumes.pruneTitle"),
              description: t("volumes.pruneDescription"),
              action: t("volumes.prune"),
              run: () =>
                void report(
                  t("volumes.pruneFailed"),
                  api.POST("/api/containers/volumes/prune")
                ),
            })
          }
        >
          {t("volumes.prune")}
        </Button>
      </form>
      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader className="bg-muted">
            <TableRow>
              <TableHead>{t("table.name")}</TableHead>
              <TableHead className="hidden md:table-cell">
                {t("volumes.location")}
              </TableHead>
              <TableHead className="w-10">
                <span className="sr-only">{t("table.actions")}</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {volumes.length === 0 && (
              <TableRow>
                <TableCell
                  colSpan={3}
                  className="text-center text-muted-foreground"
                >
                  {t("volumes.none")}
                </TableCell>
              </TableRow>
            )}
            {volumes.map((v) => (
              <TableRow key={v.name}>
                <TableCell className="max-w-56 truncate font-medium">
                  {v.name}
                </TableCell>
                <TableCell className="hidden max-w-96 truncate text-muted-foreground md:table-cell">
                  {v.mountpoint}
                </TableCell>
                <TableCell>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t("volumes.remove", { name: v.name })}
                    onClick={() =>
                      setAsk({
                        title: t("table.removeTitle", { name: v.name }),
                        description: t("remove.dataLost"),
                        action: t("table.remove"),
                        run: () =>
                          void report(
                            t("remove.extraFailed", { name: v.name }),
                            api.DELETE("/api/containers/volumes/{name}", {
                              params: { path: { name: v.name } },
                            })
                          ),
                      })
                    }
                  >
                    <Trash2Icon />
                  </Button>
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </div>
      <ConfirmDialog ask={ask} onClose={() => setAsk(null)} />
    </div>
  )
}
