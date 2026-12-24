"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import {
  EllipsisVerticalIcon,
  PlayIcon,
  RotateCwIcon,
  SquareIcon,
} from "lucide-react"

import { api, errorMessage } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuGroup,
  DropdownMenuItem,
  DropdownMenuTrigger,
} from "@workspace/ui/components/dropdown-menu"
import { Spinner } from "@workspace/ui/components/spinner"
import { toast } from "@workspace/ui/components/toast"

import {
  ConfirmDialog,
  type Confirmation,
} from "@/components/containers/confirm-dialog"

type Action = "start" | "stop" | "restart"

/** Actions on every container of a compose project. */
export function StackMenu({
  project,
  onDone,
}: {
  project: string
  onDone: () => void
}) {
  const { t } = useTranslation("containers")
  const [busy, setBusy] = React.useState(false)
  const [ask, setAsk] = React.useState<Confirmation | null>(null)

  async function act(action: Action) {
    setBusy(true)
    const { error } = await api.POST(
      "/api/containers/stacks/{project}/{action}",
      { params: { path: { project, action } } }
    )
    setBusy(false)
    if (error) {
      toast.add({
        type: "error",
        title: t("stack.failed", { name: project }),
        description: errorMessage(error),
      })
    }
    onDone()
  }

  return (
    <>
      <DropdownMenu>
        <DropdownMenuTrigger
          render={<Button variant="ghost" size="icon" disabled={busy} />}
        >
          {busy ? <Spinner /> : <EllipsisVerticalIcon />}
          <span className="sr-only">
            {t("stack.actionsFor", { name: project })}
          </span>
        </DropdownMenuTrigger>
        <DropdownMenuContent align="end" className="min-w-40">
          <DropdownMenuGroup>
            <DropdownMenuItem onClick={() => void act("start")}>
              <PlayIcon />
              {t("stack.start")}
            </DropdownMenuItem>
            <DropdownMenuItem onClick={() => void act("restart")}>
              <RotateCwIcon />
              {t("stack.restart")}
            </DropdownMenuItem>
            <DropdownMenuItem
              onClick={() =>
                setAsk({
                  title: t("stack.stopTitle", { name: project }),
                  description: t("stack.stopDescription"),
                  action: t("stack.stop"),
                  run: () => void act("stop"),
                })
              }
            >
              <SquareIcon />
              {t("stack.stop")}
            </DropdownMenuItem>
          </DropdownMenuGroup>
        </DropdownMenuContent>
      </DropdownMenu>
      <ConfirmDialog ask={ask} onClose={() => setAsk(null)} />
    </>
  )
}
