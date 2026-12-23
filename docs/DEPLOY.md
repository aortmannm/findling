# Running Seekloft for real

Seekloft listens on `127.0.0.1:8080` by default. To use it from your phone, pick
one of these. Either way, sign in with an account; on the internet, also turn on
two-factor codes ([SECURITY.md](../SECURITY.md)).

## On your home network over plain HTTP

The simplest start: Seekloft on a server in your LAN, opened as
`http://<server>:8080`. In `.env`:

```sh
PUBLISH_ADDRESS=0.0.0.0                    # reachable from other devices in the LAN
SEEKLOFT_AUTH__ALLOW_INSECURE_HTTP=true     # only if you choose a password in the wizard
```

Passwords then travel unencrypted inside your network, which is acceptable only
on a network you trust; with "no login" in the wizard the second line isn't
needed. Two things need HTTPS and stay off until you add it: the offline copy on
the phone (browsers run service workers only on HTTPS) and the `Secure` cookie
flag. Don't forward this port to the internet; add HTTPS first (below).

## Behind Nginx Proxy Manager

Add a proxy host for your domain that forwards to `http://<seekloft-host>:8080`,
request a Let's Encrypt certificate and enable "Force SSL". Nginx Proxy Manager
sends `X-Forwarded-For` and `X-Forwarded-Proto`; tell Seekloft to trust it and
drop the plain-HTTP allowance:

```sh
SEEKLOFT_AUTH__TRUSTED_PROXIES=["<address of the proxy host>"]
# SEEKLOFT_AUTH__ALLOW_INSECURE_HTTP=true   (remove)
```

## On the internet, behind Caddy (automatic HTTPS)

Point a DNS name at your server, open ports 80 and 443, and run Caddy next to
Seekloft. `Caddyfile`:

```
seekloft.example.com {
    reverse_proxy 127.0.0.1:8080
}
```

Caddy gets and renews the certificate and sets `X-Forwarded-For` and
`X-Forwarded-Proto`. Tell Seekloft to trust it, in `.env`:

```sh
SEEKLOFT_AUTH__TRUSTED_PROXIES=["<gateway address>"]   # see below
SEEKLOFT_AUTH__REQUIRE_2FA_FOR_ADMINS=true
```

### Trusting a proxy on the same host

Seekloft runs in a container, so requests from a proxy on the same host reach it from
the Docker network's gateway, not from `127.0.0.1`. Once the stack is running, look
the address up, put it in `.env` and run `docker compose up -d` again:

```sh
docker network inspect seekloft_default --format '{{(index .IPAM.Config 0).Gateway}}'
```

If sign-in is refused with "Passwords are only sent over HTTPS" although you use
HTTPS, this address is wrong; it can change when the Docker network is recreated
(`docker compose down`). Keep `PUBLISH_ADDRESS=127.0.0.1`, so only this machine can
reach the port the proxy uses.

If Caddy runs in Docker on the same compose network, use its container network
instead (its subnet in CIDR form, e.g. `["192.0.2.0/24"]` with your own range) and publish Seekloft only on that network.
Traefik, nginx and others work the same way: terminate TLS, forward
`X-Forwarded-For` and `X-Forwarded-Proto`, list the proxy in `trusted_proxies`.

## Only through a VPN

