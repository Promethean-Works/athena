"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import Link from "next/link"
import { useRouter } from "next/navigation"
import {
  PlayIcon,
  RefreshCcwIcon,
  RotateCwIcon,
  SaveIcon,
  ScrollTextIcon,
  SquareTerminalIcon,
  SquareIcon,
  Trash2Icon,
  GlobeIcon,
} from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { CodeEditor } from "@workspace/ui/components/athena/code-editor"
import { ComposeForm } from "@/components/apps/compose-form"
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
import { VersionsCard } from "@/components/backup/versions-card"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import { FieldDescription } from "@workspace/ui/components/field"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from "@workspace/ui/components/item"
import { Skeleton } from "@workspace/ui/components/skeleton"
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/components/tabs"
import { toast } from "@workspace/ui/components/toast"

import {
  AppStatusBadge,
  DeleteAppDialog,
  OpenLinks,
  UpdateBadge,
} from "@/components/apps/app-bits"
import { PublicAddressDialog } from "@/components/apps/public-address-dialog"
import { useAuth } from "@/components/auth-provider"
import { useAppJobs } from "@/components/apps/use-app-jobs"
import {
  DockerAccessAlert,
  ProfileOptions,
} from "@/components/store/profile-options"
import { LogsSheet } from "@/components/containers/logs-sheet"
import { ShellSheet } from "@/components/terminal/shell-sheet"
import { useTerminalAccess } from "@/components/terminal/use-terminal-access"
import i18n from "@/lib/i18n"
import { useCanPublish } from "@/hooks/use-cloudflare-selected"

type AppDetailOut = Schemas["AppDetail"]
type Container = Schemas["ContainerOut"]

