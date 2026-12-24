"use client"

import * as React from "react"
import Link from "next/link"
import { useTranslation } from "react-i18next"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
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
import { useApi } from "@/hooks/use-api"
import i18n from "@/lib/i18n"

const BUILTIN = ["bridge", "host", "none", "podman"]

export function NetworksTable() {
  const { t } = useTranslation("containers")
  const [networks, setNetworks] = React.useState<
    Schemas["NetworkOut"][] | null
  >(null)
  const [error, setError] = React.useState<string | null>(null)
  const [creating, setCreating] = React.useState(false)
  const [name, setName] = React.useState("")
  const [shown, setShown] = React.useState<string | null>(null)
  const [ask, setAsk] = React.useState<Confirmation | null>(null)

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/containers/networks")
    if (data) {
      setNetworks(data)
      setError(null)
    } else {
      setError(errorMessage(err, i18n.t("containers:networks.listFailed")))
    }
  }, [])

  React.useEffect(() => {
    void load()
  }, [load])

  async function create(e: React.FormEvent) {
    e.preventDefault()
    setCreating(true)
    const { error: err } = await api.POST("/api/containers/networks", {
      body: { name: name.trim(), driver: "bridge" },
    })
    setCreating(false)
    if (err) {
      toast.add({
        type: "error",
        title: t("networks.createFailed"),
        description: errorMessage(err),
      })
      return
    }
    setName("")
    await load()
  }

  async function remove(network: string) {
    const { error: err } = await api.DELETE("/api/containers/networks/{name}", {
      params: { path: { name: network } },
    })
    if (err) {
      toast.add({
        type: "error",
        title: t("networks.removeFailed", { name: network }),
        description: errorMessage(err),
      })
    }
    await load()
  }

  if (error && !networks) return <p className="p-4 text-destructive">{error}</p>
  if (!networks) return <Skeleton className="h-24 w-full" />

  return (
    <div className="flex flex-col gap-3">
      <form className="flex gap-2" onSubmit={create}>
        <Input
          className="sm:w-72"
          aria-label={t("networks.name")}
          placeholder={t("networks.name")}
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button type="submit" disabled={creating || !name.trim()}>
          <PlusIcon />
          {t("new.create")}
        </Button>
      </form>
      <div className="overflow-hidden rounded-lg border">
        <Table>
          <TableHeader className="bg-muted">
            <TableRow>
              <TableHead>{t("table.name")}</TableHead>
              <TableHead className="hidden sm:table-cell">
                {t("networks.driver")}
              </TableHead>
              <TableHead className="hidden sm:table-cell">
                {t("networks.usedBy")}
              </TableHead>
              <TableHead className="w-10">
                <span className="sr-only">{t("table.actions")}</span>
              </TableHead>
            </TableRow>
          </TableHeader>
          <TableBody>
            {networks.map((n) => (
              <TableRow key={n.id}>
                <TableCell className="max-w-56 truncate font-medium">
                  <button
                    type="button"
                    className="underline-offset-4 hover:underline"
                    onClick={() => setShown(n.name)}
                  >
                    {n.name}
                  </button>
                </TableCell>
                <TableCell className="hidden sm:table-cell">
                  {n.driver}
                </TableCell>
                <TableCell className="hidden max-w-64 truncate text-muted-foreground sm:table-cell">
                  {n.containers.join(", ") || "—"}
                </TableCell>
                <TableCell>
                  <Button
                    variant="ghost"
                    size="icon"
                    aria-label={t("networks.remove", { name: n.name })}
                    disabled={
                      BUILTIN.includes(n.name) || n.containers.length > 0
                    }
                    onClick={() =>
                      setAsk({
                        title: t("table.removeTitle", { name: n.name }),
                        description: t("networks.removeDescription"),
                        action: t("table.remove"),
                        run: () => void remove(n.name),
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
      <Dialog
        open={shown !== null}
        onOpenChange={(open) => !open && setShown(null)}
      >
        <DialogContent className="sm:max-w-lg">
          {shown && <Details key={shown} name={shown} />}
        </DialogContent>
      </Dialog>
      <ConfirmDialog ask={ask} onClose={() => setAsk(null)} />
    </div>
  )
}

function Details({ name }: { name: string }) {
  const { t } = useTranslation("containers")
  const details = useApi(() =>
    api.GET("/api/containers/networks/{name}", {
      params: { path: { name } },
    })
  )

  return (
    <>
      <DialogHeader>
        <DialogTitle className="break-all">{name}</DialogTitle>
        <DialogDescription>
          {details.status === "ok" && details.data.builtin
            ? t("networks.builtin")
            : t("networks.details")}
        </DialogDescription>
      </DialogHeader>
      {details.status === "loading" && <Skeleton className="h-24 w-full" />}
      {details.status === "error" && (
        <p className="text-destructive">{details.error}</p>
      )}
      {details.status === "ok" && (
        <div className="flex max-h-[60vh] flex-col gap-4 overflow-y-auto text-sm">
          <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1">
            <dt className="text-muted-foreground">{t("detail.id")}</dt>
            <dd>{details.data.id}</dd>
            <dt className="text-muted-foreground">{t("networks.driver")}</dt>
            <dd>{details.data.driver}</dd>
            <dt className="text-muted-foreground">{t("networks.internal")}</dt>
            <dd>
              {details.data.internal ? t("networks.yes") : t("networks.no")}
            </dd>
            {details.data.subnets.map((s) => (
              <React.Fragment key={s.subnet}>
                <dt className="text-muted-foreground">
                  {t("networks.subnet")}
                </dt>
                <dd className="break-all">
                  {s.gateway
                    ? t("networks.gateway", {
                        subnet: s.subnet,
                        gateway: s.gateway,
                      })
                    : s.subnet}
                </dd>
              </React.Fragment>
            ))}
          </dl>
          <div className="flex flex-col gap-1">
            <h3 className="font-medium">{t("networks.usedBy")}</h3>
            {details.data.containers.length === 0 && (
              <p className="text-muted-foreground">{t("networks.unused")}</p>
            )}
            {details.data.containers.map((c) => (
              <div key={c.id} className="flex justify-between gap-3">
                <Link
                  className="min-w-0 truncate underline-offset-4 hover:underline"
                  href={`/containers/view/?id=${encodeURIComponent(c.id)}&tab=network`}
                >
                  {c.name}
                </Link>
                <span className="text-muted-foreground">
                  {c.ip_address ?? c.state}
                </span>
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  )
}
