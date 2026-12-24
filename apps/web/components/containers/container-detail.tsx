"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import Link from "next/link"
import { useRouter, useSearchParams } from "next/navigation"
import {
  ArrowLeftIcon,
  DownloadIcon,
  PauseIcon,
  PlayIcon,
  RotateCwIcon,
  SquareIcon,
  Trash2Icon,
  ZapIcon,
} from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Card,
  CardContent,
  CardHeader,
  CardTitle,
} from "@workspace/ui/components/card"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import { Input } from "@workspace/ui/components/input"
import { Skeleton } from "@workspace/ui/components/skeleton"
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/components/tabs"
import { toast } from "@workspace/ui/components/toast"

import { ContainerNetwork } from "@/components/containers/container-network"
import { ContainerStorage } from "@/components/containers/container-storage"
import { ContainerSettings } from "@/components/containers/container-settings"
import { ContainerStats } from "@/components/containers/container-stats"
import { StateBadge } from "@/components/containers/state-badge"
import { JobDialog } from "@/components/job-dialog"
import { LogView } from "@/components/log-view"
import {
  TerminalSession,
  type SessionState,
} from "@/components/terminal/terminal-session"
import { SessionBadge } from "@/components/terminal/terminal-view"
import { useTerminalAccess } from "@/components/terminal/use-terminal-access"
import { useApi } from "@/hooks/use-api"
import { useEventStream } from "@/hooks/use-event-stream"
import i18n, { currentLocale } from "@/lib/i18n"

type Details = Schemas["ContainerDetailsOut"]
type Action = "start" | "stop" | "restart" | "pause" | "unpause" | "kill"

const REFRESH_MS = 5_000

