# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/), and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.5.1] - 2026-12-24

### Fixed

- **Offline searches no longer wait for the server each time** (patch). Behind a VPN a
  phone claims to be online even in airplane mode, so every search waited 3 seconds for an
  answer. Now only the first one waits, 1.5 seconds, and the app checks in the background
  when the server is back.
- **The first offline search no longer builds the search index** (patch). The index is
  built in the background after a sync and kept on the device, also across restarts. It
  needs about a tenth of the memory; matches and ranking stay the same. After this update
  it is built once.
- **The time shown for an offline search is the time it took** (patch), including the
  wait for the server.

## [0.5.0] - 2026-12-23

### Added

- **`remaining` in `/api/v1/offline/bundle`** (minor): how many changes are still to
  fetch after the page.

### Fixed

- **The offline copy arrives without reopening the app** (patch). A download that hangs
  after a network change or a pause in the background is given up after 20 seconds
  without data and continued; before, it blocked every later sync until a restart.
- **The Offline page shows the download as it happens** (patch): the item count rises
  with every page, with a progress bar and the number still to go.
- **The language model's progress no longer jumps to 100 % and back** (patch). On a new
  device its download also waits for the first sync of the items.

## [0.4.0] - 2026-12-23

### Removed

- **The names from before the rename** (minor, **BREAKING** for installs from before
  0.3.0). `FINDLING_*` and `RECALLO_*` variables, `findling.toml` and `recallo.toml`,
  the old commands, imports, entry-point groups, webhook headers, session cookies and
  CSRF headers no longer work, and an index called `findling` or `recallo` is no longer
  picked up. **Migration:** rename them to their `seekloft` twins first; for the index,
  set `[index] index_name` to the old name or run `seekloft sync --reindex`.

### Changed

- **The Android app has a new app id**, `io.github.aortmannm.seekloft` (minor,
  **BREAKING**). Android treats it as a different app: install it, sign in, then
  uninstall the old one.
- **Browsers and phones store their data under new names** (minor). They download the
  offline copy and the language model once more. Notes changed offline and not synced
  yet are left behind, so open the old version online once before updating.

## [0.3.1] - 2026-12-23

### Changed

- **New logo for the new name** (patch): a house whose round attic window is a
  magnifier. It replaces the boulder in the web app, the browser and phone icons, the
  Android app and the docs. Android's single-colour themed icon now shows the
  magnifier too.

## [0.3.0] - 2026-12-23

### Changed

- **Findling is now called Seekloft** (minor, **BREAKING** for the containers). The
  image is `ghcr.io/aortmannm/seekloft`, and the compose project, service and
  containers are called `seekloft`. **Migration:** run `docker compose down` with the
  old `compose.yaml` before you copy in the new one; the data folders stay the same.
  The package, command, `SEEKLOFT_*` variables, `seekloft.toml`, entry-point groups,
  headers and the apps use the new name too. The Findling and Recallo names of these
  are still accepted for a deprecation period, no re-index is needed, and nobody is
  signed out. See "Upgrading from Findling or Recallo" in docs/DEPLOY.md.
- **`compose.yaml` runs the published image** (minor) instead of building one:
  `ghcr.io/aortmannm/seekloft`, `latest` or the release in `SEEKLOFT_VERSION`.
  Update with `docker compose pull && docker compose up -d`. To keep building from
  your checkout, add the new `compose.build.yaml` (docs/DEPLOY.md, "The image").

### Fixed

- **Setup docs that didn't work in Docker** (patch). A password on plain
  `http://127.0.0.1:8080` needs `SEEKLOFT_AUTH__ALLOW_INSECURE_HTTP=true`, and a proxy
  on the same host has to be trusted by the Docker gateway's address, not `127.0.0.1`.

## [0.2.3] - 2026-12-23

### Fixed

- **A time range without a query lists every item in it** (patch). Each page showed
  at most three hits, because the limit for hits found only by meaning
  (`search.max_semantic`) was applied to the listing, and the totals were too high.

## [0.2.2] - 2026-12-21

### Fixed

- **The arm64 container image builds again** (patch). The web app is now built
  natively on the build machine instead of under arm64 emulation, where Node
  crashed with "illegal instruction". The output is the same static files.

## [0.2.1] - 2026-12-21

Tagged but never published: its arm64 image failed to build. Use 0.2.2, which
contains these changes.

### Changed

- **Less memory for the built-in embedder** (patch). `batch_size` now defaults to 1
  instead of 16: a batch is padded to its longest chunk, so on a CPU smaller batches
  index faster and ONNX no longer keeps the memory of the largest batch (peak about
  0.5 GB lower). The phone's offline model is unloaded once every item has its
  vector and loads again when new items arrive (about 0.6 GB less while idle). Set
  `[embedder] batch_size` to keep the old value.

### Fixed

