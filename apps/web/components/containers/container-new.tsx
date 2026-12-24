"use client"

import * as React from "react"
import { useRouter } from "next/navigation"
import { useTranslation } from "react-i18next"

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
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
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
import { toast } from "@workspace/ui/components/toast"

import {
  invalidPorts,
  PortsEditor,
  toBindings,
  type PortRow,
} from "@/components/containers/container-network"
import { Pairs } from "@/components/containers/container-settings"
import {
  invalidMounts,
  MountsEditor,
  type Mount,
} from "@/components/containers/container-storage"
import { JobDialog } from "@/components/job-dialog"
import { useApi } from "@/hooks/use-api"

type Body = Schemas["CreateContainerIn"]
type Pair = { key: string; value: string }

const POLICIES = ["no", "always", "unless-stopped", "on-failure"] as const
const MB = 1024 * 1024

export function ContainerNew() {
  const { t } = useTranslation("containers")
  const router = useRouter()
  const networks = useApi(() => api.GET("/api/containers/networks"))
  const [name, setName] = React.useState("")
  const [image, setImage] = React.useState("")
  const [network, setNetwork] = React.useState("bridge")
  const [start, setStart] = React.useState(true)
  const [policy, setPolicy] =
    React.useState<(typeof POLICIES)[number]>("unless-stopped")
  const [user, setUser] = React.useState("")
  const [memory, setMemory] = React.useState("")
  const [cpus, setCpus] = React.useState("")
  const [env, setEnv] = React.useState<Pair[]>([])
  const [labels, setLabels] = React.useState<Pair[]>([])
  const [ports, setPorts] = React.useState<PortRow[]>([])
  const [dns, setDns] = React.useState("")
  const [mounts, setMounts] = React.useState<Mount[]>([])
  const [confirming, setConfirming] = React.useState(false)
  const [sending, setSending] = React.useState(false)
  const [job, setJob] = React.useState<Schemas["JobOut"] | null>(null)
  const created = React.useRef(false)

  const filled = (pairs: Pair[]) => pairs.filter((p) => p.key)
  // A row without a name, or a name used twice, would be lost without a word.
  const badRows = (pairs: Pair[]) => {
    const keys = filled(pairs).map((p) => p.key)
    return (
      pairs.some((p) => !p.key && p.value) || new Set(keys).size < keys.length
    )
  }
  const noPorts = network === "host" || network === "none"
  const mountsInvalid = invalidMounts(mounts)
  const invalid =
    badRows(env) ||
    badRows(labels) ||
    (!noPorts && invalidPorts(ports)) ||
    mountsInvalid

  const names = networks.status === "ok" ? networks.data.map((n) => n.name) : []
  const networkItems = [...new Set(["bridge", ...names])].map((value) => ({
    value,
    label: value,
  }))
  const policyItems = POLICIES.map((value) => ({
    value,
    label: t(`settings.policy.${value}`),
  }))

  // Either one gives the container access to this computer.
  const risks = [
    ...(mounts.some((m) => m.type === "bind")
      ? [t("storage.bindWarning")]
      : []),
    ...(network === "host" ? [t("new.hostWarning")] : []),
  ]

  async function create() {
    const body: Body = {
      name,
      image: image.trim(),
      network,
      start,
      restart_policy: policy,
      env: filled(env),
      labels: Object.fromEntries(filled(labels).map((p) => [p.key, p.value])),
      mounts,
      dns: dns.split(/[\s,]+/).filter(Boolean),
      ports: noPorts ? [] : toBindings(ports),
    }
    if (user) body.user = user
    if (memory) body.memory = Math.round(Number(memory) * MB)
    if (cpus) body.cpus = Number(cpus)
    setSending(true)
    const { data, error } = await api.POST("/api/containers", { body })
    setSending(false)
    if (data) setJob(data)
    else
      toast.add({
        type: "error",
        title: t("new.failed"),
        description: errorMessage(error),
      })
  }

  const close = React.useCallback(() => {
    setJob(null)
    if (created.current) {
      router.push(`/containers/view/?id=${encodeURIComponent(name)}`)
    }
  }, [router, name])

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <h2 className="text-xl font-semibold">{t("new.title")}</h2>
      <form
        className="flex flex-col gap-6"
        onSubmit={(e) => {
          e.preventDefault()
          if (risks.length > 0) setConfirming(true)
          else void create()
        }}
      >
        <FieldGroup>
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
              placeholder="nginx:latest"
              value={image}
              onChange={(e) => setImage(e.target.value)}
            />
            <FieldDescription>{t("new.imageHelp")}</FieldDescription>
          </Field>
          <Field>
            <FieldLabel htmlFor="c-network">{t("new.network")}</FieldLabel>
            <Select
              items={networkItems}
              value={network}
              onValueChange={(v) => v && setNetwork(v)}
            >
              <SelectTrigger id="c-network" className="w-full">
                <SelectValue />
              </SelectTrigger>
              <SelectContent>
                <SelectGroup>
                  {networkItems.map((item) => (
                    <SelectItem key={item.value} value={item.value}>
                      {item.label}
                    </SelectItem>
                  ))}
                </SelectGroup>
              </SelectContent>
            </Select>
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
          <PortsEditor
            rows={ports}
            onChange={setPorts}
            noPortsMode={noPorts ? network : null}
          />
          <MountsEditor mounts={mounts} onChange={setMounts} />
          <Pairs
            legend={t("settings.env")}
            pairs={env}
            onChange={setEnv}
            error={badRows(env) ? t("settings.invalidRows") : undefined}
            secret
          />
          <Pairs
            legend={t("settings.labels")}
            pairs={labels}
            onChange={setLabels}
            error={badRows(labels) ? t("settings.invalidRows") : undefined}
          />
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
          <Field>
            <FieldLabel htmlFor="c-dns">{t("network.dns")}</FieldLabel>
            <Input
              id="c-dns"
              value={dns}
              onChange={(e) => setDns(e.target.value)}
            />
            <FieldDescription>{t("network.dnsHelp")}</FieldDescription>
          </Field>
          <Label className="flex items-center gap-2">
            <Checkbox
              checked={start}
              onCheckedChange={(checked) => setStart(checked === true)}
            />
            {t("new.start")}
          </Label>
        </FieldGroup>
        <Button
          type="submit"
          className="self-start"
          disabled={invalid || sending || job !== null}
        >
          {t("new.create")}
        </Button>
      </form>

      <AlertDialog open={confirming} onOpenChange={setConfirming}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {t("new.confirmTitle", { name })}
            </AlertDialogTitle>
            <AlertDialogDescription>{risks.join(" ")}</AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              onClick={() => {
                setConfirming(false)
                void create()
              }}
            >
              {t("new.create")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>

      <JobDialog
        key={job?.id}
        job={job}
        keepOpen
        onFinished={(ok) => {
          created.current = ok
        }}
        onClose={close}
      />
    </div>
  )
}
