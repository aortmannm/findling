# Security

## Reporting a vulnerability

Please report security problems privately through GitHub: on the repository
page, **Security → Report a vulnerability**. Don't open a public issue. You'll
get an answer within a week; fixes for confirmed issues are released as soon as
they are ready, with credit if you want it.

## The security model

Recallo holds a searchable copy of private data, so it is built to stay on your
own network:

- **Not for the internet.** Recallo is meant for a LAN or a VPN such as
  Tailscale. Don't expose its port publicly.
- **Access token.** Set `RECALLO_ACCESS_TOKEN` as soon as anything but the host
  itself can reach Recallo. Without it, anyone who reaches the port can search
  everything. The setup API can be switched off with `setup_enabled = false`.
  - Use a long random value: `openssl rand -hex 32`.
  - Beyond localhost, reach Recallo only over HTTPS (for example a Tailscale
    `*.ts.net` certificate). Over plain HTTP the token travels readable.
  - The server compares it in constant time (`hmac.compare_digest`). Every
    `/api/v1` call needs `Authorization: Bearer <token>`, except `health`,
    `hooks/*` (own per-source secret) and `offline/model/*` (public model
    weights).
  - The web app keeps the token in the browser's `localStorage` (key
    `recallo.token`, readable by scripts on Recallo's origin only) and sends it
    as that header; it is not a cookie. Document text is never rendered as HTML
    except the search highlights, which keeps other scripts off that origin.
  - **Rotate it** by putting a new value into `.env` and restarting
    (`docker compose up -d`). Every browser then asks for the new token once.
- **Read-only connectors.** Connectors refuse write requests, and each should
  use a dedicated read-only account. Tokens belong in `.env`, never in
  `recallo.toml` or the repository.
- **No secret stores.** There is no connector for password managers, by design.
- **Webhooks** need a per-source `webhook_secret`.
- **The phone copy** (offline bundle and kept files) is as sensitive as the
  index. It is stored in the browser's storage for the Recallo origin and is not
  encrypted at rest yet.
