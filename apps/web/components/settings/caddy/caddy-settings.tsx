"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import { Skeleton } from "@workspace/ui/components/skeleton"

import { AddressCard } from "@/components/settings/caddy/address-card"
import { AdvancedCard } from "@/components/settings/caddy/advanced-card"
import { AppsCard } from "@/components/settings/caddy/apps-card"

export type Caddy = Schemas["CaddyOut"]

/** Settings → Caddy: Athena and every app on one address. */
export function CaddySettings() {
  const { t } = useTranslation("settings")
  const [caddy, setCaddy] = React.useState<Caddy | null>(null)
  const [error, setError] = React.useState<string | null>(null)

  const load = React.useCallback(async () => {
    try {
      const { data, error: err } = await api.GET("/api/caddy")
      if (data) {
        setCaddy(data)
        setError(null)
      } else setError(errorMessage(err))
    } catch (err) {
      // Turning Caddy off from a page it serves cuts the connection.
      setError(err instanceof Error ? err.message : String(err))
    }
  }, [])

  React.useEffect(() => {
    void load()
    const timer = window.setInterval(load, 5000)
    return () => window.clearInterval(timer)
  }, [load])

  if (!caddy) {
    return error ? (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>{t("caddy.loadFailed")}</EmptyTitle>
          <EmptyDescription>{error}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    ) : (
      <Skeleton className="h-64 w-full" />
    )
  }

  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <AddressCard caddy={caddy} onChange={setCaddy} reload={load} />
      <AppsCard caddy={caddy} onChange={setCaddy} reload={load} />
      <AdvancedCard caddy={caddy} reload={load} />
    </div>
  )
}