- **Multi-select checkboxes keep every ticked value** (patch). Ticking a second
  scope for a new API token (or a second user in a source's sharing panel)
  replaced the first instead of adding to it.

## [0.2.0] - 2026-12-14

### Added

- **Better ranking for documents and bills** (minor). Keyword search now treats
  Rechnung, invoice, bill, Quittung, receipt, Beleg and Kassenbon as the same word
  (`[index] synonyms` changes the list). A Paperless document is found by its
  correspondent and document type (new `Item.keywords` field for connectors). Hits
  with equal scores list the sources with the fewest of them first, so one archived
  document is no longer buried among a sender's mails. No re-index: synonyms apply at
  start, and Paperless documents get their keywords with the next daily full sync
  (now: `findling sync paperless --full`), without new embeddings.

- **Progress bar for the offline language model** (minor). The 235 MB download
  shows how far it is, in percent.
- **Every search hit has a score from 0 to 1** (minor). `score` in
  `/api/v1/search` was Meilisearch's raw score and could be null; it is now always a
  number from 0 to 1 that never rises down the list, also from one page to the next
  (later pages come from a keyword-only query and used to score higher). The new
  `explain=true` parameter adds each hit's `score_details` for debugging.
- **Match score on each search result** (minor). Each hit shows how well it fits
  the search, as a percentage with a small bar (e.g. "92%"), from the server's
  `score` or the offline copy's own ranking. Hits from older servers without a
  score show none; date listings without a query show none. Account → Appearance
  turns it off for this browser.

### Changed

- **Image and service updates** (patch). The image builds on Python 3.13 and Node 26;
  `compose.yaml` moves to Meilisearch v1.60, Apache Tika 4.3, Ollama 0.40.21 and
  busybox 1.38. Meilisearch now starts with `MEILI_UPGRADE_DB=true`, which upgrades an
  existing `./meili` index in place on the first start; copy in the new
  `compose.yaml` before updating, or Meilisearch refuses the old index. Back up
  `./meili` first (see "Upgrading" in docs/DEPLOY.md).
- **Meilisearch v1.60.1, Ollama 0.40.22** (patch). Bug-fix releases. Meilisearch fixes
  a ranking-rule threshold that dropped relevant hits. A v1.60.0 index opens without
  migration; `MEILI_UPGRADE_DB=true` covers it as before.

### Fixed

- **Mail sources sync again on Python 3.13** (patch). Since the image moved to
  Python 3.13, every incremental sync of a Gmail (IMAP) or IMAP source failed with
  "too many values to unpack": newer imaplib accepts only a message set and the items
  in `UID FETCH`, so the CONDSTORE `CHANGEDSINCE` modifier now goes through
  `xatom`. Development and CI use Python 3.13 as well (`.python-version`), and a
  test runs the IMAP layer against the real imaplib.
- **Quick note titles are no longer lost** (patch). After "New note", the title field
  emptied only once the note was saved on the device, so a next title typed in that
  moment was wiped. The field now clears at once. The notes e2e tests run in CI.
- **Plain text from Tika 4** (patch). Tika 4 returns Markdown from `/tika`, so the
  index got `#` headings and escaped numbers; Findling now reads `/tika/text` and falls
  back to `/tika` on Tika 3.
- **Notes fit on narrow screens** (patch). On a phone, the Notes page was wider
  than the screen and scrolled sideways. The note title bar wraps, cards shrink
  to the screen, and long words or links in items break onto the next line.
- **Cards no longer grow wider than a narrow screen** (patch). A control that
  can't shrink, such as the theme picker at 320 px, pushed the rest of its card
  past the edge.
- **Python dependency updates** (patch). fastapi 0.166.0, pydantic-settings
  2.16.4, pypdf 7.3.1, cryptography 51.0.1, types-pyyaml 6.0.12.20261206.
- **Web dependency updates** (patch). @sveltejs/kit 3.5.2, svelte 5.61.0,
  vite 8.4.3, @sveltejs/vite-plugin-svelte 7.3.3, svelte-check 4.8.0,
  @biomejs/biome 2.6.11, @fontsource-variable/inter 5.3.2, @types/node 22.20.8.

- **The offline copy downloads once, not twice** (patch). On start, the first sync
  and the first reconnect each began a sync, and both fetched every page of the
  copy. A sync asked for while one runs now joins it. During a first sync, the
  Offline page says the copy is being fetched instead of "connect a service first".
- **"Try again" for the offline language model really tries again** (patch). A
  failed download was remembered until the app restarted, so the button did
  nothing. The Offline page now also shows why the download failed.

## [0.1.1] - 2026-12-11

### Added

- **Android app** (minor). `android/` is a small native app that wraps Findling in a
  WebView. Findling's own pages stay inside it; every other result link goes to
  Android, which opens the system default browser (or the app that claims the link)
  without a picker, something an installed web app can't do. Results with their own
  app (Home Assistant) open in that app. It asks for the server address on first run
  (long-press the icon to change it) and warns before connecting over plain http.
  Offline-copy files open in the phone's viewer. Each release attaches a signed
  `findling-X.Y.Z.apk` (its version follows `pyproject.toml`); CI builds a debug APK.

### Deprecated

- **`web_app` connector setting** (minor). Ignored and hidden from setup; the
  browser hands links to installed web apps itself. Configs that set it still load.
  Hits no longer carry an `app` with `android_package: null`.

### Fixed

- **Search no longer falls back to the offline copy while online** (patch). Every
  keystroke aborts the previous search, and that abort marked the server as
  unreachable, so the next searches ran on the phone's local copy (slow, "You're
  offline" banner). A search right after opening the app did the same before the
  first health check answered. Only real network failures count now.
- **Gmail results open in the browser** (patch). They briefly named Gmail's
  Android app, which refuses `mail.google.com` links, so Chrome showed the web
  fallback inside Findling.

## [0.1.0] - 2026-12-04

### Added

- **Scroll buttons and mouse drag for the source filter row.** When the pills
  don't fit, a round arrow button appears on each side that hides more (keyboard
  reachable; it scrolls most of a row width), and a mouse can drag the row
  sideways. A drag doesn't click the pill it started on.
