# Connectors

A connector turns one service into a stream of `Item`s. It only reads.

## Contract

Everything a connector author needs is in `seekloft.sdk`. A complete connector:

```python
from collections.abc import Iterator
from datetime import datetime

from seekloft.sdk import Checkpoint, Connector, Delete, HttpConnectorConfig, Item


# HttpConnectorConfig brings url, token, timeout, poll_interval, ...
class NotesConfig(HttpConnectorConfig):
    tag: str | None = None  # your own settings, validated by Pydantic


class NotesConnector(Connector[NotesConfig]):
    name = "notes"
    Config = NotesConfig

    def full_sync(self) -> Iterator[Item | Checkpoint]:
        latest = ""
        # self.http: read-only client with auth, retries and rate limit
        for note in self.http.paginate("/api/notes/"):
            latest = max(latest, note["modified"])
            yield self._item(note)
        yield Checkpoint(latest)

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        latest = cursor
        for note in self.http.paginate("/api/notes/", params={"modified_after": cursor}):
            latest = max(latest, note["modified"])
            yield self._item(note)
        yield Checkpoint(latest)

    def _item(self, note: dict) -> Item:
        return Item(
            id=str(note["id"]),
            kind="note",
            title=note["title"],
            text=note["body"],
            url=f"{self.config.url}/notes/{note['id']}",
            updated=datetime.fromisoformat(note["modified"]),
        )
```

| Part | Required | What it does |
|---|---|---|
| `name`, `Config` | yes | Connector type and its settings model. Each field becomes a key under `[connectors.<source>]` |
| `title` | no | The service's name as people write it (`"Home Assistant"`). Default: `name` in words. Shown wherever a source kept the type's name |
| `full_sync()` | yes | Yields every item, then a `Checkpoint` for `changes()`. Items the full sync no longer yields are removed from the index (reconcile) |
| `changes(cursor)` | yes | Yields what changed since `cursor` (`Item` for new or edited, `Delete(id)` for removed), then a `Checkpoint` with the new cursor. A service that can't report deletions yields none; the daily full sync catches them |
| `health()` | no | Default: `GET /` on `config.url` must succeed |
| `handle_webhook(payload)` | no | Turns a webhook call into changes |
| `original(item_id, extra)` + `has_originals = True` | no | Downloads the item's file, so the PWA can keep it offline |
| `estimated_total()` | no | How many items a full sync will yield, for the progress display |
| `public_url_hint()` | no | The service's own public address, offered as `public_url` on the setup page |
| `app_url(url)` + `android_package` | no | Opens results in the service's Android app (e.g. `homeassistant://navigate/<path>`); the web link stays the fallback |
| `detect(http)` + `default_ports` | no | Recognises the service without credentials, for discovery on the setup page |
| `auth()` | no | Default: `Authorization: Bearer <token>`. Return `HeaderAuth(token, "Token")` and the like for other schemes |
| `Bookmark` + `resume_full_sync(position)` | no | For huge first syncs (a mailbox): yield `Bookmark(position)` every few hundred items; after a restart Seekloft calls `resume_full_sync()` with the last one instead of starting over |
| `Reconcile(ids)` in `changes()` | no | Every id the service has now; Seekloft removes the rest. For services that list ids cheaply but can't report deletions |
| `raise CursorExpiredError` in `changes()` | no | The service refused the cursor (an expired sync token); Seekloft runs a full sync |
| `full_sync_every` | no | Seconds between routine full syncs (default a day); `None` when `changes()` reports every deletion |
| `user_addable` | no | `True` lets users who aren't admins add a source of this type for themselves. Only for a service at a fixed address (a cloud mailbox); a setting that points Seekloft at any host would let every user probe the server's network |
| `admin_only_settings` | no | Settings users who aren't admins can't change; they keep their defaults (e.g. `{"api_url", "token_url"}` for Gmail). Hidden from those users' setup form |
| `sensitive` | no | `True` for private data such as mail: the Sources page asks before such a source is shared with everyone |
| `oauth = OAuthSpec(...)` | no | Sign-in with OAuth 2 (code + PKCE) on the setup page; the refresh token lands in a config field, encrypted. Use `RefreshTokenAuth` for the HTTP client. See `connectors/gmail.py` |

**Services that can only list everything.** Subclass `SnapshotConnector` instead and
implement one method, `snapshot()`, that yields every item. Seekloft fingerprints
each item (everything but `updated`) and turns the next snapshot into exactly the
upserts and deletions that happened. Mealie, Home Assistant, Immich, Homepage and
the Markdown folder connector work this way.

What the SDK gives you: `self.http` (read-only `HttpClient` with `get_json`,
`paginate`, `paginate_offset`, `paginate_token`, retries with backoff and `max_rate`),
`self.extract(data, filename=...)` (text from PDF, DOCX, text files, and Tika if
configured), `self.log`, cursor storage, scheduling, chunking, embedding and indexing.

