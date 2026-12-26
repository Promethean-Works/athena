import { TunnelCard } from "@/components/settings/tunnel-card"
import { TunnelPortsCard } from "@/components/settings/tunnel-ports-card"

export default function TunnelSettingsPage() {
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <TunnelCard />
      <TunnelPortsCard />
    </div>
  )
}
