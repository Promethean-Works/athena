"use client"

import { useTranslation } from "react-i18next"

import type { Schemas } from "@workspace/api-client"
import { Badge } from "@workspace/ui/components/badge"

export function StateBadge({
  c,
}: {
  c: Pick<Schemas["ContainerOut"], "state" | "exit_code">
}) {
  const { t } = useTranslation("containers")
  if (c.state === "running")
    return <Badge variant="secondary">{t("state.running")}</Badge>
  if (c.state === "dead")
    return <Badge variant="destructive">{t("state.dead")}</Badge>
  if (c.state === "exited") {
    return (
      <Badge variant="outline">
        {c.exit_code
          ? t("state.exitedWithCode", { code: c.exit_code })
          : t("state.exited")}
      </Badge>
    )
  }
  const other = ["paused", "created", "restarting"] as const
  const known = other.find((s) => s === c.state)
  return (
    <Badge variant="outline" className="capitalize">
      {known ? t(`state.${known}`) : c.state}
    </Badge>
  )
}
