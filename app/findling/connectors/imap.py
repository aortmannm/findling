"""Any IMAP mail server (your own Dovecot, a mail host, ...): every folder, read-only.

Findling opens each folder with ``EXAMINE`` (read-only), reads messages with
``BODY.PEEK`` so nothing is marked read, and never changes anything. By default it
reads every folder except Junk, Trash and Drafts (found by their SPECIAL-USE flags,
whatever their names in your language).

The first sync reads folder by folder, newest mail first, and survives restarts.
After that each check fetches new mail and, on servers with CONDSTORE, messages
whose flags changed; every few hours a cheap pass over the UIDs removes deleted
mail. A message moved to another folder is a new item there.

IMAP has no web address for a message, so results link to your webmail only if
you give ``link_template`` (Roundcube, SOGo, ...); without one they are shown
without a link. Setup guide: docs/connectors/imap.md.
"""

import imaplib
import json
import ssl
import string
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any, ClassVar
from urllib.parse import quote, urlsplit

from pydantic import Field, SecretStr, field_validator

from findling.health import Health
from findling.mail.common import MailSettings, mail_text
from findling.mail.imap import (
    ImapError,
    ImapLike,
    ReadOnlyImap,
    Value,
    decode_mutf7,
    fetch_messages,
)
from findling.mail.message import parse
from findling.sdk import (
    Bookmark,
    Checkpoint,
    Connector,
    Delete,
    Item,
    Reconcile,
)

#: The placeholders ``link_template`` may use.
LINK_PLACEHOLDERS = frozenset({"mailbox", "uid", "message_id"})
#: Folders left out by default, by SPECIAL-USE flag; \\Noselect ones hold no mail.
_SKIPPED_FLAGS = frozenset({"\\junk", "\\trash", "\\drafts", "\\noselect", "\\nonexistent"})
_META = "(UID FLAGS RFC822.SIZE)"
_FULL = "(UID FLAGS INTERNALDATE BODY.PEEK[])"
_HEADER = "(UID FLAGS INTERNALDATE BODY.PEEK[HEADER])"
_BATCH = 50  # messages per metadata FETCH
_FETCH_BYTES = 16 * 1024 * 1024  # bytes of whole messages per FETCH at most