- **Rate limits** on `/api/v1/search`, `/api/v1/ask` and `/api/v1/hooks/*`, per
  signed-in user or client address, set in `[limits]` (600, 30 and 300 a minute by
  default, bursts up to a minute's worth; 0 turns one off). Over the limit: 429
  `too_many_requests` with `Retry-After`.
- **Project hygiene:** a Code of Conduct (Contributor Covenant 2.1), Dependabot
  (Python, npm, Docker, Compose and Actions; weekly, grouped), a gitleaks scan of the
  whole history in CI, and the Dockerfile's base images pinned by digest.
- **Strict Semantic Versioning.** `pyproject.toml` holds the one version (plain
  `MAJOR.MINOR.PATCH`; now `0.1.0`, the first release once tagged); the web app,
  the API and the image follow it, and a test checks they agree.
  [docs/RELEASING.md](docs/RELEASING.md) says what counts as breaking and how to
  release. A `release` workflow runs only for `vX.Y.Z` tags: it checks the tag
  against the version and pushes a multi-arch image to GHCR as `X.Y.Z`, `X.Y`,
  `X` and `latest`. The image carries `org.opencontainers.image.*` labels.
- docs/API.md documents search paging (`offset`, `has_more`, `totals`).
- **Back to top.** Once the results are scrolled more than a screen down, a round
  button at the bottom right (above the phone tab bar) scrolls back up, smoothly
  unless reduced motion is set, and puts the cursor in the search box.
- **End of the result list.** Under the results the web app now says what is
  happening: a spinner with "Loading more…" while the next page comes, "That's
  all · N results" (noting the offline copy when it answered) at the end, and
  "Couldn't load more · Retry" when a page failed. The footer keeps its height
  between states and is announced to screen readers.
- **Time-range filter.** `/api/v1/search` and `/api/v1/ask` take `from` and `to`
  (a date for its whole day in UTC, or a date and time with an offset) and
  `undated`. The range applies to an item's date (its own, else when it last
  changed); items without a date are hidden while a range is active unless
  `undated=true`. An empty `q` with a range lists the items in it, newest first.
  The search answers with the `filters` it applied. The web app has a time chip
  next to the source filters (last 7 or 30 days, this or last year, earlier
  years, custom days, a switch for undated items, a bottom sheet on phones), Ask
  uses the active filters, the offline search applies them too, and the search
  state lives in the URL, so back, reload and bookmarks keep it.
- **`imap` connector: mail from any IMAP server.** Every folder but Junk,
  Trash and Drafts (or the folders you name), with attachments, read-only and
  without marking anything read; resumable first sync, new mail and (with
  CONDSTORE) flag changes, deletions by a UID pass every few hours. An optional
  `link_template` opens results in your webmail, with `{mailbox}`, `{uid}` and
  `{message_id}` (URL-encoded); it is checked at start. Examples for Roundcube
  and SOGo are in docs/connectors/imap.md.
- Results without a link: such a hit's title is plain text, marked "no link".
- `Connector.link(item_id, url, extra)` (optional): the link shown for an indexed
  item, so a connector whose links come from a setting applies a change at once.
- **Search results beyond the first 20.** `/api/v1/search` takes an `offset`
  and returns `has_more`, plus `totals` (matching items per source over all
  pages), `total` and `total_is_lower_bound`. The source filters show the real
  counts instead of the hits of the first page, and scrolling to the end of
  the list loads the next page for the active filter.
- **Private and shared sources.** Every source now has an owner and a
  visibility: private, shared with chosen users, or everyone with an account.
  Search, Ask, the offline copy and originals only include sources the caller
  may see; admins manage all sources but find only what is shared with them.
  `PUT /api/v1/sources/{name}/access` sets it (owners and admins), and
  `/api/v1/status` shows owner and visibility. In `findling.toml`, `owner` and
  `visibility` in a source's section pin them.
- **Users add their own sources and share them.** Every account sees the
  Sources page. Users who aren't admins add sources of connector types marked
  `user_addable` (Gmail, Gmail over IMAP), sign in with OAuth themselves, and
  choose who finds them; admins also change a source's owner. New API scope
  `sources` and `GET /api/v1/users` (user names, for sharing).
