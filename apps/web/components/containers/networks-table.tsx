"use client"

import * as React from "react"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyTitle,
} from "@workspace/ui/components/empty"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

type Network = Schemas["NetworkOut"]

export function NetworksTable() {
  const [networks, setNetworks] = React.useState<Network[] | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [creating, setCreating] = React.useState(false)
  const [name, setName] = React.useState("")

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/containers/networks")
    if (data) {
      setNetworks(data)
      setError(null)
    } else {
      setError(errorMessage(err))
    }
  }, [])

  React.useEffect(() => { void load() }, [load])

  async function create() {
    if (!name.trim()) return
    setCreating(true)
    try {
      const { error: err } = await api.POST("/api/containers/networks", {
        body: { name: name.trim(), driver: "bridge" },
      })
      if (err) {
        toast.add({ type: "error", title: "Create network failed", description: errorMessage(err) })
      } else {
        setName("")
        await load()
        toast.add({ type: "default", title: "Network created" })
      }
    } finally {
      setCreating(false)
    }
  }

  async function remove(n: string) {
    const { error: err } = await api.DELETE("/api/containers/networks/{name}", {
      params: { path: { name: n } },
    })
    if (err) {
      toast.add({ type: "error", title: "Remove network failed", description: errorMessage(err) })
    } else {
      await load()
      toast.add({ type: "default", title: "Network removed" })
    }
  }

  if (error) return <div className="text-destructive p-4">{error}</div>
  if (networks === null) return <Skeleton className="h-24 w-full" />

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <input
          className="border rounded px-2 py-1 flex-1"
          placeholder="Network name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button onClick={create} disabled={creating || !name.trim()}>
          <PlusIcon className="size-4" /> Create
        </Button>
      </div>
      {networks.length === 0 ? (
        <Empty>
          <EmptyHeader>
            <EmptyTitle>No networks</EmptyTitle>
            <EmptyDescription>Create a network to get started.</EmptyDescription>
          </EmptyHeader>
        </Empty>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className="text-left p-2">Name</th>
              <th className="text-left p-2">Driver</th>
              <th className="text-left p-2">Scope</th>
              <th className="text-left p-2">Containers</th>
              <th className="p-2"></th>
            </tr>
          </thead>
          <tbody>
            {networks.map((n) => (
              <tr key={n.name} className="border-t">
                <td className="p-2 font-medium">{n.name}</td>
                <td className="p-2">{n.driver}</td>
                <td className="p-2">{n.scope}</td>
                <td className="p-2">{n.containers.join(", ") || "—"}</td>
                <td className="p-2">
                  <Button variant="ghost" size="sm" onClick={() => remove(n.name)}>
                    <Trash2Icon className="size-4" />
                  </Button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}