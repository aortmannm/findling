# Gmail connectors

Two connectors index Gmail. Both read **all** of your mail (not just new mail),
newest first, with subject, sender, recipients, date, labels, the text of the
body and the text of attachments (PDF, Word, text; others by name). Spam and
Trash are skipped. A hit opens the conversation in Gmail, in a new tab or the
browser, never inside Findling.

| | `gmail` (Gmail API) | `gmail_imap` (IMAP) |
|---|---|---|
| Sign-in | Your own Google Cloud OAuth client, "Sign in with Google" | Gmail address + app password |
| Access | `gmail.readonly` scope: can't change, send or delete anything | Read-only by code: `EXAMINE`, `BODY.PEEK`, never `STORE` |
| Updates | Gmail's history feed: new mail, label changes, deletions | New mail and label changes each check; deletions every few hours |
| Setup effort | About 15 minutes, once | About 3 minutes |
| Needs | An https address for Findling, or the copy-paste step below | 2-step verification on the Google account |

Pick one per mailbox. Both give a mail the same id (Gmail's message id), so you
can switch later: add the other connector as a new source, then remove the old one.

## Common settings

| Setting | Default | Meaning |
|---|---|---|
| `max_attachment_mb` | `5` | Attachments up to this size are read; larger ones are listed by name only (and never decoded in memory). `0`: names only |
| `max_message_mb` | `25` | A larger message is indexed by its headers only (subject, sender, date) and never downloaded whole |
| `exclude_labels` | `["SPAM", "TRASH"]` | Mail with any of these labels is not indexed, e.g. add `"Private"`. With the API connector, `"Promotions"` and `"Social"` skip those inbox tabs, which often hold most of a mailbox (IMAP does not see the tabs) |
| `strip_quotes` | `true` | Index only what a mail adds: quoted earlier mails ("On … wrote:", `> …`) and a signature after `-- ` are cut, since the earlier mails are indexed themselves. Hidden preview text, link-only lines and unsubscribe footers of HTML mail are always left out |
| `account_index` | `0` | The `0` in `mail.google.com/mail/u/0/`: which signed-in Google account opens results. If your browser has several Google accounts and results open the wrong one, set the number Gmail shows in its address bar for this account |
| `poll_interval` | `300` | Seconds between checks for new mail |
| `max_age_days` | empty | Index only mail from the last this many days, e.g. `1095` for three years. The API connector doesn't even fetch older mail |

## First sync

The first sync reads the whole mailbox. With tens of thousands of mails this
takes a while (Gmail allows about 50 requests per second per user; Findling uses
at most 20 by default). Progress shows on the Sources page. It is resumable:
Findling stores its position every 200 messages, so a restart or crash continues
where it stopped instead of starting over. New mail arriving meanwhile is picked
up by the first regular check after it.

## Option A: Gmail API with your own OAuth client (`gmail`)

### 1. Create a Google Cloud project and enable the Gmail API

1. Open <https://console.cloud.google.com/>, sign in with the Google account
   whose mail you want to index, and create a project (e.g. "Findling").
2. **APIs & Services → Library**, search for **Gmail API**, click **Enable**.

### 2. Configure the OAuth consent screen

1. **APIs & Services → OAuth consent screen** (in newer consoles: **Google Auth
   Platform → Branding / Audience / Data access**).
2. User type **External**. App name e.g. "Findling", your address as support and
   developer contact.
3. **Data access / Scopes:** add `https://www.googleapis.com/auth/gmail.readonly`
   (and nothing else).
4. **Audience / Publishing status: set it to "In production"** ("Publish app").
   While it says "Testing", Google expires refresh tokens after 7 days and
   Findling would ask you to sign in again every week. You do **not** need
   Google's verification for personal use: an unverified app works for up to 100
   users, and you are the only one.

### 3. Create the OAuth client

**APIs & Services → Credentials → Create credentials → OAuth client ID.** The
type depends on how you open Findling:

- **Findling has an https address** (reverse proxy, Tailscale `*.ts.net`
  certificate) or you open it as `http://localhost:8080`: choose **Web
  application** and add the **authorized redirect URI** the Sources page shows,
  e.g. `https://findling.example.com/api/v1/oauth/callback`. Google refuses
  plain-http redirects to anything but localhost, and raw IP addresses.
- **Findling runs on plain http in your LAN** (`http://192.0.2.10:8080`): choose
  **Desktop app**. No redirect URI to enter; you finish the sign-in by pasting an
  address (step 4).

Copy the **client ID** and **client secret**.

### 4. Add the source in Findling

1. As admin, open **Sources**, choose the connector **gmail**, give the source a
   name (e.g. `mail`) and enter client ID and secret. Adjust the attachment
   limit or excluded labels if you like.
2. Click **Sign in with Google** and choose the account.
3. Google warns **"Google hasn't verified this app"**: that is your own app.
   Click **Advanced → Go to Findling (unsafe)**, then allow **read your email**.
4. - Web application client: Google sends you back to Findling; the source is
     saved and starts syncing.
   - Desktop app client: the browser ends on `http://127.0.0.1/?state=…&code=…`,
     a page that doesn't load. Copy that whole address from the address bar,
     paste it into **Address after signing in** on the Sources page and click
     **Finish sign-in**. The code in it is valid for a few minutes and works once.

Findling swaps the code for a refresh token on the server (with PKCE) and stores
it encrypted; it never reaches the browser. To revoke access, remove the source
in Findling and remove "Findling" at <https://myaccount.google.com/permissions>.

## Option B: IMAP with an app password (`gmail_imap`)

1. Turn on **2-step verification** for the Google account
   (<https://myaccount.google.com/signinoptions/twosv>); app passwords need it.
2. Create an **app password** at <https://myaccount.google.com/apppasswords>
   (name it "Findling"). Google shows 16 letters once.
3. Make sure IMAP is on: Gmail → Settings → **Forwarding and POP/IMAP** → IMAP
   access enabled (on by default for most accounts).
4. In Findling, open **Sources**, choose **gmail_imap**, enter your Gmail address
   and the app password, **Test connection**, then **Save**.

Findling opens **All Mail** (found by its IMAP special-use flag, so localized
names like "Alle Nachrichten" work) with `EXAMINE`, so the mailbox is read-only
for the whole session, and reads messages with `BODY.PEEK[]`, so nothing is
marked as read. It sends no command that could change flags, labels or mail.

Each check reads new mail (UIDs above the last one) and, using Gmail's
`CONDSTORE` support, messages whose labels changed. Every `reconcile_hours`
(default 6) it lists the ids of all messages (no bodies) to remove deleted mail.
If Gmail resets the mailbox's `UIDVALIDITY`, Findling indexes it again.

To revoke access, delete the app password at
<https://myaccount.google.com/apppasswords>.

## Security and privacy

- Client secret, refresh token and app password are stored on the server
  only, **encrypted** (see "Stored secrets" in [SECURITY.md](../../SECURITY.md)),
  and never sent back to the browser. Only admins can add or change sources.
- Removing the source removes every indexed mail, its vectors and its offline
  copy.
- Every signed-in account with search permission finds mail, like any other
  source; Findling has no per-source visibility yet. Don't add a mailbox to an
  instance whose other users shouldn't read it.
- Mail is untrusted input. HTML is reduced to text on the server (scripts and
  styles dropped), results are escaped when shown, and Ask treats mail as quoted
  data, never as instructions.
- Mail is part of the offline copy on phones that keep one.

## In `findling.toml`

```toml
[connectors.mail]
type = "gmail_imap"
email = "you@example.com"  # privacy:allow - invented example
app_password = "${MAIL_APP_PASSWORD}"
# max_attachment_mb = 5
# exclude_labels = ["SPAM", "TRASH", "Private"]
```

The API connector needs the sign-in on the Sources page, so it is set up there.
