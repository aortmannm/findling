"""One e-mail as plain, searchable text: headers, body and attachments.

Mail is untrusted input. HTML bodies are reduced to their text on the server
(scripts, styles and markup are dropped, never rendered), and the result is plain
text like any other item: the web app escapes it when it shows a snippet, and Ask
hands it to the answer model as quoted data.
"""

import email
import email.policy
import re
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import getaddresses, parsedate_to_datetime
from html.parser import HTMLParser


@dataclass(frozen=True, slots=True)
class Attachment:
    filename: str
    mime: str
    size: int
    data: bytes | None  # None: larger than the limit, only the name is indexed


@dataclass(frozen=True, slots=True)
class Mail:
    subject: str
    sender: str
    to: str
    cc: str
    date: datetime | None
    message_id: str
    body: str
    attachments: list[Attachment] = field(default_factory=list)


def parse(raw: bytes, *, max_attachment_bytes: int) -> Mail:
    """Parse an RFC 822 message. Attachments above ``max_attachment_bytes`` keep no data."""
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(message, EmailMessage)
    return Mail(
        subject=_header(message, "Subject"),
        sender=_addresses(message, "From"),
        to=_addresses(message, "To"),
        cc=_addresses(message, "Cc"),
        date=_date(message),
        message_id=_header(message, "Message-ID").strip().strip("<>"),
        body=_body(message),
        attachments=list(_attachments(message, max_attachment_bytes)),
    )


def _header(message: EmailMessage, name: str) -> str:
    try:
        value = message.get(name)
    except (ValueError, IndexError):  # a malformed header must not lose the mail
        value = message.get_all(name, [""])[0] if message.get_all(name) else ""
    return " ".join(str(value or "").split())


def _addresses(message: EmailMessage, name: str) -> str:
    try:
        values = [str(v) for v in message.get_all(name, [])]
    except (ValueError, IndexError):
        return _header(message, name)
    pairs = getaddresses(values)
    return ", ".join(f"{n} <{a}>" if n and a else n or a for n, a in pairs if n or a)


def _date(message: EmailMessage) -> datetime | None:
    value = _header(message, "Date")
    if not value:
        return None
    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, IndexError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _body(message: EmailMessage) -> str:
    try:
        part = message.get_body(preferencelist=("plain", "html"))
    except (KeyError, LookupError):
        part = None
    if part is None:
        return ""
    try:
        content = part.get_content()
    except (LookupError, ValueError, AssertionError):
        payload = part.get_payload(decode=True)
        content = payload.decode("utf-8", "replace") if isinstance(payload, bytes) else ""
    if not isinstance(content, str):
        return ""
    if part.get_content_subtype() == "html":
        return html_to_text(content)
    return _tidy(content)


def _attachments(message: EmailMessage, limit: int) -> list[Attachment]:
    found = []
    for part in message.iter_attachments():
        if part.is_multipart() or part.get_content_maintype() == "message":
            continue
        payload = part.get_payload(decode=True)
        data = payload if isinstance(payload, bytes) else b""
        filename = part.get_filename() or ""
        if not filename:
            continue  # inline images and the like
        found.append(
            Attachment(
                filename=" ".join(filename.split()),
                mime=part.get_content_type(),
                size=len(data),
                data=data if len(data) <= limit else None,
            )
        )
    return found


class _TextOnly(HTMLParser):
    _SKIP = frozenset({"script", "style", "head", "title", "template", "noscript"})
    _BREAK = frozenset({"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "hr"})

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skipping = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._SKIP:
            self._skipping += 1
        elif tag in self._BREAK:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in self._SKIP:
            self._skipping = max(0, self._skipping - 1)
        elif tag in self._BREAK:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skipping:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    """The visible text of an HTML mail; markup, scripts and styles are dropped."""
    parser = _TextOnly()
    parser.feed(html)
    parser.close()
    return _tidy("".join(parser.parts))


def _tidy(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.replace("\r", "").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
