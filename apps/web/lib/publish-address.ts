/** What follows an app's name in its public address (the server's `Settings.host`). */
export function addressSuffix(domain: string, base: string, format: string) {
  if (!base) return `.${domain}`
  return `${format === "dash" ? "-" : "."}${base}.${domain}`
}
