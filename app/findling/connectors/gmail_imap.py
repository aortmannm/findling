"""Gmail over IMAP: every mail with its attachments, signed in with an app password.

No Google Cloud project needed: turn on 2-step verification, create an app password
and enter it here. Findling opens "All Mail" read-only (whatever its name in your
language), reads messages without marking them read, and never changes anything.

The first sync reads the whole mailbox, newest mail first, and survives restarts.
After that each check fetches only new mail and messages whose labels changed;
every few hours a cheap pass over the message ids removes deleted mail. Spam and
Trash are not in All Mail, so they are skipped. Results open the conversation in
Gmail. Setup guide: docs/connectors/gmail.md.
"""

import imaplib
import json
import ssl
import time
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

from pydantic import Field, SecretStr

from findling.health import Health
from findling.mail.gmail import GmailSettings, Label, excluded, imap_label, mail_item
from findling.mail.imap import ImapError, ImapLike, MailboxState, ReadOnlyImap, Value, decode_mutf7
from findling.mail.message import parse
from findling.sdk import (
    Bookmark,
    Checkpoint,
    Connector,
    CursorExpiredError,
    Delete,
    Item,
    Reconcile,
)

_FALLBACK_ALL_MAIL = ("[Gmail]/All Mail", "[Google Mail]/All Mail")
_META = "(UID X-GM-MSGID X-GM-LABELS RFC822.SIZE)"
_FULL = "(UID X-GM-MSGID X-GM-THRID X-GM-LABELS INTERNALDATE BODY.PEEK[])"
_HEADER = "(UID X-GM-MSGID X-GM-THRID X-GM-LABELS INTERNALDATE BODY.PEEK[HEADER])"
_BATCH = 50  # messages per FETCH at most
#: Bytes of whole messages per FETCH at most: the answer is held in memory, so 50
#: messages with large attachments would otherwise take gigabytes at once.
_FETCH_BYTES = 16 * 1024 * 1024


class GmailImapConfig(GmailSettings):
    email: str = Field(title="Gmail address", description="The account to index.")
    app_password: SecretStr = Field(
        title="App password",
        description="16 letters from myaccount.google.com/apppasswords (needs 2-step "
        "verification). Not your Google password.",
    )
    reconcile_hours: float = Field(
        6.0,
        gt=0,
        description="Hours between passes that remove deleted mail (reads ids only).",
        json_schema_extra={"x-advanced": True},
    )
    host: str = Field("imap.gmail.com", json_schema_extra={"x-advanced": True})
    port: int = Field(993, json_schema_extra={"x-advanced": True})
    timeout: float = Field(60.0, gt=0, json_schema_extra={"x-advanced": True})