export function ContainerDetail({ id }: { id: string }) {
  const { t } = useTranslation("containers")
  const router = useRouter()
  const tab = useSearchParams().get("tab") ?? "overview"
  const [details, setDetails] = React.useState<Details | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)
  const [confirming, setConfirming] = React.useState<"kill" | "remove" | null>(
    null
  )

  // While a settings job replaces the container, a reload would drop the page.
  const replacing = React.useRef(false)
  const [saving, setSaving] = React.useState<{
    name: string
    tab: string
  } | null>(null)
  const [job, setJob] = React.useState<Schemas["JobOut"] | null>(null)
  const succeeded = React.useRef(false)
  // Bumped after a change, so the settings form is read again.
  const [version, setVersion] = React.useState(0)

  const load = React.useCallback(async () => {
    if (replacing.current) return
    if (!id) return setError(i18n.t("containers:detail.noId"))
    const {
      data,
      error: err,
      response,
    } = await api.GET("/api/containers/{ref}/details", {
      params: { path: { ref: id } },
    })
    if (replacing.current) return
    if (data) {
      setDetails(data)
      setError(null)
    } else {
      // Removed elsewhere: stop showing it. Other errors keep the last state.
      if (response.status === 404) setDetails(null)
      setError(errorMessage(err, i18n.t("containers:detail.loadFailed")))
    }
  }, [id])

  React.useEffect(() => {
    void load()
    const timer = window.setInterval(load, REFRESH_MS)
    return () => window.clearInterval(timer)
  }, [load])

  async function act(action: Action) {
    setBusy(true)
    const { error: err } = await api.POST(`/api/containers/{ref}/${action}`, {
      params: { path: { ref: id } },
    })
    setBusy(false)
    if (err) {
      toast.add({
        type: "error",
        title: t(`table.actionFailed.${action}`, {
          name: details?.name ?? id,
        }),
        description: errorMessage(err),
      })
    }
    await load()
  }

  async function save(
    change: Schemas["ContainerSettingsIn"],
    name: string,
    tab: string
  ) {
    replacing.current = true
    succeeded.current = false
    setSaving({ name, tab })
    const { data, error: err } = await api.PATCH(
      "/api/containers/{ref}/settings",
      { params: { path: { ref: id } }, body: change }
    )
    if (data) return setJob(data)
    replacing.current = false
    setSaving(null)
    toast.add({
      type: "error",
      title: t("settings.saveFailed"),
      description: errorMessage(err),
    })
  }

  function finishSave() {
    const name = saving?.name ?? id
    setJob(null)
    setSaving(null)
    // By name: recreating gives the container a new id, so don't reload the old one.
    if (succeeded.current && name !== id) {
      router.replace(
        `/containers/view/?id=${encodeURIComponent(name)}&tab=${saving?.tab}`
      )
      return
    }
    replacing.current = false
    if (succeeded.current) setVersion((v) => v + 1)
    void load()
  }

  async function remove(current: Details) {
    setBusy(true)
    const { error: err } = await api.DELETE("/api/containers/{ref}", {
      params: {
        path: { ref: id },
        query: { force: current.state !== "exited" },
      },
    })
    setBusy(false)
    if (err) {
      toast.add({
        type: "error",
        title: t("table.removeFailed", { name: current.name }),
        description: errorMessage(err),
      })
      return
    }
    toast.add({
      type: "success",
      title: t("table.removed", { name: current.name }),
    })
    router.push("/containers/")
  }

  const back = (
    <Button
      variant="ghost"
      size="sm"
      className="self-start"
      nativeButton={false}
      render={<Link href="/containers/" />}
    >
      <ArrowLeftIcon />
      {t("detail.back")}
    </Button>
  )

  if (error && !details) {
    return (
      <div className="flex flex-col gap-4">
        {back}
        <Empty className="border">
          <EmptyHeader>
            <EmptyTitle>{t("detail.loadFailed")}</EmptyTitle>
            <EmptyDescription>{error}</EmptyDescription>
          </EmptyHeader>
        </Empty>
      </div>
    )
  }
  if (!details) return <Skeleton className="h-64 w-full" />

  const { state } = details
  const running = state === "running"
  const paused = state === "paused"
  const active = running || paused || state === "restarting"

  return (
    <div className="flex flex-col gap-4">
      {back}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 items-center gap-2">
          <h2 className="truncate font-heading text-xl font-medium">
            {details.name}
          </h2>
          <StateBadge c={details} />
          {details.health && (
            <Badge
              variant={
                details.health === "unhealthy" ? "destructive" : "outline"
              }
            >
              {t(`health.${details.health as "healthy"}`)}
            </Badge>
          )}
        </div>
        <div className="flex flex-wrap gap-2">
          {!active && (
            <Button size="sm" disabled={busy} onClick={() => act("start")}>
              <PlayIcon />
              {t("table.start")}
            </Button>
          )}
          {paused && (
            <Button size="sm" disabled={busy} onClick={() => act("unpause")}>
              <PlayIcon />
              {t("table.unpause")}
            </Button>
          )}
          {running && (
            <>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => act("restart")}
              >
                <RotateCwIcon />
                {t("table.restart")}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => act("pause")}
              >
                <PauseIcon />
                {t("table.pause")}
              </Button>
            </>
          )}
          {active && (
            <>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => act("stop")}
              >
                <SquareIcon />
                {t("table.stop")}
              </Button>
              <Button
                size="sm"
                variant="outline"
                disabled={busy}
                onClick={() => setConfirming("kill")}
              >
                <ZapIcon />
                {t("table.kill")}
              </Button>
            </>
          )}
          <Button
            size="sm"
            variant="destructive"
            disabled={busy}
            onClick={() => setConfirming("remove")}
          >
            <Trash2Icon />
            {t("table.remove")}
          </Button>
        </div>
      </div>

      <Tabs defaultValue={tab}>
        <TabsList className="max-w-full justify-start overflow-x-auto">
          <TabsTrigger value="overview">{t("detail.overview")}</TabsTrigger>
          <TabsTrigger value="logs">{t("table.logs")}</TabsTrigger>
          <TabsTrigger value="terminal">{t("detail.terminal")}</TabsTrigger>
          <TabsTrigger value="settings">{t("detail.settings")}</TabsTrigger>
          <TabsTrigger value="network">{t("detail.network")}</TabsTrigger>
          <TabsTrigger value="storage">{t("detail.storage")}</TabsTrigger>
        </TabsList>
        <TabsContent value="overview" className="flex flex-col gap-3">
          {running && saving === null && <ContainerStats id={id} />}
          <Facts details={details} />
        </TabsContent>
        <TabsContent value="logs">
          {/* The stream ends when the container stops: a new start reconnects. */}
          <Logs key={details.started_at} id={id} name={details.name} />
        </TabsContent>
        <TabsContent value="terminal">
          <Shell id={id} running={running} />
        </TabsContent>
        <TabsContent value="settings">
          <ContainerSettings
            key={version}
            id={id}
            project={details.project}
            saving={saving !== null}
            onSave={(change, name) => void save(change, name, "settings")}
          />
        </TabsContent>
        <TabsContent value="network">
          <ContainerNetwork
            key={version}
            id={id}
            project={details.project}
            saving={saving !== null}
            onSave={(change) => void save(change, details.name, "network")}
            onAttached={() => {
              // The primary network, and so whether ports apply, may have changed.
              setVersion((v) => v + 1)
              void load()
            }}
          />
        </TabsContent>
        <TabsContent value="storage">
          <ContainerStorage
            key={version}
            id={id}
            project={details.project}
            saving={saving !== null}
            onSave={(change) => void save(change, details.name, "storage")}
          />
        </TabsContent>
      </Tabs>

      <JobDialog
        key={job?.id}
        job={job}
        keepOpen
        onFinished={(ok) => {
          succeeded.current = ok
        }}
        onClose={finishSave}
      />

      <AlertDialog
        open={confirming !== null}
        onOpenChange={(open) => !open && setConfirming(null)}
      >
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>
              {confirming === "kill"
                ? t("detail.killTitle", { name: details.name })
                : t("table.removeTitle", { name: details.name })}
            </AlertDialogTitle>
            <AlertDialogDescription>
              {confirming === "kill"
                ? t("detail.killDescription")
                : active
                  ? t("table.removeRunningDescription")
                  : t("table.removeDescription")}
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>{t("table.cancel")}</AlertDialogCancel>
            <AlertDialogAction
              variant="destructive"
              onClick={() => {
                const what = confirming
                setConfirming(null)
                if (what === "kill") void act("kill")
                else void remove(details)
              }}
            >
              {confirming === "kill" ? t("table.kill") : t("table.remove")}
            </AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}

