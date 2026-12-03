# Markdown folder connector

Indexes a folder of Markdown files on the Findling host, such as runbooks, notes
or a wiki checkout. The title is the first `# heading` (or the file name), front
matter is dropped, and the parent folder becomes a tag.

```toml
[connectors.notes]
type = "markdown"
path = "/notes"                       # in Docker: mount the folder here
link_template = "https://git.example/me/notes/src/branch/main/{path}"
# patterns = ["*.md", "*.markdown"]
# exclude = [".git/*", "node_modules/*"]
```

A file on the server is not something a phone can open, so `link_template` says
where the folder can be browsed: a Git web UI, a Nextcloud share, a static site.
`{path}` is the file's URL-encoded path relative to the folder.

Changes are found by polling file modification times (default every 60 s).
Renaming a file is a delete plus an add, since the path is the id.