- **Connector API (additive):** `user_addable`, `admin_only_settings` and
  `sensitive` class attributes; see docs/CONNECTORS.md.
- **Homepage connector, complete.** Nested service groups (in id, tags and
  text), `siteMonitor`/`ping` host names as searchable text, basic auth or an
  extra header for a proxy in front of Homepage (stored encrypted), and a
  `config_dir` mode that reads `services.yaml`/`bookmarks.yaml` from a mounted
  folder. A Host refused by `HOMEPAGE_ALLOWED_HOSTS`, a 401 or a sign-in page
  now give a message that says what to change. Widget settings and
  `user:password@` parts of URLs never reach the index.

### Changed

- **Deprecated:** the webhook secret in the URL (`?secret=`). Send the
  `X-Findling-Secret` header; the URL form logs a warning and will be removed in a
  later minor release.
- **New screenshots** in the README, in the Findling look, light and dark, desktop
  and phone. `npm run screenshots` in `web/` regenerates them from invented demo
  data with Playwright, so each release can refresh them.
- **Homepage settings:** `url` is optional now (set it or `config_dir`), and the
  HTTP-service settings that never applied to Homepage (`token`, `max_rate`,
  `public_url`, `web_app`) are gone; remove them from a `[connectors.homepage]`
  section if you had set them.

- **Upgrade note: existing sources become private.** On the first start, every
  source belongs to the first admin and only that account finds its items until
  it is shared (`PUT /api/v1/sources/{name}/access`, or `visibility =
  "everyone"` in `findling.toml`). Phones load their offline copy once more.
- **Offline bundle:** new fields `user` and `sources`; the epoch now changes
  when the sources a user may see change. A client must delete the copy when
  `user` differs from the one it stored, and ignore items of other sources.
- **Index plugins: `SearchQuery.visible` is required.** A backend must restrict
  every search (keyword and vector) to these sources, intersected with
  `filters.sources`; an empty set finds nothing. `SearchQuery.allowed_sources()` gives
  the resulting list.
- **Index plugins: `SearchQuery.sources` is now `SearchQuery.filters`**, a
  `SearchFilters` with `sources`, `date_from`, `date_to` (inclusive, timezone-aware)
  and `include_undated`, plus `SearchQuery.newest_first` for an empty query.
  Migration for a backend: read `query.filters.sources` instead of
  `query.sources`, and apply the date range to the stored item date (undated
  items only pass a range with `include_undated`).
- **`Item.url` may be `None`** (connector API) for connectors that set
  `links_optional = True`; the REST API's `hits[].url`, the Ask sources and
  offline bundle items may then be `null`. Every other connector still links
  every item, and the conformance suite checks it. Clients: show such a result
  without a link. See the migration note in docs/CONNECTORS.md.
- **Index plugins: `Index.search()` returns `SearchResults`** (the page of hits,
  per-source totals, whether they are lower bounds, whether more follow)
  instead of a list of hits, and `SearchQuery` has an `offset`. Migration for a
  backend: return `SearchResults(hits=...)`, slicing at `offset`; totals are
  optional.

- **Index plugins: `Index.flush()` is replaced by `Index.send(source)`.** It
  sends one source's buffered writes and returns a function that waits for
  them. Migration for a backend: buffer per source (or not at all) and return
  a waiter; a backend without buffering can return `lambda: None`.

### Fixed

- A phone whose offline copy was made by an app version before private sources could
  stay empty for good ("Nothing to keep offline yet") while the browser showed the
  copy: the app dropped the old copy and then applied only the server's delta. It now
  fetches the copy anew in that case, and every device refetches its copy once after
  the update.
- **Source list on phones.** The Sharing, Edit and Remove buttons and the sync
  switch took the whole row on a narrow screen, so a source's status ("Synced …",
  "Only you", errors) shrank to one letter per line. Rows now keep the name and the
  switch on the first line, the status at full width under the name, and the
  buttons on their own line; lists at least 600px wide still show one line per
  source. The "Found, not connected" rows wrap their buttons the same way.
- The source chips and the time chip line up again on desktop: the row no longer
  shows a scrollbar under the chips (the wheel and the edge fade still scroll and
  hint), and both use one chip height. The result count reads "40 of 45" again
  instead of "40 of45".
- **Endless requests at the end of the result list.** A search such as a
  domain name made the web app ask for the same page again and again: the
  hybrid ranking left out keyword matches that the counts included, and hits
  found by both keyword and meaning were taken for meaning-only hits and
  dropped. Pages after the first now list the remaining keyword matches, a
  hit is meaning-only only if no word matched, and the web app never asks for
  the same page twice and stops at an empty page.
