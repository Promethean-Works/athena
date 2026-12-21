"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon } from "lucide-react"

import { api, errorMessage } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Field,
  FieldDescription,
  FieldGroup,
  FieldLabel,
} from "@workspace/ui/components/field"
import { Input } from "@workspace/ui/components/input"
import { toast } from "@workspace/ui/components/toast"

export function CustomAppForm({ onCreated }: { onCreated: () => void }) {
  const { t } = useTranslation("apps")
  const [name, setName] = React.useState("")
  const [path, setPath] = React.useState("")
  const [target, setTarget] = React.useState("")
  const [busy, setBusy] = React.useState(false)

  const nameError = name && !/^[a-z0-9][a-z0-9_-]{0,62}$/.test(name)
    ? t("customApp.nameInvalid")
    : null
  const pathError = path && !path.startsWith("/") ? t("customApp.pathInvalid") : null

  async function add() {
    if (!name || !path || !target || nameError || pathError || busy) return
    setBusy(true)
    const { error } = await api.POST("/api/apps/custom", {
      body: { name, path, target },
    })
    setBusy(false)
    if (error) {
      toast.add({
        type: "error",
        title: t("customApp.addFailed"),
        description: errorMessage(error),
      })
      return
    }
    setName("")
    setPath("")
    setTarget("")
    toast.add({ type: "success", title: t("customApp.added") })
    void onCreated()
  }

  return (
    <div className="flex flex-col gap-4">
      <FieldGroup>
        <Field data-invalid={nameError ? true : undefined}>
          <FieldLabel htmlFor="custom-app-name">{t("customApp.name")}</FieldLabel>
          <Input
            id="custom-app-name"
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="home-assistant"
            aria-invalid={nameError ? true : undefined}
            disabled={busy}
            autoComplete="off"
          />
          {nameError ? (
            <FieldDescription className="text-destructive">{nameError}</FieldDescription>
          ) : (
            <FieldDescription>{t("customApp.nameHelp")}</FieldDescription>
          )}
        </Field>
      </FieldGroup>
      <FieldGroup>
        <Field data-invalid={pathError ? true : undefined}>
          <FieldLabel htmlFor="custom-app-path">{t("customApp.path")}</FieldLabel>
          <Input
            id="custom-app-path"
            value={path}
            onChange={(e) => setPath(e.target.value)}
            placeholder="/home-assistant"
            aria-invalid={pathError ? true : undefined}
            disabled={busy}
            autoComplete="off"
          />
          {pathError ? (
            <FieldDescription className="text-destructive">{pathError}</FieldDescription>
          ) : (
            <FieldDescription>{t("customApp.pathHelp")}</FieldDescription>
          )}
        </Field>
      </FieldGroup>
      <FieldGroup>
        <Field>
          <FieldLabel htmlFor="custom-app-target">{t("customApp.target")}</FieldLabel>
          <Input
            id="custom-app-target"
            value={target}
            onChange={(e) => setTarget(e.target.value)}
            placeholder="http://localhost:8123"
            disabled={busy}
            autoComplete="off"
          />
          <FieldDescription>{t("customApp.targetHelp")}</FieldDescription>
        </Field>
      </FieldGroup>
      <Button
        onClick={add}
        disabled={busy || !name || !path || !target || !!nameError || !!pathError}
      >
        {busy ? (
          <PlusIcon data-icon="inline-start" />
        ) : null}
        {t("customApp.add")}
      </Button>
    </div>
  )
}
