"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Badge } from "@workspace/ui/components/badge"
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
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from "@workspace/ui/components/item"
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@workspace/ui/components/select"
import { Switch } from "@workspace/ui/components/switch"

import { useAuth } from "@/components/auth-provider"
import { useCapability } from "@/components/capabilities-provider"

type Mapping = Schemas["PortMappingOut"]

/** The ports Tailscale Funnel can listen on besides 443, which is Athena's. */
const PUBLIC_PORTS = [8443, 10000]

/** Settings → Remote access: ports of the Tailscale address, forwarded to this computer. */
export function TunnelPortsCard() {
  const tailscale = useCapability("tunnel.tailscale")
  const { user } = useAuth()
  if (!user.is_admin || !tailscale || tailscale.status === "missing") return null
  return <PortMappings />
}

function PortMappings() {
  const { t } = useTranslation("settings")
  const [mappings, setMappings] = React.useState<Mapping[]>([])
  const [localPort, setLocalPort] = React.useState("")
  const [port, setPort] = React.useState("")
  const [isPublic, setPublic] = React.useState(false)
  const [publicPort, setPublicPort] = React.useState(PUBLIC_PORTS[0]!)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  React.useEffect(() => {
    void api.GET("/api/tunnel/ports").then(({ data, error: err }) => {
      if (data) setMappings(data)
      else setError(errorMessage(err))
    })
  }, [])

  async function add(e: React.FormEvent) {
    e.preventDefault()
    setBusy(true)
    const { data, error: err } = await api.POST("/api/tunnel/ports", {
      body: {
        local_port: Number(localPort),
        port: isPublic ? publicPort : Number(port || localPort),
        public: isPublic,
      },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setMappings(data)
    setError(null)
    setLocalPort("")
    setPort("")
  }

  async function remove(target: number) {
    setBusy(true)
    const { data, error: err } = await api.DELETE("/api/tunnel/ports/{port}", {
      params: { path: { port: target } },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    setMappings(data)
    setError(null)
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("tunnel.ports.title")}</CardTitle>
        <CardDescription>{t("tunnel.ports.description")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-4">
        {mappings.length ? (
          <ItemGroup className="gap-2">
            {mappings.map((mapping) => (
              <Item key={mapping.port} variant="outline" size="sm">
                <ItemContent className="min-w-0">
                  <ItemTitle className="flex-wrap font-mono break-all">
                    {mapping.url ? (
                      <a href={mapping.url} target="_blank" rel="noreferrer">
                        {mapping.url}
                      </a>
                    ) : (
                      `:${mapping.port}`
                    )}
                    <Badge variant={mapping.public ? "destructive" : "secondary"}>
                      {mapping.public
                        ? t("tunnel.ports.public")
                        : t("tunnel.ports.private")}
                    </Badge>
                  </ItemTitle>
                  <ItemDescription className="font-mono break-all">
                    → {mapping.target}
                  </ItemDescription>
                </ItemContent>
                <ItemActions>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    disabled={busy}
                    aria-label={t("tunnel.ports.remove", { port: mapping.port })}
                    onClick={() => void remove(mapping.port)}
                  >
                    <Trash2Icon />
                  </Button>
                </ItemActions>
              </Item>
            ))}
          </ItemGroup>
        ) : null}
        <form onSubmit={add}>
          <FieldGroup>
            <Field>
              <FieldLabel htmlFor="map-local">
                {t("tunnel.ports.localPort")}
              </FieldLabel>
              <Input
                id="map-local"
                type="number"
                min={1}
                max={65535}
                required
                value={localPort}
                onChange={(e) => setLocalPort(e.target.value)}
                className="w-32"
              />
            </Field>
            <Field orientation="horizontal">
              <FieldContent>
                <FieldLabel htmlFor="map-public">
                  {t("tunnel.ports.makePublic")}
                </FieldLabel>
                <FieldDescription>
                  {t("tunnel.ports.makePublicHelp")}
                </FieldDescription>
              </FieldContent>
              <Switch
                id="map-public"
                checked={isPublic}
                onCheckedChange={setPublic}
              />
            </Field>
            <Field>
              <FieldLabel htmlFor="map-port">
                {t("tunnel.ports.port")}
              </FieldLabel>
              {isPublic ? (
                <Select
                  items={PUBLIC_PORTS.map((p) => ({
                    value: p,
                    label: String(p),
                  }))}
                  value={publicPort}
                  onValueChange={(v) => setPublicPort(v as number)}
                >
                  <SelectTrigger id="map-port" className="w-32">
                    <SelectValue />
                  </SelectTrigger>
                  <SelectContent>
                    {PUBLIC_PORTS.map((p) => (
                      <SelectItem key={p} value={p}>
                        {p}
                      </SelectItem>
                    ))}
                  </SelectContent>
                </Select>
              ) : (
                <Input
                  id="map-port"
                  type="number"
                  min={1}
                  max={65535}
                  value={port}
                  placeholder={localPort}
                  onChange={(e) => setPort(e.target.value)}
                  className="w-32"
                />
              )}
            </Field>
            {error ? <FieldError>{error}</FieldError> : null}
            <Button type="submit" disabled={busy} className="self-start">
              {t("tunnel.ports.add")}
            </Button>
          </FieldGroup>
        </form>
      </CardContent>
    </Card>
  )
}