`Item` fields: `id` (stable inside the source), `kind`, `title`, `text` (plain,
already extracted), `url` (deep link; `None` only for a connector that sets
`links_optional = True` because its links come from a setting the owner may leave
empty, like the IMAP webmail address), `updated` (timezone-aware; when the item
last changed, used to notice changes), `tags`, `extra` (small filterable
metadata), `keywords` (short words that say what the item is or who it is from when
the title may not, like a document's correspondent and type; keyword search weighs
them right after the title), and optionally `date` (timezone-aware; when the thing itself happened:
a document's date, a mail's `Date` header, the first day of a photo album). Set
`date` only when the service knows it; search falls back to `updated`, and a
connector without any time puts the Unix epoch in `updated` and leaves `date`
`None`, so no 1970 date is shown. The search's time filter uses the same date,
so an item without one (no `date`, epoch `updated`) counts as undated and is
hidden while a time range is active unless the user shows undated items. The source name comes from the config
section, so one connector type can run twice (two Nextcloud accounts).

How a result shows its type is derived when results leave the API, never stored,
so it improves without a re-sync. A file's format wins ("PDF", "Spreadsheet",
"Markdown note"), otherwise `kind` in words ("Recipe", "To-do list"). Help it with
these generic `extra` keys where the service knows them:

| `extra` key | Example | Shown as |
|---|---|---|
| `mime` or `mime_type` | `application/pdf` | the format (wins over the name) |
| `filename` or `path` | `/Docs/Lease.pdf` | the format, from the extension (the title is tried last) |
| `document_type` | `Invoice` | after the format: "PDF · Invoice" |

The table lives in `app/seekloft/display.py` (the web app mirrors it for the
offline copy); `tests/display_types.json` holds the cases both must agree on.

Rules:

- `url` must open the item itself, not a list or a search page. Build it from
  `config.url`; when a source sets `public_url` (`HttpConnectorConfig`), Seekloft
  swaps that prefix as results leave the API, so links open the public address
  and changing it needs no re-index.
- `id` must be stable across renames where the service allows it (Paperless
  document id, Nextcloud file id), so a rename is an update, not delete + add.
- Large binaries are never stored in the index. The connector extracts text and
  links to the original.
- Only read. The HTTP client refuses every method but GET, HEAD, OPTIONS,
  PROPFIND and REPORT; an endpoint that reads via POST (search, GraphQL) goes
  through `http.post_readonly()`, so it is visible in review.
- Credentials come from the config file or environment, never from code.

## Writing a connector

For a connector that stays on your own server, see
[LOCAL_CONNECTORS.md](LOCAL_CONNECTORS.md): no pull request, no package, no
rebuild. The steps below are for connectors that go into Seekloft itself.


Goal: a contributor who knows the service's API writes a working connector in
an afternoon. What you write versus what Seekloft does for you:

| You write | Seekloft provides |
|---|---|
| A config model (Pydantic): URL, token, filters | Setup page, validation and docs generated from it; the common settings `poll_interval`, `max_age_days` and `webhook_secret` |
| `full_sync()`: yield `Item`s | Chunking, embedding, indexing, offline bundle |
| `changes(cursor)`: yield changes since the cursor | Cursor storage, scheduling, retries, backoff |
| The deep link for each item | Link check in the conformance tests |
| A fake of the service's API for tests | The conformance test suite |

Every source has `max_age_days`: the sync engine leaves out items whose `date` (else
`updated`) is older, so a connector needs no code for it. If the service can filter by
date, apply it in `full_sync()` too (the Gmail connector adds `after:` to its
query), so old items aren't even fetched.

Steps:

1. `uv run seekloft connector new <name>` creates
   `app/seekloft/connectors/<name>.py`, a fake of the service in
   `tests/fakes/<name>.py`, `tests/connectors/test_<name>.py` and
   `docs/connectors/<name>.md`. The generated code is a working connector for an
   imaginary notes API, and its tests pass from the start.
2. Replace the endpoints and fields with the real service's, in the connector
   and in the fake (`seekloft.testing.FakeService`, routes via `@route`).
3. Run `uv run pytest tests/connectors/test_<name>.py` until it's green. The
   test class subclasses `seekloft.testing.ConnectorConformance`, which checks
   the contract: items with titles, unique and stable ids, a working deep link
   per item (unless `links_optional`), no 1970 `date`, no write requests, incremental changes (add, edit, delete) and an
   empty change set when nothing changed. Set `reports_deletes = False` if the
   service can't report deletions, and list the paths of read-only `POST`
   endpoints (search, template rendering) in `readonly_posts`.
