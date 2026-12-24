"use client"

import { useTranslation } from "react-i18next"

import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@workspace/ui/components/tabs"

import { ContainersTable } from "@/components/containers/containers-table"
import { ImagesTable } from "@/components/containers/images-table"
import { NetworksTable } from "@/components/containers/networks-table"
import { RequireContainers } from "@/components/containers/require-containers"
import { VolumesTable } from "@/components/containers/volumes-table"

export default function ContainersPage() {
  const { t } = useTranslation("containers")
  return (
    <RequireContainers>
      <Tabs defaultValue="containers">
        <TabsList>
          <TabsTrigger value="containers">{t("tabs.containers")}</TabsTrigger>
          <TabsTrigger value="images">{t("tabs.images")}</TabsTrigger>
          <TabsTrigger value="networks">{t("tabs.networks")}</TabsTrigger>
          <TabsTrigger value="volumes">{t("tabs.volumes")}</TabsTrigger>
        </TabsList>
        <TabsContent value="containers">
          <ContainersTable />
        </TabsContent>
        <TabsContent value="images">
          <ImagesTable />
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
