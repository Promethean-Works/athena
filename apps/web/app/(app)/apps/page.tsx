"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"

import Link from "next/link"
import { PlusIcon } from "lucide-react"

import { Button } from "@workspace/ui/components/button"

import { useAuth } from "@/components/auth-provider"
import { AppsGrid } from "@/components/apps/apps-grid"
import { CustomAppForm } from "@/components/apps/custom-app-form"
import { RequireContainers } from "@/components/containers/require-containers"

export default function AppsPage() {
  const { t } = useTranslation("apps")
  const { user } = useAuth()
  const appsListRef = React.useRef<{ load: () => void } | null>(null)
  return (
    <RequireContainers>
      <div className="flex flex-col gap-4">
        <div className="flex items-center justify-between gap-2">
          <p className="text-sm text-muted-foreground">
            {t("page.description")}
          </p>
          {user.is_admin ? (
            <>
              <Button render={<Link href="/apps/new/" />} nativeButton={false}>
                <PlusIcon data-icon="inline-start" />
                {t("newApp")}
              </Button>
              <CustomAppForm onCreated={() => appsListRef.current?.load()} />
            </>
          ) : null}
        </div>
        <AppsGrid ref={appsListRef} />
      </div>
    </RequireContainers>
  )
}
