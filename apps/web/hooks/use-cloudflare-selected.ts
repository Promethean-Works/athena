import * as React from "react"

import { api } from "@workspace/api-client"

import { useCapability } from "@/components/capabilities-provider"

/**
 * Which apps offer "Public address": all of them with Cloudflare selected, and
 * otherwise those that still have one, so it can be removed.
 */
export function useCanPublish(isAdmin: boolean) {
  const cloudflare = useCapability("tunnel.cloudflare")
  const installed = !!cloudflare && cloudflare.status !== "missing"
  const [selected, setSelected] = React.useState(false)
  const [published, setPublished] = React.useState<string[]>([])
  React.useEffect(() => {
    if (!isAdmin) return
    void api.GET("/api/publish").then(({ data }) => {
      if (data) setPublished(data.apps.map((a) => a.app))
    })
    void api.GET("/api/settings/system").then(({ data }) => {
      if (!data) return
      setSelected(
        data.tunnel_enabled &&
          (data.tunnel_provider ?? "cloudflare") === "cloudflare"
      )
    })
  }, [isAdmin])
  return (app: string) =>
    isAdmin && ((installed && selected) || published.includes(app))
}
