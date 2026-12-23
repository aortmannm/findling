"""One e-mail as plain, searchable text: headers, body and attachments.

Only the text a mail adds is kept: quoted replies and signatures are cut (the
earlier mails of a thread are indexed themselves), and so are a newsletter's
hidden preview text, link-only lines and unsubscribe footers. Less text means
less to embed, and fewer results that only matched an old quote.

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


def parse(raw: bytes, *, max_attachment_bytes: int, strip_quotes: bool = True) -> Mail:
    """Parse an RFC 822 message. Attachments above ``max_attachment_bytes`` keep no data.

    ``strip_quotes`` cuts quoted replies and signatures from the body.
    """
    message = email.message_from_bytes(raw, policy=email.policy.default)
    assert isinstance(message, EmailMessage)
    return Mail(
        subject=_header(message, "Subject"),
        sender=_addresses(message, "From"),
        to=_addresses(message, "To"),
        cc=_addresses(message, "Cc"),
        date=_date(message),
        message_id=_header(message, "Message-ID").strip().strip("<>"),
        body=_body(message, strip_quotes=strip_quotes),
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


def _body(message: EmailMessage, *, strip_quotes: bool) -> str:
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
        return html_to_text(content, strip_quotes=strip_quotes)
    return _tidy(_without_links(without_quotes(content) if strip_quotes else content))


def _attachments(message: EmailMessage, limit: int) -> list[Attachment]:
    found = []
    for part in message.iter_attachments():
        if part.is_multipart() or part.get_content_maintype() == "message":
            continue
        filename = part.get_filename() or ""
        if not filename:
            continue  # inline images and the like
        size = _decoded_size(part)
        data: bytes | None = None
        if size <= limit:  # a larger one is never decoded: no second copy in memory
            payload = part.get_payload(decode=True)
            data = payload if isinstance(payload, bytes) else b""
            size = len(data)
        found.append(
            Attachment(
                filename=" ".join(filename.split()),
                mime=part.get_content_type(),
                size=size,
                data=data,
            )
        )
    return found


# -- quotes and signatures ------------------------------------------------------------

_REPLY_HEADER = re.compile(
    r"^(On\s.{4,200}\swrote:"  # Gmail, Apple Mail, Thunderbird (en)
    r"|Am\s.{4,200}\sschrieb\s?.{0,200}:"  # the same in German
    r"|-{2,}\s*(Original Message|Ursprüngliche Nachricht)\s*-{2,})\s*$",
    re.IGNORECASE,
)
_HEADER_FROM = re.compile(r"^\*?(From|Von):\*?\s", re.IGNORECASE)
_HEADER_SENT = re.compile(r"^\*?(Sent|Gesendet|Date|Datum):\*?\s", re.IGNORECASE)
_FORWARD = re.compile(r"^-{2,}\s*(Forwarded message|Weitergeleitete Nachricht)", re.IGNORECASE)
#: Lines after a signature delimiter that still look like a signature.
_SIGNATURE_LINES = 10


def without_quotes(text: str) -> str:
    """``text`` without quoted replies (``> ...``, "On ... wrote:" and what follows)
    and without a short signature after ``-- ``. Text that is nothing but a quote,
    and forwarded mail, stay as they are."""
    lines = text.replace("\r\n", "\n").split("\n")
    cut = _reply_start(lines)
    kept = [line for line in lines[:cut] if not line.lstrip().startswith(">")]
    if not any(line.strip() for line in kept):
        return text
    for i in range(len(kept) - 1, -1, -1):
        if kept[i].rstrip() == "--":
            tail = [line for line in kept[i + 1 :] if line.strip()]
            if len(tail) <= _SIGNATURE_LINES and any(line.strip() for line in kept[:i]):
                kept = kept[:i]
            break
    return "\n".join(kept).strip()


def _reply_start(lines: list[str]) -> int:
    """Where the quoted earlier mail begins, or ``len(lines)``."""
    for i, line in enumerate(lines):
        stripped = line.strip()
        if _FORWARD.match(stripped):
            break  # a forwarded mail is the content
        joined = f"{stripped} {lines[i + 1].strip()}" if i + 1 < len(lines) else stripped
        if _REPLY_HEADER.match(stripped) or _REPLY_HEADER.match(joined):
            return i
        if _HEADER_FROM.match(stripped) and any(
            _HEADER_SENT.match(n.strip()) for n in lines[i + 1 : i + 4]
        ):
            return i
    return len(lines)


# -- HTML ------------------------------------------------------------------------------

_VOID = frozenset(
    {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"}
)
_LINK_ONLY = re.compile(r"^\s*(<?https?://\S+>?\s*)+$")
_FOOTER = re.compile(
    r"unsubscribe|abmelden|abbestellen|austragen|view\s(it\s|this\s)?(e-?mail\s)?in\s"
    r"(your\s|a\s)?browser|im\sbrowser\s(an)?sehen|online\sansehen|"
    r"(manage|update)\s(your\s)?(e-?mail\s|subscription\s)?preferences|"
    r"einstellungen\s(verwalten|ändern)",
    re.IGNORECASE,
)
#: A footer line is short; a longer line that mentions unsubscribing is content.
_FOOTER_MAX = 80


def _decoded_size(part: EmailMessage) -> int:
    """About how many bytes the part decodes to, without decoding it."""
    encoded = part.get_payload(decode=False)
    length = len(encoded) if isinstance(encoded, str | bytes) else 0
    if part.get("Content-Transfer-Encoding", "").strip().lower() == "base64":
        return length * 3 // 4  # line breaks make this a slight overestimate
    return length


class _TextOnly(HTMLParser):
    _SKIP = frozenset({"script", "style", "head", "title", "template", "noscript"})
    _BREAK = frozenset({"br", "p", "div", "tr", "li", "h1", "h2", "h3", "h4", "table", "hr"})

    def __init__(self, *, strip_quotes: bool) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._strip_quotes = strip_quotes
        self._open: list[tuple[str, bool]] = []  # open elements, and whether hidden
        self._hidden = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in self._BREAK:
            self.parts.append("\n")
        if tag in _VOID:
            return
        hidden = tag in self._SKIP or self._invisible(tag, dict(attrs))
        self._open.append((tag, hidden))
        self._hidden += hidden

    def handle_endtag(self, tag: str) -> None:
        if tag in self._BREAK:
            self.parts.append("\n")
        if not any(name == tag for name, _ in self._open):
            return  # a stray end tag
        while self._open:
            name, hidden = self._open.pop()
            self._hidden -= hidden
            if name == tag:
                return

    def handle_data(self, data: str) -> None:
        if not self._hidden:
            self.parts.append(data)

    def _invisible(self, tag: str, attrs: dict[str, str | None]) -> bool:
        style = (attrs.get("style") or "").replace(" ", "").lower()
        if "display:none" in style:
            return True  # a newsletter's preview text
        if not self._strip_quotes:
            return False
        classes = (attrs.get("class") or "").split()
        return "gmail_quote" in classes or (
            tag == "blockquote" and (attrs.get("type") or "").lower() == "cite"
        )


def html_to_text(html: str, *, strip_quotes: bool = True) -> str:
    """The visible text of an HTML mail; markup, scripts, styles, link-only lines and
    unsubscribe footers are dropped, and with ``strip_quotes`` quoted replies too."""
    parser = _TextOnly(strip_quotes=strip_quotes)
    parser.feed(html)
    parser.close()
    text = "".join(parser.parts)
    if strip_quotes:
        text = without_quotes(text)
    lines = text.split("\n")
    return _tidy(
        _without_links(
            "\n".join(
                line
                for line in lines
                if not (len(line.strip()) <= _FOOTER_MAX and _FOOTER.search(line))
            )
        )
    )


def _without_links(text: str) -> str:
    """Lines that are nothing but links (tracking URLs) are not worth searching."""
    return "\n".join(line for line in text.split("\n") if not _LINK_ONLY.match(line))


def _tidy(text: str) -> str:
    lines = [" ".join(line.split()) for line in text.replace("\r", "").split("\n")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip()
