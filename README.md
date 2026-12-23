<h1>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/seekloft-lockup-dark.svg">
    <img src="docs/assets/seekloft-lockup.svg" alt="Seekloft" height="64">
  </picture>
</h1>

**Find anything you keep in your self-hosted services, from one search box, even offline.**

Seekloft indexes your own services (documents, files, mail, notes, recipes,
smart-home config, photo albums and more) into one local search index. You can
search in one language and find items written in another, with a link that opens
each one in the service it lives in. Searching for "fork settings" finds your note
"Federgabel Einstellungen".

> **Status:** early (0.x), but released and usable. The connectors marked *ready*
> below, hybrid search, accounts, the offline copy, the Android app and "Ask" work.
> A minor release may still contain breaking changes; the
> [changelog](CHANGELOG.md) marks them. Next steps: [docs/ROADMAP.md](docs/ROADMAP.md).

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/search-desktop-dark.png">
    <img src="docs/images/search-desktop-light.png" alt="Searching for 'contract' finds German and English contracts, with a cited answer next to the results" width="640">
  </picture>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/images/search-phone-dark.png">
    <img src="docs/images/search-phone-light.png" alt="The same search on a phone" width="200">
  </picture>
</p>
<p align="center"><sub>Screenshots use invented data.</sub></p>

## Principles

- **Self-hosted.** Everything (the index, the built-in embedding model, the
  optional LLM) runs on your own hardware. No cloud API is required. You decide
  whether your instance is reachable from the internet (behind HTTPS, with
  accounts and optional two-factor codes) or only through your VPN.
- **Sources stay where they are.** Seekloft only reads. It never moves, edits or
  deletes anything in a connected service. Hits link back to the original (IMAP
  mail only if you configure a webmail link).
- **Fast first, clever second.** Search is hybrid: keyword and typo-tolerant
  matching plus multilingual semantic vectors, answering as you type. An LLM is
  optional and never sits in the search path.
- **Live.** Connectors poll for changes, so new items usually show up within
  minutes. Paperless-ngx can also call a webhook, which takes seconds.
- **Offline on the phone.** The web app is an installable PWA that keeps a
  compact copy of the index on the device, so you can still search when the
  phone has no connection. This needs HTTPS.
- **No secrets.** Password managers and other secret stores are never indexed,
  by design.

## Connectors

| Service | What gets indexed | Status |
|---|---|---|
| Paperless-ngx | Documents with OCR text, tags, correspondent, type | ready |
| Nextcloud | Files by name, and by content for PDF, Word (.docx) and text; other formats with the `tika` profile | ready |
| Mealie | Recipes with ingredients and steps | ready |
| Home Assistant | Entities, areas, automations, scripts, scenes, to-do lists | ready |
| Immich | Albums and named people, not the photos themselves; photo search stays in Immich | ready |
| Homepage | Your services and bookmarks, as quick links | ready |
| Markdown folder | Runbooks and notes on disk | ready |
| Gmail | All mail with attachments, via the Gmail API or IMAP ([setup](docs/connectors/gmail.md)) | ready |
| Mail (IMAP) | Any IMAP server's mail with attachments; links into Roundcube, SOGo and other webmail ([setup](docs/connectors/imap.md)) | ready |
| Dawarich | Visits and places | planned |
| Bambuddy | Print archive, 3D models | planned |

Your own connector for a service only you run goes into the `connectors/` folder
and is loaded without a rebuild: [write one in 10 minutes](docs/LOCAL_CONNECTORS.md).
Adding a connector means writing one small Python class (about 50 lines for a simple service); the SDK handles HTTP, retries, cursors, extraction and indexing. See
[docs/CONNECTORS.md](docs/CONNECTORS.md).

## How it works

```
 services ──► connectors ──► chunk + embed ─────────► search index ◄── web app / PWA
              (webhook or                                     │                │
               incremental poll)                              └── offline bundle ──► phone (IndexedDB)
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Running it

You need Docker with Compose 2.24 or newer.

```sh
git clone https://github.com/aortmannm/seekloft.git && cd seekloft
cp .env.example .env                      # then set MEILI_MASTER_KEY in it (openssl rand -hex 32)
cp seekloft.example.toml config/seekloft.toml
docker compose up -d                      # Seekloft + Meilisearch, CPU only
```

This downloads the published image (`ghcr.io/aortmannm/seekloft`, amd64 and arm64).
Optional extras:

```sh
docker compose --profile ollama up -d     # plus Ollama for a GPU and "Ask"
docker compose --profile tika up -d       # plus Apache Tika for more formats and OCR
```

Then open `http://127.0.0.1:8080`: the first visitor chooses how Seekloft is
protected (password and two-factor codes, password only, or no login for a private
network or VPN) and becomes its admin. From outside your private networks the
wizard asks for a one-time setup code from the log (`docker compose logs seekloft`).

