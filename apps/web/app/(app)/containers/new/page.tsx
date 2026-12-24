"use client"

import { ContainerNew } from "@/components/containers/container-new"
import { RequireContainers } from "@/components/containers/require-containers"

export default function NewContainerPage() {
  return (
    <RequireContainers>
      <ContainerNew />
    </RequireContainers>
  )
}
