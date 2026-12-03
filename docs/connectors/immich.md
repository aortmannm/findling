# Immich connector

Indexes albums (name, description, date range, photo count) and named people.
A hit opens the album or person in Immich. Searching inside photos stays with
Immich's own smart search.

## Setup

1. In Immich, as a dedicated user that the albums are shared with: Account
   Settings → API Keys → New API Key, with only the permissions `album.read` and
   `person.read`.
2. Add to `findling.toml`:

   ```toml
   [connectors.immich]
   url = "http://immich.example:2283"
   token = "${IMMICH_API_KEY}"
   ```
