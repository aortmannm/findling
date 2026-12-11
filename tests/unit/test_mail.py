"""Mail parsing and the read-only IMAP layer, without a server."""

from datetime import UTC, datetime
from email.message import EmailMessage

import pytest

from findling.connectors.gmail import GmailConnector
from findling.connectors.gmail_imap import GmailImapConnector
from findling.mail.gmail import thread_link
from findling.mail.imap import ImapError, ReadOnlyImap, decode_mutf7
from findling.mail.message import html_to_text, parse
from tests.fakes.gmail import ADDRESS, APP_PASSWORD, SENDER, FakeImap, raw_mail


def test_html_only_mail_keeps_the_visible_text_and_drops_code() -> None:
    html = (
        "<html><head><title>x</title><style>.a{color:red}</style></head><body>"
        "<script>steal()</script><p>Termin am <b>Montag</b></p><p>Grüße&nbsp;Anna</p></body></html>"
    )
    assert html_to_text(html) == "Termin am Montag\n\nGrüße\xa0Anna".replace("\xa0", " ")


def test_parse_reads_headers_body_and_skips_data_of_large_attachments() -> None:
    raw = raw_mail(
        "Angebot",
        "Siehe Anhang.",
        when=datetime(2026, 1, 2, 9, 30, tzinfo=UTC),
        attachments=[
            ("a.txt", "text/plain", b"small"),
            ("b.bin", "application/octet-stream", b"0" * 100),
        ],
    )
    mail = parse(raw, max_attachment_bytes=50)
    assert (mail.subject, mail.body) == ("Angebot", "Siehe Anhang.")
    assert mail.sender == SENDER
    assert mail.date == datetime(2026, 1, 2, 9, 30, tzinfo=UTC)
    assert [(a.filename, a.data) for a in mail.attachments] == [
        ("a.txt", b"small"),
        ("b.bin", None),
    ]


def test_modified_utf7_label_names() -> None:
    assert decode_mutf7("[Gmail]/Gesendet") == "[Gmail]/Gesendet"
    assert decode_mutf7("Entw&APw-rfe") == "Entwürfe"
    assert decode_mutf7("Tom &- Jerry") == "Tom & Jerry"


def test_links_open_the_thread_or_fall_back_to_a_message_id_search() -> None:
    assert thread_link(1, "18e0abc", "x@y") == "https://mail.google.com/mail/u/1/#all/18e0abc"
    assert thread_link(0, None, "abc@mail.example.com") == (  # privacy:allow - a made-up id
        "https://mail.google.com/mail/u/0/#search/rfc822msgid%3Aabc%40mail.example.com"
    )


@pytest.mark.parametrize("connector", [GmailConnector, GmailImapConnector])
def test_phones_open_gmail_links_in_the_gmail_app(connector: type[GmailConnector]) -> None:
    # The Android app doesn't claim mail.google.com links, so a plain link stays in
    # the browser; the web app names Gmail's package and keeps the link as fallback.
    link = thread_link(0, "18e0abc", "x@y")
    gmail = object.__new__(connector)  # app_url needs no sign-in
    assert connector.android_package == "com.google.android.gm"
    assert gmail.app_url(link) == link
    assert gmail.app_url("https://elsewhere.example/x") is None


def test_fetch_answers_with_literals_are_parsed() -> None:
    imap = ReadOnlyImap(FakeImap())
    imap.login(ADDRESS, APP_PASSWORD)
    imap.examine("[Gmail]/Alle Nachrichten")
    messages = imap.fetch(
        [1, 2], "(UID X-GM-MSGID X-GM-THRID X-GM-LABELS INTERNALDATE BODY.PEEK[])"
    )
    assert [m["UID"] for m in messages] == [1, 2]
    assert isinstance(messages[0]["BODY[]"], bytes)
    assert messages[0]["X-GM-LABELS"] == ["\\Inbox", "Rechnungen"]


@pytest.mark.parametrize("items", ["(BODY[])", "(UID RFC822)", "(BODY[TEXT])", "(RFC822.TEXT)"])
def test_fetches_that_would_mark_mail_read_are_refused(items: str) -> None:
    fake = FakeImap()
    with pytest.raises(ImapError, match="mark mail as read"):
        ReadOnlyImap(fake).fetch([1], items)
    assert not any(c.startswith("UID FETCH") for c in fake.commands)


def test_peek_and_size_are_allowed() -> None:
    ReadOnlyImap(FakeImap()).fetch([1], "(UID RFC822.SIZE BODY.PEEK[])")


def test_an_attachment_above_the_limit_is_never_decoded(monkeypatch: pytest.MonkeyPatch) -> None:
    raw = raw_mail(
        "Scan",
        "Anbei.",
        when=datetime(2026, 1, 2, tzinfo=UTC),
        attachments=[("scan.pdf", "application/pdf", b"%PDF" + b"0" * 3_000_000)],
    )
    decoded: list[bool] = []
    original = EmailMessage.get_payload

    def spy(self: EmailMessage, *args: object, **kwargs: object) -> object:
        decoded.append(bool(kwargs.get("decode")) and self.get_filename() == "scan.pdf")
        return original(self, *args, **kwargs)  # type: ignore[call-overload]

    monkeypatch.setattr(EmailMessage, "get_payload", spy)
    [attachment] = parse(raw, max_attachment_bytes=1_000_000).attachments
    assert attachment.data is None
    assert 2_900_000 < attachment.size < 3_200_000
    assert not any(decoded)
