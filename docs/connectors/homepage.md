# Homepage connector

Makes your services and bookmarks from [Homepage](https://gethomepage.dev)
searchable: typing "paperless" finds Paperless itself. A hit opens the service.

```toml
[connectors.homepage]
url = "http://homepage.example:3000"
```

No token: it reads the same `/api/services` and `/api/bookmarks` lists the
dashboard uses. Entries without an `href` are skipped.
