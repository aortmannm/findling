# Mail over IMAP

Indexes the mail of any IMAP server: your own Dovecot or Stalwart, a mail host,
a company server. Every message with its attachments (PDF, Office, text) becomes
a result. For Gmail, use the [Gmail connectors](gmail.md) instead; they link
straight to Gmail.

```toml
[connectors.mail]
type = "imap"
host = "mail.example.org"
username = "kim@example.org"            # privacy:allow - example
password = "${MAIL_PASSWORD}"           # from .env
# port = 993                            # IMAP over TLS
# folders = ["INBOX", "Archive"]        # default: every folder but Junk, Trash, Drafts
# link_template = "https://mail.example.org/?_task=mail&_mbox={mailbox}&_uid={uid}&_action=show"
# max_age_days = 1095                   # only the last three years
```

Or add it on the **Sources** page ("Mail (IMAP)"); the form has the same fields.

## What it reads, and what it never does

Findling opens each folder with `EXAMINE` (read-only) and reads messages with
`BODY.PEEK`, so nothing is marked read; it sends no command that could flag,
move, copy or delete mail. Use an app password if your server has them.

- **Folders:** every folder except the ones the server marks as Junk, Trash or
  Drafts (by their SPECIAL-USE flags, so the names in your language don't
  matter). List folders by name in `folders` to choose them yourself.
- **First sync:** folder by folder, newest mail first; it continues after a
  restart where it stopped.
- **Changes:** new mail every `poll_interval` (5 minutes). On servers with
  CONDSTORE, a message you flag or give a keyword is updated too. Every
  `reconcile_hours` (6) a pass over the message numbers removes deleted mail.
- **Tags:** the folder, "Flagged", and the server's keywords (labels some
  webmail sets). Read/unread is left out, so reading a mail changes nothing.
- A message moved to another folder is removed there and found in the new one.
- Only IMAP over TLS (port 993) is supported.

## Opening results in your webmail

IMAP has no web address for a message, so Findling can't link a result to it by
itself. Without `link_template` the results show up as usual, but their title is
not a link and they are marked "no link". With it, each result opens the message
in your webmail.

The template is your webmail's address for one message, with placeholders:

| Placeholder | Filled with |
|---|---|
| `{mailbox}` | the folder's IMAP name, e.g. `INBOX` or `INBOX.Archive` (as the server spells it) |
| `{uid}` | the message's number in that folder (its IMAP UID) |
| `{message_id}` | its `Message-ID` header, without `< >` |

Each value is URL-encoded. The template must start with `http://` or `https://`,
use only these placeholders, and contain `{uid}` or `{message_id}`; Findling
checks this when it reads the config and says what is wrong. A literal `{` or `}`
is written twice. A changed template applies to every result at once, with no re-sync.

**Roundcube:**

```toml
link_template = "https://mail.example.org/?_task=mail&_mbox={mailbox}&_uid={uid}&_action=show"
```

If Roundcube runs in a subfolder (`https://example.org/roundcube/`), keep that
path in front of the `?`.

**SOGo:**

```toml
link_template = "https://mail.example.org/SOGo/so/kim@example.org/Mail/view#!/Mail/0/{mailbox}/{uid}"  # privacy:allow - example
```

Put your own SOGo login in place of the example's address. SOGo may write
subfolder paths differently from the IMAP name, so open one result from a
subfolder to check it.

**Other webmail:** open a message, copy the address from the browser, and
replace the folder name with `{mailbox}` and the message's number with `{uid}`.
If your webmail can search by Message-ID instead, use `{message_id}`.

## Ids

A message's id is `<folder>/<UIDVALIDITY>/<UID>`. If the server rebuilds a
folder (its UIDVALIDITY changes), Findling reads that folder again and removes
the old entries.
