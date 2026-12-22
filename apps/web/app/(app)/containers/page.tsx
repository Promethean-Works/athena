"use client"

import * as React from "react"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"

import { ContainersTable } from "@/components/containers/containers-table"
<<<<<<< HEAD
import { NetworksTable } from "@/components/containers/networks-table"
=======
import { VolumesTable } from "@/components/containers/volumes-table"
>>>>>>> 7c29356 (feat(containers): volumes UI + stacks + volumes API)
import { RequireContainers } from "@/components/containers/require-containers"

export default function ContainersPage() {
  return (
    <RequireContainers>
      <Tabs defaultValue="containers">
        <TabsList>
          <TabsTrigger value="containers">Containers</TabsTrigger>
<<<<<<< HEAD
          <TabsTrigger value="networks">Networks</TabsTrigger>
=======
          <TabsTrigger value="volumes">Volumes</TabsTrigger>
>>>>>>> 7c29356 (feat(containers): volumes UI + stacks + volumes API)
        </TabsList>
        <TabsContent value="containers">
          <ContainersTable />
        </TabsContent>
<<<<<<< HEAD
        <TabsContent value="networks">
          <NetworksTable />
=======
        <TabsContent value="volumes">
          <VolumesTable />
>>>>>>> 7c29356 (feat(containers): volumes UI + stacks + volumes API)
        </TabsContent>
      </Tabs>
    </RequireContainers>
  )
}
