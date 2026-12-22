"use client"

import * as React from "react"
import { useTranslation } from "react-i18next"
import { NetworkIcon, PlusIcon, Trash2Icon } from "lucide-react"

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
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@workspace/ui/components/select"
import { Skeleton } from "@workspace/ui/components/skeleton"
import { toast } from "@workspace/ui/components/toast"

type Network = Schemas["NetworkOut"]

const REFRESH_MS = 10_000

export function NetworksTable() {
  const { t } = useTranslation("containers")
  const [networks, setNetworks] = React.useState<Network[]>([])
  const [loading, setLoading] = React.useState(true)
  const [createOpen, setCreateOpen] = React.useState(false)
  const [name, setName] = React.useState("")
  const [driver, setDriver] = React.useState("bridge")
  const [subnet, setSubnet] = React.useState("")
  const [deleteName, setDeleteName] = React.useState<string | null>(null)

  const load = React.useCallback(async () => {
    try {
      const { data, error: err } = await api.GET("/api/containers/networks")
      if (err) throw err
      setNetworks(data ?? [])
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
      const { error: err } = await api.POST("/api/containers/networks", { body: { name, driver, subnet: subnet || undefined } })
      if (err) throw err
      setCreateOpen(false)
      setName("")
      setSubnet("")
      load()
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    }
  }

  async function remove() {
    if (!deleteName) return
    try {
      const { error: err } = await api.DELETE("/api/containers/networks/{name}", { params: { path: { name: deleteName } } })
      if (err) throw err
      setDeleteName(null)
      load()
    } catch (err) {
      toast.add({ title: errorMessage(err), type: "error" })
    }
  }

  if (loading) return <Skeleton className="h-40 w-full" />

  return (
    <div className="space-y-4">
      <div className="flex justify-end">
        <Button onClick={() => setCreateOpen(true)}>
          <PlusIcon className="size-4" /> New network
        </Button>
      </div>

      {networks.length === 0 ? (
        <div className="rounded-md border p-8 text-center text-sm text-muted-foreground">
          No networks yet. Create one to let containers reach each other by name.
        </div>
      ) : (
        <div className="rounded-md border">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b">
                <th className="p-2 text-left">Name</th>
                <th className="p-2 text-left">Driver</th>
                <th className="p-2 text-left">Scope</th>
                <th className="p-2 text-left">Containers</th>
                <th className="p-2" />
              </tr>
            </thead>
            <tbody>
              {networks.map((n) => (
                <tr key={n.id} className="border-b">
                  <td className="p-2 font-medium">{n.name}</td>
                  <td className="p-2"><Badge variant="outline">{n.driver}</Badge></td>
                  <td className="p-2">{n.scope}</td>
                  <td className="p-2">{n.containers.join(", ") || "—"}</td>
                  <td className="p-2 text-right">
                    <Button variant="ghost" size="icon" onClick={() => setDeleteName(n.name)}>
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
            <DialogTitle>Create network</DialogTitle>
          </DialogHeader>
          <div className="space-y-3">
            <div>
              <Label>Name</Label>
              <Input value={name} onChange={(e) => setName(e.target.value)} />
            </div>
            <div>
              <Label>Driver</Label>
              <Select value={driver} onValueChange={(v) => setDriver(v ?? "bridge")}>
                <SelectTrigger><SelectValue /></SelectTrigger>
                <SelectContent>
                  <SelectItem value="bridge">bridge</SelectItem>
                  <SelectItem value="host">host</SelectItem>
                  <SelectItem value="none">none</SelectItem>
                </SelectContent>
              </Select>
            </div>
            <div>
              <Label>Subnet (optional)</Label>
              <Input value={subnet} onChange={(e) => setSubnet(e.target.value)} placeholder="172.20.0.0/16" />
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
              Containers attached to this network will be disconnected.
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
