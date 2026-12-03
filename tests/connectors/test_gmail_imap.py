"""Gmail IMAP connector: the conformance suite plus IMAP-specific behaviour."""

import json
import tracemalloc

import pytest

from findling.connectors import gmail_imap
from findling.connectors.gmail_imap import GmailImapConfig, GmailImapConnector
from findling.sdk import Bookmark, Checkpoint, CursorExpiredError, Delete, Item, Reconcile
from findling.testing import ConnectorConformance
from tests.fakes.gmail import ADDRESS, APP_PASSWORD, FakeImap, Mailbox

_WRITES = ("STORE", "COPY", "MOVE", "EXPUNGE", "APPEND", "DELETE", "SELECT", "CREATE", "RENAME")


def make(fake: FakeImap, **options: object) -> GmailImapConnector:
    config = GmailImapConfig.model_validate(
        {"email": ADDRESS, "app_password": APP_PASSWORD, **options}
    )
    connector = GmailImapConnector(config)
    connector.connect = fake.connect
    return connector


class TestGmailImapConformance(ConnectorConformance):
    def make_fake(self) -> FakeImap:
        return FakeImap()

    def make_connector(self, fake: FakeImap) -> GmailImapConnector:
        return make(fake, reconcile_hours=1e-9)

    def add_item(self, fake: FakeImap) -> str:
        return fake.box.add("Kaufvertrag Auto", "Kaufpreis 1.234 EUR", labels=["INBOX"])

    def change_item(self, fake: FakeImap, item_id: str) -> None:
        fake.box.relabel(item_id, ["Label_1"])

    def delete_item(self, fake: FakeImap, item_id: str) -> None:
        fake.box.remove(item_id)


def events(connector: GmailImapConnector) -> list[object]:
    return list(connector.full_sync())


def test_reads_all_mail_read_only_without_marking_anything_read() -> None:
    fake = FakeImap()
    connector = make(fake, reconcile_hours=1e-9)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    fake.box.add("Neu", "neu", labels=["INBOX"])
    list(connector.changes(checkpoint.cursor))
    assert "EXAMINE" in fake.commands
    assert "ENABLE CONDSTORE" in fake.commands, "label changes need CONDSTORE (seen after login)"
    assert fake.selected == FakeImap.all_mail, "found via SPECIAL-USE \\All, not by name"
    writes = [
        c
        for c in fake.commands
        if c.split()[0] in _WRITES or c.startswith(("UID STORE", "UID COPY", "UID MOVE"))
    ]
    assert writes == []
    fetches = [c for c in fake.commands if c.startswith("UID FETCH")]
    assert fetches
    assert all("BODY[" not in c.replace("BODY.PEEK[", "") for c in fetches)


def test_same_ids_links_and_labels_as_the_api() -> None:
    found = {e.title: e for e in events(make(FakeImap())) if isinstance(e, Item)}
    mail = found["Lohnsteuerbescheinigung"]
    box = Mailbox.sample()
    gid = next(m.gid for m in box.messages.values() if b"Lohnsteuer" in m.raw)
    assert mail.id == format(gid, "x"), "X-GM-MSGID in hex = the API's message id"
    assert mail.url == f"https://mail.google.com/mail/u/0/#all/{format(gid, 'x')}"
    assert mail.tags == ["Inbox", "Steuer"]
    assert "Attachment: bescheinigung.txt" in mail.text
    assert "Gewinnspiel!!!" not in found, "Spam is not in All Mail"


def test_first_sync_is_newest_first_and_resumable() -> None:
    fake = FakeImap()
    connector = make(fake)
    connector.bookmark_every = 1
    first = events(connector)
    titles = [e.title for e in first if isinstance(e, Item)]
    assert titles == ["Newsletter", "Lohnsteuerbescheinigung", "Rechnung März"]
    bookmark = next(e for e in first if isinstance(e, Bookmark))
    rest = [e.title for e in connector.resume_full_sync(bookmark.position) if isinstance(e, Item)]
    assert rest == ["Lohnsteuerbescheinigung", "Rechnung März"]


def test_a_new_uidvalidity_asks_for_a_full_sync() -> None:
    fake = FakeImap()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    fake.uidvalidity += 1
    try:
        list(connector.changes(checkpoint.cursor))
    except CursorExpiredError:
        return
    raise AssertionError("a changed UIDVALIDITY must expire the cursor")


def test_label_changes_are_picked_up_and_an_excluded_label_removes_the_mail() -> None:
    fake = FakeImap()
    connector = make(fake, exclude_labels=["SPAM", "TRASH", "Rechnungen"])
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    newsletter = next(
        format(m.gid, "x") for m in fake.box.messages.values() if b"Newsletter" in m.raw
    )
    fake.box.relabel(newsletter, ["Label_2"])
    changes = list(connector.changes(checkpoint.cursor))
    assert Delete(newsletter) in changes


def test_reconcile_lists_current_ids_now_and_then() -> None:
    fake = FakeImap()
    connector = make(fake, reconcile_hours=1)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    assert not any(isinstance(e, Reconcile) for e in connector.changes(checkpoint.cursor))
    stale = json.dumps({**json.loads(checkpoint.cursor), "reconciled": 0})
    reconcile = next(e for e in connector.changes(stale) if isinstance(e, Reconcile))
    assert len(reconcile.ids) == 3


def test_health_explains_a_wrong_password() -> None:
    fake = FakeImap()
    assert make(fake).health().detail == f"Signed in as {ADDRESS}, 3 messages."
    fake.password = "something else"
    health = make(fake).health()
    assert not health.ok
    assert "app password" in health.detail


HUGE = 200 * 1024 * 1024  # declared by the fake, never held in memory


def huge_mailbox() -> Mailbox:
    box = Mailbox.sample()
    gid = box.add("Riesiger Anhang", "Fotos vom Urlaub", labels=["INBOX"])
    box.messages[int(gid, 16)].declared_size = HUGE
    return box


def test_a_huge_message_is_indexed_by_its_header_without_fetching_it() -> None:
    tracemalloc.start()
    try:
        found = {e.title: e for e in events(make(FakeImap(huge_mailbox()))) if isinstance(e, Item)}
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert "Not read: the message is 200 MB." in found["Riesiger Anhang"].text
    assert "Fotos vom Urlaub" not in found["Riesiger Anhang"].text
    assert "Rechnung März" in found  # the others are read as usual
    assert peak < 20 * 1024 * 1024


def test_bodies_are_fetched_in_groups_of_bounded_size(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(gmail_imap, "_FETCH_BYTES", 1)  # every message alone
    fake = FakeImap()
    events(make(fake))
    bodies = [c for c in fake.commands if "BODY.PEEK[]" in c]
    assert len(bodies) == 3  # the sample's three mails outside spam, one per FETCH