class GmailImapConnector(Connector[GmailImapConfig]):
    name = "gmail_imap"
    title = "Gmail (IMAP)"
    Config = GmailImapConfig
    full_sync_every = None  # changes() reconciles every few hours on its own
    bookmark_every = 200

    def __init__(self, config: GmailImapConfig, **kwargs: Any) -> None:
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
    def _mailbox(self) -> Iterator[tuple[ReadOnlyImap, MailboxState]]:
        imap = ReadOnlyImap(self.connect())
        try:
            imap.login(self.config.email, self.config.app_password.get_secret_value())
            state = imap.examine(imap.find_mailbox("\\All", _FALLBACK_ALL_MAIL))
            yield imap, state
        finally:
            imap.logout()

    # -- contract ----------------------------------------------------------------------------

    def health(self) -> Health:
        try:
            with self._mailbox() as (_, state):
                return Health.healthy(f"Signed in as {self.config.email}, {state.exists} messages.")
        except (ImapError, imaplib.IMAP4.error) as exc:
            text = str(exc)
            if "AUTHENTICATIONFAILED" in text.upper() or "LOGIN" in text.upper():
                return Health.failing(
                    "Gmail refused the sign-in. Use an app password (not your Google "
                    f"password) and check the address. Server said: {text}"
                )
            return Health.failing(f"IMAP error: {text}")
        except OSError as exc:
            return Health.failing(f"{self.config.host}:{self.config.port} is not reachable: {exc}")

    def estimated_total(self) -> int | None:
        with self._mailbox() as (_, state):
            return state.exists

    def full_sync(self) -> Iterator[Item | Checkpoint | Bookmark]:
        with self._mailbox() as (imap, state):
            top = (state.uidnext - 1) if state.uidnext else max(imap.search_uids(1) or [0])
            start = {
                "v": state.uidvalidity,
                "top": top,
                "below": top + 1,
                "modseq": state.highestmodseq,
            }
            yield from self._backfill(imap, start)

    def resume_full_sync(self, position: str) -> Iterator[Item | Checkpoint | Bookmark]:
        saved = json.loads(position)
        with self._mailbox() as (imap, state):
            if state.uidvalidity != saved["v"]:  # the mailbox was rebuilt: start over
                saved = {
                    "v": state.uidvalidity,
                    "top": (state.uidnext or 1) - 1,
                    "below": state.uidnext or 1,
                    "modseq": state.highestmodseq,
                }
            yield from self._backfill(imap, saved)

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint | Reconcile]:
        saved = json.loads(cursor)
        with self._mailbox() as (imap, state):
            if state.uidvalidity != saved["v"]:
                raise CursorExpiredError("All Mail's UIDVALIDITY changed")
            last: int = saved["uid"]
            new = [u for u in imap.search_uids(last + 1) if u > last]
            changed: list[int] = []
            if saved.get("modseq") and state.highestmodseq and last > 0:
                changed = [
                    int(str(m["UID"]))
                    for m in imap.fetch(
                        f"1:{last}", "(UID X-GM-LABELS)", changed_since=saved["modseq"]
                    )
                ]
            yield from self._read(imap, sorted(set(new) | set(changed), reverse=True), gone=True)
            reconciled = float(saved.get("reconciled", 0))
            if time.time() - reconciled >= self.config.reconcile_hours * 3600:
                yield Reconcile(self._current_ids(imap))
                reconciled = time.time()
            yield Checkpoint(
                json.dumps(
                    {
                        "v": state.uidvalidity,
                        "uid": max([last, *new]),
                        "modseq": state.highestmodseq,
                        "reconciled": reconciled,
                    }
                )
            )

    # -- reading -----------------------------------------------------------------------------

    def _backfill(
        self, imap: ReadOnlyImap, position: dict[str, Any]
    ) -> Iterator[Item | Checkpoint | Bookmark]:
        below: int = position["below"]
        uids = sorted(imap.search_uids(1, below - 1) if below > 1 else [], reverse=True)
        uids = [u for u in uids if u < below]
        for start in range(0, len(uids), self.bookmark_every):
            batch = uids[start : start + self.bookmark_every]
            yield from (e for e in self._read(imap, batch, gone=False) if isinstance(e, Item))
            yield Bookmark(json.dumps({**position, "below": batch[-1]}))
        yield Checkpoint(
            json.dumps(
                {
                    "v": position["v"],
                    "uid": position["top"],
                    "modseq": position["modseq"],
                    "reconciled": time.time(),
                }
            )
        )

    def _read(
        self, imap: ReadOnlyImap, uids: Sequence[int], *, gone: bool
    ) -> Iterator[Item | Delete]:
        """Items for ``uids`` (newest first); excluded mail is skipped, or with ``gone``
        reported as deleted (its labels changed to an excluded one)."""
        for start in range(0, len(uids), _BATCH):
            batch = uids[start : start + _BATCH]
            wanted: dict[int, int] = {}  # uid -> size
            for meta in imap.fetch(batch, _META):
                if excluded(self._labels(meta), self.config.exclude_labels):
                    if gone:
                        yield Delete(_hex(meta.get("X-GM-MSGID")))
                else:
                    wanted[int(str(meta["UID"]))] = int(str(meta.get("RFC822.SIZE") or 0))
            yield from self._read_bodies(imap, wanted)

    def _read_bodies(self, imap: ReadOnlyImap, sizes: dict[int, int]) -> Iterator[Item]:
        """Items for these messages, newest first, fetched in groups of at most
        ``_FETCH_BYTES``; one above ``max_message_bytes`` is read by its header only."""
        group: list[int] = []
        group_bytes = 0
        for uid in sorted(sizes, reverse=True):
            size = sizes[uid]
            if size > self.config.max_message_bytes:
                self.log.warning(
                    "message too large, indexing its header only", extra={"bytes": size}
                )
                for message in imap.fetch([uid], _HEADER):
                    if (item := self._item(message, too_large=size)) is not None:
                        yield item
                continue
            if group and group_bytes + size > _FETCH_BYTES:
                yield from self._fetch_items(imap, group)
                group, group_bytes = [], 0
            group.append(uid)
            group_bytes += size
        if group:
            yield from self._fetch_items(imap, group)

    def _fetch_items(self, imap: ReadOnlyImap, uids: list[int]) -> Iterator[Item]:
        full = {int(str(m["UID"])): m for m in imap.fetch(uids, _FULL)}
        for uid in sorted(full, reverse=True):
            item = self._item(full.pop(uid))  # each answer is freed once read
            if item is not None:
                yield item

    def _current_ids(self, imap: ReadOnlyImap) -> frozenset[str]:
        return frozenset(
            _hex(m.get("X-GM-MSGID"))
            for m in imap.fetch("1:*", _META)
            if not excluded(self._labels(m), self.config.exclude_labels)
        )

    def _labels(self, message: dict[str, Value]) -> list[Label]:
        raw = message.get("X-GM-LABELS")
        names = raw if isinstance(raw, list) else []
        return [imap_label(decode_mutf7(_str(n))) for n in names if n is not None]

    def _item(self, message: dict[str, Value], *, too_large: int | None = None) -> Item | None:
        raw = message.get("BODY[HEADER]" if too_large is not None else "BODY[]")
        if not isinstance(raw, bytes):
            return None
        mail = parse(
            raw,
            max_attachment_bytes=self.config.max_attachment_bytes,
            strip_quotes=self.config.strip_quotes,
        )
        thread = message.get("X-GM-THRID")
        return mail_item(
            gmail_id=_hex(message.get("X-GM-MSGID")),
            thread_hex=_hex(thread) if thread is not None else None,
            labels=self._labels(message),
            mail=mail,
            received=_internal_date(message.get("INTERNALDATE")),
            settings=self.config,
            extract=lambda content, filename, mime: self.extract(
                content, filename=filename, mime=mime
            ),
            too_large=too_large,
        )


def _str(value: Value) -> str:
    return value.decode("utf-8", "replace") if isinstance(value, bytes) else str(value)


def _hex(value: Value) -> str:
    """Gmail's 64-bit ids (decimal in IMAP) in hex, as the API and Gmail's links use them."""
    return format(int(_str(value)), "x")


def _internal_date(value: Value) -> datetime | None:
    if value is None:
        return None
    try:
        parsed = imaplib.Internaldate2tuple(f'INTERNALDATE "{_str(value)}"'.encode())
    except (ValueError, OverflowError):
        return None
    return datetime.fromtimestamp(time.mktime(parsed), UTC) if parsed else None
