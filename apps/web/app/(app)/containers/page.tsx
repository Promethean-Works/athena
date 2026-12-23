"use client"

import * as React from "react"
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@workspace/ui/components/tabs"

import { ContainersTable } from "@/components/containers/containers-table"
import { NetworksTable } from "@/components/containers/networks-table"
import { VolumesTable } from "@/components/containers/volumes-table"
import { RequireContainers } from "@/components/containers/require-containers"

export default function ContainersPage() {
  return (
    <RequireContainers>
      <Tabs defaultValue="containers">
        <TabsList>
          <TabsTrigger value="containers">Containers</TabsTrigger>
          <TabsTrigger value="networks">Networks</TabsTrigger>
          <TabsTrigger value="volumes">Volumes</TabsTrigger>
        </TabsList>
        <TabsContent value="containers">
          <ContainersTable />
        </TabsContent>
        <TabsContent value="networks">
          <NetworksTable />
        </TabsContent>
        <TabsContent value="volumes">
          <VolumesTable />
        </TabsContent>
      </Tabs>
    </RequireContainers>
  )
}
