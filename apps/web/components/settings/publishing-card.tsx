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
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

import { useAuth } from "@/components/auth-provider"
import { useCapability } from "@/components/capabilities-provider"

type Publishing = Schemas["PublishingOut"]

/** Settings → Remote access: what Athena needs to give apps Cloudflare subdomains. */
export function PublishingCard() {
  const cloudflare = useCapability("tunnel.cloudflare")
  const { user } = useAuth()
  if (!user.is_admin || !cloudflare || cloudflare.status === "missing")
    return null
  return <Loader />
}

function Loader() {
  const { t } = useTranslation("settings")
  const [publishing, setPublishing] = React.useState<Publishing | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  React.useEffect(() => {
    void api.GET("/api/publish").then(({ data, error: err }) => {
      if (data) setPublishing(data)
      else setError(errorMessage(err))
    })
  }, [])

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("publish.title")}</CardTitle>
        <CardDescription>{t("publish.description")}</CardDescription>
      </CardHeader>
      <CardContent>
        {publishing ? (
          <Form publishing={publishing} onSaved={setPublishing} />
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
}: {
  publishing: Publishing
  onSaved: (next: Publishing) => void
}) {
  const { t } = useTranslation("settings")
  const [domain, setDomain] = React.useState(publishing.domain)
  const [emails, setEmails] = React.useState(publishing.emails.join(", "))
  const [token, setToken] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  async function save(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    const { data, error: err } = await api.PUT("/api/publish", {
      body: {
        domain,
        emails: emails.split(",").filter((email) => email.trim()),
        api_token: token || null,
      },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setError(null)
    setToken("")
    onSaved(data)
    toast.add({ type: "success", title: t("publish.saved") })
  }

  return (
    <form onSubmit={save}>
      <FieldGroup>
        {publishing.missing.includes("tunnel") ? (
          <p className="text-sm text-muted-foreground">
            {t("publish.needsTunnel")}
          </p>
        ) : null}
        <Field>
          <FieldLabel htmlFor="publish-domain">
            {t("publish.domain")}
          </FieldLabel>
          <Input
            id="publish-domain"
            value={domain}
            placeholder="example.com"
            autoComplete="off"
            onChange={(e) => setDomain(e.target.value)}
          />
        </Field>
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
        {error || publishing.error ? (
          <FieldError>{error ?? publishing.error}</FieldError>
        ) : null}
        <Button type="submit" disabled={busy} className="self-start">
          {t("publish.save")}
        </Button>
      </FieldGroup>
    </form>
  )
}
