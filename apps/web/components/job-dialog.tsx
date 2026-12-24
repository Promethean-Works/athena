"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { CircleCheckIcon, CircleXIcon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import { Progress } from "@workspace/ui/components/progress"
import { Spinner } from "@workspace/ui/components/spinner"
import { toast } from "@workspace/ui/components/toast"

import { LogView } from "@/components/log-view"
import { useEventStream } from "@/hooks/use-event-stream"

type Job = Schemas["JobOut"]

/** Live progress of a background job (GET /api/jobs/{id}/events), with a progress bar
 * and a Cancel button for jobs that offer them. */
export function JobDialog({
  job,
  onClose,
  onFinished,
  keepOpen = false,
}: {
  job: Job | null
  onClose: () => void
  /** Called once when the job ends, with whether it succeeded. */
  onFinished?: (succeeded: boolean) => void
  /** Don't let the dialog be dismissed while the job is still running. */
  keepOpen?: boolean
}) {
  const { t } = useTranslation()
  const stream = useEventStream(job ? `/api/jobs/${job.id}/events` : null)
  const status = stream.final?.status
  const reported = React.useRef<string | null>(null)

  React.useEffect(() => {
    if (job && status && reported.current !== job.id) {
      reported.current = job.id
      onFinished?.(status === "succeeded")
    }
  }, [job, status, onFinished])
  // Auto-close the dialog 10 seconds after the job finishes.
  React.useEffect(() => {
    if (!job || !status) return
    const timer = window.setTimeout(() => onClose(), 10000)
    return () => window.clearTimeout(timer)
  }, [job, status, onClose])

  const running = !status && stream.phase !== "error"
  const progress = stream.progress ?? job?.progress ?? null
  const [cancelling, setCancelling] = React.useState(false)
  React.useEffect(() => setCancelling(false), [job?.id])

  async function cancel() {
    if (!job) return
    setCancelling(true)
    const { error } = await api.POST("/api/jobs/{job_id}/cancel", {
      params: { path: { job_id: job.id } },
    })
    if (error) {
      setCancelling(false)
      toast.add({
        type: "error",
        title: t("job.stopFailed"),
        description: errorMessage(error),
      })
    }
  }

  return (
    <Dialog
      open={job !== null}
      onOpenChange={(open) => !open && !(keepOpen && running) && onClose()}
    >
      <DialogContent
        className="sm:max-w-2xl"
        showCloseButton={!(keepOpen && running)}
      >
        <DialogHeader>
          <DialogTitle className="flex items-center gap-2">
            {running ? (
              <Spinner />
            ) : status === "succeeded" ? (
              <CircleCheckIcon className="text-primary" />
            ) : (
              <CircleXIcon className="text-destructive" />
            )}
            {job?.title}
          </DialogTitle>
          <DialogDescription>
            {running
              ? t(keepOpen ? "job.workingKeepOpen" : "job.working")
              : status === "succeeded"
                ? t("job.done")
                : (stream.final?.error ??
                  t("job.connectionLost"))}
          </DialogDescription>
        </DialogHeader>
        {progress ? (
          <div className="flex flex-col gap-2">
            {progress.fraction != null ? (
              <Progress
                value={Math.round(progress.fraction * 100)}
                aria-label={t("job.progress")}
              />
            ) : null}
            <p className="text-sm text-muted-foreground tabular-nums">
              {progress.text}
              {/* rclone counts bytes once read; the remote may still be taking them. */}
              {running && (progress.fraction ?? 0) >= 1 ? t("job.finishing") : null}
            </p>
          </div>
        ) : null}
        <LogView lines={stream.lines} className="h-72" />
        <DialogFooter>
          {running && job?.cancellable ? (
            <Button
              variant="destructive"
              disabled={cancelling}
              onClick={() => void cancel()}
            >
              {cancelling ? <Spinner data-icon="inline-start" /> : null}
              {t("job.cancel")}
            </Button>
          ) : null}
          {keepOpen && running ? null : (
            <Button variant={running ? "outline" : "default"} onClick={onClose}>
              {t("close")}
            </Button>
          )}
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}