4. Open a PR, or publish it as your own package with a `seekloft.connectors`
   entry point.

**Migration note (`date`, connector API):** `Item.date` is new and optional, so
existing connectors keep working unchanged; set it where the service has a real
date. The index stores it as a filterable, sortable `date` (Unix seconds,
`date` else `updated`), so an update re-indexes once (`INDEX_SCHEMA` 2).

**Migration note (`url` may be `None`, connector API and REST API):** `Item.url`
is `str | None` now. Connectors keep working unchanged; only one that sets
`links_optional = True` may yield `None`, and the conformance suite checks that.
Such a connector can also override `link(item_id, url, extra)`, which gives the
link shown for an indexed item, so a changed setting applies without a re-index.
Code that reads items or the API (`hits[].url`, `/api/v1/ask` sources, offline
bundle items) must handle `null`: show the result without a link.

**Migration note (rename):** the package was called `findling`, and `recallo` before
that. Connectors that import `findling.sdk` or `recallo.sdk`, or register an old
`….connectors` entry point, keep working for a deprecation period, with a warning on
import; change them to `seekloft`.

## Built-in and planned connectors

✅ marks a built-in connector; the others are planned.

| Connector | API | Live updates | Notes |
|---|---|---|---|
| `paperless` ✅ | REST `/api/documents/` (OCR text in `content`) | Workflow webhook action on add/update; poll `modified__gt` as fallback | Read-only user with view permissions. [Setup](connectors/paperless.md) |
| `nextcloud` ✅ | WebDAV `PROPFIND` for files (Notes, Deck, CalDAV/CardDAV later) | Poll the root folder's ETag; only changed folders are re-listed | App password of a read-only user; skip media (photos belong to Immich). [Setup](connectors/nextcloud.md) |
| `mealie` ✅ | REST `/api/recipes` | Poll the list, fetch changed recipes | API token. [Setup](connectors/mealie.md) |
| `homeassistant` ✅ | REST: states, automation config, template (areas), `todo.get_items` | Poll every 5 min, diff of config only (states ignored) | Long-lived token; indexes config, not state history. [Setup](connectors/homeassistant.md) |
| `immich` ✅ | REST: albums (own and shared), people | Poll, diff | API key; photo content search stays with Immich's smart search. [Setup](connectors/immich.md) |
| `dawarich` | REST (visits, places) | Poll | |
| `bambuddy` | REST (print archive) | Poll | |
| `homepage` ✅ | `/api/services`, `/api/bookmarks`, or `services.yaml`/`bookmarks.yaml` | Poll, diff | Makes "open Paperless" a search result; nested groups, proxy sign-in, never widget secrets. [Setup](connectors/homepage.md) |
| `gmail` ✅ | Gmail API (`gmail.readonly`) with the owner's own OAuth client | History feed (`historyId`); full resync if it expired | All mail and attachments, resumable first sync. [Setup](connectors/gmail.md) |
| `gmail_imap` ✅ | IMAP with an app password, read-only (`EXAMINE`, `BODY.PEEK`), Gmail's X-GM-* extensions | New UIDs + `CONDSTORE` label changes; id reconcile every few hours | Shares the read-only IMAP layer (`seekloft/mail/imap.py`) with `imap`. [Setup](connectors/gmail.md) |
| `imap` ✅ | Any IMAP server, read-only (`EXAMINE`, `BODY.PEEK`); folders by SPECIAL-USE | New UIDs per folder + `CONDSTORE` flag changes; UID reconcile every few hours | Results link to webmail via `link_template` (Roundcube, SOGo, ...), else no link. [Setup](connectors/imap.md) |
| `markdown` ✅ | A local folder of `.md` files | Poll file times (inotify later) | For runbooks and notes on disk; `link_template` gives the deep link. [Setup](connectors/markdown.md) |

## Discovery ("auto-connect")

Every service needs its own token, so connecting can't be fully automatic. The
setup page does the rest:

1. **Scan** hosts or a private network (pre-filled with the /24 of the admin's
   own device, at most 1024 addresses). A quick TCP check per port comes first;
   on open ports each connector's optional `detect()` recognises its service
   from an anonymous request (`default_ports` says where to look). No
   credentials are sent and nothing is changed. One scan runs at a time, in the
   background (`POST /api/v1/discover/jobs`, then poll `GET …/jobs/<id>` for
   progress, `DELETE` to cancel), and it has hard limits: 60 s in total, 3 s per
   host, 64 KB per answer, so a device that streams forever can't hold it up.
2. Found services are remembered on the server and listed as **Found, not
   connected** with a **Set up** button (URL filled in) until they are connected
   or dismissed; a later scan marks ones it no longer sees as "not seen recently".
3. A token is **tested** with the connector's `health()`, and the page shows the
   `seekloft.toml` section to paste.
