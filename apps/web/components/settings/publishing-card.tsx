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
import { Checkbox } from "@workspace/ui/components/checkbox"
import {
  Field,
  FieldContent,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSeparator,
  FieldSet,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { Switch } from "@workspace/ui/components/switch"
import { toast } from "@workspace/ui/components/toast"

import { JobDialog } from "@/components/job-dialog"
import { CopyField } from "@/components/settings/copy-field"
import { addressSuffix } from "@/lib/publish-address"

type Publishing = Schemas["PublishingOut"]
type Format = Publishing["format"]
type Job = Schemas["JobOut"]

/**
 * Settings → Remote access, with Cloudflare selected: the domain Athena and its apps
 * get their addresses on, and the tunnel that serves them.
 */
export function PublishingCard({
  onTunnelChanged,
}: {
  onTunnelChanged(): void
}) {
  const { t } = useTranslation("settings")
  const [publishing, setPublishing] = React.useState<Publishing | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/publish")
    if (data) setPublishing(data)
    else setError(errorMessage(err))
  }, [])

  React.useEffect(() => {
    void load()
  }, [load])

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("publish.title")}</CardTitle>
        <CardDescription>{t("publish.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        {publishing ? (
          <Form
            publishing={publishing}
            onSaved={setPublishing}
            onSetUp={() => {
              void load()
              onTunnelChanged()
            }}
          />
        ) : error ? (
          <FieldError>{error}</FieldError>
        ) : (
          <Skeleton className="h-40 w-full" />
        )}
      </CardContent>
    </Card>
  )
}

function Form({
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
  const [emails, setEmails] = React.useState(publishing.emails.join(", "))
  const [token, setToken] = React.useState("")
  const [publishAll, setPublishAll] = React.useState(publishing.publish_all)
  const [protectAll, setProtectAll] = React.useState(publishing.protect_all)
  const [excluded, setExcluded] = React.useState(publishing.excluded)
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
  }, [publishing])

  const dirty =
    token !== "" ||
    domain !== publishing.domain ||
    base !== publishing.base ||
    format !== publishing.format ||
    emails !== publishing.emails.join(", ") ||
    publishAll !== publishing.publish_all ||
    protectAll !== publishing.protect_all ||
    excluded.join() !== publishing.excluded.join()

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
      body: {
        domain,
        base,
        format,
        emails: emails.split(",").filter((email) => email.trim()),
        api_token: token || null,
        publish_all: publishAll,
        protect_all: protectAll,
        excluded,
      },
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
    setEmails(data.emails.join(", "))
    setExcluded(data.excluded)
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
    <form onSubmit={save}>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="publish-token">{t("publish.token")}</FieldLabel>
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
          {zonesError ? <FieldError>{zonesError}</FieldError> : null}
        </Field>
        <Field>
          <FieldLabel htmlFor="publish-base">{t("publish.base")}</FieldLabel>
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
        <Field>
          <FieldLabel htmlFor="publish-emails">
            {t("publish.emails")}
          </FieldLabel>
          <Input
            id="publish-emails"
            value={emails}
            placeholder="you@example.com"
            autoComplete="off"
            onChange={(e) => setEmails(e.target.value)}
          />
          <FieldDescription>{t("publish.emailsHelp")}</FieldDescription>
        </Field>
        <Field orientation="horizontal">
          <FieldContent>
            <FieldLabel htmlFor="publish-all">{t("publish.all")}</FieldLabel>
            <FieldDescription>{t("publish.allHelp")}</FieldDescription>
          </FieldContent>
          <Switch
            id="publish-all"
            checked={publishAll}
            onCheckedChange={setPublishAll}
          />
        </Field>
        {publishAll ? (
          <Field orientation="horizontal">
            <FieldContent>
              <FieldLabel htmlFor="publish-all-protect">
                {t("publish.protect")}
              </FieldLabel>
              <FieldDescription>{t("publish.protectHelp")}</FieldDescription>
            </FieldContent>
            <Switch
              id="publish-all-protect"
              checked={protectAll}
              onCheckedChange={setProtectAll}
            />
          </Field>
        ) : null}
        {publishAll && publishing.app_names.length > 0 ? (
          <FieldSet>
            <FieldLegend variant="label">{t("publish.apps")}</FieldLegend>
            <FieldGroup className="gap-3">
              {publishing.app_names.map((app) => (
                <Field key={app} orientation="horizontal">
                  <Checkbox
                    id={`publish-app-${app}`}
                    checked={!excluded.includes(app)}
                    onCheckedChange={(checked) =>
                      setExcluded(
                        checked
                          ? excluded.filter((name) => name !== app)
                          : [...excluded, app].sort()
                      )
                    }
                  />
                  <FieldLabel htmlFor={`publish-app-${app}`}>{app}</FieldLabel>
                </Field>
              ))}
            </FieldGroup>
          </FieldSet>
        ) : null}
        {error || publishing.error ? (
          <FieldError>{error ?? publishing.error}</FieldError>
        ) : null}
        <Button type="submit" disabled={busy} className="self-start">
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
              <FieldDescription className="break-all">{url}</FieldDescription>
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
          variant="outline"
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
      <JobDialog job={job} onClose={() => setJob(null)} onFinished={onSetUp} />
    </form>
  )
}
