"use client"

import * as React from "react"
import { useCallback, useState } from "react"
import { RefreshCcwIcon } from "lucide-react"
import { useTranslation } from "react-i18next"

import { type Schemas } from "@workspace/api-client"
import { api, errorMessage } from "@workspace/api-client"
import { toast } from "@workspace/ui/components/toast"
import {
  Card,
  CardContent,
  CardDescription,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import { Button } from "@workspace/ui/components/button"
import { Skeleton } from "@workspace/ui/components/skeleton"

import { UpdateAction } from "@/components/update-action"
import { formatRelative, parseServerTime } from "@/lib/time"

type UpdateInfo = Schemas["UpdateInfo"]

/** Settings → System → Updates: the installed and latest version, and the way to update. */
export function UpdatesCard() {
  const { t } = useTranslation("settings")
  const [info, setInfo] = useState<UpdateInfo | null>(null)
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    setLoading(true)
    setError(null)
    try {
      const { data } = await api.GET("/api/system/update")
      setInfo(data ?? null)
    } catch (err) {
      setError(errorMessage(err))
    } finally {
      setLoading(false)
    }
  }, [])

  const checkNow = useCallback(async () => {
    const { data, error } = await api.POST("/api/system/update/check")
    if (data !== undefined) {
      setInfo(data)
      toast.add({
        type: "success",
        title: t("updates.checked"),
      })
    } else {
      toast.add({
        type: "error",
        title: t("updates.checkFailed"),
        description: errorMessage(error),
      })
    }
  }, [t])

  React.useEffect(() => {
    void load()
  }, [load])

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("updates.title")}</CardTitle>
        <CardDescription>{t("updates.description")}</CardDescription>
      </CardHeader>
      <CardContent className="flex flex-col gap-3 text-sm">
        {loading ? (
          <Skeleton className="h-12 w-full" />
        ) : error !== null ? (
          <p className="text-muted-foreground">{error}</p>
        ) : (
          <>
            <div className="flex items-center justify-between">
              <dl className="grid grid-cols-[max-content_1fr] gap-x-6 gap-y-1">
                <dt className="text-muted-foreground">
                  {t("updates.installed")}
                </dt>
                <dd>{info?.current}</dd>
                <dt className="text-muted-foreground">{t("updates.latest")}</dt>
                <dd>
                  {info?.latest ??
                    (info?.enabled
                      ? t("updates.unknown")
                      : t("updates.noticeOff"))}
                </dd>
                <dt className="text-muted-foreground">
                  {t("updates.lastChecked")}
                </dt>
                <dd>
                  {info?.checked_at
                    ? formatRelative(parseServerTime(info.checked_at))
                    : t("updates.never")}
                </dd>
              </dl>
              <Button
                variant="outline"
                size="sm"
                onClick={checkNow}
                disabled={loading}
              >
                <RefreshCcwIcon className="mr-1" data-icon="inline-start" />
                {t("updates.checkNow")}
              </Button>
            </div>
            {info?.available ? (
              <UpdateAction info={info} />
            ) : (
              info?.latest && <p>{t("updates.upToDate")}</p>
            )}
          </>
        )}
      </CardContent>
    </Card>
  )
}
