# Recallo

**Find anything you keep in your self-hosted services, from one search box, even offline.**

Recallo indexes your own services (documents, files, notes, recipes, smart-home
config, photos, location history and more) into one local search index. You type
in any language and get the right item back, with a link that opens it in the
service it lives in. Searching for "fork settings" finds your note
"Federgabel Einstellungen".

> **Status:** design phase. Nothing runs yet. See [docs/ROADMAP.md](docs/ROADMAP.md).

## Principles

- **Local only.** Everything (the index, the built-in embedding model, the optional LLM)
  runs on your own hardware. No cloud API is required, and the server is not
  meant to be exposed to the internet.
- **Sources stay where they are.** Recallo only reads. It never moves, edits or
  deletes anything in a connected service. Every hit links back to the original.
- **Fast first, clever second.** Search is hybrid: keyword and typo-tolerant
  matching plus multilingual semantic vectors, answering as you type. An LLM is
  optional and never sits in the search path.
- **Live.** Connectors use webhooks where a service offers them and cheap
  incremental polling where it doesn't, so new items show up in seconds to minutes.
- **Offline on the phone.** The web app is an installable PWA that keeps a
  compact copy of the index on the device, so you can still search when the
  phone has no connection.
- **No secrets.** Password managers and other secret stores are never indexed,
  by design.

## Planned connectors

| Service | What gets indexed |
|---|---|
| Paperless-ngx | Documents with OCR text, tags, correspondents |
| Nextcloud | Files (PDF, Office, text), Notes, Calendar, Contacts, Deck |
| Google Keep | Notes and lists (the one non-self-hosted source) |
| Mealie | Recipes |
| Home Assistant | Entities, areas, automations, scripts, to-do lists |
| Immich | Albums, people and places; photo search delegated to Immich |
| Dawarich | Visits and places |
| Bambuddy | Print archive, 3D models |
| Homepage | Your services themselves, as quick links |

Adding a connector means writing one small Python class (about 50 lines for a simple service); the SDK handles HTTP, retries, cursors, extraction and indexing. See
[docs/CONNECTORS.md](docs/CONNECTORS.md).

## How it works

```
 services ──► connectors ──► chunk + embed ─────────► search index ◄── web app / PWA
              (webhook or                                     │                │
               incremental poll)                              └── offline bundle ──► phone (IndexedDB)
```

Details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Running it (planned)

```sh
docker compose up -d                      # Recallo + Meilisearch, CPU only
docker compose --profile ollama up -d     # plus Ollama for a GPU and "Ask"
```

No GPU and no model server needed: a small multilingual embedding model runs
inside Recallo. Images for amd64 and arm64.

## License

MIT. See [LICENSE](LICENSE).
