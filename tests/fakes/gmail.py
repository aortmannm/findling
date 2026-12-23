"""In-memory fakes of Gmail: the REST API with Google's token endpoint, and IMAP.

Both serve the same invented mailbox, so the two connectors are tested on the
same mail. Nothing here talks to Google.
"""

import base64
import email
import email.policy
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from email.utils import format_datetime
from typing import Any
from urllib.parse import parse_qs

import httpx

from seekloft.testing import FakeService, route

type Answer = tuple[str, list[Any]]

T0 = datetime(2026, 3, 2, 8, 0, tzinfo=UTC)
CLIENT_ID = "client-123.apps.example"
CLIENT_SECRET = "client-secret-xyz"
REFRESH = "refresh-token-abc"
APP_PASSWORD = "abcd efgh ijkl mnop"
ADDRESS = "anna@example.com"  # privacy:allow - invented test data
SENDER = "Max Muster <max@example.com>"  # privacy:allow - invented test data


def raw_mail(
    subject: str,
    body: str,
    *,
    when: datetime,
    html: str | None = None,
    attachments: list[tuple[str, str, bytes]] = (),  # type: ignore[assignment]
    sender: str = SENDER,
) -> bytes:
    message = EmailMessage()
    message["From"] = sender
    message["To"] = f"Anna Beispiel <{ADDRESS}>"
    message["Subject"] = subject
    message["Date"] = format_datetime(when)
    message["Message-ID"] = f"<{abs(hash((subject, when)))}@mail.example.com>"
    message.set_content(body)
    if html is not None:
        message.add_alternative(html, subtype="html")
    for filename, mime, data in attachments:
        maintype, subtype = mime.split("/")
        message.add_attachment(data, maintype=maintype, subtype=subtype, filename=filename)
    return message.as_bytes()


@dataclass
class Message:
    gid: int  # Gmail's 64-bit message id
    thread: int
    labels: list[str]  # API label ids (INBOX, Label_1)
    internal: datetime
    raw: bytes
    uid: int = 0
    modseq: int = 0
    #: The size the server reports; set it far above len(raw) to play a huge message
    #: without holding one in memory. Its body must then never be fetched.
    declared_size: int | None = None

    @property
    def size(self) -> int:
        return self.declared_size if self.declared_size is not None else len(self.raw)

    @property
    def header(self) -> bytes:
        return self.raw.split(b"\n\n", 1)[0].replace(b"\r", b"") + b"\n\n"


@dataclass
class Mailbox:
    """The mail both fakes serve, with a change log for the history feed and CONDSTORE."""

    labels: dict[str, str] = field(
        default_factory=lambda: {"Label_1": "Steuer", "Label_2": "Rechnungen"}
    )
    messages: dict[int, Message] = field(default_factory=dict)
    history: list[tuple[int, dict[str, Any]]] = field(default_factory=list)
    history_id: int = 1000
    next_gid: int = 0x18E0000000000001
    next_uid: int = 1
    modseq: int = 50
    clock: datetime = T0

    @classmethod
    def sample(cls) -> "Mailbox":
        box = cls()
        box.add(
            "Rechnung März",
            "Ihre Rechnung über 49,00 EUR für den Monat März.",
            labels=["INBOX", "Label_2"],
        )
        box.add(
            "Lohnsteuerbescheinigung",
            "Anbei die Bescheinigung.",
            labels=["INBOX", "Label_1"],
            attachments=[("bescheinigung.txt", "text/plain", b"Bruttoarbeitslohn 42.000 EUR")],
        )
        box.add(
            "Newsletter",
            "Plain part",
            html="<html><head><style>p{}</style><script>alert(1)</script></head>"
            "<body><p>Fahrrad <b>Federgabel</b> Angebot</p></body></html>",
            labels=["INBOX", "CATEGORY_PROMOTIONS", "UNREAD"],
        )
        box.add("Gewinnspiel!!!", "You won", labels=["SPAM"])
        return box

    def _log(self, record: dict[str, Any]) -> None:
        self.history_id += 1
        self.history.append((self.history_id, record))

    def add(
        self,
        subject: str,
        body: str,
        *,
        labels: list[str],
        html: str | None = None,
        attachments: list[tuple[str, str, bytes]] | None = None,
        thread: int | None = None,
    ) -> str:
        self.clock += timedelta(hours=1)
        gid = self.next_gid
        self.next_gid += 1
        self.modseq += 1
        message = Message(
            gid=gid,
            thread=thread or gid,
            labels=list(labels),
            internal=self.clock,
            raw=raw_mail(subject, body, when=self.clock, html=html, attachments=attachments or []),
            uid=self.next_uid,
            modseq=self.modseq,
        )
        self.next_uid += 1
        self.messages[gid] = message
        self._log({"messagesAdded": [{"message": {"id": format(gid, "x")}}]})
        return format(gid, "x")

    def relabel(self, gid_hex: str, add: list[str]) -> None:
        message = self.messages[int(gid_hex, 16)]
        message.labels += add
        self.modseq += 1
        message.modseq = self.modseq
        self._log({"labelsAdded": [{"message": {"id": gid_hex}, "labelIds": add}]})

    def remove(self, gid_hex: str) -> None:
        del self.messages[int(gid_hex, 16)]
        self._log({"messagesDeleted": [{"message": {"id": gid_hex}}]})

    def newest_first(self) -> list[Message]:
        return sorted(self.messages.values(), key=lambda m: m.internal, reverse=True)


