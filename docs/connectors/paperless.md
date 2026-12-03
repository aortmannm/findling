# Paperless-ngx connector

Indexes every document Paperless knows: its OCR text, title, tags,
correspondent, document type and creation date. A hit opens the document's
details page in Paperless.

## Setup

1. In Paperless, create a user `findling` with **view** permissions only
   (Documents, Tags, Correspondents, Document types) and create an API token for
   it (Profile → API Auth Token).
2. Add to `findling.toml`:

   ```toml
   [connectors.paperless]
   url = "http://paperless.example:8000"
   token = "${PAPERLESS_TOKEN}"
   # exclude_tags = ["private"]
   # webhook_secret = "${PAPERLESS_WEBHOOK_SECRET}"
   ```

3. Put `PAPERLESS_TOKEN=...` into `.env`.

## Live updates

Findling polls `modified__gt` every `poll_interval` seconds (default 60). For
updates within seconds, add a Paperless workflow:

- Trigger: *Document added* and *Document updated*.
- Action: *Webhook*, URL `http://findling.example:8080/api/v1/hooks/paperless`,
  header `X-Findling-Secret: <webhook_secret>`, body `{"id": "{doc_id}"}`
  (use the placeholder for the document id that your Paperless version offers).

Paperless has no list of deleted documents. Deletions disappear from Findling
with the daily full sync.

## What is indexed

| Kind | Title | Text | Tags | Extra | Deep link |
|---|---|---|---|---|---|
| document | title, else file name | OCR text (`content`) | tag names | correspondent, document_type, created | `/documents/<id>/details` |
