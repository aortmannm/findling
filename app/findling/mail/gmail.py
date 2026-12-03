"""What both Gmail connectors share: settings, labels, deep links and the item itself.

Both give a message the same id, Gmail's message id in hex (the API's ``id``, IMAP's
``X-GM-MSGID``), so switching the sign-in method keeps every result's identity.
"""

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from urllib.parse import quote

from pydantic import Field, field_validator

from findling.mail.message import Mail
from findling.sdk import ConnectorConfig, Item

#: IMAP's names of Gmail's system labels, mapped to the API's label ids.
IMAP_SYSTEM_LABELS = {
    "\\inbox": "INBOX",
    "\\sent": "SENT",
    "\\draft": "DRAFT",
    "\\drafts": "DRAFT",
    "\\important": "IMPORTANT",
    "\\starred": "STARRED",
    "\\flagged": "STARRED",
    "\\spam": "SPAM",
    "\\junk": "SPAM",
    "\\trash": "TRASH",
}
#: System labels as shown in results; UNREAD and the inbox tabs (CATEGORY_*) are left
#: out, so reading a mail doesn't re-index it.
_SHOWN = {
    "INBOX": "Inbox",
    "SENT": "Sent",
    "DRAFT": "Draft",
    "IMPORTANT": "Important",
    "STARRED": "Starred",
    "SPAM": "Spam",
    "TRASH": "Trash",
    "CHAT": "Chat",
}
_HIDDEN = frozenset({"UNREAD"})


class GmailSettings(ConnectorConfig):
    """Settings both Gmail connectors have."""

    poll_interval: int = Field(300, ge=30, description="Seconds between checks for new mail.")
    account_index: int = Field(
        0,
        ge=0,
        title="Account number in links",
        description="Which signed-in Google account opens results: 0 for the first one in "
        "your browser, 1 for the second, and so on (the number in mail.google.com/mail/u/0).",
    )
    max_attachment_mb: float = Field(
        5.0,
        ge=0,
        title="Largest attachment (MB)",
        description="Attachments up to this size are read (PDF, Office, text); larger ones "
        "are listed by name only. 0: names only.",
    )
    exclude_labels: list[str] = Field(
        default_factory=lambda: ["SPAM", "TRASH"],
        description="Mail with any of these labels is not indexed (SPAM and TRASH, or the "
        "names of your own labels). With 'Sign in with Google', Promotions and Social skip "
        "those inbox tabs, which often hold most of a mailbox.",
    )
    strip_quotes: bool = Field(
        True,
        title="Leave out quoted replies",
        description="Index only what a mail adds: quoted earlier mails and signatures are "
        "cut, as the earlier mails are indexed themselves.",
    )

    @field_validator("exclude_labels")
    @classmethod
    def _strip(cls, v: list[str]) -> list[str]:
        return [label.strip() for label in v if label.strip()]

    @property
    def max_attachment_bytes(self) -> int:
        return int(self.max_attachment_mb * 1024 * 1024)


@dataclass(frozen=True, slots=True)
class Label:
    key: str  # a system label id (INBOX) or a label's own name
    shown: str


def label(key: str) -> Label:
    return Label(
        key, _SHOWN.get(key, key.removeprefix("CATEGORY_").title()) if key.isupper() else key
    )


def imap_label(name: str) -> Label:
    system = IMAP_SYSTEM_LABELS.get(name.casefold())
    return label(system) if system else Label(name, name)


def excluded(labels: Iterable[Label], exclude: Iterable[str]) -> bool:
    unwanted = {e.casefold() for e in exclude}
    return any(lab.key.casefold() in unwanted or lab.shown.casefold() in unwanted for lab in labels)


def thread_link(account_index: int, thread_hex: str | None, message_id: str) -> str:
    """Opens the conversation in Gmail; without a thread id, a search for the message."""
    base = f"https://mail.google.com/mail/u/{account_index}/"
    if thread_hex:
        return f"{base}#all/{thread_hex}"
    return f"{base}#search/{quote('rfc822msgid:' + message_id, safe='')}"


def mail_item(
    *,
    gmail_id: str,
    thread_hex: str | None,
    labels: Iterable[Label],
    mail: Mail,
    received: datetime | None,
    settings: GmailSettings,
    extract: Callable[[bytes, str, str], str],
) -> Item:
    """The searchable item for one message; ``extract(data, filename, mime)`` reads files."""
    shown = [
        lab.shown
        for lab in labels
        if lab.key not in _HIDDEN and not lab.key.startswith("CATEGORY_")
    ]
    when = mail.date or received or datetime.now(UTC)
    head = [
        f"From: {mail.sender}" if mail.sender else "",
        f"To: {mail.to}" if mail.to else "",
        f"Cc: {mail.cc}" if mail.cc else "",
        f"Date: {when.isoformat(timespec='minutes')}",
        f"Labels: {', '.join(shown)}" if shown else "",
    ]
    parts = ["\n".join(line for line in head if line), mail.body]
    for attachment in mail.attachments:
        if attachment.data is None:
            size = attachment.size / 1024 / 1024
            parts.append(f"Attachment: {attachment.filename} ({size:.1f} MB, not read)")
            continue
        text = (
            extract(attachment.data, attachment.filename, attachment.mime)
            if attachment.data
            else ""
        )
        parts.append(f"Attachment: {attachment.filename}\n{text}".rstrip())
    return Item(
        id=gmail_id,
        kind="email",
        title=mail.subject or "(no subject)",
        text="\n\n".join(p for p in parts if p.strip()),
        url=thread_link(settings.account_index, thread_hex, mail.message_id or gmail_id),
        updated=when,
        date=mail.date or received,
        tags=shown,
        extra={
            "from": mail.sender,
            "thread": thread_hex or "",
            "attachments": len(mail.attachments),
        },
    )
