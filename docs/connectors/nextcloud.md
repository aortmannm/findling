# Nextcloud connector

Indexes the files of one Nextcloud user over WebDAV: documents by their text,
everything else by name. A hit opens the file in Nextcloud (`/f/<fileid>`).

## Setup

1. Create a user `findling` in Nextcloud and share the folders to index with it,
   **read-only**. (Or use your own account and restrict `root`.)
2. As that user: Settings → Security → *Create new app password*.
3. Add to `findling.toml`:

   ```toml
   [connectors.nextcloud]
   url = "https://cloud.example"
   user = "findling"
   token = "${NEXTCLOUD_APP_PASSWORD}"
   # root = "/"                    # folder to index
   # exclude = ["Archive/*", "*.tmp"]
   # max_file_mb = 50
   ```

4. Put `NEXTCLOUD_APP_PASSWORD=...` into `.env`.

## What is indexed

| Kind | Title | Text | Extra | Deep link |
|---|---|---|---|---|
| file | file name | extracted text for PDF, DOCX, text and (with Tika) Office/ODF files; empty for other types | `path`, `folder` | `/f/<fileid>` |

Photos, videos and audio are skipped (`skip_types`); Immich is the better place
for them. Files larger than `max_file_mb` are found by name only.

## Live updates

Every `poll_interval` seconds (default 60) Findling asks for the ETag of the root
folder. Nextcloud changes a folder's ETag when anything below it changes, so an
unchanged tree costs one request, and a change re-lists only the folders on the
path to it. Renames and moves keep the file id, so they are updates, not
delete + add. Deleted files are removed on the next sync.