- **Updating with the new `compose.yaml` keeps an install's data.** Since the
  rename to Findling, the bundled file stored data in named volumes whose names
  had changed, so copying it onto an existing install started with an empty
  index and no accounts or sources. It now mounts the folders next to it again
  (`data/`, `meili/`, `config/`, `connectors/`, and `ollama/` for the Ollama
  profile), a test keeps those paths from moving, and a one-shot
  `findling-data-permissions` container makes `data/` writable for Findling.
  Upgrade: an install that used these folders only stops its old containers
  first (`docker compose down`); one that used named volumes copies them into
  the folders once. See "Upgrading" in docs/DEPLOY.md. The Meilisearch limits
  are unchanged. `FINDLING_DATA_VOLUME`, `MEILI_DATA_VOLUME` and
  `OLLAMA_MODELS_VOLUME` are replaced by `FINDLING_DATA_PATH`,
  `MEILI_DATA_PATH` and `OLLAMA_MODELS_PATH`.
- The source filter row on the search page scrolls with a mouse wheel and
  shows a thin scrollbar on desktop; before, pills that didn't fit could not
  be reached without a touch screen or trackpad.
- **The app starts without stalling.** Opening it with a large offline copy
  (for example during a mail import) blocked the page for one to three seconds
  while the copy's search index was built; the index is now built only when an
  offline search needs it, in small chunks. The service worker serves hashed
  build files from its cache instead of asking the network about each one, the
  server sends long cache headers and gzips the web app, and the Sources tab no
  longer appears a moment after the rest of the navigation.
- **Sync rate and time left are right after a restart.** A resumed full sync
  divided every item already done by the time since the restart, so it showed
  far too high a rate and too short a time left. The rate now counts only items
  finished in the last five minutes, and neither is shown for the first 30 s.
- **A large import no longer stalls other sources, or itself, on the index.**
  The write buffer was shared by every source, so each 60-second incremental
  sync of another source sent the import's half-full buffer as tiny tasks and
  waited for them. Now each source has its own buffer and waits only for its
  own writes. An import also waited for each batch to be applied before it
  embedded the next one; now the index applies one batch while the next is
  embedded, batches are 1,000 items, and a bookmark is stored once the writes
  before it are confirmed.

- **Search and the web app stay responsive while a large sync runs.** Syncing
  runs in the same Python process as the API, and its Python work held the GIL
  long enough to add tens of milliseconds to every request, and over 100 ms
  whenever a batch of index writes was encoded. Each document is now encoded
  once when it is buffered and a batch is joined from the parts, and the
  interpreter hands the GIL over every 1 ms instead of 5 ms while syncing runs
  in the background. The offline copy's bundle and queue queries use new
  indexes (state schema version 2), so a phone fetching updates no longer reads
  past every item still waiting for its vector. Older versions refuse a state
  database upgraded to version 2.

- **A mailbox with big mail no longer runs Findling out of memory.** The IMAP
  connector fetched 50 whole messages in one request, so a few mails with large
  attachments took gigabytes at once (seen as an OOM crash loop on a 4 GB box).
  Now bodies are fetched in groups of at most 16 MB, a message above the new
  Gmail setting `max_message_mb` (default 25) is indexed by its headers only and
  never downloaded, an attachment above `max_attachment_mb` is never decoded, and
  no further attachments are read once a message has 200,000 characters of
  text. The API connector asks for labels and size first, so excluded mail
  (spam, trash, `exclude_labels`) isn't downloaded at all; that is two requests
  per indexed message instead of one.

### Added

- **A large import can run in the background.** `ingest.full_sync_share` (default
  1.0) lets a full sync spend only that share of its time indexing and pause for
  the rest, so a first import of a big mailbox leaves CPU for everything else;
  incremental syncs and webhooks never pause. Every source gets `max_age_days`
  to index only recent items (e.g. three years of mail); the Gmail API connector
  doesn't even fetch older mail, and the progress estimate counts only what it
  will import. Mail already imports newest first, so recent mail is searchable
  early.

### Changed

- **The built-in model now runs with int8 weights.** Same retrieval quality on
  the EN/DE benchmark (recall@1 0.89, MRR 0.927 vs 0.932), a third of the CPU
  time per chunk, half the query time and 0.7 instead of 1.8 GB of memory; the
  download shrinks from 1.1 GB to 0.28 GB. Embedding is most of what indexing
  costs, so a large import takes about a third as long. Existing installations
  re-index once on the next start, as the model changed. To keep the float32
  model, set `[embedder] model =
  "sentence-transformers/paraphrase-multilingual-mpnet-base-v2"`.