export function AppDetail({ name }: { name: string }) {
  const { t } = useTranslation("apps")
  const router = useRouter()
  const { user } = useAuth()
  const [publishing, setPublishing] = React.useState(false)
  const canPublish = useCanPublish(user.is_admin)
  const [app, setApp] = React.useState<AppDetailOut | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [draft, setDraft] = React.useState<string | null>(null)
  const [envDraft, setEnvDraft] = React.useState<string | null>(null)
  const [profilesDraft, setProfilesDraft] = React.useState<string[] | null>(
    null
  )
  const [logsFor, setLogsFor] = React.useState<Container | null>(null)
  const [shellFor, setShellFor] = React.useState<Container | null>(null)
  const canShell = useTerminalAccess().state === "ready"
  const [removing, setRemoving] = React.useState(false)
  const removed = React.useRef(false)

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/apps/{name}", {
      params: { path: { name } },
    })
    if (data) {
      setApp(data)
      setError(null)
    } else setError(errorMessage(err, i18n.t("apps:detail.loadFailed")))
  }, [name])

  React.useEffect(() => {
    void load()
    const timer = window.setInterval(load, 10_000)
    return () => window.clearInterval(timer)
  }, [load])

  const jobs = useAppJobs((ok) => {
    if (removed.current && ok) router.push("/apps/")
    else {
      setDraft(null)
      setEnvDraft(null)
      void load()
    }
  })

  if (error && !app) {
    return (
      <Empty className="border">
        <EmptyHeader>
          <EmptyTitle>{t("detail.loadFailedNamed", { name })}</EmptyTitle>
          <EmptyDescription>{error}</EmptyDescription>
        </EmptyHeader>
      </Empty>
    )
  }
  if (!app) return <Skeleton className="h-64 w-full" />

  const stateLabel = (state: string) => {
    const known = (
      ["running", "exited", "dead", "paused", "created", "restarting"] as const
    ).find((s) => s === state)
    return known ? t(`containerState.${known}`) : state
  }

  const dirty = draft !== null && draft !== app.compose
  const envDirty = envDraft !== null && envDraft !== app.env

  const enabledProfiles = app.profiles.filter((p) => p.enabled).map((p) => p.id)
  const profilesDirty =
    profilesDraft !== null &&
    [...profilesDraft].sort().join() !== [...enabledProfiles].sort().join()
  const hasDockerAccess =
    app.docker_access || app.profiles.some((p) => p.enabled && p.docker_access)

  async function saveProfiles() {
    if (profilesDraft === null) return
    jobs.show(
      await api.PUT("/api/apps/{name}/profiles", {
        params: { path: { name } },
        body: { profiles: profilesDraft },
      }),
      `update ${name}`
    )
    setProfilesDraft(null)
  }

  async function saveEnv() {
    if (envDraft === null) return
    jobs.show(
      await api.PUT("/api/apps/{name}/env", {
        params: { path: { name } },
        body: { env: envDraft },
      }),
      t("jobs.failed.saveSettings", { name })
    )
  }

  async function save() {
    if (draft === null) return
    jobs.show(
      await api.PUT("/api/apps/{name}", {
        params: { path: { name } },
        body: { compose: draft },
      }),
      t("jobs.failed.save", { name })
    )
  }

  if (app.status === "external") {
    return (
      <div className="flex flex-col gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <h2 className="text-xl font-semibold">{app.name}</h2>
          <AppStatusBadge app={app} />
          <div className="flex flex-wrap gap-2 md:ml-auto">
            <OpenLinks app={app} />
            {canPublish(name) ? (
              <Button
                variant="outline"
                size="sm"
                onClick={() => setPublishing(true)}
              >
                <GlobeIcon data-icon="inline-start" />
                {t("publish.menu", { ns: "settings" })}
              </Button>
            ) : null}
            <Button
              variant="destructive"
              size="sm"
              onClick={() => setRemoving(true)}
            >
              <Trash2Icon data-icon="inline-start" />
              {t("actions.remove")}
            </Button>
          </div>
        </div>
        <p className="text-sm text-muted-foreground">
          {t("detail.external", { target: app.target })}{" "}
          <Link href="/settings/caddy/" className="underline">
            {t("detail.externalEdit")}
          </Link>
        </p>
        <PublicAddressDialog
          name={publishing ? name : null}
          onClose={() => setPublishing(false)}
        />
        <AlertDialog open={removing} onOpenChange={setRemoving}>
          <AlertDialogContent>
            <AlertDialogHeader>
              <AlertDialogTitle>{t("delete.title", { name })}</AlertDialogTitle>
              <AlertDialogDescription>
                {t("delete.external")}
              </AlertDialogDescription>
            </AlertDialogHeader>
            <AlertDialogFooter>
              <AlertDialogCancel>{t("delete.cancel")}</AlertDialogCancel>
              <AlertDialogAction
                variant="destructive"
                onClick={async () => {
                  const { response, error: err } = await api.DELETE(
                    "/api/apps/custom/{name}",
                    { params: { path: { name } } }
                  )
                  if (response.ok) router.push("/apps/")
                  else
                    toast.add({
                      type: "error",
                      title: t("jobs.failed.remove", { name }),
                      description: errorMessage(err),
                    })
                }}
              >
                {t("delete.confirm")}
              </AlertDialogAction>
            </AlertDialogFooter>
          </AlertDialogContent>
        </AlertDialog>
      </div>
    )
  }

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <h2 className="text-xl font-semibold">{app.name}</h2>
        <AppStatusBadge app={app} />
        <UpdateBadge app={app} />
        <div className="flex flex-wrap gap-2 md:ml-auto">
          <OpenLinks app={app} />
          {canPublish(name) ? (
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPublishing(true)}
            >
              <GlobeIcon data-icon="inline-start" />
              {t("publish.menu", { ns: "settings" })}
            </Button>
          ) : null}
          {app.status === "running" ? (
            <>
              <Button
                variant="outline"
                size="sm"
                onClick={() => jobs.action(name, "restart")}
              >
                <RotateCwIcon data-icon="inline-start" />
                {t("actions.restart")}
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => jobs.action(name, "stop")}
              >
                <SquareIcon data-icon="inline-start" />
                {t("actions.stop")}
              </Button>
            </>
          ) : (
            <Button size="sm" onClick={() => jobs.action(name, "start")}>
              <PlayIcon data-icon="inline-start" />
              {t("actions.start")}
            </Button>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={() => jobs.action(name, "update")}
          >
            <RefreshCcwIcon data-icon="inline-start" />
            {t("actions.updateImages")}
          </Button>
          <Button
            variant="destructive"
            size="sm"
            onClick={() => setRemoving(true)}
          >
            <Trash2Icon data-icon="inline-start" />
            {t("actions.remove")}
          </Button>
        </div>
      </div>

      {hasDockerAccess ? (
        <DockerAccessAlert title="This app controls this server's Docker">
          It can start, stop and read every container here, including your other
          apps.
        </DockerAccessAlert>
      ) : null}

      <Tabs defaultValue="containers">
        <TabsList>
          <TabsTrigger value="containers">
            {t("detail.tabContainers")}{" "}
            <Badge variant="secondary">{app.total}</Badge>
          </TabsTrigger>
          <TabsTrigger value="compose">{t("detail.tabCompose")}</TabsTrigger>
          {app.env !== null ? (
            <TabsTrigger value="settings">
              {t("detail.tabSettings")}
            </TabsTrigger>
          ) : null}
          <TabsTrigger value="backups">{t("detail.tabBackups")}</TabsTrigger>
        </TabsList>

        <TabsContent value="containers" className="pt-2">
          {app.containers.length === 0 ? (
            <Empty className="border">
              <EmptyHeader>
                <EmptyTitle>{t("detail.noContainers")}</EmptyTitle>
                <EmptyDescription>
                  {t("detail.noContainersHint")}
                </EmptyDescription>
              </EmptyHeader>
            </Empty>
          ) : (
            <ItemGroup className="gap-2">
              {app.containers.map((c) => (
                <Item key={c.id} variant="outline">
                  <ItemContent>
                    <ItemTitle>
                      {c.service ?? c.name}
                      <Badge
                        variant={
                          c.state === "running" ? "secondary" : "outline"
                        }
                        className="capitalize"
                      >
                        {stateLabel(c.state)}
                      </Badge>
                    </ItemTitle>
                    <ItemDescription>
                      {c.image}
                      {c.ports.length ? ` · ${c.ports.join(", ")}` : ""}
                    </ItemDescription>
                  </ItemContent>
                  <ItemActions>
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() => setLogsFor(c)}
                    >
                      <ScrollTextIcon data-icon="inline-start" />
                      {t("detail.logs")}
                    </Button>
                    {canShell && c.state === "running" && (
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setShellFor(c)}
                      >
                        <SquareTerminalIcon data-icon="inline-start" />
                        {t("detail.shell")}
                      </Button>
                    )}
                  </ItemActions>
                </Item>
              ))}
            </ItemGroup>
          )}
        </TabsContent>

        <TabsContent value="compose" className="flex flex-col gap-3 pt-2">
          <ComposeForm
            value={draft ?? app.compose}
            onChange={setDraft}
            ariaLabel={`${app.name} compose.yaml`}
            minHeight="20rem"
          />
          <FieldDescription>{t("detail.composeHelp")}</FieldDescription>
          <div className="flex gap-2">
            <Button onClick={save} disabled={!dirty}>
              <SaveIcon data-icon="inline-start" />
              {t("detail.saveRedeploy")}
            </Button>
            <Button
              variant="outline"
              onClick={() => setDraft(null)}
              disabled={!dirty}
            >
              {t("detail.discard")}
            </Button>
          </div>
        </TabsContent>

        {app.env !== null ? (
          <TabsContent value="settings" className="flex flex-col gap-3 pt-2">
            {app.profiles.length > 0 ? (
              <div className="flex flex-col gap-3 pb-4">
                <ProfileOptions
                  profiles={app.profiles}
                  selected={profilesDraft ?? enabledProfiles}
                  onChange={setProfilesDraft}
                  hint={false}
                />
                <div className="flex gap-2">
                  <Button onClick={saveProfiles} disabled={!profilesDirty}>
                    <SaveIcon data-icon="inline-start" />
                    Apply and redeploy
                  </Button>
                  <Button
                    variant="outline"
                    onClick={() => setProfilesDraft(null)}
                    disabled={!profilesDirty}
                  >
                    Discard changes
                  </Button>
                </div>
              </div>
            ) : null}
            <CodeEditor
              value={envDraft ?? app.env ?? ""}
              onChange={setEnvDraft}
              language="text"
              aria-label={`${app.name} .env`}
              minHeight="12rem"
            />
            <FieldDescription>{t("detail.settingsHelp")}</FieldDescription>
            <div className="flex gap-2">
              <Button onClick={saveEnv} disabled={!envDirty}>
                <SaveIcon data-icon="inline-start" />
                {t("detail.saveRedeploy")}
              </Button>
              <Button
                variant="outline"
                onClick={() => setEnvDraft(null)}
                disabled={!envDirty}
              >
                {t("detail.discard")}
              </Button>
            </div>
          </TabsContent>
        ) : null}

        <TabsContent value="backups" className="flex flex-col gap-3 pt-2">
          <VersionsCard item={`app:${app.name}`} />
        </TabsContent>
      </Tabs>

      <PublicAddressDialog
        name={publishing ? name : null}
        onClose={() => setPublishing(false)}
      />
      <LogsSheet container={logsFor} onClose={() => setLogsFor(null)} />
      <ShellSheet container={shellFor} onClose={() => setShellFor(null)} />
      <DeleteAppDialog
        name={removing ? name : null}
        onCancel={() => setRemoving(false)}
        onConfirm={(deleteData) => {
          setRemoving(false)
          removed.current = true
          void jobs.remove(name, deleteData)
        }}
      />
      {jobs.dialog}
    </div>
  )
}
