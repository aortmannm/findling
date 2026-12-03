"""What of a mail body is worth indexing: the new text, not quotes, signatures or chrome."""

from datetime import UTC, datetime

from findling.mail.message import html_to_text, parse, without_quotes
from tests.fakes.gmail import raw_mail

REPLY_EN = """Sounds good, Thursday works for me.

On Mon, 2 Mar 2026 at 10:15, Max Muster wrote:
> Shall we meet on Thursday?
> Max
"""

REPLY_DE = """Passt, ich bringe die Unterlagen mit.

Am 02.03.2026 um 10:15 schrieb Max Muster:
> Kannst du die Unterlagen mitbringen?
"""

OUTLOOK = """Invoice attached.

-----Original Message-----
From: Max Muster
Sent: Monday, March 2, 2026 10:15
Subject: Invoice
Please send the invoice.
"""

OUTLOOK_DE = """Rechnung anbei.

Von: Max Muster
Gesendet: Montag, 2. März 2026 10:15
An: Anna Beispiel
Betreff: Rechnung

Bitte schicken Sie die Rechnung.
"""


def test_quoted_replies_are_cut_in_english_and_german() -> None:
    assert without_quotes(REPLY_EN) == "Sounds good, Thursday works for me."
    assert without_quotes(REPLY_DE) == "Passt, ich bringe die Unterlagen mit."
    assert without_quotes(OUTLOOK) == "Invoice attached."
    assert without_quotes(OUTLOOK_DE) == "Rechnung anbei."


def test_inline_quotes_are_dropped_but_answers_between_them_stay() -> None:
    text = "> Kommst du?\nJa.\n> Um wie viel Uhr?\nUm acht."
    assert without_quotes(text) == "Ja.\nUm acht."


def test_a_short_signature_after_the_delimiter_is_cut() -> None:
    text = "Die Reifen sind da.\n\n-- \nWerkstatt Beispiel\nTel. 0000 000000\n"
    assert without_quotes(text) == "Die Reifen sind da."


def test_a_long_tail_after_dashes_is_kept() -> None:
    tail = "\n".join(f"Punkt {n}" for n in range(30))
    text = f"Liste:\n--\n{tail}"
    assert without_quotes(text) == text


def test_a_mail_that_is_only_a_quote_keeps_it() -> None:
    text = "On Mon, 2 Mar 2026, Max wrote:\n> Shall we meet?"
    assert without_quotes(text) == text


def test_forwarded_mail_is_the_content_and_stays() -> None:
    text = (
        "FYI\n\n---------- Forwarded message ---------\nFrom: Max\n"
        "Subject: Tickets\n\nYour tickets for the 14th."
    )
    assert without_quotes(text) == text


def test_html_quotes_hidden_text_and_unsubscribe_footers_are_dropped() -> None:
    html = (
        '<div style="display:none">Preview text nobody sees</div>'
        "<p>Neue Federgabel im Angebot</p>"
        '<div class="gmail_quote"><p>Old message</p></div>'
        '<blockquote type="cite">Older message</blockquote>'
        '<p><a href="https://example.com/u">Unsubscribe</a> | '
        "<a href='https://example.com/b'>View in browser</a></p>"
        "<p>Newsletter abbestellen</p>"
        "<p>https://example.com/track?id=0123456789abcdef</p>"
    )
    assert html_to_text(html) == "Neue Federgabel im Angebot"


def test_quotes_can_be_kept() -> None:
    raw = raw_mail("Re: Termin", REPLY_DE, when=datetime(2026, 3, 2, tzinfo=UTC))
    assert "Unterlagen mitbringen" not in parse(raw, max_attachment_bytes=0).body
    kept = parse(raw, max_attachment_bytes=0, strip_quotes=False).body
    assert "Kannst du die Unterlagen mitbringen?" in kept