**Passwords need HTTPS.** To set one over plain `http://127.0.0.1:8080`, first
uncomment `SEEKLOFT_AUTH__ALLOW_INSECURE_HTTP=true` in `.env` and run
`docker compose up -d` again (inside Docker, Seekloft can't tell your own machine
from others). To reach Seekloft from your phone, put it behind HTTPS
(a reverse proxy with Let's Encrypt, or Tailscale): [docs/DEPLOY.md](docs/DEPLOY.md).
Turn on two-factor codes on the account page if it faces the internet; see
[SECURITY.md](SECURITY.md).

For "Ask" (an answer written from your own items, with links to each source),
start the `ollama` profile, pull a chat model and set the `SEEKLOFT_ANSWERER__*`
lines in `.env`.

As admin, open **Sources** (`/setup/`) to find services on your network, test a token and
**save** the source: it starts syncing at once, and the token stays on the
server (`data/sources.json`, mode 600, encrypted), never shown again. Prefer files? The
page also shows the section for `config/seekloft.toml`.

Each source is private to whoever added it until they share it ("Sharing" on
the Sources page: chosen people or everyone). Other accounts can add their own
mailbox there, which nobody else finds unless they share it.

No GPU and no model server needed: a small multilingual embedding model runs
inside Seekloft. It is downloaded once at the first start, together with a smaller
one for the phone's offline copy (about 500 MB in total). The web app listens on
`127.0.0.1:8080` by default; `/api/v1/status` shows the index and every source.

`docker compose pull && docker compose up -d` updates Seekloft. To pin a release or
build the image yourself, see [docs/DEPLOY.md](docs/DEPLOY.md#the-image).

## Android app

On Android you can install Seekloft as a web app from the browser, but then result
links open in a tab inside Seekloft, and a web page can't reach the phone's default
browser. The small Android app in [`android/`](android/) fixes that: it shows Seekloft
in a WebView, keeps Seekloft's own pages inside, and hands every other link to
Android, which opens your default browser (or the app that claims the link) without
asking. Results with their own app, such as Home Assistant, open in that app.

- **Install:** download `seekloft-X.Y.Z.apk` from the
  [GitHub releases](https://github.com/aortmannm/seekloft/releases) and open it on
  the phone (allow installing from your browser or file manager when Android asks).
  Releases are signed with the same key, so a newer APK installs over the old one.
  The app is a thin shell around your server's web app, so most updates arrive with
  the server and need no new APK.
- **Debug builds:** every CI run also builds an unsigned debug APK (artifact
  `seekloft-android-debug`). Each is signed with a throwaway key, so it can't
  update a release install or an older debug build: uninstall first, which signs
  you out and removes the offline copy.
- **First run:** enter your server's address. Over plain `http` the app warns that
  passwords and results travel unencrypted. To change the address later,
  long-press the app icon → *Change server*.
- **Default browser:** links go to the browser set under Settings → Apps → Default
  apps → Browser app. Without one, Android asks each time.
- The offline copy needs HTTPS, as in the browser (a service worker requires it).
  Files kept offline open in the phone's viewer.
- **Gmail results:** Gmail's mobile web page ignores links to a single conversation
  and shows the inbox. Turn on *Desktop site* for mail.google.com in your phone's
  browser (the browser remembers it), and Gmail results open the right email.

## Development

```sh
uv sync                                   # Python 3.13, dependencies, dev tools
git config core.hooksPath .githooks       # privacy guard and checks before each commit
tools/check.sh                            # what CI runs: privacy guard, ruff, mypy, tests
uv run seekloft connector new <name>       # start a connector (see docs/CONNECTORS.md)
cd web && npm ci && npm run dev           # web app on :5173, talks to the API on :8080
cd android && gradle testDebugUnitTest assembleDebug   # Android app: JDK 17, Android SDK, Gradle 8.11
```

## Contributing and security

Connectors are the best way to help; see [CONTRIBUTING.md](CONTRIBUTING.md).
Please report vulnerabilities privately as described in [SECURITY.md](SECURITY.md).

## The name

Seekloft was called Findling until version 0.2.3. Existing installations keep working:
[Upgrading from Findling or Recallo](docs/DEPLOY.md#upgrading-from-findling-or-recallo).

## License

MIT. See [LICENSE](LICENSE).
