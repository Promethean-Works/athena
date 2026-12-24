"use client"

import * as React from "react"
import { useSearchParams } from "next/navigation"

import { Skeleton } from "@workspace/ui/components/skeleton"

import { ContainerDetail } from "@/components/containers/container-detail"
import { RequireContainers } from "@/components/containers/require-containers"

// Static export has no dynamic routes, so the container is a query parameter.
function View() {
  const id = useSearchParams().get("id") ?? ""
  return <ContainerDetail key={id} id={id} />
}

export default function ContainerViewPage() {
  return (
    <RequireContainers>
      <React.Suspense fallback={<Skeleton className="h-64 w-full" />}>
        <View />
      </React.Suspense>
    </RequireContainers>
  )
}
