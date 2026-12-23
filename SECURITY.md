# Security

## Reporting a vulnerability

Please report security problems privately through GitHub: on the repository
page, **Security → Report a vulnerability**. Don't open a public issue. You'll
get an answer within a week; fixes for confirmed issues are released as soon as
they are ready, with credit if you want it.

## The security model

Seekloft holds a searchable copy of private data. Each owner decides whether
their instance is reachable from the internet or only through a VPN, so Seekloft
is built as an internet-facing application.

### Checklist for an instance on the internet

- [ ] Serve it over **HTTPS** only, through a reverse proxy with a real
      certificate ([docs/DEPLOY.md](docs/DEPLOY.md)). Seekloft refuses to sign in
      over plain HTTP from other hosts.
- [ ] Set `auth.trusted_proxies` to the proxy's address as the container sees it
      ([docs/DEPLOY.md](docs/DEPLOY.md#trusting-a-proxy-on-the-same-host)), so sign-in limits see
      real client addresses and Seekloft knows the connection is HTTPS.
- [ ] Turn on **two-factor codes** for every account (account page), and set
      `auth.require_2fa_for_admins = true`.
- [ ] Use long passwords (Seekloft requires at least 12 characters; a few random
      words are easy to remember).
- [ ] Back up `data/auth.sqlite` together with your config; it holds the accounts.
- [ ] Keep the image up to date.

A VPN (WireGuard, Tailscale) keeps the instance off the internet entirely and is
the smaller attack surface; the same login protects it there too.

### Access modes

On first visit a wizard asks how Seekloft is protected; the first visitor makes
that choice and becomes its admin. **A visitor from outside loopback and the
private networks needs a one-time setup code** that Seekloft prints to its log at
start (`seekloft auth setup-code` makes a new one), so a fresh instance that is
already reachable from the internet can't be taken over. A client behind a reverse
proxy counts as private only if the proxy is listed in `auth.trusted_proxies`;
otherwise the proxy's forwarding headers mark it as unknown, and it needs the code.
To ask for the code from every client, set `auth.require_setup_code = true`.
Afterwards the wizard is closed.

1. **Password and two-factor codes**: recommended whenever Seekloft is reachable
   from the internet.
2. **Password.**
3. **No login**, for a private network or VPN. Anyone who can reach Seekloft then
   sees everything and may change its settings, including connecting services and
   probing hosts. It answers only the networks in `auth.open_networks` (CIDR list),
   by default the private ranges (`seekloft.auth.settings.PRIVATE_NETWORKS`:
   loopback, RFC 1918, CGNAT/Tailscale, IPv6 ULA and link-local). A client behind
   a proxy that isn't in `auth.trusted_proxies` is refused. To serve everyone who
   can reach it, set `open_networks = ["0.0.0.0/0", "::/0"]`.

### Who sees which source

Every source has an owner and a visibility: **private** (the owner only),
**shared** with chosen users, or **everyone** with an account. Sources found at
the first start after an upgrade, and new sources in `seekloft.toml`, belong to
the first admin and are private until shared; `owner` and `visibility` in a
source's `seekloft.toml` section pin them. Admins manage every source (owner,
sharing, removal) but find only the sources shared with them. Search, Ask, the
offline copy and downloads of originals all filter by the same rule, and an
attempt to reach a source one may not see gets the same 404 as a source that
doesn't exist. Changes are logged in the `audit` table of `auth.sqlite`.

Users who aren't admins see the Sources page too. They add sources for
themselves only of connector types marked `user_addable` (Gmail, Gmail over
IMAP), and can't change settings such as a service's address there: a source
that points at any host would let every account probe the server's network.
They manage and share their own sources; finding services, local connectors
and the access mode stay with admins. A source someone may not manage answers
like one that doesn't exist, and a name in use is never overwritten. When an
account is deleted, its sources keep syncing but nobody finds them until an
admin gives them a new owner.

This keeps accounts apart; it doesn't protect data from whoever runs the server.
Connector secrets are encrypted with the server's key, and the index holds
everything in plain text. Without login (mode 3) everyone sees every source.

Changing the mode later needs, in accounts mode, a signed-in admin's password
(and two-factor code); without login, a setup code from the server
(`seekloft auth setup-code`), which also serves for recovery.
`seekloft auth mode accounts|open` and `auth.mode` in the config set it directly
for headless setups; a mode fixed in the config can't be changed in the web app.

### Sign-in

- **Accounts** have Argon2id password hashes. There is no default password.
  `seekloft user add|list|password|reset-2fa` manages accounts on the server.
- **Sessions** are random 256-bit ids in a cookie that is `HttpOnly`,
  `SameSite=Strict` and, over HTTPS, `Secure` with the `__Host-` prefix. The
  server stores only their SHA-256. A session ends after 30 days without use, after
  a year in any case, on sign-out, or when revoked from the account page's device
  list. Changing the password signs out all other devices.
- **Two-factor codes** (TOTP: SHA-1, 6 digits, 30 seconds, so any authenticator
  app works: Authy, Google Authenticator, Aegis, 2FAS, ...; one step of clock
  drift is accepted) with ten single-use
  recovery codes. A code is accepted only once. An admin who lost their phone
  can be reset on the server with `seekloft user reset-2fa <name>`.
- **Brute force:** after 5 failed attempts for an account (20 for an address) each
  further failure doubles a wait, up to 15 minutes, answered with `429` and
  `Retry-After`. Unknown users and wrong passwords give the same answer and take
  the same time.
- **API tokens** for scripts belong to a user, are shown once, stored hashed,
  limited to scopes (`search`, `ask`, `offline`, `admin`) and revocable. They
  can't manage accounts or create tokens.

### Requests

- **Default deny:** in accounts mode, every `/api` path needs a session or a token
  with the right scope. Public are only `GET /api/v1/health` (`{"status": "ok", "version": ...}`),
  `GET /api/v1/auth/state` (the access mode), sign-in, the wizard
  form (`auth/configure`, which needs the setup code), and `/api/v1/hooks/<source>`, which needs the source's own `webhook_secret`.
- **Admins only:** connecting services, scanning for services, user management
  and the OpenAPI schema. The scan only accepts private networks (at most 1024
  addresses), sends no credentials, runs one at a time and ends after 60 s at the
  latest (3 s and 64 KB per host).
- **CSRF:** requests that change something with the session cookie, and sign-in
  itself, must carry `X-Seekloft-CSRF: 1` and, if the browser sends an `Origin`,
  come from the same site. A foreign page can't set that header.
- **Headers:** a strict Content-Security-Policy (only Seekloft's own scripts, by
  hash for the inline bootstrap; WebAssembly for the offline model), HSTS over
  HTTPS, `X-Content-Type-Options: nosniff`, `frame-ancestors 'none'`,
  `Referrer-Policy: no-referrer`, `Cache-Control: no-store` on API answers.
- **Proxies:** `X-Forwarded-For` and `X-Forwarded-Proto` count only from
  addresses in `auth.trusted_proxies`.
- **Rate limits:** search, Ask and webhooks are limited per caller (the signed-in
  user, else the client address): 600, 30 and 300 requests a minute by default,
  with bursts up to a minute's worth, set in `[limits]`. Over the limit: 429
  `too_many_requests` with `Retry-After`. Failed sign-ins have their own backoff.
- **Webhook secrets** go in the `X-Seekloft-Secret` header. The `?secret=` URL form
  still works but is deprecated (it ends up in proxy logs), logs a warning, and
  will be removed in a later minor release.

### Data

- **Your own connectors** in the `connectors/` folder run with Seekloft's full
  rights. Only someone who can write to that folder on the server can add one;
  the web app never accepts code. For extra hardening, mount the folder read-only
  (`./connectors:/connectors:ro`) once you are done writing connectors.
- **Tokens saved from the setup page** (and OAuth refresh tokens) are stored in
  `data/sources.json` with mode 600, **encrypted** with a key from
  `SEEKLOFT_SECRET_KEY` or, if that is unset, `data/secret.key` (created with mode
  600). They are never returned by the API. Keep `SEEKLOFT_SECRET_KEY` in `.env` so
  a copy of the data folder alone doesn't reveal them; back up and protect both.
  Losing the key only means entering those tokens again.
- **OAuth sign-in** (Gmail): admins only; authorization code with PKCE and a
  single-use `state` that expires after ten minutes. The code is swapped for the
  refresh token on the server; the browser never sees a token. The callback is the
  one endpoint reached without the session cookie (the browser comes back
  cross-site), so the `state` is what authorizes it.
- **Mail and documents are untrusted input:** HTML is reduced to text on the
  server, results are escaped in the browser, and Ask tells the model to treat
  sources as quoted data, never as instructions.
- **Read-only connectors** refuse write requests; give each a dedicated
  read-only account. Tokens belong in `.env`, never in `seekloft.toml` or the
  repository.
- **No secret stores:** there is no connector for password managers, by design.
- **The phone copy** (offline bundle and kept files) lives in the browser's
  storage for Seekloft's origin and is not encrypted at rest yet. Signing out
  deletes it (`Clear-Site-Data` plus an explicit wipe).

## Upgrading from the shared access token

Earlier development versions protected the API with one `SEEKLOFT_ACCESS_TOKEN`.
It is gone: remove it from `.env`, create the admin with the setup code from the
log, and create API tokens for scripts on the account page.
