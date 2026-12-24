"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PencilIcon, PlusIcon } from "lucide-react"

import type { Schemas } from "@workspace/api-client"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardAction,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemMedia,
  ItemTitle,
} from "@workspace/ui/components/item"

import { CustomAppDialog } from "@/components/apps/custom-app-dialog"
import { AppPathDialog } from "@/components/settings/caddy/app-path-dialog"
import type { Caddy } from "@/components/settings/caddy/caddy-settings"
import { AppIcon } from "@/components/store/app-icon"

export type CaddyApp = Schemas["CaddyAppOut"]

function StateBadge({ app }: { app: CaddyApp }) {
  const { t } = useTranslation("settings")
  if (app.state === "ok")
    return <Badge variant="secondary">{t("caddy.state.ok")}</Badge>
  if (app.state === "off")
    return <Badge variant="outline">{t("caddy.state.off")}</Badge>
  return (
    <Badge variant="destructive">
      {app.state === "no_port"
        ? t("caddy.state.noPort")
        : t("caddy.state.unreachable")}
    </Badge>
  )
}

export function AppsCard({
  caddy,
  onChange,
  reload,
}: {
  caddy: Caddy
  onChange: (caddy: Caddy) => void
  reload: () => Promise<void>
}) {
  const { t } = useTranslation("settings")
  const [editing, setEditing] = React.useState<CaddyApp | null>(null)
  const [adding, setAdding] = React.useState(false)
  const linkable = caddy.running && !caddy.caddyfile_custom

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("caddy.apps.title")}</CardTitle>
        <CardDescription>{t("caddy.apps.description")}</CardDescription>
        <CardAction>
          <Button variant="outline" size="sm" onClick={() => setAdding(true)}>
            <PlusIcon data-icon="inline-start" />
            {t("caddy.apps.add")}
          </Button>
        </CardAction>
      </CardHeader>
      <CardContent>
        {caddy.apps.length === 0 ? (
          <p className="text-sm text-muted-foreground">
            {t("caddy.apps.empty")}
          </p>
        ) : (
          <ItemGroup className="gap-2">
            {caddy.apps.map((app) => (
              <Item key={app.name} variant="outline" size="sm">
                <ItemMedia>
                  <AppIcon
                    title={app.title ?? app.name}
                    icon={app.icon}
                    className="size-8"
                  />
                </ItemMedia>
                <ItemContent className="min-w-0">
                  <ItemTitle className="flex-wrap">
                    {app.title ?? app.name}
                    <StateBadge app={app} />
                  </ItemTitle>
                  <ItemDescription className="font-mono break-all">
                    {app.path ? (
                      linkable ? (
                        <a
                          href={`${caddy.via_caddy ? "" : `http://${window.location.hostname}:${caddy.port}`}${app.path}/`}
                          target="_blank"
                          rel="noreferrer"
                        >
                          {app.path}/
                        </a>
                      ) : (
                        `${app.path}/`
                      )
                    ) : (
                      t("caddy.apps.notServed")
                    )}
                    {app.target ? ` → ${app.target}` : null}
                  </ItemDescription>
                </ItemContent>
                <ItemActions>
                  <Button
                    variant="ghost"
                    size="icon-sm"
                    aria-label={t("caddy.apps.edit", { name: app.name })}
                    onClick={() => setEditing(app)}
                  >
                    <PencilIcon />
                  </Button>
                </ItemActions>
              </Item>
            ))}
          </ItemGroup>
        )}
      </CardContent>
      <AppPathDialog
        app={editing}
        onClose={() => setEditing(null)}
        onSaved={(next) => {
          onChange(next)
          setEditing(null)
        }}
        onRemoved={() => {
          setEditing(null)
          void reload()
        }}
      />
      <CustomAppDialog
        open={adding}
        onOpenChange={setAdding}
        onCreated={() => void reload()}
      />
    </Card>
  )
}
