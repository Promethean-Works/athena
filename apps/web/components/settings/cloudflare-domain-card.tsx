"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldSeparator,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { toast } from "@workspace/ui/components/toast"

import { JobDialog } from "@/components/job-dialog"
import type { Publishing } from "@/components/settings/cloudflare-settings"
import { CopyField } from "@/components/settings/copy-field"
import { addressSuffix } from "@/lib/publish-address"

type Format = Publishing["format"]
type Job = Schemas["JobOut"]

/** The API token and domain, then the tunnel that serves them. */
export function CloudflareDomainCard({
  publishing,
  onSaved,
  onSetUp,
}: {
  publishing: Publishing
  onSaved: (next: Publishing) => void
  onSetUp: () => void
}) {
  const { t } = useTranslation("settings")
  const [domain, setDomain] = React.useState(publishing.domain)
  const [base, setBase] = React.useState(publishing.base)
  const [format, setFormat] = React.useState<Format>(publishing.format)
  const [token, setToken] = React.useState("")
  const [name, setName] = React.useState(publishing.tunnel_name || "athena")
  const [zones, setZones] = React.useState<string[]>([])
  const [zonesError, setZonesError] = React.useState<string | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [job, setJob] = React.useState<Job | null>(null)

  React.useEffect(() => {
    if (!publishing.token_set) return
    void api.GET("/api/publish/zones").then(({ data, error: err }) => {
      if (data) setZones(data)
      setZonesError(data ? null : errorMessage(err))
    })
  }, [publishing.token_set, publishing.domain])

  const dirty =
    token !== "" ||
    domain !== publishing.domain ||
    base !== publishing.base ||
    format !== publishing.format

  const suffix = domain ? addressSuffix(domain, base, format) : ""
  const examples: { value: Format; label: string }[] = (
    ["dot", "dash"] as const
  ).map((value) => ({
    value,
    label: `app${addressSuffix(domain || "example.com", base || "home", value)}`,
  }))

  async function save(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    const { data, error: err } = await api.PUT("/api/publish", {
      body: { domain, base, format, api_token: token || null },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setError(null)
    setToken("")
    // As the server stored them, so nothing looks unsaved.
    setDomain(data.domain)
    setBase(data.base)
    onSaved(data)
    toast.add({ type: "success", title: t("publish.saved") })
  }

  async function removeOld(url: string) {
    setBusy(true)
    const { data, error: err } = await api.DELETE(
      "/api/publish/athena/{hostname}",
      { params: { path: { hostname: new URL(url).hostname } } }
    )
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setError(null)
    onSaved(data)
  }

  async function createTunnel() {
    setBusy(true)
    const { data, error: err } = await api.POST("/api/publish/tunnel", {
      body: { name },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setError(null)
    setJob(data)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("publish.domainTitle")}</CardTitle>
        <CardDescription>{t("publish.domainDescription")}</CardDescription>
      </CardHeader>
      <CardContent>
        <form onSubmit={save}>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="publish-token">
                {t("publish.token")}
              </FieldLabel>
              <Input
                id="publish-token"
                type="password"
                value={token}
                placeholder={publishing.token_set ? t("publish.tokenSet") : ""}
                autoComplete="off"
                onChange={(e) => setToken(e.target.value)}
              />
              <FieldDescription>{t("publish.tokenHelp")}</FieldDescription>
            </Field>
            <Field>
              <FieldLabel htmlFor="publish-domain">
                {t("publish.domain")}
              </FieldLabel>
              <Select
                items={[...new Set([...zones, domain])]
                  .filter(Boolean)
                  .map((zone) => ({ value: zone, label: zone }))}
                value={domain || null}
                onValueChange={(value) => value && setDomain(value)}
                disabled={!publishing.token_set}
              >
                <SelectTrigger id="publish-domain" className="w-full">
                  <SelectValue placeholder={t("publish.pickDomain")} />
                </SelectTrigger>
                <SelectContent>
                  {zones.map((zone) => (
                    <SelectItem key={zone} value={zone}>
                      {zone}
                    </SelectItem>
                  ))}
                </SelectContent>
              </Select>
              {publishing.token_set ? null : (
                <FieldDescription>{t("publish.tokenFirst")}</FieldDescription>
              )}
              {zonesError ? <FieldError>{zonesError}</FieldError> : null}
            </Field>
            <Field>
              <FieldLabel htmlFor="publish-base">
                {t("publish.base")}
              </FieldLabel>
              <Input
                id="publish-base"
                value={base}
                placeholder="home"
                autoComplete="off"
                onChange={(e) => setBase(e.target.value.toLowerCase())}
              />
              <FieldDescription>
                {suffix
                  ? t("publish.baseHelp", {
                      athena: `athena${suffix}`,
                      app: `app${suffix}`,
                    })
                  : null}
              </FieldDescription>
            </Field>
            {base ? (
              <Field>
                <FieldLabel htmlFor="publish-format">
                  {t("publish.format")}
                </FieldLabel>
                <Select
                  items={examples}
                  value={format}
                  onValueChange={(value) => value && setFormat(value as Format)}
                >
                  <SelectTrigger id="publish-format" className="w-full">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {examples.map((example) => (
                      <SelectItem key={example.value} value={example.value}>
                        {example.label}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
                {format === "dot" ? (
                  <FieldDescription>{t("publish.dotWarning")}</FieldDescription>
                ) : null}
              </Field>
            ) : null}
            {error ? <FieldError>{error}</FieldError> : null}
            <Button
              type="submit"
              disabled={busy || !dirty}
              className="self-start"
            >
              {t("publish.save")}
            </Button>

            <FieldSeparator />

            {publishing.athena_url ? (
              <CopyField
                id="publish-athena"
                label={t("publish.athenaAt")}
                value={publishing.athena_url}
              />
            ) : null}
            {publishing.old_athena_urls.map((url) => (
              <Field key={url} orientation="horizontal">
                <FieldContent>
                  <FieldDescription className="break-all">
                    {url}
                  </FieldDescription>
                </FieldContent>
                <Button
                  type="button"
                  variant="outline"
                  size="sm"
                  disabled={busy}
                  onClick={() => void removeOld(url)}
                >
                  {t("publish.remove")}
                </Button>
              </Field>
            ))}
            <Field>
              <FieldLabel htmlFor="publish-tunnel">
                {t("publish.tunnelName")}
              </FieldLabel>
              <Input
                id="publish-tunnel"
                value={name}
                autoComplete="off"
                onChange={(e) => setName(e.target.value)}
              />
              <FieldDescription>{t("publish.createHelp")}</FieldDescription>
            </Field>
            <Button
              type="button"
              variant={publishing.athena_url ? "outline" : "default"}
              className="self-start"
              disabled={
                busy ||
                dirty ||
                !name ||
                !publishing.domain ||
                !publishing.token_set
              }
              onClick={() => void createTunnel()}
            >
              {t("publish.create")}
            </Button>
          </FieldGroup>
          <JobDialog
            job={job}
            onClose={() => setJob(null)}
            onFinished={onSetUp}
          />
        </form>
      </CardContent>
    </Card>
  )
}