class ImapConfig(MailSettings):
    host: str = Field(description="The IMAP server, e.g. mail.example.org.")
    port: int = Field(993, description="IMAP over TLS (IMAPS); usually 993.")
    username: str = Field(description="Your login, often the mail address.")
    password: SecretStr = Field(
        description="Its password, or better an app password if the server offers them."
    )
    folders: list[str] = Field(
        default_factory=list,
        description="Folders to index, by name (INBOX, Archive, Sent). Empty: every "
        "folder except Junk, Trash and Drafts.",
    )
    link_template: str | None = Field(
        None,
        title="Webmail link",
        description="Opens a result in your webmail. Placeholders (URL-encoded): "
        "{mailbox} = the folder, {uid} = the message's number in it, {message_id} = "
        "its Message-ID. Roundcube: https://mail.example.org/?_task=mail&_mbox={mailbox}"
        "&_uid={uid}&_action=show. Empty: results are shown without a link.",
    )
    reconcile_hours: float = Field(
        6.0,
        gt=0,
        description="Hours between passes that remove deleted mail (reads UIDs only).",
        json_schema_extra={"x-advanced": True},
    )
    timeout: float = Field(60.0, gt=0, json_schema_extra={"x-advanced": True})

    @field_validator("folders")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [name.strip() for name in v if name.strip()]

    @field_validator("link_template")
    @classmethod
    def _valid_template(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        value = value.strip()
        parts = urlsplit(value)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise ValueError("must be an http(s) address, e.g. https://mail.example.org/...")
        try:
            parsed = [(f, spec, conv) for _, f, spec, conv in string.Formatter().parse(value)]
        except ValueError as exc:
            raise ValueError(f"has an unmatched brace ({exc}); write a literal one twice") from None
        fields = [f for f, _, _ in parsed if f is not None]
        specs = [(spec, conv) for f, spec, conv in parsed if f is not None]
        unknown = sorted(set(fields) - LINK_PLACEHOLDERS)
        if unknown or any(spec or conv for spec, conv in specs):
            known = ", ".join("{" + p + "}" for p in sorted(LINK_PLACEHOLDERS))
            shown = ", ".join("{" + f + "}" for f in unknown) or "a format option"
            raise ValueError(f"uses {shown}; only {known} are known")
        if not {"uid", "message_id"} & set(fields):
            raise ValueError("needs {uid} or {message_id}, or every result gets the same link")
        return value


class ImapConnector(Connector[ImapConfig]):
    name = "imap"
    title = "Mail (IMAP)"
    Config = ImapConfig
    full_sync_every = None  # changes() reconciles every few hours on its own
    bookmark_every = 200
    links_optional: ClassVar[bool] = True  # IMAP has no links; link_template adds them

    def __init__(self, config: ImapConfig, **kwargs: Any) -> None:
        super().__init__(config, **kwargs)
        #: Opens the connection; tests replace it with a fake server.
        self.connect: Callable[[], ImapLike] = self._connect

    def _connect(self) -> ImapLike:
        context = ssl.create_default_context()
        conn: ImapLike = imaplib.IMAP4_SSL(
            self.config.host, self.config.port, ssl_context=context, timeout=self.config.timeout
        )
        return conn

    @contextmanager
    def _session(self) -> Iterator[tuple[ReadOnlyImap, list[str]]]:
        """Signed in, with the raw names of the folders to read (sorted)."""
        imap = ReadOnlyImap(self.connect())
        try:
            imap.login(self.config.username, self.config.password.get_secret_value())
            yield imap, self._folders(imap)
        finally:
            imap.logout()

    def _folders(self, imap: ReadOnlyImap) -> list[str]:
        boxes = imap.mailboxes()
        if self.config.folders:
            wanted = {name.casefold() for name in self.config.folders}
            chosen = [
                raw
                for flags, raw in boxes
                if decode_mutf7(raw).casefold() in wanted and "\\noselect" not in flags
            ]
            found = {decode_mutf7(raw).casefold() for raw in chosen}
            missing = [name for name in self.config.folders if name.casefold() not in found]
            if missing:
                raise ImapError(f"no folder named {', '.join(missing)} on this server")
            return sorted(chosen)
        return sorted(raw for flags, raw in boxes if not flags & _SKIPPED_FLAGS)

    # -- contract ----------------------------------------------------------------------------

    def health(self) -> Health:
        try:
            with self._session() as (_, folders):
                shown = ", ".join(decode_mutf7(f) for f in folders[:5])
                more = f" and {len(folders) - 5} more" if len(folders) > 5 else ""
                return Health.healthy(
                    f"Signed in as {self.config.username}; reading {shown}{more}."
                )
        except (ImapError, imaplib.IMAP4.error) as exc:
            text = str(exc)
            if "AUTHENTICATIONFAILED" in text.upper() or "LOGIN" in text.upper():
                return Health.failing(
                    f"The server refused the sign-in. Check username and password. "
                    f"Server said: {text}"
                )
            return Health.failing(f"IMAP error: {text}")
        except OSError as exc:
            return Health.failing(f"{self.config.host}:{self.config.port} is not reachable: {exc}")

    def estimated_total(self) -> int | None:
        with self._session() as (imap, folders):
            return sum(imap.examine(folder).exists for folder in folders)

    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        with self._session() as (imap, folders):
            yield from self._backfill(imap, folders, {"boxes": {}, "done": []})

    def resume_full_sync(self, position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        with self._session() as (imap, folders):
            yield from self._backfill(imap, folders, json.loads(position))

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint | Reconcile]:
        saved = json.loads(cursor)
        marks: dict[str, dict[str, Any]] = saved["boxes"]
        with self._session() as (imap, folders):
            reconcile = set(marks) - set(folders)  # a folder went away or was left out
            new_marks: dict[str, dict[str, Any]] = {}
            for folder in folders:
                state = imap.examine(folder)
                mark = marks.get(folder)
                if mark is not None and mark["v"] != state.uidvalidity:
                    reconcile.add(folder)  # the folder was rebuilt: its old ids are gone
                    mark = None
                last: int = mark["uid"] if mark else 0
                new = [u for u in imap.search_uids(last + 1) if u > last]
                changed: list[int] = []
                if mark and mark.get("modseq") and state.highestmodseq and last > 0:
                    changed = [
                        int(str(m["UID"]))
                        for m in imap.fetch(
                            f"1:{last}", "(UID FLAGS)", changed_since=mark["modseq"]
                        )
                    ]
                uids = sorted(set(new) | set(changed), reverse=True)
                yield from self._read(imap, folder, state.uidvalidity, uids)
                new_marks[folder] = {
                    "v": state.uidvalidity,
                    "uid": max([last, *new]),
                    "modseq": state.highestmodseq,
                }
            reconciled = float(saved.get("reconciled", 0))
            if reconcile or time.time() - reconciled >= self.config.reconcile_hours * 3600:
                yield Reconcile(self._current_ids(imap, folders))
                reconciled = time.time()
            yield Checkpoint(json.dumps({"boxes": new_marks, "reconciled": reconciled}))

    def link(self, item_id: str, url: str | None, extra: Mapping[str, Any]) -> str | None:
        """The link from the current ``link_template``, so changing it needs no re-index."""
        folder, _, uid = item_id.rsplit("/", 2)
        message_id = extra.get("message_id")
        return webmail_link(
            self.config.link_template,
            folder,
            int(uid),
            message_id if isinstance(message_id, str) else "",
        )

    # -- reading -----------------------------------------------------------------------------

    def _backfill(
        self, imap: ReadOnlyImap, folders: Sequence[str], position: dict[str, Any]
    ) -> Iterator[Item | Checkpoint | Bookmark]:
        """Every folder not in ``position["done"]``, newest mail first, with a bookmark
        after each batch; ``position["box"]`` continues below ``position["below"]``."""
        marks: dict[str, dict[str, Any]] = position["boxes"]
        done: list[str] = position["done"]
        for folder in folders:
            if folder in done:
                continue
            state = imap.examine(folder)
            mark = marks.get(folder)
            if mark is not None and mark["v"] == state.uidvalidity:
                below = position["below"] if position.get("box") == folder else mark["uid"] + 1
            else:  # not started yet, or rebuilt since: from the top
                top = (state.uidnext - 1) if state.uidnext else max(imap.search_uids(1) or [0])
                mark = {"v": state.uidvalidity, "uid": top, "modseq": state.highestmodseq}
                marks[folder] = mark
                below = top + 1
            found = imap.search_uids(1, below - 1) if below > 1 else []
            uids = sorted((u for u in found if u < below), reverse=True)
            for start in range(0, len(uids), self.bookmark_every):
                batch = uids[start : start + self.bookmark_every]
                yield from self._read(imap, folder, state.uidvalidity, batch)
                yield Bookmark(
                    json.dumps({"boxes": marks, "done": done, "box": folder, "below": batch[-1]})
                )
            done = [*done, folder]
        yield Checkpoint(
            json.dumps(
                {"boxes": {f: marks[f] for f in folders if f in marks}, "reconciled": time.time()}
            )
        )

    def _read(
        self, imap: ReadOnlyImap, folder: str, validity: int, uids: Sequence[int]
    ) -> Iterator[Item]:
        """Items for ``uids`` in ``folder``, newest first."""
        for start in range(0, len(uids), _BATCH):
            batch = uids[start : start + _BATCH]
            sizes = {
                int(str(m["UID"])): int(str(m.get("RFC822.SIZE") or 0))
                for m in imap.fetch(batch, _META)
            }
            for message, too_large in fetch_messages(
                imap,
                sizes,
                full=_FULL,
                header=_HEADER,
                max_message_bytes=self.config.max_message_bytes,
                fetch_bytes=_FETCH_BYTES,
            ):
                if too_large is not None:
                    self.log.warning(
                        "message too large, indexing its header only", extra={"bytes": too_large}
                    )
                if (item := self._item(folder, validity, message, too_large)) is not None:
                    yield item

    def _current_ids(self, imap: ReadOnlyImap, folders: Sequence[str]) -> frozenset[str]:
        ids: set[str] = set()
        for folder in folders:
            validity = imap.examine(folder).uidvalidity
            ids.update(item_id(folder, validity, uid) for uid in imap.search_uids(1))
        return frozenset(ids)

    def _item(
        self, folder: str, validity: int, message: dict[str, Value], too_large: int | None
    ) -> Item | None:
        raw = message.get("BODY[HEADER]" if too_large is not None else "BODY[]")
        if not isinstance(raw, bytes):
            return None
        mail = parse(
            raw,
            max_attachment_bytes=self.config.max_attachment_bytes,
            strip_quotes=self.config.strip_quotes,
        )
        uid = int(str(message["UID"]))
        received = _internal_date(message.get("INTERNALDATE"))
        when = mail.date or received or datetime.now(UTC)
        name = decode_mutf7(folder)
        tags = [name, *_flag_tags(message.get("FLAGS"))]
        return Item(
            id=item_id(folder, validity, uid),
            kind="email",
            title=mail.subject or "(no subject)",
            text=mail_text(
                mail,
                when=when,
                labels=tags,
                extract=lambda content, filename, mime: self.extract(
                    content, filename=filename, mime=mime
                ),
                too_large=too_large,
            ),
            url=webmail_link(self.config.link_template, folder, uid, mail.message_id),
            updated=when,
            date=mail.date or received,
            tags=tags,
            extra={
                "from": mail.sender,
                "folder": name,
                "message_id": mail.message_id,
                "attachments": len(mail.attachments),
            },
        )


def item_id(folder: str, validity: int, uid: int) -> str:
    """A message's id: its folder (raw IMAP name), the folder's UIDVALIDITY and its UID."""
    return f"{folder}/{validity}/{uid}"


def webmail_link(template: str | None, folder: str, uid: int, message_id: str) -> str | None:
    """``template`` filled in, each value URL-encoded; None without a template, or when
    it needs a Message-ID the message doesn't have."""
    if template is None or ("{message_id}" in template and not message_id):
        return None
    return template.format(
        mailbox=quote(folder, safe=""),
        uid=uid,
        message_id=quote(message_id, safe=""),
    )


def _flag_tags(value: Value) -> list[str]:
    """``\\Flagged`` and the server's own keywords (labels some webmails set) as tags;
    ``\\Seen`` and the like are left out, so reading a mail doesn't change its item."""
    flags = value if isinstance(value, list) else []
    names = [f.decode() if isinstance(f, bytes) else str(f) for f in flags if f is not None]
    tags = ["Flagged"] if any(n.casefold() == "\\flagged" for n in names) else []
    return tags + sorted(n for n in names if not n.startswith(("\\", "$")))


def _internal_date(value: Value) -> datetime | None:
    if value is None:
        return None
    text = value.decode() if isinstance(value, bytes) else str(value)
    try:
        parsed = imaplib.Internaldate2tuple(f'INTERNALDATE "{text}"'.encode())
    except (ValueError, OverflowError):
        return None
    return datetime.fromtimestamp(time.mktime(parsed), UTC) if parsed else None