- **Tailscale:** `tailscale serve --bg https / http://127.0.0.1:8080` gives the
  instance a `https://<machine>.<tailnet>.ts.net` address with a trusted
  certificate, reachable only from your tailnet. Add the Docker gateway to
  `SEEKLOFT_AUTH__TRUSTED_PROXIES`
  ([Trusting a proxy on the same host](#trusting-a-proxy-on-the-same-host)).
- **WireGuard or another VPN without HTTPS:** set `PUBLISH_ADDRESS` to the VPN
  interface's address and `SEEKLOFT_AUTH__ALLOW_INSECURE_HTTP=true`, because the
  VPN already encrypts the traffic. The offline PWA needs HTTPS, though; browsers
  only run its service worker on HTTPS or localhost.

## No login inside a VPN

If only you can reach Seekloft (a home network, a VPN), the first-start wizard
also offers **no login**. Anyone who can reach the address then sees everything,
so don't combine it with a public address. By default it answers only private
networks (loopback, RFC 1918, CGNAT/Tailscale, IPv6 ULA and link-local), so a port
opened by mistake doesn't expose it. Behind a reverse proxy, list the proxy in
`auth.trusted_proxies`, or every request through it is refused. To choose the
networks yourself, set in `config/seekloft.toml`:

```toml
[auth]
open_networks = ["127.0.0.0/8", "10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10"]  # privacy:allow
# or, for everyone who can reach it: open_networks = ["0.0.0.0/0", "::/0"]
```

## Hardening

- Mount your `connectors/` folder read-only once you have written your
  connectors: `- ./connectors:/connectors:ro` in `compose.yaml`. Scaffolding
  (`seekloft connector new --local`) then needs the writable mount again.
- Keep `config/` read-only (the default): Seekloft never writes its own config.

## The image

`compose.yaml` runs the published image `ghcr.io/aortmannm/seekloft` (amd64 and
arm64), by default `latest`, the newest release. To stay on one release, set it in
`.env`:

```sh
SEEKLOFT_VERSION=0.5.0
```

To build the image from your checkout instead (to run `main` or your own changes),
add `compose.build.yaml`, which builds and runs `seekloft:local`:

```sh
docker compose -f compose.yaml -f compose.build.yaml up -d --build
```

To make that the default for every `docker compose` command, set
`COMPOSE_FILE=compose.yaml:compose.build.yaml` in `.env`.

## Where the data lives

With the bundled `compose.yaml`, everything stays in folders next to it:

| Folder | Mounted at | Holds |
|---|---|---|
| `data/` | `/data` in `seekloft` | accounts (`auth.sqlite`), sync state, saved sources, offline copies, the built-in model |
| `meili/` | `/meili_data` in `seekloft-meilisearch` | the search index |
| `config/` | `/config` (read-only) | `seekloft.toml` |
| `connectors/` | `/connectors` | your own connectors |
| `ollama/` | `/root/.ollama` in `seekloft-ollama` | Ollama's models (`--profile ollama` only) |

To keep one elsewhere (another disk, say), set `SEEKLOFT_DATA_PATH`,
`MEILI_DATA_PATH` or `OLLAMA_MODELS_PATH` in `.env`. Seekloft runs as user
10001; the one-shot `seekloft-data-permissions` container hands `data/` to that
user before Seekloft starts, so a fresh clone works without a `chown`.

## Backups

Back up `data/auth.sqlite` (accounts, two-factor secrets, API tokens) and your
`config/` and `.env`. Everything else (`state.sqlite`, `meili/`, models) is
rebuilt by a full sync.

Updates migrate the databases at start. Back up `auth.sqlite` before updating:
a newer Seekloft's database can't be opened by an older one, so going back means
restoring the backup. An update that changes the index's document format empties
the index and syncs every source again in full; search fills up as it goes.

## Upgrading

To update, get the new `compose.yaml` (`git pull`, or copy it over the old one)
and run `docker compose pull && docker compose up -d`. If you build the image
yourself ([The image](#the-image)), run the build command from there instead.
The data folders above are a
stable contract: an update never moves them, and a test fails if `compose.yaml`
changes one. Your `.env`, `config/` and `data/` stay as they are, and the
Meilisearch limits (`MEILI_MAX_INDEXING_MEMORY`, `MEILI_MAX_INDEXING_THREADS`)
keep their values.

**Meilisearch version bumps.** A Meilisearch image only opens an index written by
its own version. `compose.yaml` sets `MEILI_UPGRADE_DB=true`, so the first start
of a newer image upgrades `./meili` in place (an `upgradeDatabase` task; search
keeps working meanwhile) and later starts skip it. The upgrade is not atomic, so
stop the stack and copy `./meili` first (`docker compose down && cp -a meili
meili.bak`). If Meilisearch still won't start, the index can be rebuilt from the
sources: stop the stack, move `./meili` away, start it again and run
`docker compose exec seekloft seekloft sync --reindex`, which forgets what
`data/` remembers as indexed and syncs every source in full (accounts and settings
stay). A `compose.yaml` older
than this setting fails with "Your database version … is incompatible" until you
copy in the new file (or add `MEILI_UPGRADE_DB: "true"` yourself).
