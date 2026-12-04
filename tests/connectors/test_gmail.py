"""Gmail API connector: the conformance suite plus mail-specific behaviour."""

import json
from datetime import UTC, datetime, timedelta

import pytest

from findling.connectors.gmail import GmailConfig, GmailConnector
from findling.sdk import Bookmark, Checkpoint, CursorExpiredError, Delete, Item
from findling.testing import ConnectorConformance
from tests.fakes.gmail import (
    ADDRESS,
    CLIENT_ID,
    CLIENT_SECRET,
    REFRESH,
    SENDER,
    FakeGmail,
    Mailbox,
)


def make(fake: FakeGmail, **options: object) -> GmailConnector:
    config = GmailConfig.model_validate(
        {
            "client_id": CLIENT_ID,
            "client_secret": CLIENT_SECRET,
            "refresh_token": REFRESH,
            "api_url": fake.base_url,
            "token_url": fake.token_url,
            **options,
        }
    )
    return GmailConnector(config, transport=fake.transport)


class TestGmailConformance(ConnectorConformance):
    readonly_posts = frozenset({"/token"})  # Google's token endpoint: issues tokens only

    def make_fake(self) -> FakeGmail:
        return FakeGmail()

    def make_connector(self, fake: FakeGmail) -> GmailConnector:
        return make(fake)

    def add_item(self, fake: FakeGmail) -> str:
        return fake.box.add("Kaufvertrag Auto", "Kaufpreis 1.234 EUR", labels=["INBOX"])

    def change_item(self, fake: FakeGmail, item_id: str) -> None:
        fake.box.relabel(item_id, ["Label_1"])

    def delete_item(self, fake: FakeGmail, item_id: str) -> None:
        fake.box.remove(item_id)


def items(connector: GmailConnector) -> dict[str, Item]:
    return {e.title: e for e in connector.full_sync() if isinstance(e, Item)}


def test_indexes_headers_labels_body_and_attachments() -> None:
    found = items(make(FakeGmail()))
    mail = found["Lohnsteuerbescheinigung"]
    assert mail.kind == "email"
    assert f"From: {SENDER}" in mail.text
    assert f"To: Anna Beispiel <{ADDRESS}>" in mail.text
    assert "Labels: Inbox, Steuer" in mail.text
    assert "Attachment: bescheinigung.txt\nBruttoarbeitslohn 42.000 EUR" in mail.text
    assert mail.tags == ["Inbox", "Steuer"]
    assert mail.date is not None, "from the Date header"
    assert mail.url == f"https://mail.google.com/mail/u/0/#all/{mail.extra['thread']}"


def test_html_mail_is_reduced_to_its_text() -> None:
    mail = items(make(FakeGmail()))["Newsletter"]
    assert "Plain part" in mail.text  # the plain alternative wins
    assert mail.tags == ["Inbox"], "UNREAD and inbox tabs are no labels worth indexing"


def test_spam_and_excluded_labels_are_skipped() -> None:
    assert "Gewinnspiel!!!" not in items(make(FakeGmail()))
    found = items(make(FakeGmail(), exclude_labels=["SPAM", "TRASH", "steuer"]))
    assert "Lohnsteuerbescheinigung" not in found
    assert "Rechnung März" in found
    assert "Newsletter" not in items(make(FakeGmail(), exclude_labels=["Promotions"]))


def test_large_attachments_are_listed_by_name_only() -> None:
    box = Mailbox()
    box.add(
        "Scan",
        "see attached",
        labels=["INBOX"],
        attachments=[("scan.txt", "text/plain", b"x" * 2_000_000)],
    )
    mail = items(make(FakeGmail(box), max_attachment_mb=1))["Scan"]
    assert "Attachment: scan.txt (1.9 MB, not read)" in mail.text
    assert "xxxx" not in mail.text


def test_account_index_goes_into_the_link() -> None:
    mail = items(make(FakeGmail(), account_index=2))["Newsletter"]
    assert (mail.url or "").startswith("https://mail.google.com/mail/u/2/#all/")


def test_first_sync_runs_newest_first_and_resumes_from_a_bookmark() -> None:
    fake = FakeGmail(page_size=2)
    connector = make(fake)
    connector.bookmark_every = 1
    events = list(connector.full_sync())
    titles = [e.title for e in events if isinstance(e, Item)]
    assert titles == ["Newsletter", "Lohnsteuerbescheinigung", "Rechnung März"]
    bookmarks = [e for e in events if isinstance(e, Bookmark)]
    assert bookmarks, "a long first sync must be resumable"
    # Stopped after the first mail: the rest comes from the bookmark.
    rest = list(connector.resume_full_sync(bookmarks[0].position))
    resumed = [e.title for e in rest if isinstance(e, Item)]
    assert "Rechnung März" in resumed
    assert "Lohnsteuerbescheinigung" in resumed
    assert isinstance(rest[-1], Checkpoint)
    assert rest[-1].cursor == next(e for e in events if isinstance(e, Checkpoint)).cursor


def test_an_expired_history_id_asks_for_a_full_sync() -> None:
    fake = FakeGmail()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    fake.oldest_history = fake.box.history_id + 1
    with pytest.raises(CursorExpiredError):
        list(connector.changes(checkpoint.cursor))


def test_moving_mail_to_trash_removes_it() -> None:
    fake = FakeGmail()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    gid = fake.box.add("Alt", "alt", labels=["INBOX"])
    fake.box.relabel(gid, ["TRASH"])
    changes = list(connector.changes(checkpoint.cursor))
    assert Delete(gid) in changes


def test_marking_mail_read_does_not_refetch_it() -> None:
    fake = FakeGmail()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    first = next(iter(fake.box.messages))
    fake.box.relabel(format(first, "x"), ["UNREAD"])
    changes = [c for c in connector.changes(checkpoint.cursor) if not isinstance(c, Checkpoint)]
    assert changes == []


def test_health_names_the_account_and_explains_a_revoked_sign_in() -> None:
    fake = FakeGmail()
    assert make(fake).health().detail == f"Signed in as {ADDRESS}, 4 messages."
    fake.refresh_tokens.clear()
    health = make(fake).health()
    assert not health.ok
    assert "Sign in with Google again" in health.detail


def test_cursor_is_json_with_the_history_id() -> None:
    fake = FakeGmail()
    *_, checkpoint = make(fake).full_sync()
    assert isinstance(checkpoint, Checkpoint)
    assert json.loads(checkpoint.cursor) == {"history": str(fake.box.history_id)}


def test_max_age_days_fetches_only_recent_mail() -> None:
    box = Mailbox.sample()
    box.clock = datetime.now(UTC) - timedelta(days=2)
    box.add("Neue Rechnung", "Frisch", labels=["INBOX"])
    connector = make(FakeGmail(box), max_age_days=30)
    assert set(items(connector)) == {"Neue Rechnung"}
    assert connector.estimated_total() == 1


def test_a_huge_message_is_indexed_by_its_headers_without_downloading_it() -> None:
    box = Mailbox.sample()
    gid = box.add("Riesiger Anhang", "Fotos vom Urlaub", labels=["INBOX"])
    box.messages[int(gid, 16)].declared_size = 200 * 1024 * 1024  # never held in memory
    mail = items(make(FakeGmail(box)))["Riesiger Anhang"]
    assert "Not read: the message is 200 MB." in mail.text
    assert f"From: {SENDER}" in mail.text
    assert "Fotos vom Urlaub" not in mail.text
