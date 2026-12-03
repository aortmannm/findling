# Write your own connector in 10 minutes

A connector for a service only you run doesn't need a pull request or a package.
Put it in your `connectors/` folder (next to `compose.yaml`; inside the container
it is `/connectors`), and Findling loads it.

## 1. Scaffold it (1 minute)

```sh
mkdir -p connectors
docker compose exec --user "$(id -u):$(id -g)" findling \
    findling connector new bookshelf --local
```

This writes three files you own:

| File | What it is |
|---|---|
| `connectors/bookshelf.py` | The connector: a working example for an imaginary notes API |
| `connectors/tests/fake_bookshelf.py` | A fake of the service, for tests (invented data) |
| `connectors/tests/test_bookshelf.py` | The conformance suite plus your own tests |

Without Docker, run `findling connector new bookshelf --local` in the folder that
holds `findling.toml`; `connectors_dir` (default `connectors`) says where it goes.

## 2. Point it at your service (5 minutes)

Edit `connectors/bookshelf.py`. You need: a `Config` with your settings, and
either `full_sync()` + `changes(cursor)`, or, if the API can only list everything,
subclass `SnapshotConnector` and write one method, `snapshot()`. Every item needs
a stable `id` and a `url` that opens it. [CONNECTORS.md](CONNECTORS.md) has the
details; `self.http` is a read-only HTTP client with retries.

Change the fake the same way, so the tests describe your service.

## 3. Test it (1 minute)

```sh
docker compose exec findling findling connector test bookshelf
```

The conformance suite checks stable ids, working deep links, that nothing writes,
and incremental changes. It runs inside the container, so you need no Python
setup on your machine.

## 4. Switch it on (2 minutes)

Add a source to `config/findling.toml`:

```toml
[connectors.books]
type = "bookshelf"
url = "http://bookshelf.example:8080"
token = "${BOOKSHELF_TOKEN}"
```

Then load it without restarting:

```sh
docker compose exec findling findling connector reload
```

or use **Reload connectors** on the Sources page. A connector that fails to load
shows its file, line and error there and in `findling connector list`; Findling
and the other sources keep running. (A new `[connectors.*]` section in
`findling.toml` needs a restart: `docker compose restart findling`.)

## Switching sources on and off

Every source, built-in or yours, has a switch on the Sources page (admins only when
login is on), or:

```sh
docker compose exec findling findling source disable books
docker compose exec findling findling source enable books
```

A switched-off source isn't synced; what it already indexed stays findable.
`enabled = false` in `findling.toml` removes a source completely.

## What a local connector may do

A local connector is Python code that Findling imports: **it runs with Findling's
full rights** and can read everything Findling can, including the index and the
tokens of other sources. Findling never accepts code through the web app; only
someone who can write to the server's `connectors/` folder can add one. Read a
connector you didn't write before you put it there, as you would any script.
Once you are done writing connectors, mount the folder read-only (`:ro`).

## Sharing it

When it works, consider a pull request (it moves to `app/findling/connectors/`) or
your own package with a `findling.connectors` entry point
([CONTRIBUTING.md](../CONTRIBUTING.md)).