class FakeGmail(FakeService):
    """The Gmail REST API (users/me/...) and Google's token endpoint."""

    base_url = "https://gmail.example"

    def __init__(self, box: Mailbox | None = None, *, page_size: int = 2) -> None:
        super().__init__()
        self.box = box or Mailbox.sample()
        self.page_size = page_size
        self.oldest_history = self.box.history_id
        self.tokens_issued = 0
        self.refresh_tokens = {REFRESH}
        self.codes: dict[str, str] = {}  # code -> PKCE challenge it was issued for

    @property
    def token_url(self) -> str:
        return f"{self.base_url}/token"

    def _authorized(self, request: httpx.Request) -> bool:
        return str(request.headers.get("Authorization", "")).startswith("Bearer access-")

    @route("POST", "/token")
    def token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        if form.get("client_id") != CLIENT_ID or form.get("client_secret") != CLIENT_SECRET:
            return httpx.Response(401, json={"error": "invalid_client"})
        if form.get("grant_type") == "authorization_code":
            if form.get("code") not in self.codes or not form.get("code_verifier"):
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(200, json={"access_token": "access-1", "refresh_token": REFRESH})
        if form.get("refresh_token") not in self.refresh_tokens:
            return httpx.Response(
                400,
                json={
                    "error": "invalid_grant",
                    "error_description": "Token has been expired or revoked.",
                },
            )
        self.tokens_issued += 1
        return httpx.Response(
            200, json={"access_token": f"access-{self.tokens_issued}", "expires_in": 3599}
        )

    @route("GET", "/gmail/v1/users/me/profile")
    def profile(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        return httpx.Response(
            200,
            json={
                "emailAddress": ADDRESS,
                "messagesTotal": len(self.box.messages),
                "historyId": str(self.box.history_id),
            },
        )

    @route("GET", "/gmail/v1/users/me/labels")
    def labels(self, request: httpx.Request) -> httpx.Response:
        system = [
            {"id": i, "name": i, "type": "system"} for i in ("INBOX", "SPAM", "TRASH", "UNREAD")
        ]
        user = [{"id": i, "name": n, "type": "user"} for i, n in self.box.labels.items()]
        return httpx.Response(200, json={"labels": system + user})

    @route("GET", "/gmail/v1/users/me/messages")
    def list_messages(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        q = request.url.params.get("q", "")
        before = re.search(r"before:(\d+)", q)
        after = re.search(r"after:(\d+)", q)
        found = [
            m
            for m in self.box.newest_first()
            if not {"SPAM", "TRASH"} & set(m.labels)
            and (before is None or m.internal.timestamp() < int(before.group(1)))
            and (after is None or m.internal.timestamp() > int(after.group(1)))
        ]
        start = int(request.url.params.get("pageToken", "0"))
        page = found[start : start + self.page_size]
        body: dict[str, Any] = {"resultSizeEstimate": len(found)}
        if page:
            body["messages"] = [
                {"id": format(m.gid, "x"), "threadId": format(m.thread, "x")} for m in page
            ]
        if start + self.page_size < len(found):
            body["nextPageToken"] = str(start + self.page_size)
        return httpx.Response(200, json=body)

    @route("GET", r"/gmail/v1/users/me/messages/(?P<gid>[0-9a-f]+)")
    def message(self, request: httpx.Request, gid: str) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        m = self.box.messages.get(int(gid, 16))
        if m is None:
            return httpx.Response(
                404, json={"error": {"message": "Requested entity was not found."}}
            )
        body: dict[str, Any] = {
            "id": gid,
            "threadId": format(m.thread, "x"),
            "labelIds": m.labels,
            "internalDate": str(int(m.internal.timestamp() * 1000)),
            "sizeEstimate": m.size,
        }
        fmt = request.url.params.get("format", "full")
        if fmt == "raw":
            assert m.declared_size is None, "the body of a huge message was downloaded"
            body["raw"] = base64.urlsafe_b64encode(m.raw).decode().rstrip("=")
        elif fmt == "metadata":
            parsed = email.message_from_bytes(m.header, policy=email.policy.default)
            body["payload"] = {"headers": [{"name": k, "value": str(v)} for k, v in parsed.items()]}
        return httpx.Response(200, json=body)

    @route("GET", "/gmail/v1/users/me/history")
    def history(self, request: httpx.Request) -> httpx.Response:
        start = int(request.url.params["startHistoryId"])
        if start < self.oldest_history:
            return httpx.Response(
                404, json={"error": {"message": "Requested entity was not found."}}
            )
        records = [{"id": str(h), **r} for h, r in self.box.history if h > start]
        return httpx.Response(200, json={"history": records, "historyId": str(self.box.history_id)})

    def serves(self, url: str) -> bool:
        match = re.fullmatch(r"https://mail\.google\.com/mail/u/0/#all/([0-9a-f]+)", url)
        return match is not None and any(
            format(m.thread, "x") == match.group(1) for m in self.box.messages.values()
        )


class FakeImap(FakeService):
    """Gmail's IMAP server as imaplib would see it: All Mail with X-GM-* extensions.

    ``commands`` records every command. Spam and Trash are not in All Mail, as on Gmail.
    """

    base_url = "imap://imap.example"
    #: Before login; CONDSTORE and ENABLE show up only after it, as on Gmail.
    capabilities: tuple[str, ...] = ("IMAP4REV1", "X-GM-EXT-1", "SPECIAL-USE")
    all_mail = "[Gmail]/Alle Nachrichten"

    def __init__(self, box: Mailbox | None = None) -> None:
        super().__init__()
        self.box = box or Mailbox.sample()
        self.uidvalidity = 7
        self.commands: list[str] = []
        self.selected: str | None = None
        self._responses: dict[str, list[bytes]] = {}
        self.password = APP_PASSWORD

    # -- what imaplib offers -----------------------------------------------------------

    def connect(self) -> "FakeImap":
        return self

    def login(self, user: str, password: str) -> Answer:
        self.commands.append("LOGIN")
        if user != ADDRESS or password != self.password:
            import imaplib

            raise imaplib.IMAP4.error("b'[AUTHENTICATIONFAILED] Invalid credentials (Failure)'")
        return "OK", [b"LOGIN completed"]

    def capability(self) -> Answer:
        self.capabilities = ("IMAP4REV1", "X-GM-EXT-1", "SPECIAL-USE", "CONDSTORE", "ENABLE")
        return "OK", [" ".join(self.capabilities).encode()]

    def enable(self, capability: str) -> Answer:
        assert "ENABLE" in self.capabilities, "imaplib refuses ENABLE it hasn't seen"
        self.commands.append(f"ENABLE {capability}")
        return "OK", [None]

    def list_mailboxes(self, directory: str = '""', pattern: str = "*") -> Answer:
        self.commands.append("LIST")
        return "OK", [
            b'(\\HasNoChildren) "/" "INBOX"',
            b'(\\HasChildren \\Noselect) "/" "[Gmail]"',
            b'(\\All \\HasNoChildren) "/" "' + self.all_mail.encode() + b'"',
            b'(\\HasNoChildren \\Junk) "/" "[Gmail]/Spam"',
        ]

    def select(self, mailbox: str = "INBOX", readonly: bool = False) -> Answer:
        self.commands.append("EXAMINE" if readonly else "SELECT")
        self.selected = mailbox.strip('"')
        visible = self._visible()
        self._responses = {
            "UIDVALIDITY": [str(self.uidvalidity).encode()],
            "UIDNEXT": [str(self.box.next_uid).encode()],
            "HIGHESTMODSEQ": [str(self.box.modseq).encode()],
        }
        return "OK", [str(len(visible)).encode()]

    def response(self, code: str) -> Answer:
        if code == "FETCH":  # imaplib hands each untagged answer out once
            return code, self._responses.pop(code, [None])
        return code, self._responses.get(code, [None])

    def uid(self, command: str, *args: str) -> Answer:
        self.commands.append(f"UID {command} {' '.join(args)}")
        if command == "SEARCH":
            first, last = args[1].split(":")
            uids = [m.uid for m in self._visible()]
            top = max(uids, default=0)
            hi = top if last == "*" else int(last)
            lo = int(first)
            found = [u for u in uids if lo <= u <= hi] or ([top] if last == "*" and top else [])
            return "OK", [" ".join(map(str, sorted(found))).encode()]
        if command == "FETCH":
            # Like imaplib since Python 3.13.x: exactly a set and the items.
            spec, items = args
            return "OK", self._fetch(spec, items, "")
        raise AssertionError(f"unexpected UID {command}")

    def xatom(self, name: str, *args: str) -> Answer:
        """imaplib's raw command: only ``UID FETCH`` with a modifier is expected."""
        assert (name, args[0]) == ("UID", "FETCH"), f"unexpected {name} {args}"
        _, spec, items, modifier = args
        self.commands.append(f"UID FETCH {spec} {items} {modifier}")
        self._responses["FETCH"] = self._fetch(spec, items, modifier)
        return "OK", [b"FETCH completed"]

    def logout(self) -> Answer:
        self.commands.append("LOGOUT")
        return "BYE", []

    # -- helpers -----------------------------------------------------------------------

    def _visible(self) -> list[Message]:
        return [m for m in self.box.messages.values() if not {"SPAM", "TRASH"} & set(m.labels)]

    def _labels(self, m: Message) -> bytes:
        names = []
        for label in m.labels:
            if label == "INBOX":
                names.append('"\\\\Inbox"')
            elif label in self.box.labels:
                names.append(f'"{self.box.labels[label]}"')
            elif label in ("UNREAD",) or label.startswith("CATEGORY_"):
                continue
            else:
                names.append("\\" + label.title())
        return ("(" + " ".join(names) + ")").encode()

    def _fetch(self, spec: str, items: str, modifier: str) -> list[Any]:
        visible = {m.uid: m for m in self._visible()}
        wanted: set[int] = set()
        for part in spec.split(","):
            lo, _, hi = part.partition(":")
            top = max(visible, default=0)
            start = int(lo)
            end = top if hi == "*" else int(hi or lo)
            wanted |= {u for u in visible if start <= u <= end}
        since = re.search(r"CHANGEDSINCE (\d+)", modifier)
        out: list[Any] = []
        for seq, uid in enumerate(sorted(wanted), 1):
            m = visible[uid]
            if since and m.modseq <= int(since.group(1)):
                continue
            head = f"{seq} (UID {uid} X-GM-MSGID {m.gid} X-GM-LABELS ".encode() + self._labels(m)
            if "RFC822.SIZE" in items:
                head += f" RFC822.SIZE {m.size}".encode()
            if "X-GM-THRID" in items:
                head += f" X-GM-THRID {m.thread}".encode()
            if "INTERNALDATE" in items:
                head += f' INTERNALDATE "{m.internal.strftime("%d-%b-%Y %H:%M:%S +0000")}"'.encode()
            if "BODY.PEEK[]" in items:
                assert m.declared_size is None, "the body of a huge message was fetched"
                out.append((head + f" BODY[] {{{len(m.raw)}}}".encode(), m.raw))
                out.append(b")")
            elif "BODY.PEEK[HEADER]" in items:
                out.append((head + f" BODY[HEADER] {{{len(m.header)}}}".encode(), m.header))
                out.append(b")")
            else:
                out.append(head + b")")
        return out

    def serves(self, url: str) -> bool:
        match = re.fullmatch(r"https://mail\.google\.com/mail/u/0/#all/([0-9a-f]+)", url)
        return match is not None and any(
            format(m.thread, "x") == match.group(1) for m in self._visible()
        )

    list = list_mailboxes  # imaplib's name; assigned last so `list[...]` above still works
