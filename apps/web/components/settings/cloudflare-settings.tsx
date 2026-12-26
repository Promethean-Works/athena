"use client"

import * as React from "react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { FieldError } from "@workspace/ui/components/field"
import { Skeleton } from "@workspace/ui/components/skeleton"

import { CloudflareAddressesCard } from "@/components/settings/cloudflare-addresses-card"
import { CloudflareDomainCard } from "@/components/settings/cloudflare-domain-card"

export type Publishing = Schemas["PublishingOut"]

/**
 * Settings → Remote access with Cloudflare selected, below the connection: first the
 * domain and its tunnel, then the addresses on it.
 */
export function CloudflareSettings({
  quick,
  onTunnelChanged,
}: {
  /** A temporary trycloudflare.com address: no domain involved. */
  quick: boolean
  onTunnelChanged(): void
}) {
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

  if (!publishing) {
    if (error) return <FieldError>{error}</FieldError>
    return quick ? null : <Skeleton className="h-40 w-full" />
  }
  return (
    <>
      {quick ? null : (
        <CloudflareDomainCard
          publishing={publishing}
          onSaved={setPublishing}
          onSetUp={() => {
            void load()
            onTunnelChanged()
          }}
        />
      )}
      {/* Addresses made earlier stay manageable in quick mode. */}
      {!quick || publishing.apps.length > 0 ? (
        <CloudflareAddressesCard
          quick={quick}
          publishing={publishing}
          onSaved={setPublishing}
          onReload={load}
        />
      ) : null}
    </>
  )
}
