"""Generic IMAP connector: the conformance suite plus IMAP-specific behaviour."""

import json

import pytest
from pydantic import ValidationError

from findling.connectors.imap import ImapConfig, ImapConnector
from findling.sdk import Bookmark, Checkpoint, Item, Reconcile
from findling.testing import ConnectorConformance
from tests.fakes.imap import PASSWORD, ROUNDCUBE, USER, FakeImapServer

_WRITES = ("STORE", "COPY", "MOVE", "EXPUNGE", "APPEND", "DELETE", "SELECT", "CREATE", "RENAME")


def make(fake: FakeImapServer, **options: object) -> ImapConnector:
    config = ImapConfig.model_validate(
        {"host": "imap.example.org", "username": USER, "password": PASSWORD, **options}
    )
    connector = ImapConnector(config)
    connector.connect = fake.connect
    return connector


class TestImapConformance(ConnectorConformance):
    def make_fake(self) -> FakeImapServer:
        return FakeImapServer()

    def make_connector(self, fake: FakeImapServer) -> ImapConnector:
        return make(fake, reconcile_hours=1e-9, link_template=ROUNDCUBE)

    def add_item(self, fake: FakeImapServer) -> str:
        return fake.add("INBOX", "Kaufvertrag Auto", "Kaufpreis 1.234 EUR")

    def change_item(self, fake: FakeImapServer, item_id: str) -> None:
        fake.flag(item_id, "\\Flagged")

    def delete_item(self, fake: FakeImapServer, item_id: str) -> None:
        fake.remove(item_id)


def items(connector: ImapConnector) -> dict[str, Item]:
    return {e.title: e for e in connector.full_sync() if isinstance(e, Item)}


def cursor_of(connector: ImapConnector) -> str:
    *_, last = connector.full_sync()
    assert isinstance(last, Checkpoint)
    return last.cursor


def test_reads_every_folder_but_junk_trash_and_drafts_without_writing() -> None:
    fake = FakeImapServer()
    connector = make(fake, reconcile_hours=1e-9)
    found = items(connector)
    assert set(found) == {"Rechnung Mai", "Team lunch", "Mietvertrag"}
    assert found["Mietvertrag"].tags == ["Archiv"]
    list(connector.changes(cursor_of(connector)))
    assert "SELECT" not in fake.commands
    assert "EXAMINE" in fake.commands
    assert not [c for c in fake.commands if c.split()[0] in _WRITES]
    fetches = [c for c in fake.commands if c.startswith("UID FETCH")]
    assert fetches
    assert all("BODY[" not in c.replace("BODY.PEEK[", "") for c in fetches)


def test_chosen_folders_by_their_shown_name() -> None:
    found = items(make(FakeImapServer(), folders=["entwürfe"]))
    assert set(found) == {"Halbfertig"}
    assert found["Halbfertig"].tags == ["Entwürfe"]


def test_a_missing_folder_fails_health_with_its_name() -> None:
    health = make(FakeImapServer(), folders=["Nope"]).health()
    assert not health.ok
    assert "Nope" in health.detail


def test_wrong_password_says_so() -> None:
    health = make(FakeImapServer(), password="wrong").health()
    assert not health.ok
    assert "refused the sign-in" in health.detail


def test_without_a_link_template_items_have_no_link() -> None:
    connector = make(FakeImapServer())
    assert ImapConnector.links_optional
    assert all(item.url is None for item in items(connector).values())


def test_link_template_fills_in_url_encoded_values() -> None:
    fake = FakeImapServer()
    mid = "<a+b/c@example.org>"  # privacy:allow - invented
    fake.add("Entw&APw-rfe", "Entwurf", "x", message_id=mid)
    template = "https://mail.example.org/m/{mailbox}/{uid}?id={message_id}"
    found = items(make(fake, folders=["Entwürfe"], link_template=template))
    assert found["Entwurf"].url == (
        "https://mail.example.org/m/Entw%26APw-rfe/2?id=a%2Bb%2Fc%40example.org"
    )


def test_a_changed_link_template_applies_to_indexed_mail() -> None:
    indexed = items(make(FakeImapServer()))["Mietvertrag"]  # indexed without a template
    later = make(FakeImapServer(), link_template=ROUNDCUBE)
    assert later.link(indexed.id, indexed.url, indexed.extra) == (
        "https://webmail.example.org/?_task=mail&_mbox=Archiv&_uid=1&_action=show"
    )
    assert make(FakeImapServer()).link(indexed.id, "https://old.example/x", {}) is None


@pytest.mark.parametrize(
    ("template", "message"),
    [
        ("javascript:alert(1)//{uid}", "http(s)"),
        ("ftp://mail.example.org/{uid}", "http(s)"),
        ("https://mail.example.org/{folder}/{uid}", "{folder}"),
        ("https://mail.example.org/{uid!r}", "format option"),
        ("https://mail.example.org/{uid", "brace"),
        ("https://mail.example.org/?_mbox={mailbox}", "needs {uid} or {message_id}"),
    ],
)
def test_bad_link_templates_are_refused_at_config_time(template: str, message: str) -> None:
    with pytest.raises(ValidationError, match=message.replace("(", r"\(").replace(")", r"\)")):
        ImapConfig.model_validate(
            {"host": "h", "username": "u", "password": "p", "link_template": template}
        )


def test_an_empty_link_template_means_none() -> None:
    config = ImapConfig.model_validate(
        {"host": "h", "username": "u", "password": "p", "link_template": "  "}
    )
    assert config.link_template is None


def test_flag_changes_are_found_without_condstore_only_by_new_mail() -> None:
    fake = FakeImapServer(condstore=False)
    connector = make(fake)
    cursor = cursor_of(connector)
    first = next(iter(items(connector).values()))
    fake.flag(first.id, "\\Flagged")
    added = fake.add("INBOX", "Neu", "neu")
    changed = [e.id for e in connector.changes(cursor) if isinstance(e, Item)]
    assert changed == [added]


def test_flags_and_keywords_become_tags_but_seen_does_not() -> None:
    fake = FakeImapServer()
    connector = make(fake)
    cursor = cursor_of(connector)
    lunch = items(connector)["Team lunch"]
    fake.flag(lunch.id, "\\Seen", "\\Flagged", "Arbeit", "$Forwarded")
    [item] = [e for e in connector.changes(cursor) if isinstance(e, Item)]
    assert item.tags == ["INBOX", "Flagged", "Arbeit"]


def test_a_rebuilt_folder_is_read_again_and_its_old_ids_reconciled() -> None:
    fake = FakeImapServer()
    connector = make(fake)  # reconcile only every 6 hours
    cursor = cursor_of(connector)
    fake.folders["Archiv"].uidvalidity = 99
    events = list(connector.changes(cursor))
    [rebuilt] = [e for e in events if isinstance(e, Item)]
    assert rebuilt.id == "Archiv/99/1"
    [reconcile] = [e for e in events if isinstance(e, Reconcile)]
    assert "Archiv/12/1" not in reconcile.ids
    assert "Archiv/99/1" in reconcile.ids


def test_resume_skips_finished_folders() -> None:
    connector = make(FakeImapServer())
    connector.bookmark_every = 1
    events = list(connector.full_sync())
    positions = [json.loads(e.position) for e in events if isinstance(e, Bookmark)]
    assert [p["box"] for p in positions] == ["Archiv", "INBOX", "INBOX"]  # sorted, newest first
    rest = [
        e.title for e in connector.resume_full_sync(json.dumps(positions[1])) if isinstance(e, Item)
    ]
    assert rest == ["Rechnung Mai"]
