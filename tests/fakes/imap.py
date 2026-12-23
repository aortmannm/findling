"""An in-memory IMAP server (no Gmail extensions) as imaplib would see it.

Folders with SPECIAL-USE flags, UIDVALIDITY, CONDSTORE and a webmail that answers
Roundcube-style links. ``commands`` records every command, so tests can prove the
connector only reads.
"""

import imaplib
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit

from seekloft.testing import FakeService

type Answer = tuple[str, list[Any]]

T0 = datetime(2026, 5, 4, 9, 30, tzinfo=UTC)
USER = "kim@example.org"  # privacy:allow - invented test data
PASSWORD = "correct horse battery"
WEBMAIL = "https://webmail.example.org/"
ROUNDCUBE = WEBMAIL + "?_task=mail&_mbox={mailbox}&_uid={uid}&_action=show"


@dataclass
class Message:
    uid: int
    raw: bytes
    internal: datetime
    flags: list[str] = field(default_factory=list)
    modseq: int = 1

    @property
    def header(self) -> bytes:
        return self.raw.split(b"\n\n", 1)[0].replace(b"\r", b"") + b"\n\n"


@dataclass
class Folder:
    name: str  # raw IMAP name (modified UTF-7)
    flags: list[str] = field(default_factory=list)
    uidvalidity: int = 1
    next_uid: int = 1
    messages: dict[int, Message] = field(default_factory=dict)


def raw_mail(subject: str, body: str, when: datetime, message_id: str = "") -> bytes:
    message = EmailMessage()
    message["From"] = "Jo Beispiel <jo@example.org>"  # privacy:allow - invented test data
    message["To"] = USER
    message["Subject"] = subject
    message["Date"] = format_datetime(when)
    message["Message-ID"] = message_id or f"<{abs(hash((subject, when)))}@example.org>"
    message.set_content(body)
    return message.as_bytes()


