import { SettingsFileCard } from "@/components/settings/settings-file-card"
import { SystemForm } from "@/components/settings/system-form"
import { UpdatesCard } from "@/components/settings/updates-card"
import { WebDavCard } from "@/components/settings/webdav-card"

export default function SystemSettingsPage() {
  return (
    <div className="flex flex-col gap-4 md:gap-6">
      <SystemForm />
      <UpdatesCard />
      <WebDavCard />
      <SettingsFileCard />
    </div>
  )
}