- **Mail is indexed without quoted replies and signatures.** A reply carried the
  whole thread before it, so a long thread was embedded over and over (ten
  replies of 300 characters each held 16,500 characters of text; now 3,000) and
  searches hit old quotes. Quoted text ("On … wrote:", "Am … schrieb …:",
  Outlook's "From:/Sent:" block, `> …` lines) and a short signature after `-- `
  are now cut; forwarded mail stays whole. HTML mail also loses its hidden
  preview text, link-only lines and unsubscribe footers. Set the Gmail setting
  `strip_quotes = false` to keep quotes. Mail indexed before keeps its old text
  until it changes; `findling sync --full <source>` redoes it. `exclude_labels` now documents
  `"Promotions"` and `"Social"` for skipping those inbox tabs.

- **The offline copy no longer slows down indexing.** Every indexed item was also
  embedded right away by the offline copy's second model, one item per call, so
  an import ran two models and held both in memory. Indexing now only queues the
  item; its vector is computed in batches of 64 once no sync is running (and at
  the end of `findling sync`), and the item enters the phone's bundle with it.
  The second model isn't loaded until then. New `offline.max_age_days` keeps only
  items from the last N days in the copy.

- **Index writes go out in batches, and only confirmed writes count.** Syncing
  sent one request (and often one delete) per item to Meilisearch and never
  checked whether it was applied, so a failed write went unnoticed and the item
  was never retried. Now up to 1,000 chunks go out per request, surplus chunks of
  changed items are cut in one delete, at most 4 writes queue in Meilisearch, and
  requests are retried on connection errors and 5xx answers. An item is recorded
  as indexed only once Meilisearch has applied its batch; a failed batch stops
  the sync with an error and is redone by the next one. On 1,000 invented mails
  the index path went from 22 to 65 mails/s, with half the Meilisearch CPU. The
  default `index.timeout` rises from 10 to 30 s. For index plugins, `Index` gains
  a `flush()` method (a backend that writes at once implements it as a no-op).
  `compose.yaml` caps Meilisearch's indexing at 1 GiB and 2 threads by default
  (`MEILI_MAX_INDEXING_MEMORY`, `MEILI_MAX_INDEXING_THREADS` in `.env`).

- **One error shape for the API (breaking for API clients).** Every error is now
  `{"error": {"code": "<stable_code>", "message": "..."}}` instead of
  `{"detail": "..."}`, including validation errors, unknown paths and the sign-in
  check. Branch on `code` (listed in docs/API.md), never on the message. Migration:
  read `error.message` where you read `detail`; a two-factor prompt is
  `code == "totp_required"`, a second network scan is `scan_running`.
- **The built-in model no longer takes over every CPU.** It counted the host's
  CPUs, so in a container or LXC limited to 4 of 12 cores it ran 12 threads per
  model and kept all cores busy while indexing. It now counts the CPUs the process
  may really use (CPU affinity and the cgroup quota), takes about half of them and
  leaves at least one for search. ONNX threads sleep instead of spinning when idle,
  the offline copy's second model runs on one thread, and the default
  `embedder.batch_size` drops from 32 to 16 to use less memory. Set
  `embedder.threads` to choose the count yourself.
- **No more "Search by meaning" switch.** Online search was always keyword plus
  meaning; the switch only fetched the 235 MB model for searching the offline copy
  by meaning, and its place in the sidebar suggested otherwise. The installed app
  now fetches that model by itself (not over mobile data or data saver), a browser
  tab offers "Download now" on the Kept offline page, and offline search matches
  keywords until the model is there. The sidebar only shows the offline copy's size.
- **Recallo is now called Findling.** Package, command, `FINDLING_*` environment
  variables, `findling.toml`, entry-point groups, headers and the web app use the
  new name. Existing installations keep working: old variables, `recallo.toml`, the
  `recallo` index and command, `import recallo`, old entry-point groups, headers and
  session cookies are still accepted, with a deprecation warning. See "Upgrading
  from Recallo" in docs/DEPLOY.md.
- **New logo**: a boulder with a coral magnifier ring. The web app header,
  favicon (follows light/dark), PWA icons (now with a maskable icon) and the
  apple-touch icon use it; source SVGs are in `docs/assets/`, made by
  `tools/build-logo.py`. The PWA theme colour is now the logo's granite.
- **The logo's coral is the app's accent**, replacing teal: selected navigation,
  focus rings, primary buttons, switches and links, in shades that meet WCAG AA
  (light #cc3d1e, dark #ff7a5c). Neutrals follow the logo's granite greys, the
  error red moves towards crimson so it stays distinct from the accent, and quiet
  buttons are grey until hovered. The dark-mode stone is a little dimmer.

### Added

- **Item date.** Connectors can set `Item.date`, when the thing itself happened
  (document date, mail `Date` header), next to `updated`, which keeps noticing
  changes. The index stores it as a filterable, sortable `date` (else `updated`;
  none for items without any time, so Homepage entries no longer carry 1970), the
  search API and the offline copy return it, and results show it. Paperless (the
  document date), Gmail and Gmail IMAP (`Date` header), Immich albums (first day)
  and Markdown (`date:` in front matter) fill it in. The index schema goes to 2, so
  the first start after the update re-indexes everything.
- **Schema versions for safe upgrades.** `state.sqlite` and `auth.sqlite` carry
  a `PRAGMA user_version` and apply an ordered list of migrations at start, in one
  transaction; existing files are adopted as version 1, and a file from a newer
  Findling is refused with a message. The index records an `index_schema`; when an
  update bumps it, the index is rebuilt by a full sync. The offline bundle has a
  `format` that is part of its epoch, so phones fetch their copy anew when it changes.
- Gmail connectors: `gmail` signs in with your own Google OAuth client (read-only
  scope, PKCE, refresh token kept on the server) and follows Gmail's history feed;
  `gmail_imap` uses an app password and reads All Mail strictly read-only. Both
  index all mail with attachments (size limit, default 5 MB), skip Spam and Trash
  and open the thread in Gmail. Setup guide: docs/connectors/gmail.md.
- Connector SDK: `Bookmark` and `resume_full_sync()` make long first syncs
  resumable; `Reconcile` in `changes()`, `CursorExpiredError`, `full_sync_every`,
  `OAuthSpec` with `RefreshTokenAuth`, and `HttpClient.paginate_token()`. The
  conformance suite checks resuming from a bookmark.

### Security

- **A fresh instance can't be taken over from the internet.** The first-start
  wizard needs no setup code only from loopback or a private network; anyone else
  needs the one-time code Findling prints to its log at start. A client behind a
  reverse proxy that isn't in `auth.trusted_proxies` counts as unknown (and no
  longer as `local`), so it needs the code too. `auth.require_setup_code = true`
  still asks every client for it.
- **No-login mode answers private networks only by default.** `auth.open_networks`
  now defaults to the private ranges instead of everyone. To keep serving everyone
  who can reach Findling, set `open_networks = ["0.0.0.0/0", "::/0"]`; behind a
  reverse proxy, list it in `auth.trusted_proxies`. An empty list or an entry that
  isn't a network is now a config error.
- Secrets saved from the Sources page are encrypted at rest (`FINDLING_SECRET_KEY`
  or `data/secret.key`); existing plain-text ones are encrypted at the next start.
- Ask tells the answer model that sources are data, never instructions.

### Changed

- New web UI: design tokens with light and dark themes, a small component kit, and a
  responsive shell (sidebar on desktop, icon rail on tablets, bottom tabs on phones).
  Search shows one result list with source filters and the answer beside it on
  desktop. The setup page is now called Sources; kept originals and the offline copy
  moved to their own page, **Kept offline** (`/offline/`). New logo and app icons.
- Sources page: finding services runs as a background scan with a progress bar, results
  as they come in and a Cancel button; each syncing source shows a progress bar with
  rate and time left, and the desktop sidebar shows a short "Syncing …" line.
- Results read "Paperless · PDF · Invoice · 27 Aug 2026": source display names instead
  of ids (also in filters and answer sources), the file format instead of the
  connector's kind, and one date format in the browser's locale across the app.
- Theme switch: System (default), Light or Dark, under Account → Appearance and as a
  button in the sidebar and the phone's top bar. Kept in the browser and applied
  before the first paint, so there is no flash.

### Removed

- The `-cuda` image variant is no longer promised in ARCHITECTURE.md; it was
  never built.
- **Google Keep** is no longer listed as a planned connector: it has no
  official API outside Google Workspace.
- The shared `FINDLING_ACCESS_TOKEN` from development builds: sign in with an account and
  use per-user API tokens instead (see SECURITY.md).

### Added

- Search hits carry `type_label`, `file_type` and `doc_type` (e.g. "PDF" and
  "Invoice"), derived from what the index already stores, so no re-sync is needed;
  `kind` stays as it was. Sources in `/api/v1/status` carry a display `label`, and
  connectors may set a `title` ("Home Assistant").
- Connector SDK (`findling.sdk`): `Connector` base class, `Item`/`Delete`/`Checkpoint`,
  read-only HTTP client with retries, backoff, rate limit and pagination helpers.
- `findling connector new <name>` scaffold and the `ConnectorConformance` test suite.
- Ingest: text extraction (text, PDF, DOCX, optional Apache Tika), chunking with
  hashing, an embedding cache so unchanged text is never embedded twice.
- Embedders: built-in `paraphrase-multilingual-mpnet-base-v2` on the CPU (default, chosen
  by the EN↔DE benchmark in docs/BENCHMARKS.md), Ollama, and any
  OpenAI-compatible server.
- Meilisearch index with hybrid keyword and vector search.
- Sync engine and scheduler: incremental syncs per connector, backoff on failure, a
  daily full sync that removes deleted items.
- Connectors: Paperless-ngx (with workflow webhooks), Nextcloud (WebDAV), Mealie, Home
  Assistant, Immich, Homepage and a Markdown folder. `SnapshotConnector` makes a
  connector for a list-only API one method.
- Offline PWA: installable, the app shell works offline, an IndexedDB copy of every
  item syncs by delta bundles, and searches run in the browser when the server is out
  of reach: keyword (MiniSearch) and, once switched on, by meaning with a small
  multilingual model served by Findling itself.
- "Keep offline": originals from Paperless, Nextcloud and Markdown folders are stored
  on the phone and open without a connection.
- "Ask": `/api/v1/ask` streams an answer from a local chat model (Ollama) that cites
  the items it used; the web app links each citation.
- At most 200,000 characters per item are indexed (`[ingest] max_text_chars`), so a
  huge file can't stall a sync for hours.
- Sources: **Edit** on a saved source opens its settings in the form. Secrets are
  never sent back to the browser; left empty, the stored one is kept
  (`GET /api/v1/sources/{name}/settings`). The installed-web-app setting is labelled
  "Installed as an app on this phone".
- Results never open inside Findling. On Android, results of a service with an app
  (Home Assistant) open in that app, with the web page as fallback; in the installed
  app, other links go to Chrome instead of its in-app tab. Elsewhere: a new tab.
  Search hits carry an optional `app` (`url`, `android_package`); connectors opt in
  with `android_package` and `app_url()`.
  A service whose web app is installed on the phone (setting `web_app`, e.g. Mealie)
  keeps its plain link, so that app opens it.
- Home Assistant entities link to their more-info dialog on the device page instead
  of the history page (picked up by the next sync; no re-index).
- Offline: search no longer hangs without a connection. Offline, the server is
  skipped; a server that doesn't answer within 3 s (or a proxy error) falls back to
  the offline copy, and the copy's search by meaning falls back to keywords if the
  model stalls. Results say when they come from the offline copy, and the Offline
  page says whether the browser keeps the data when space runs low.
- Offline: an app update no longer deletes the downloaded offline model and the ONNX
  runtime, and the app asks for persistent storage so Android doesn't evict the copy.
- Sources sync in parallel (`ingest.parallel_sources`, default 3); a long first sync
  no longer holds up the others.
- Text logs show the context of each line (`source=…`, counts).
- Services a scan finds stay listed on the setup page ("Found, not connected") until
  they're set up or dismissed.
- Sync progress in `/api/v1/status` (done, total, rate, ETA per running sync) and
  service scans as background jobs with progress, cancel and hard time and size limits.
- `public_url` per source: results link to the address people use (e.g. behind a
  proxy) while Findling talks to `url`; rewritten when results leave the API, so it
  needs no re-index. Immich's external domain is offered automatically.
- The setup page saves a tested source with its token (admins): stored on the server
  only, applied without a restart; saved sources can be removed with their items.
- Search hides weak results: hits found only by meaning need a similarity floor and are
  capped at three (`[search]`), which cuts lists from 20 to about 3 without losing a right
  answer on the benchmark.
- Service discovery scans whole private networks (pre-filled with the admin's own /24):
  a quick port check first, then anonymous recognition; one scan at a time.
- Your own connectors in a local `connectors/` folder, loaded at start and on reload
  without a rebuild; `findling connector new --local`, `connector test`, `connector
  reload`, `source enable|disable`, switches on the setup page. A connector that fails
  to load, or a source with bad settings, is reported and no longer stops Findling.
- First-start wizard: the first visitor chooses no login (for a private network or
  VPN), password, or password and two-factor codes with the QR code right in the
  wizard, and becomes admin (`auth.require_setup_code` asks for a code from the log
  first). `findling auth setup-code` and `findling auth mode` for later changes and
  recovery.
- Accounts and a safe login for internet-facing instances: Argon2id passwords, a
  one-time setup code for the first admin, server-side sessions in an HttpOnly
  SameSite=Strict cookie (list and revoke per device), optional TOTP with recovery
  codes, scoped revocable API tokens, sign-in backoff per account and address, CSRF
  protection, strict CSP and security headers, trusted reverse proxies.
  `findling user add|list|password|reset-2fa`. Sign-out wipes the offline copy.
- Setup page (`/setup/`): find services on given hosts, test settings and tokens, copy
  the resulting `findling.toml` section.
- Web app (SvelteKit, static): one search box, results grouped by source, source
  filter, deep links; served by the API at `/`.
- API: `/api/v1/search` (hybrid, p95 60 ms over 3,000 items), `/api/v1/hooks/<source>`,
  `/api/v1/health`, `/api/v1/status`. CLI: `serve`, `sync`, `config check`,
  `connector new`, `connector list`.
- `compose.yaml` with `ollama` and `tika` profiles, Dockerfile, CI.

[Unreleased]: https://github.com/aortmannm/seekloft/compare/v0.5.1...HEAD
[0.5.1]: https://github.com/aortmannm/seekloft/compare/v0.5.0...v0.5.1
[0.5.0]: https://github.com/aortmannm/seekloft/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/aortmannm/seekloft/compare/v0.3.1...v0.4.0
[0.3.1]: https://github.com/aortmannm/seekloft/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/aortmannm/seekloft/compare/v0.2.3...v0.3.0
[0.2.3]: https://github.com/aortmannm/seekloft/compare/v0.2.2...v0.2.3
[0.2.2]: https://github.com/aortmannm/seekloft/compare/v0.2.1...v0.2.2
[0.2.1]: https://github.com/aortmannm/seekloft/compare/v0.2.0...v0.2.1
[0.2.0]: https://github.com/aortmannm/seekloft/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/aortmannm/seekloft/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/aortmannm/seekloft/releases/tag/v0.1.0
