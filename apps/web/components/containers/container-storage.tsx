"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  FieldDescription,
  FieldError,
  FieldLegend,
  FieldSet,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"

import { ApplyForm, SettingsGate } from "@/components/containers/settings-gate"
import { useApi } from "@/hooks/use-api"

type Settings = Schemas["ContainerSettings"]
type Change = Schemas["ContainerSettingsIn"]
type Mount = Required<Schemas["Mount"]>

const TYPES = ["bind", "volume", "tmpfs"] as const

export function ContainerStorage({
  id,
  project,
  saving,
  onSave,
}: {
  id: string
  project: string | null
  saving: boolean
  onSave: (change: Change) => void
}) {
  return (
    <SettingsGate id={id} project={project}>
      {(saved) => <MountsForm saved={saved} saving={saving} onSave={onSave} />}
    </SettingsGate>
  )
}

function MountsForm({
  saved,
  saving,
  onSave,
}: {
  saved: Settings
  saving: boolean
  onSave: (change: Change) => void
}) {
  const { t } = useTranslation("containers")
  const savedMounts: Mount[] = saved.mounts.map((m) => ({
    type: m.type,
    source: m.source ?? "",
    target: m.target,
    read_only: m.read_only ?? false,
  }))
  const [mounts, setMounts] = React.useState<Mount[]>(savedMounts)
  const volumes = useApi(() => api.GET("/api/containers/volumes"))

  const targets = mounts.map((m) => m.target.replace(/\/+$/, ""))
  const invalid =
    new Set(targets).size < targets.length ||
    mounts.some(
      (m, i) =>
        !m.target.startsWith("/") ||
        !targets[i] ||
        (m.type !== "tmpfs" && !m.source)
    )
  const dirty = JSON.stringify(mounts) !== JSON.stringify(savedMounts)
  const newFolder = mounts.some(
    (m) =>
      m.type === "bind" &&
      !savedMounts.some((s) => JSON.stringify(s) === JSON.stringify(m))
  )

  const set = (i: number, patch: Partial<Mount>) =>
    setMounts(mounts.map((m, j) => (j === i ? { ...m, ...patch } : m)))
  const types = TYPES.map((value) => ({
    value,
    label: t(`storage.types.${value}`),
  }))

  return (
    <div className="max-w-3xl">
      <ApplyForm
        name={saved.name}
        recreates
        disabled={saving || invalid || !dirty}
        warning={newFolder ? t("storage.bindWarning") : undefined}
        onApply={() => onSave({ mounts })}
      >
        <FieldSet>
          <FieldLegend variant="label">{t("storage.mounts")}</FieldLegend>
          <FieldDescription>{t("storage.help")}</FieldDescription>
          <datalist id="c-volumes">
            {volumes.status === "ok" &&
              volumes.data.map((v) => <option key={v.name} value={v.name} />)}
          </datalist>
          {mounts.map((mount, i) => (
            <div key={i} className="flex flex-col gap-2 rounded-lg border p-3">
              <div className="flex flex-wrap items-center gap-2">
                <Select
                  items={types}
                  value={mount.type}
                  onValueChange={(v) =>
                    v && set(i, { type: v as Mount["type"], source: "" })
                  }
                >
                  <SelectTrigger
                    className="w-32"
                    aria-label={t("storage.type", { row: i + 1 })}
                  >
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    <SelectGroup>
                      {types.map((item) => (
                        <SelectItem key={item.value} value={item.value}>
                          {item.label}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  </SelectContent>
                </Select>
                <Label className="flex items-center gap-2">
                  <Checkbox
                    checked={mount.read_only}
                    onCheckedChange={(checked) =>
                      set(i, { read_only: checked === true })
                    }
                  />
                  {t("storage.readOnly")}
                </Label>
                <Button
                  type="button"
                  variant="ghost"
                  size="icon"
                  className="ml-auto"
                  aria-label={t("storage.remove", { row: i + 1 })}
                  onClick={() => setMounts(mounts.filter((_, j) => j !== i))}
                >
                  <Trash2Icon />
                </Button>
              </div>
              <div className="grid gap-2 sm:grid-cols-2">
                <Input
                  className="font-mono"
                  aria-label={t("storage.source", { row: i + 1 })}
                  disabled={mount.type === "tmpfs"}
                  list={mount.type === "volume" ? "c-volumes" : undefined}
                  placeholder={
                    mount.type === "bind"
                      ? t("storage.folder")
                      : mount.type === "volume"
                        ? t("storage.volume")
                        : t("storage.inMemory")
                  }
                  value={mount.source}
                  onChange={(e) => set(i, { source: e.target.value })}
                />
                <Input
                  className="font-mono"
                  aria-label={t("storage.target", { row: i + 1 })}
                  placeholder={t("storage.inContainer")}
                  value={mount.target}
                  onChange={(e) => set(i, { target: e.target.value })}
                />
              </div>
            </div>
          ))}
          {invalid && <FieldError>{t("storage.invalid")}</FieldError>}
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="self-start"
            onClick={() =>
              setMounts([
                ...mounts,
                { type: "volume", source: "", target: "", read_only: false },
              ])
            }
          >
            <PlusIcon />
            {t("settings.addRow")}
          </Button>
        </FieldSet>
      </ApplyForm>
    </div>
  )
}
