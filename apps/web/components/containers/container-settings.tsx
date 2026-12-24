"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import Link from "next/link"
import { EyeIcon, EyeOffIcon, PlusIcon, Trash2Icon } from "lucide-react"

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
import { Skeleton } from "@workspace/ui/components/skeleton"

import i18n from "@/lib/i18n"

type Settings = Schemas["ContainerSettings"]
type Change = Schemas["ContainerSettingsIn"]
type Pair = { key: string; value: string }

const POLICIES = ["no", "always", "unless-stopped", "on-failure"] as const
const MB = 1024 * 1024

export function ContainerSettings({
  id,
  project,
  saving,
  onSave,
}: {
  id: string
  project: string | null
  /** A change is being applied. */
  saving: boolean
  /** `name` is what the container will be called afterwards. */
  onSave: (change: Change, name: string) => void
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
  return <SettingsForm saved={out.settings} saving={saving} onSave={onSave} />
}

function SettingsForm({
  saved,
  saving,
  onSave,
}: {
  saved: Settings
  saving: boolean
  onSave: (change: Change, name: string) => void
}) {
  const { t } = useTranslation("containers")
  const [name, setName] = React.useState(saved.name)
  const [image, setImage] = React.useState(saved.image)
  const [policy, setPolicy] = React.useState(saved.restart_policy)
  const [user, setUser] = React.useState(saved.user)
  const savedMemory = saved.memory ? String(Math.round(saved.memory / MB)) : ""
  const savedCpus = saved.cpus ? String(saved.cpus) : ""
  const [memory, setMemory] = React.useState(savedMemory)
  const [cpus, setCpus] = React.useState(savedCpus)
  const [env, setEnv] = React.useState<Pair[]>(saved.env)
  const savedLabels = Object.entries(saved.labels).map(([key, value]) => ({
    key,
    value,
  }))
  const [labels, setLabels] = React.useState<Pair[]>(savedLabels)
  const [confirming, setConfirming] = React.useState(false)

  const same = (a: Pair[], b: Pair[]) => JSON.stringify(a) === JSON.stringify(b)
  // Only what was edited is sent, so nothing else is rounded or rewritten.
  const change: Change = {}
  if (name !== saved.name) change.name = name
  if (image !== saved.image) change.image = image.trim()
  if (policy !== saved.restart_policy) change.restart_policy = policy
  if (user !== saved.user) change.user = user
  if (memory !== savedMemory) change.memory = Math.round(Number(memory) * MB)
  if (cpus !== savedCpus) change.cpus = Number(cpus)
  const filled = (pairs: Pair[]) => pairs.filter((p) => p.key)
  if (!same(filled(env), saved.env)) change.env = filled(env)
  if (!same(filled(labels), savedLabels))
    change.labels = Object.fromEntries(
      filled(labels).map((p) => [p.key, p.value])
    )
  const dirty = Object.keys(change).length > 0
  // A row without a name, or a name used twice, would be lost without a word.
  const invalid = (pairs: Pair[]) => {
    const keys = filled(pairs).map((p) => p.key)
    return (
      pairs.some((p) => !p.key && p.value) || new Set(keys).size < keys.length
    )
  }
  const envInvalid = invalid(env)
  const labelsInvalid = invalid(labels)
  const recreates = Object.keys(change).some(
    (k) => k !== "name" && k !== "restart_policy"
  )

  function save() {
    setConfirming(false)
    onSave(change, name)
  }

  const policyItems = POLICIES.map((value) => ({
    value,
    label: t(`settings.policy.${value}`),
  }))

  return (
    <>
      <form
        onSubmit={(e) => {
          e.preventDefault()
          if (recreates) setConfirming(true)
          else save()
        }}
      >
        <FieldGroup className="max-w-3xl">
          <Field>
            <FieldLabel htmlFor="c-name">{t("table.name")}</FieldLabel>
            <Input
              id="c-name"
              required
              minLength={2}
              pattern="[A-Za-z0-9][A-Za-z0-9_.\-]+"
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </Field>
          <Field>
            <FieldLabel htmlFor="c-image">{t("table.image")}</FieldLabel>
            <Input
              id="c-image"
              required
              value={image}
              onChange={(e) => setImage(e.target.value)}
            />
            <FieldDescription>{t("settings.imageHelp")}</FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="c-policy">
              {t("detail.restartPolicy")}
            </FieldLabel>
            <Select
              items={policyItems}
              value={policy}
              onValueChange={(v) => v && setPolicy(v as typeof policy)}
            >
              <SelectTrigger id="c-policy" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {policyItems.map((item) => (
                    <SelectItem key={item.value} value={item.value}>
                      {item.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
          </Field>
          <Field>
            <FieldLabel htmlFor="c-user">{t("settings.user")}</FieldLabel>
            <Input
              id="c-user"
              placeholder={t("settings.userDefault")}
              value={user}
              onChange={(e) => setUser(e.target.value)}
            />
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field>
              <FieldLabel htmlFor="c-memory">{t("settings.memory")}</FieldLabel>
              <Input
                id="c-memory"
                type="number"
                min={6}
                step="any"
                placeholder={t("settings.unlimited")}
                value={memory}
                onChange={(e) => setMemory(e.target.value)}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="c-cpus">{t("settings.cpus")}</FieldLabel>
              <Input
                id="c-cpus"
                type="number"
                min={0}
                step="any"
                placeholder={t("settings.unlimited")}
                value={cpus}
                onChange={(e) => setCpus(e.target.value)}
              />
            </Field>
          </div>
          <Pairs
            legend={t("settings.env")}
            help={t("settings.envHelp")}
            pairs={env}
            onChange={setEnv}
            error={envInvalid ? t("settings.invalidRows") : undefined}
            secret
          />
          <Pairs
            legend={t("settings.labels")}
            pairs={labels}
            onChange={setLabels}
            error={labelsInvalid ? t("settings.invalidRows") : undefined}
          />
          <Button
            type="submit"
            className="self-start"
            disabled={!dirty || saving || envInvalid || labelsInvalid}
          >
            {t("settings.save")}
          </Button>
        </FieldGroup>
      </form>

      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("settings.confirmTitle", { name: saved.name })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {t("settings.confirmDescription")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
            <AlertDialogAction onClick={save}>
              {t("settings.apply")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </>
  )
}

/** Editable key/value rows. */
function Pairs({
  legend,
  help,
  pairs,
  onChange,
  secret,
  error,
}: {
  legend: string
  help?: string
  pairs: Pair[]
  onChange: (pairs: Pair[]) => void
  /** Hide values until asked: they're often passwords. */
  secret?: boolean
  error?: string
}) {
  const { t } = useTranslation("containers")
  const [shown, setShown] = React.useState(false)
  const set = (i: number, patch: Partial<Pair>) =>
    onChange(pairs.map((p, j) => (j === i ? { ...p, ...patch } : p)))

  return (
    <FieldSet>
      <FieldLegend variant="label">{legend}</FieldLegend>
      {help && <FieldDescription>{help}</FieldDescription>}
      {pairs.map((pair, i) => (
        <div key={i} className="flex items-center gap-2">
          <Input
            className="w-2/5 font-mono"
            aria-label={t("settings.keyLabel", { list: legend, row: i + 1 })}
            value={pair.key}
            onChange={(e) => set(i, { key: e.target.value })}
          />
          <Input
            className="min-w-0 flex-1 font-mono"
            type={secret && !shown ? "password" : "text"}
            autoComplete="off"
            aria-label={t("settings.valueLabel", { list: legend, row: i + 1 })}
            value={pair.value}
            onChange={(e) => set(i, { value: e.target.value })}
          />
          <Button
            type="button"
            variant="ghost"
            size="icon"
            aria-label={t("settings.removeRow", { list: legend, row: i + 1 })}
            onClick={() => onChange(pairs.filter((_, j) => j !== i))}
          >
            <Trash2Icon />
          </Button>
        </div>
      ))}
      {error && <FieldError>{error}</FieldError>}
      <div className="flex flex-wrap gap-2">
        <Button
          type="button"
          variant="outline"
          size="sm"
          onClick={() => onChange([...pairs, { key: "", value: "" }])}
        >
          <PlusIcon />
          {t("settings.addRow")}
        </Button>
        {secret && pairs.length > 0 && (
          <Button
            type="button"
            variant="ghost"
            size="sm"
            onClick={() => setShown(!shown)}
          >
            {shown ? <EyeOffIcon /> : <EyeIcon />}
            {shown ? t("settings.hideValues") : t("settings.showValues")}
          </Button>
        )}
      </div>
    </FieldSet>
  )
}
