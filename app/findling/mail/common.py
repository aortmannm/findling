"""What every mail connector shares: its size and quoting settings and an item's text."""

from collections.abc import Callable, Iterable
from datetime import datetime

from pydantic import Field

from findling.mail.message import Mail
from findling.sdk import ConnectorConfig

#: Text per message beyond which no more attachments are read (the default of
#: ``ingest.max_text_chars``, beyond which nothing is indexed).
MAX_TEXT_CHARS = 200_000


class MailSettings(ConnectorConfig):
    """Settings every mail connector has."""

    poll_interval: int = Field(300, ge=30, description="Seconds between checks for new mail.")
    max_attachment_mb: float = Field(
        5.0,
        ge=0,
        title="Largest attachment (MB)",
        description="Attachments up to this size are read (PDF, Office, text); larger ones "
        "are listed by name only. 0: names only.",
    )
    max_message_mb: float = Field(
        25.0,
        gt=0,
        title="Largest message (MB)",
        description="A larger message is indexed by its headers only (subject, sender, "
        "date), so one huge mail can't exhaust the memory.",
    )
    strip_quotes: bool = Field(
        True,
        title="Leave out quoted replies",
        description="Index only what a mail adds: quoted earlier mails and signatures are "
        "cut, as the earlier mails are indexed themselves.",
    )

    @property
    def max_attachment_bytes(self) -> int:
        return int(self.max_attachment_mb * 1024 * 1024)

    @property
    def max_message_bytes(self) -> int:
        return int(self.max_message_mb * 1024 * 1024)


def mail_text(
    mail: Mail,
    *,
    when: datetime,
    labels: Iterable[str],
    extract: Callable[[bytes, str, str], str],
    too_large: int | None = None,
) -> str:
    """The searchable text of one message: headers, body and attachments.

    ``extract(data, filename, mime)`` reads a file. ``too_large`` is the size of a
    message that was not read beyond its headers. Attachments are read until the
    text reaches ``MAX_TEXT_CHARS``; the rest are listed by name, as the index would
    not take more text anyway.
    """
    shown = list(labels)
    head = [
        f"From: {mail.sender}" if mail.sender else "",
        f"To: {mail.to}" if mail.to else "",
        f"Cc: {mail.cc}" if mail.cc else "",
        f"Date: {when.isoformat(timespec='minutes')}",
        f"Labels: {', '.join(shown)}" if shown else "",
    ]
    parts = ["\n".join(line for line in head if line), mail.body]
    if too_large is not None:
        parts.append(f"Not read: the message is {too_large / 1024 / 1024:.0f} MB.")
    for attachment in mail.attachments:
        if attachment.data is None or sum(map(len, parts)) >= MAX_TEXT_CHARS:
            size = attachment.size / 1024 / 1024
            parts.append(f"Attachment: {attachment.filename} ({size:.1f} MB, not read)")
            continue
        text = (
            extract(attachment.data, attachment.filename, attachment.mime)
            if attachment.data
            else ""
        )
        parts.append(f"Attachment: {attachment.filename}\n{text}".rstrip())
    return "\n\n".join(p for p in parts if p.strip())
