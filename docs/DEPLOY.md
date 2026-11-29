# Running Recallo for real

Recallo listens on `127.0.0.1:8080` by default. To use it from your phone, pick
one of these. Either way, sign in with an account; on the internet, also turn on
two-factor codes ([SECURITY.md](../SECURITY.md)).

## On the internet, behind Caddy (automatic HTTPS)

Point a DNS name at your server, open ports 80 and 443, and run Caddy next to
Recallo. `Caddyfile`:

```
recallo.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Caddy gets and renews the certificate and sets `X-Forwarded-For` and
`X-Forwarded-Proto`. Tell Recallo to trust it, in `.env`:

```sh
RECALLO_AUTH__TRUSTED_PROXIES=["127.0.0.1"]
RECALLO_AUTH__REQUIRE_2FA_FOR_ADMINS=true
```

If Caddy runs in Docker on the same compose network, use its container network
instead (its subnet in CIDR form, e.g. `["192.0.2.0/24"]` with your own range) and publish Recallo only on that network.
Traefik, nginx and others work the same way: terminate TLS, forward
`X-Forwarded-For` and `X-Forwarded-Proto`, list the proxy in `trusted_proxies`.

## Only through a VPN

- **Tailscale:** `tailscale serve --bg https / http://127.0.0.1:8080` gives the
  instance a `https://<machine>.<tailnet>.ts.net` address with a trusted
  certificate, reachable only from your tailnet. Add
  `RECALLO_AUTH__TRUSTED_PROXIES=["127.0.0.1"]`.
- **WireGuard or another VPN without HTTPS:** set `PUBLISH_ADDRESS` to the VPN
  interface's address and `RECALLO_AUTH__ALLOW_INSECURE_HTTP=true`, because the
  VPN already encrypts the traffic. The offline PWA needs HTTPS, though; browsers
  only run its service worker on HTTPS or localhost.

## No login inside a VPN

If only you can reach Recallo (a home network, a VPN), the first-start wizard
also offers **no login**. Anyone who can reach the address then sees everything,
so don't combine it with a public address. To keep it to private networks even
if a port is opened by mistake, set in `config/recallo.toml`:

```toml
[auth]
open_networks = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"]  # privacy:allow
```

## Hardening

- Mount your `connectors/` folder read-only once you have written your
  connectors: `- ./connectors:/connectors:ro` in `compose.yaml`. Scaffolding
  (`recallo connector new --local`) then needs the writable mount again.
- Keep `config/` read-only (the default): Recallo never writes its own config.

## Backups

Back up `data/auth.sqlite` (accounts, two-factor secrets, API tokens) and your
`config/` and `.env`. Everything else (`state.sqlite`, the Meilisearch volume,
models) is rebuilt by a full sync.
