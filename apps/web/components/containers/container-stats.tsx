"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, type Schemas } from "@workspace/api-client"
import {
  Card,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"

import { formatBytes } from "@/lib/format"
import { currentLocale } from "@/lib/i18n"

type Sample = {
  stats: Schemas["ContainerStatsOut"]
  /** Bytes per second since the previous sample; null on the first one. */
  down: number | null
  up: number | null
}

const WAIT_MS = 3_000

/** Polls one at a time: the engine takes a while to answer. */
function useContainerStats(id: string) {
  const [sample, setSample] = React.useState<Sample | null>(null)

  React.useEffect(() => {
    let stopped = false
    let timer = 0
    let last: { at: number; down: number; up: number } | null = null

    async function load() {
      const { data } = await api.GET("/api/containers/{ref}/stats", {
        params: { path: { ref: id } },
      })
      if (stopped) return
      const stats = data?.[0]
      if (stats) {
        const now = {
          at: Date.now(),
          down: stats.net_download,
          up: stats.net_upload,
        }
        const seconds = last ? (now.at - last.at) / 1000 : 0
        const rate = (value: number, before: number) =>
          seconds > 0 ? Math.max(0, value - before) / seconds : null
        setSample({
          stats,
          down: last ? rate(now.down, last.down) : null,
          up: last ? rate(now.up, last.up) : null,
        })
        last = now
      }
      timer = window.setTimeout(load, WAIT_MS)
    }
    void load()
    return () => {
      stopped = true
      window.clearTimeout(timer)
    }
  }, [id])

  return sample
}

export function ContainerStats({ id }: { id: string }) {
  const { t } = useTranslation("containers")
  const sample = useContainerStats(id)
  const perSecond = (value: number | null) =>
    value === null ? "—" : `${formatBytes(value)}/s`
  const percent = (value: number) =>
    `${value.toLocaleString(currentLocale(), { maximumFractionDigits: 1 })}%`

  const figures = [
    {
      label: t("detail.cpu"),
      value: sample ? percent(sample.stats.cpu_percentage) : "—",
    },
    {
      label: t("detail.memory"),
      value: sample ? formatBytes(sample.stats.memory_used) : "—",
    },
    { label: t("detail.download"), value: perSecond(sample?.down ?? null) },
    { label: t("detail.upload"), value: perSecond(sample?.up ?? null) },
  ]

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {figures.map((figure) => (
        <Card key={figure.label} size="sm">
          <CardHeader>
            <CardDescription>{figure.label}</CardDescription>
            <CardTitle className="text-lg tabular-nums">
              {figure.value}
            </CardTitle>
          </CardHeader>
        </Card>
      ))}
    </div>
  )
}
