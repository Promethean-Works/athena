"use client"

import * as React from "react"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import { Button } from "@workspace/ui/components/button"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

type Volume = Schemas["VolumeOut"]

export function VolumesTable() {
  const [volumes, setVolumes] = React.useState<Volume[] | null>(null)
  const [error, setError] = React.useState<string | null>(null)
  const [creating, setCreating] = React.useState(false)
  const [name, setName] = React.useState("")

  const load = React.useCallback(async () => {
    const { data, error: err } = await api.GET("/api/containers/volumes")
    if (data) {
      setVolumes(data)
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
      const { error: err } = await api.POST("/api/containers/volumes", {
        body: { name: name.trim(), driver: "local" },
      })
      if (err) {
        toast.add({ type: "error", title: "Create volume failed", description: errorMessage(err) })
      } else {
        setName("")
        await load()
        toast.add({ type: "default", title: "Volume created" })
      }
    } finally {
      setCreating(false)
    }
  }

  async function remove(n: string) {
    const { error: err } = await api.DELETE("/api/containers/volumes/{name}", {
      params: { path: { name: n } },
    })
    if (err) {
      toast.add({ type: "error", title: "Remove volume failed", description: errorMessage(err) })
    } else {
      await load()
      toast.add({ type: "default", title: "Volume removed" })
    }
  }

  async function prune() {
    const { error: err } = await api.POST("/api/containers/volumes/prune")
    if (err) {
      toast.add({ type: "error", title: "Prune volumes failed", description: errorMessage(err) })
    } else {
      await load()
      toast.add({ type: "default", title: "Volumes pruned" })
    }
  }

  if (error) return <div className="text-destructive p-4">{error}</div>
  if (volumes === null) return <Skeleton className="h-24 w-full" />

  return (
    <div className="space-y-4">
      <div className="flex gap-2">
        <input
          className="border rounded px-2 py-1 flex-1"
          placeholder="Volume name"
          value={name}
          onChange={(e) => setName(e.target.value)}
        />
        <Button onClick={create} disabled={creating || !name.trim()}>
          <PlusIcon className="size-4" /> Create
        </Button>
        <Button variant="outline" onClick={prune}>Prune</Button>
      </div>
      {volumes.length === 0 ? (
        <div className="text-muted-foreground p-4">No volumes</div>
      ) : (
        <table className="w-full text-sm">
          <thead>
            <tr>
              <th className="text-left p-2">Name</th>
              <th className="text-left p-2">Driver</th>
              <th className="text-left p-2">Mountpoint</th>
              <th className="text-left p-2">Scope</th>
              <th className="p-2"></th>
            </tr>
          </thead>
          <tbody>
            {volumes.map((v) => (
              <tr key={v.name} className="border-t">
                <td className="p-2 font-medium">{v.name}</td>
                <td className="p-2">{v.driver}</td>
                <td className="p-2 text-xs">{v.mountpoint}</td>
                <td className="p-2">{v.scope}</td>
                <td className="p-2">
                  <Button variant="ghost" size="sm" onClick={() => remove(v.name)}>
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