"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { PlusIcon, Trash2Icon } from "lucide-react"

import { api, errorMessage, type Schemas } from "@workspace/api-client"
import {
  AlertDialog,
  AlertDialogAction,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@workspace/ui/components/alert-dialog"
import { Badge } from "@workspace/ui/components/badge"
import { Button } from "@workspace/ui/components/button"
import {
  Dialog,
  DialogContent,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@workspace/ui/components/dialog"
import { Empty, EmptyDescription, EmptyHeader, EmptyTitle } from "@workspace/ui/components/empty"
import { Input } from "@workspace/ui/components/input"
import { Label } from "@workspace/ui/components/label"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

type Volume = Schemas["VolumeOut"]

const REFRESH_MS = 10_000

export function VolumesTable() {
  const { t } = useTranslation("containers")
  const [volumes, setVolumes] = React.useState<Volume[]>([])
  const [loading, setLoading] = React.useState(true)
  const [createOpen, setCreateOpen] = React.useState(false)
  const [name, setName] = React.useState("")
  const [driver, setDriver] = React.useState("local")
  const [deleteName, setDeleteName] = React.useState<string | null>(null)

  const load = React.useCallback(async () => {
    try {
      const { data, error: err } = await api.GET("/api/containers/volumes")
      if (err) throw err
      setVolumes(data ?? [])
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    } finally {
      setLoading(false)
    }
  }, [])

  React.useEffect(() => {
    load()
    const id = setInterval(load, REFRESH_MS)
    return () => clearInterval(id)
  }, [load])

  async function create() {
    try {
      const { error: err } = await api.POST("/api/containers/volumes", {
        body: { name, driver },
      })
      if (err) throw err
      setCreateOpen(false)
      setName("")
      load()
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    }
  }

  async function remove() {
    if (!deleteName) return
    try {
      const { error: err } = await api.DELETE("/api/containers/volumes/{name}", {
        params: { path: { name: deleteName } },
      })
      if (err) throw err
      setDeleteName(null)
      load()
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    }
  }

  async function prune() {
    try {
      const { error: err } = await api.POST("/api/containers/volumes/prune", {})
      if (err) throw err
      load()
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    }
  }

  if (loading) return <Skeleton className="h-40 w-full" />

  return (
    <div className="space-y-4">
      <div className="flex justify-end gap-2">
        <Button variant="outline" onClick={prune}>
          Prune unused
        </Button>
        <Button onClick={() => setCreateOpen(true)}>
          <PlusIcon className="size-4" /> New volume
        </Button>
      </div>

      {volumes.length === 0 ? (
        <div className="rounded-md border p-8 text-center text-sm text-muted-foreground">
          No volumes yet.
        </div>
      ) : (
        <div className="rounded-md border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b">
                <th className="p-2 text-left">Name</th>
                <th className="p-2 text-left">Driver</th>
                <th className="p-2 text-left">Scope</th>
                <th className="p-2 text-left">Mountpoint</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {volumes.map((v) => (
                <tr key={v.name} className="border-b">
                  <td className="p-2 font-medium">{v.name}</td>
                  <td className="p-2"><Badge variant="outline">{v.driver}</Badge></td>
                  <td className="p-2">{v.scope}</td>
                  <td className="p-2 text-xs text-muted-foreground">{v.mountpoint}</td>
                  <td className="p-2 text-right">
                    <Button variant="ghost" size="icon" onClick={() => setDeleteName(v.name)}>
                      <Trash2Icon className="size-4" />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <Dialog open={createOpen} onOpenChange={setCreateOpen}>
        <DialogContent>
          <DialogHeader>
            <DialogTitle>Create volume</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <Label>Name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <Label>Driver</Label>
              <Input value={driver} onChange={(e) => setDriver(e.target.value)} />
            </div>
          </div>
          <DialogFooter>
            <Button onClick={create} disabled={!name}>Create</Button>
          </DialogFooter>
        </DialogContent>
      </Dialog>

      <AlertDialog open={!!deleteName} onOpenChange={(o) => !o && setDeleteName(null)}>
        <AlertDialogContent>
          <AlertDialogHeader>
            <AlertDialogTitle>Delete {deleteName}?</AlertDialogTitle>
            <AlertDialogDescription>
              The volume is removed. Data is lost unless backed up.
            </AlertDialogDescription>
          </AlertDialogHeader>
          <AlertDialogFooter>
            <AlertDialogCancel>Cancel</AlertDialogCancel>
            <AlertDialogAction onClick={remove}>Delete</AlertDialogAction>
          </AlertDialogFooter>
        </AlertDialogContent>
      </AlertDialog>
    </div>
  )
}
