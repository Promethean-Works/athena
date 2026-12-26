# Remote access and HTTPS

By default Athena listens on your local network (port 8420, plain HTTP). Don't forward that port to the internet. Use one of the options below.

## Remote access with a tunnel

A tunnel makes Athena reachable from outside without opening a port on your router. Turn on **Remote access** in **Settings → Remote access** and pick a provider:

- **Cloudflare Tunnel:** see [Cloudflare](#cloudflare) below.
- **Tailscale Funnel:** uses your tailnet. The host must be logged in with `tailscale up`, and Funnel must be allowed in the Tailscale admin console.
- **ngrok:** needs an auth token. The free plan has limits.

Turning remote access off, or switching provider, stops the tunnel. You can't switch provider while you're connected through the tunnel; turning it off is allowed and disconnects you.

Tunnels are off by default, admin-only, and their tokens are stored encrypted. Putting Athena on the internet means your sign-in page is public: use a long password.

> A Cloudflare quick tunnel was tested for real. Named tunnels, ngrok, Tailscale and Windows were not.

### Cloudflare

Choose the kind of address:

- **Quick tunnel:** a temporary `trycloudflare.com` address, no account needed. It changes every time the tunnel starts.
- **Your own domain:** fixed addresses on a domain in your Cloudflare account. Two cards appear:
  1. **Your domain:** save an API token (Cloudflare Tunnel, DNS and Access edit, Zone read), pick the domain and choose **Create tunnel and start**. Athena gets `athena.<your domain>`. A base domain such as `macos` puts it at `athena.macos.example.com` (needs Cloudflare's paid Advanced Certificate Manager) or `athena-macos.example.com` (free).
  2. **App subdomains:** the apps on the internet, with links to open or remove each. **Publish every app** gives each app its own address; it asks for your allowed emails unless you turn that off. **Custom mapping** gives any local address its own name (for example `hermes` for `http://localhost:9119`). If something fails, **Try again** retries it.

Taking an email off the list removes its access; if Cloudflare can't be reached, Athena keeps trying. Start on boot never changes a `cloudflared` service you installed yourself.

## HTTPS

![HTTPS settings](images/settings-https.png)

In **Settings → HTTPS** choose a mode. Changes apply right away without a restart.

- **Off:** plain HTTP on port 8420. Passwords and files cross the network unencrypted.
- **Self-signed:** Athena makes its own certificate authority (CA). Trust it once on each device and browsers show a padlock with no warning. It works on your home network with no domain.
- **Let's Encrypt:** a free certificate every browser trusts, for a domain you own that points at this server. It renews automatically.
- **Custom:** upload your own certificate and private key (PEM format). Athena serves them as they are, with no automatic renewal.

HTTPS is served on port 8443 in addition to HTTP. If you lock yourself out, run `athena https off` on the server and restart Athena.

> Let's Encrypt, Cloudflare and trusting the local CA on real devices haven't been verified on real hosts yet.