class FakeImapServer(FakeService):
    base_url = WEBMAIL
    capabilities: tuple[str, ...] = ("IMAP4REV1", "SPECIAL-USE")

    def __init__(self, *, condstore: bool = True) -> None:
        super().__init__()
        self.condstore = condstore
        self.commands: list[str] = []
        self.selected: Folder | None = None
        self._untagged: dict[str, list[Any]] = {}
        self.modseq = 100
        self.clock = T0
        self.folders = {
            f.name: f
            for f in (
                Folder("INBOX", uidvalidity=11),
                Folder("Archiv", uidvalidity=12),
                Folder("Entw&APw-rfe", ["\\Drafts"], uidvalidity=13),  # "Entwürfe"
                Folder("Junk", ["\\Junk"], uidvalidity=14),
                Folder("Papierkorb", ["\\Trash"], uidvalidity=15),
            )
        }
        self.add("INBOX", "Rechnung Mai", "Ihre Rechnung über 49,00 EUR für Mai.")
        self.add("INBOX", "Team lunch", "Lunch is on Thursday at noon.")
        self.add("Archiv", "Mietvertrag", "Der Mietvertrag für die Wohnung ab Juni.")
        self.add("Entw&APw-rfe", "Halbfertig", "Noch nicht gesendet.")
        self.add("Junk", "Gewinnspiel!!!", "Sie haben gewonnen.")

    # -- changing the mailbox (what the owner does in their mail client) -----------------

    def add(self, folder: str, subject: str, body: str, *, message_id: str = "") -> str:
        box = self.folders[folder]
        self.clock += timedelta(hours=1)
        self.modseq += 1
        uid = box.next_uid
        box.next_uid += 1
        box.messages[uid] = Message(
            uid, raw_mail(subject, body, self.clock, message_id), self.clock, modseq=self.modseq
        )
        return f"{folder}/{box.uidvalidity}/{uid}"

    def flag(self, item_id: str, *flags: str) -> None:
        message = self._message(item_id)
        self.modseq += 1
        message.flags = [*message.flags, *flags]
        message.modseq = self.modseq

    def remove(self, item_id: str) -> None:
        folder, _, uid = item_id.rsplit("/", 2)
        del self.folders[folder].messages[int(uid)]

    def _message(self, item_id: str) -> Message:
        folder, _, uid = item_id.rsplit("/", 2)
        return self.folders[folder].messages[int(uid)]

    # -- what imaplib offers -------------------------------------------------------------

    def connect(self) -> "FakeImapServer":
        return self

    def login(self, user: str, password: str) -> Answer:
        self.commands.append("LOGIN")
        if (user, password) != (USER, PASSWORD):
            raise imaplib.IMAP4.error("b'[AUTHENTICATIONFAILED] Authentication failed.'")
        return "OK", [b"Logged in"]

    def capability(self) -> Answer:
        extra = ("CONDSTORE", "ENABLE") if self.condstore else ()
        self.capabilities = ("IMAP4REV1", "SPECIAL-USE", *extra)
        return "OK", [" ".join(self.capabilities).encode()]

    def enable(self, capability: str) -> Answer:
        self.commands.append(f"ENABLE {capability}")
        return "OK", [None]

    def list_mailboxes(self, directory: str = '""', pattern: str = "*") -> Answer:
        self.commands.append("LIST")
        lines = [
            f'({" ".join(["\\HasNoChildren", *f.flags])}) "/" "{f.name}"'.encode()
            for f in self.folders.values()
        ]
        return "OK", [b'(\\Noselect \\HasChildren) "/" "Shared"', *lines]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> Answer:
        self.commands.append("EXAMINE" if readonly else "SELECT")
        self.selected = self.folders[mailbox.strip('"')]
        return "OK", [str(len(self.selected.messages)).encode()]

    def response(self, code: str) -> Answer:
        if code in self._untagged:  # imaplib hands each untagged answer out once
            return code, self._untagged.pop(code)
        box = self.selected
        assert box is not None
        values = {
            "UIDVALIDITY": box.uidvalidity,
            "UIDNEXT": box.next_uid,
            "HIGHESTMODSEQ": self.modseq if self.condstore else None,
        }
        value = values.get(code)
        return code, [None if value is None else str(value).encode()]

    def uid(self, command: str, *args: str) -> Answer:
        self.commands.append(f"UID {command} {' '.join(args)}")
        box = self.selected
        assert box is not None
        if command == "SEARCH":
            first, last = args[1].split(":")
            uids = sorted(box.messages)
            top = max(uids, default=0)
            hi = top if last == "*" else int(last)
            found = [u for u in uids if int(first) <= u <= hi]
            if not found and last == "*" and top:
                found = [top]  # "n:*" always matches the highest UID
            return "OK", [" ".join(map(str, found)).encode()]
        if command == "FETCH":
            # Like imaplib since Python 3.13.x: exactly a set and the items.
            spec, items = args
            return "OK", self._fetch(box, spec, items, "")
        raise AssertionError(f"unexpected UID {command}")

    def xatom(self, name: str, *args: str) -> Answer:
        """imaplib's raw command: only ``UID FETCH`` with a modifier is expected."""
        assert (name, args[0]) == ("UID", "FETCH"), f"unexpected {name} {args}"
        _, spec, items, modifier = args
        self.commands.append(f"UID FETCH {spec} {items} {modifier}")
        assert self.selected is not None
        self._untagged["FETCH"] = self._fetch(self.selected, spec, items, modifier)
        return "OK", [b"FETCH completed"]

    def logout(self) -> Answer:
        self.commands.append("LOGOUT")
        return "BYE", []

    # -- the webmail -------------------------------------------------------------------

    def serves(self, url: str) -> bool:
        if not url.startswith(WEBMAIL):
            return False
        query = parse_qs(urlsplit(url).query)
        box = self.folders.get(query.get("_mbox", [""])[0])
        return box is not None and int(query.get("_uid", ["0"])[0]) in box.messages

    # -- helpers -----------------------------------------------------------------------

    def _fetch(self, box: Folder, spec: str, items: str, modifier: str) -> list[Any]:
        wanted: set[int] = set()
        top = max(box.messages, default=0)
        for part in spec.split(","):
            lo, _, hi = part.partition(":")
            end = top if hi == "*" else int(hi or lo)
            wanted |= {u for u in box.messages if int(lo) <= u <= end}
        since = re.search(r"CHANGEDSINCE (\d+)", modifier)
        out: list[Any] = []
        for seq, uid in enumerate(sorted(wanted), 1):
            m = box.messages[uid]
            if since and m.modseq <= int(since.group(1)):
                continue
            head = f"{seq} (UID {uid}".encode()
            if "FLAGS" in items:
                head += f" FLAGS ({' '.join(m.flags)})".encode()
            if "RFC822.SIZE" in items:
                head += f" RFC822.SIZE {len(m.raw)}".encode()
            if "INTERNALDATE" in items:
                head += f' INTERNALDATE "{m.internal.strftime("%d-%b-%Y %H:%M:%S +0000")}"'.encode()
            if "BODY.PEEK[]" in items:
                out.append((head + f" BODY[] {{{len(m.raw)}}}".encode(), m.raw))
                out.append(b")")
            elif "BODY.PEEK[HEADER]" in items:
                out.append((head + f" BODY[HEADER] {{{len(m.header)}}}".encode(), m.header))
                out.append(b")")
            else:
                out.append(head + b")")
        return out

    list = list_mailboxes  # imaplib's name; assigned last so `list[...]` above still works