function Facts({ details }: { details: Details }) {
  const { t } = useTranslation("containers")
  // Link to the app only when the compose project is one of Athena's.
  const apps = useApi(() => api.GET("/api/apps"))
  const app =
    apps.status === "ok" && apps.data.some((a) => a.name === details.project)
  const when = (value: string | null) =>
    value ? new Date(value).toLocaleString(currentLocale()) : "—"

  const facts: [string, React.ReactNode][] = [
    [t("table.image"), details.image],
    [t("detail.id"), details.id],
    [t("detail.command"), details.command.join(" ") || "—"],
    [t("detail.created"), when(details.created)],
    [t("detail.started"), when(details.started_at)],
    [t("table.ports"), details.ports.join(", ") || "—"],
    [
      t("detail.networks"),
      details.networks
        .map((n) => (n.ip_address ? `${n.name} (${n.ip_address})` : n.name))
        .join(", ") || "—",
    ],
    [t("detail.restartPolicy"), details.restart_policy],
    [t("detail.restarts"), details.restart_count],
  ]
  if (details.project) {
    facts.push([
      t("detail.project"),
      app ? (
        <Link
          className="underline underline-offset-4"
          href={`/apps/view/?name=${encodeURIComponent(details.project)}`}
        >
          {details.project}
        </Link>
      ) : (
        details.project
      ),
    ])
  }

  return (
    <Card>
      <CardHeader>
        <CardTitle>{t("detail.details")}</CardTitle>
      </CardHeader>
      <CardContent>
        <dl className="grid gap-x-6 gap-y-2 sm:grid-cols-[max-content_1fr]">
          {facts.map(([label, value]) => (
            <React.Fragment key={label}>
              <dt className="text-muted-foreground">{label}</dt>
              <dd className="min-w-0 break-all max-sm:mb-2">{value}</dd>
            </React.Fragment>
          ))}
        </dl>
      </CardContent>
    </Card>
  )
}

function Logs({ id, name }: { id: string; name: string }) {
  const { t } = useTranslation("containers")
  const [search, setSearch] = React.useState("")
  const stream = useEventStream(
    `/api/containers/${encodeURIComponent(id)}/logs/stream?tail=1000`
  )
  const needle = search.toLowerCase()
  const lines = needle
    ? stream.lines.filter((line) => line.toLowerCase().includes(needle))
    : stream.lines

  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-2">
        <Input
          type="search"
          className="w-full sm:w-72"
          aria-label={t("detail.searchLogs")}
          placeholder={t("detail.searchLogs")}
          value={search}
          onChange={(e) => setSearch(e.target.value)}
        />
        <Button
          variant="outline"
          size="sm"
          className="ml-auto"
          nativeButton={false}
          render={
            <a
              href={`/api/containers/${encodeURIComponent(name)}/logs/download`}
              download={`${name}.log`}
            />
          }
        >
          <DownloadIcon />
          {t("logs.download")}
        </Button>
      </div>
      <LogView
        lines={lines}
        className="h-[60vh]"
        placeholder={needle ? t("detail.noMatches") : t("logs.empty")}
      />
    </div>
  )
}

function Shell({ id, running }: { id: string; running: boolean }) {
  const { t } = useTranslation("containers")
  const access = useTerminalAccess()
  const [session, setSession] = React.useState<SessionState>({
    phase: "connecting",
  })

  if (access.state === "loading") return <Skeleton className="h-64 w-full" />
  const reason =
    access.state === "unavailable"
      ? access.reason
      : running
        ? null
        : t("detail.terminalStopped")
  if (reason) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>{t("detail.terminal")}</EmptyTitle>
          <EmptyDescription>{reason}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    )
  }
  return (
    <div className="flex h-[60vh] flex-col gap-2">
      <div className="flex items-center gap-2">
        <SessionBadge state={session} />
        {session.phase === "closed" && (
          <span className="text-sm text-muted-foreground">
            {session.reason}
          </span>
        )}
      </div>
      <TerminalSession
        target={`container:${id}`}
        onStateChange={setSession}
        className="flex-1"
      />
    </div>
  )
}
