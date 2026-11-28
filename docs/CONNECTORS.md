# Connectors

A connector turns one service into a stream of `Item`s. It only reads.

## Contract

```python
class Connector(Protocol):
    name: str                       # "paperless"
    def full_sync(self) -> Iterator[Item]: ...
    def changes(self, cursor: str | None) -> tuple[Iterator[Change], str]: ...
    def handle_webhook(self, payload: dict) -> Iterator[Change]: ...   # optional
    def health(self) -> Health: ...

@dataclass
class Item:
    source: str          # connector name
    id: str              # stable id inside the source
    kind: str            # "document", "file", "note", "recipe", "entity", ...
    title: str
    text: str            # plain text, already extracted
    url: str             # deep link that opens the item in its own app
    updated: datetime
    tags: list[str]
    extra: dict          # small, filterable metadata

Change = Upsert(Item) | Delete(source, id)
```

Rules:

- `url` must open the item itself, not a list or a search page.
- `id` must be stable across renames where the service allows it (Paperless
  document id, Nextcloud file id), so a rename is an update, not delete + add.
- Large binaries are never stored in the index. The connector extracts text and
  links to the original.
- Credentials come from the config file or environment, never from code.

## Writing a connector

Goal: a contributor who knows the service's API writes a working connector in
an afternoon. What you write versus what Recallo does for you:

| You write | Recallo provides |
|---|---|
| A config model (Pydantic): URL, token, filters | Setup page, validation and docs generated from it |
| `full_sync()`: yield `Item`s | Chunking, embedding, indexing, offline bundle |
| `changes(cursor)`: yield changes since the cursor | Cursor storage, scheduling, retries, backoff |
| The deep link for each item | Link check in the conformance tests |
| A fake of the service's API for tests | The conformance test suite |

Steps:

1. `recallo connector new <name>` scaffolds the module, the fake, the tests
   and a docs page.
2. Fill in the config model and the two sync methods.
3. Run the conformance suite until it's green.
4. Open a PR, or publish it as your own package with a `recallo.connectors`
   entry point.

## Planned connectors

| Connector | API | Live updates | Notes |
|---|---|---|---|
| `paperless` | REST `/api/documents/` (OCR text in `content`) | Workflow webhook action on add/update; poll `modified__gt` as fallback | Read-only user with view permissions |
| `nextcloud` | WebDAV for files, OCS for Notes/Deck, CalDAV/CardDAV | `webhook_listeners` app, or poll the activity API / ETags | App password of a read-only user; skip media (photos belong to Immich) |
| `keep` | `gkeepapi` (unofficial) or Google Takeout import | Poll every few minutes (`sync` is incremental) | The fragile one; Takeout import is the fallback |
| `mealie` | REST `/api/recipes` | Poll `updatedAt` | API token |
| `homeassistant` | REST + WebSocket (registries, `todo.get_items`) | WebSocket subscription | Long-lived token; index config, not state history |
| `immich` | REST (albums, people, places) | Poll | Photo content search is delegated to Immich's own smart search and shown as a result group |
| `dawarich` | REST (visits, places) | Poll | |
| `bambuddy` | REST (print archive) | Poll | |
| `homepage` | `services.yaml` / API | Poll | Makes "open Paperless" a search result |
| `markdown` | A local folder of `.md` files | inotify | For runbooks and notes on disk |

## Discovery ("auto-connect")

Every service needs its own token, so connecting can't be fully automatic. The
plan is a setup page that:

1. probes a list of hosts (or reads Homepage's `services.yaml`) for known
   services by their health/version endpoints,
2. shows what it found,
3. asks for a token per service and tests it with `health()`.
