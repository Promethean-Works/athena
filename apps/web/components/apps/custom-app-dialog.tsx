"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import { api, errorMessage } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import {
  InputGroup,
  InputGroupAddon,
  InputGroupInput,
  InputGroupText,
} from "@workspace/ui/components/input-group"
import { toast } from "@workspace/ui/components/toast"

type Props = {
  open: boolean
  onOpenChange: (open: boolean) => void
  onCreated: () => void
}

/** Add a service Athena doesn't run, to open it (and serve it) like an app. */
export function CustomAppDialog(props: Props) {
  return (
    <Dialog open={props.open} onOpenChange={props.onOpenChange}>
      {props.open ? (
        <DialogContent>
          <CustomAppForm {...props} />
        </DialogContent>
      ) : null}
    </Dialog>
  )
}

function CustomAppForm({ onOpenChange, onCreated }: Props) {
  const { t } = useTranslation("apps")
  const [name, setName] = React.useState("")
  const [path, setPath] = React.useState("")
  const [target, setTarget] = React.useState("")
  const [error, setError] = React.useState<string | null>(null)
  const [busy, setBusy] = React.useState(false)

  const nameValid = /^[a-z0-9][a-z0-9_-]{0,62}$/.test(name)

  async function add(e: React.FormEvent) {
    e.preventDefault()
    if (!nameValid || !target || busy) return
    setBusy(true)
    const { data, error: err } = await api.POST("/api/apps/custom", {
      body: { name, path: path || null, target },
    })
    setBusy(false)
    if (!data) {
      setError(errorMessage(err))
      return
    }
    toast.add({ type: "success", title: t("customApp.added") })
    onOpenChange(false)
    onCreated()
  }

  return (
    <form onSubmit={add} className="flex flex-col gap-4">
      <DialogHeader>
        <DialogTitle>{t("customApp.title")}</DialogTitle>
        <DialogDescription>{t("customApp.description")}</DialogDescription>
      </DialogHeader>
      <FieldGroup>
        <Field data-invalid={name && !nameValid ? true : undefined}>
          <FieldLabel htmlFor="custom-app-name">{t("customApp.name")}</FieldLabel>
          <Input
            id="custom-app-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="home-assistant"
            aria-invalid={name && !nameValid ? true : undefined}
            autoComplete="off"
          />
          <FieldDescription>
            {name && !nameValid
              ? t("customApp.nameInvalid")
              : t("customApp.nameHelp")}
          </FieldDescription>
        </Field>
        <Field>
          <FieldLabel htmlFor="custom-app-target">
            {t("customApp.target")}
          </FieldLabel>
          <Input
            id="custom-app-target"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder="http://localhost:8123"
            autoComplete="off"
          />
          <FieldDescription>{t("customApp.targetHelp")}</FieldDescription>
        </Field>
        <Field>
          <FieldLabel htmlFor="custom-app-path">{t("customApp.path")}</FieldLabel>
          <InputGroup>
            <InputGroupAddon>
              <InputGroupText>/apps/</InputGroupText>
            </InputGroupAddon>
            <InputGroupInput
              id="custom-app-path"
              value={path}
              onChange={(e) => setPath(e.target.value)}
              placeholder={name || "home-assistant"}
              autoComplete="off"
            />
          </InputGroup>
          <FieldDescription>{t("customApp.pathHelp")}</FieldDescription>
        </Field>
        {error ? <FieldError>{error}</FieldError> : null}
      </FieldGroup>
      <DialogFooter>
        <Button
          type="button"
          variant="outline"
          onClick={() => onOpenChange(false)}
        >
          {t("delete.cancel")}
        </Button>
        <Button type="submit" disabled={busy || !nameValid || !target}>
          {t("customApp.add")}
        </Button>
      </DialogFooter>
    </form>
  )
}
