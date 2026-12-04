# Homepage connector

Makes your services and bookmarks from [Homepage](https://gethomepage.dev)
searchable: typing "paperless" finds Paperless itself. A hit opens the service's
own address (its `href`) in the browser.

Each service and each bookmark becomes one result:

| Result | From Homepage |
|---|---|
| Title | the entry's name |
| Text | description, group path (`Smart Home / Lights`), `href`, and the host names of `siteMonitor` and `ping` |
| Tags | every group the entry sits in, nested groups included |
| Kind | `service` or `bookmark` |

Entries without an `http(s)` `href` are skipped. **Widgets are never read**: their
settings hold API keys and passwords, so the connector takes only `name`,
`description`, `href`, `siteMonitor` and `ping`, and drops any `user:password@`
part of a URL. Entries you remove from Homepage disappear from search on the
next sync.

## Setup: over HTTP (recommended)

Findling reads `/api/services` and `/api/bookmarks`, the same lists the
dashboard itself loads. This includes services Homepage finds through Docker or
Kubernetes labels. No token is needed.

```toml
[connectors.homepage]
url = "http://homepage.example:3000"
```

**Allow Findling's host name.** Homepage v1 answers only to host names listed in
`HOMEPAGE_ALLOWED_HOSTS`. Findling sends the `host:port` of `url` (above:
`homepage.example:3000`), so that value must be in the list, e.g. in Homepage's
compose file:

```yaml
environment:
  HOMEPAGE_ALLOWED_HOSTS: homepage.example:3000,dashboard.example.com
```

If it isn't, the source shows *refused the host name … Add … to
HOMEPAGE_ALLOWED_HOSTS*. Use the same address your browser uses for Homepage and
it is usually allowed already.

**A proxy with sign-in in front of Homepage.** Set `username` and `password` for
basic auth, or `header_name` and `header_value` for a proxy that wants a header
(an API key or access token). Both secrets are stored encrypted like every other
source secret.

```toml
[connectors.homepage]
url = "https://dashboard.example.com"
username = "findling"
password = "${HOMEPAGE_PASSWORD}"
```

Homepage's **own** sign-in (`HOMEPAGE_AUTH_ENABLED=true`) uses a browser
session that Findling can't open; the source then shows a 401. Read the config
folder instead.

## Setup: from the config folder

If Findling runs on the same machine as Homepage, it can read
`services.yaml` and `bookmarks.yaml` directly. Mount Homepage's config folder
read-only into the Findling container:

```yaml
# compose.yaml, service findling
volumes:
  - /srv/homepage/config:/homepage-config:ro
```

```toml
[connectors.homepage]
config_dir = "/homepage-config"
```

Set either `url` or `config_dir`, not both. The config folder misses services
from Docker labels, and `{{HOMEPAGE_VAR_…}}` placeholders stay unresolved (an
`href` that is only a placeholder is skipped). `bookmarks.yaml` is optional.

## Live updates

Homepage has no change feed and only a few dozen entries, so every
`poll_interval` seconds Findling reads both lists in full and indexes only the
entries whose content changed.
