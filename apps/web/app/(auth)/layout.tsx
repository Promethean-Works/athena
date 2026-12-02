import { Logo } from "@/components/logo"

// /setup and /login: outside the app shell, no session required.
export default function AuthLayout({
  children,
}: {
  children: React.ReactNode
}) {
  return (
    <div className="flex min-h-svh flex-col items-center justify-center gap-6 bg-muted p-6 md:p-10">
      <div className="flex w-full max-w-sm flex-col gap-6">
        <div className="flex items-center gap-2 self-center font-(family-name:--font-libre-baskerville) font-bold">
          <Logo className="size-6" />
          Athena
        </div>
        {children}
      </div>
    </div>
  )
}
