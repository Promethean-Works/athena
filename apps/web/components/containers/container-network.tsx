"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, Trash2Icon, UnplugIcon } from "lucide-react"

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
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { toast } from "@workspace/ui/components/toast"

import { ApplyForm, SettingsGate } from "@/components/containers/settings-gate"

type Settings = Schemas["ContainerSettings"]
type Change = Schemas["ContainerSettingsIn"]
export type PortRow = {
  host_ip: string
  host_port: string
  container_port: string
  protocol: "tcp" | "udp" | "sctp"
}

const PROTOCOLS = ["tcp", "udp", "sctp"] as const

export function ContainerNetwork({
  id,
  project,
  saving,
  onSave,
  onAttached,
}: {
  id: string
  project: string | null
  saving: boolean
  onSave: (change: Change) => void
  /** A network was connected or disconnected. */
  onAttached: () => void
}) {
  return (
    <SettingsGate id={id} project={project}>
      {(saved) => (
        <div className="flex max-w-3xl flex-col gap-8">
          <Networks id={id} disabled={saving} onChanged={onAttached} />
          <PortsForm saved={saved} saving={saving} onSave={onSave} />
        </div>
      )}
    </SettingsGate>
  )
}

function Networks({
  id,
  disabled,
  onChanged,
}: {
  id: string
  disabled: boolean
  onChanged: () => void
}) {
  const { t } = useTranslation("containers")
  const [data, setData] = React.useState<
    Schemas["ContainerNetworksOut"] | null
  >(null)
  const [chosen, setChosen] = React.useState("")
  const [leaving, setLeaving] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  const load = React.useCallback(async () => {
    const { data: found } = await api.GET("/api/containers/{ref}/networks", {
      params: { path: { ref: id } },
    })
    if (found) setData(found)
  }, [id])

  React.useEffect(() => {
    void load()
  }, [load])

  async function change(method: "POST" | "DELETE", name: string) {
    setBusy(true)
    const params = { path: { ref: id, name } }
    const { error } =
      method === "POST"
        ? await api.POST("/api/containers/{ref}/networks/{name}", { params })
        : await api.DELETE("/api/containers/{ref}/networks/{name}", { params })
    setBusy(false)
    setChosen("")
    if (error) {
      toast.add({
        type: "error",
        title: t("network.failed"),
        description: errorMessage(error),
      })
    }
    await load()
    onChanged()
  }

  const attached = data?.attached ?? []
  const free = (data?.networks ?? [])
    .map((n) => n.name)
    .filter((n) => !attached.includes(n) && n !== "host" && n !== "none")

  return (
    <FieldSet>
      <FieldLegend variant="label">{t("network.attached")}</FieldLegend>
      <FieldDescription>{t("network.attachedHelp")}</FieldDescription>
      {data && attached.length === 0 && (
        <p className="text-sm text-muted-foreground">{t("network.none")}</p>
      )}
      <ul className="flex flex-col gap-1">
        {attached.map((name) => (
          <li
            key={name}
            className="flex items-center justify-between gap-2 rounded-lg border px-3 py-1.5"
          >
            <span className="min-w-0 truncate">{name}</span>
            <Button
              type="button"
              variant="ghost"
              size="sm"
              disabled={disabled || busy}
              aria-label={t("network.disconnectFrom", { name })}
              onClick={() => setLeaving(name)}
            >
              <UnplugIcon />
              {t("network.disconnect")}
            </Button>
          </li>
        ))}
      </ul>
      <div className="flex flex-wrap gap-2">
        <Select
          items={free.map((value) => ({ value, label: value }))}
          value={chosen}
          onValueChange={(v) => v && setChosen(v as string)}
        >
          <SelectTrigger
            className="w-full sm:w-72"
            aria-label={t("network.chooseNetwork")}
          >
            <SelectValue placeholder={t("network.chooseNetwork")} />
          </SelectTrigger>
          <SelectContent>
            <SelectGroup>
              {free.map((name) => (
                <SelectItem key={name} value={name}>
                  {name}
                </SelectItem>
              ))}
            </SelectGroup>
          </SelectContent>
        </Select>
        <Button
          type="button"
          variant="outline"
          disabled={!chosen || disabled || busy}
          onClick={() => void change("POST", chosen)}
        >
          {t("network.connect")}
        </Button>
      </div>

      <AlertDialog
        open={leaving !== null}
        onOpenChange={(open) => !open && setLeaving(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("network.disconnectTitle", { name: leaving ?? "" })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("network.disconnectDescription")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                const name = leaving
                setLeaving(null)
                if (name) void change("DELETE", name)
              }}
            >
              {t("network.disconnect")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </FieldSet>
  )
}

function PortsForm({
  saved,
  saving,
  onSave,
}: {
  saved: Settings
  saving: boolean
  onSave: (change: Change) => void
}) {
  const { t } = useTranslation("containers")
  const savedRows: PortRow[] = saved.ports.map((p) => ({
    host_ip: p.host_ip ?? "",
    host_port: p.host_port ?? "",
    container_port: String(p.container_port),
    protocol: p.protocol ?? "tcp",
  }))
  const savedDns = saved.dns.join(", ")
  const [rows, setRows] = React.useState<PortRow[]>(savedRows)
  const [dns, setDns] = React.useState(savedDns)

  const mode = saved.network_mode
  const noPorts =
    mode === "host" || mode === "none" || mode.startsWith("container:")
  const invalid = invalidPorts(rows)

  const change: Change = {}
  if (JSON.stringify(rows) !== JSON.stringify(savedRows)) {
    change.ports = toBindings(rows)
  }
  if (dns !== savedDns) change.dns = dns.split(/[\s,]+/).filter(Boolean)

  return (
    <ApplyForm
      name={saved.name}
      recreates
      disabled={saving || invalid || Object.keys(change).length === 0}
      onApply={() => onSave(change)}
    >
      <FieldGroup>
        <PortsEditor
          rows={rows}
          onChange={setRows}
          noPortsMode={noPorts ? mode : null}
        />
        <Field>
          <FieldLabel htmlFor="c-dns">{t("network.dns")}</FieldLabel>
          <Input
            id="c-dns"
            value={dns}
            onChange={(e) => setDns(e.target.value)}
          />
          <FieldDescription>{t("network.dnsHelp")}</FieldDescription>
        </Field>
      </FieldGroup>
    </ApplyForm>
  )
}

export function invalidPorts(rows: PortRow[]) {
  const outOfRange = (value: string) =>
    Number(value) < 1 || Number(value) > 65535
  return rows.some((r) => {
    const host = r.host_port.trim()
    return (
      !Number.isInteger(Number(r.container_port)) ||
      outOfRange(r.container_port) ||
      !/^(\d{1,5}(-\d{1,5})?)?$/.test(host) ||
      (host !== "" && host.split("-").some(outOfRange))
    )
  })
}

export function toBindings(rows: PortRow[]) {
  return rows.map((r) => ({
    ...r,
    host_ip: r.host_ip.trim(),
    host_port: r.host_port.trim(),
    container_port: Number(r.container_port),
  }))
}

export function PortsEditor({
  rows,
  onChange,
  noPortsMode,
}: {
  rows: PortRow[]
  onChange: (rows: PortRow[]) => void
  /** The network mode that rules ports out, if it does. */
  noPortsMode: string | null
}) {
  const { t } = useTranslation("containers")
  const invalid = invalidPorts(rows)
  const set = (i: number, patch: Partial<PortRow>) =>
    onChange(rows.map((r, j) => (j === i ? { ...r, ...patch } : r)))

  return (
    <FieldSet>
      <FieldLegend variant="label">{t("network.ports")}</FieldLegend>
      <FieldDescription>
        {noPortsMode
          ? t("network.noPorts", { mode: noPortsMode })
          : t("network.portsHelp")}
      </FieldDescription>
      {rows.map((row, i) => (
        <div
          key={i}
          className="grid grid-cols-[1fr_1fr_auto] items-center gap-2 sm:grid-cols-[2fr_1fr_1fr_6rem_auto]"
        >
          <Input
            className="col-span-3 sm:col-span-1"
            aria-label={t("network.hostIp", { row: i + 1 })}
            placeholder={t("network.anyAddress")}
            value={row.host_ip}
            onChange={(e) => set(i, { host_ip: e.target.value })}
          />
          <Input
            aria-label={t("network.hostPort", { row: i + 1 })}
            inputMode="numeric"
            placeholder={t("network.randomPort")}
            value={row.host_port}
            onChange={(e) => set(i, { host_port: e.target.value })}
          />
          <Input
            aria-label={t("network.containerPort", { row: i + 1 })}
            placeholder={t("network.containerPlaceholder")}
            inputMode="numeric"
            value={row.container_port}
            onChange={(e) => set(i, { container_port: e.target.value })}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            className="sm:order-last"
            aria-label={t("network.removePort", { row: i + 1 })}
            onClick={() => onChange(rows.filter((_, j) => j !== i))}
          >
            <Trash2Icon />
          </Button>
          <Select
            items={PROTOCOLS.map((value) => ({ value, label: value }))}
            value={row.protocol}
            onValueChange={(v) =>
              v && set(i, { protocol: v as PortRow["protocol"] })
            }
          >
            <SelectTrigger
              className="col-span-3 w-full sm:col-span-1"
              aria-label={t("network.protocol", { row: i + 1 })}
            >
              <SelectValue />
            </SelectTrigger>
            <SelectContent>
              <SelectGroup>
                {PROTOCOLS.map((value) => (
                  <SelectItem key={value} value={value}>
                    {value}
                  </SelectItem>
                ))}
              </SelectGroup>
            </SelectContent>
          </Select>
        </div>
      ))}
      {invalid && !noPortsMode && (
        <FieldError>{t("network.invalidPorts")}</FieldError>
      )}
      {!noPortsMode && (
        <Button
          type="button"
          variant="outline"
          size="sm"
          className="self-start"
          onClick={() =>
            onChange([
              ...rows,
              {
                host_ip: "",
                host_port: "",
                container_port: "",
                protocol: "tcp",
              },
            ])
          }
        >
          <PlusIcon />
          {t("settings.addRow")}
        </Button>
      )}
    </FieldSet>
  )
}
