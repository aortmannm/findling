"""The connector conformance suite. Passing it is the definition of done for a connector.

Subclass :class:`ConnectorConformance` in a test module (the class name must start
with ``Test``) and implement the hooks:

    class TestNotes(ConnectorConformance):
        def make_fake(self) -> FakeNotes: ...
        def make_connector(self, fake: FakeNotes) -> NotesConnector: ...
        def add_item(self, fake: FakeNotes) -> str: ...
        def change_item(self, fake: FakeNotes, item_id: str) -> None: ...
        def delete_item(self, fake: FakeNotes, item_id: str) -> None: ...

The fake must start with at least two items and must serve each item's deep link.
"""

from typing import Any, ClassVar

from findling.sdk.connector import Connector
from findling.sdk.http import SAFE_METHODS
from findling.sdk.models import Bookmark, Checkpoint, Delete, Item, Reconcile
from findling.testing.fake import FakeService

AnyConnector = Connector[Any]


class ConnectorConformance:
    #: False if the service can't report deletions; then the nightly full sync catches them.
    reports_deletes: ClassVar[bool] = True
    #: Paths the connector reads with ``http.post_readonly()`` (search or query endpoints).
    #: Listed here so every POST a connector sends is reviewed once.
    readonly_posts: ClassVar[frozenset[str]] = frozenset()

    # -- hooks to implement --------------------------------------------------------------

    def make_fake(self) -> Any:
        raise NotImplementedError

    def make_connector(self, fake: Any) -> AnyConnector:
        raise NotImplementedError

    def add_item(self, fake: Any) -> str:
        """Add an item to the fake and return the id the connector will give it."""
        raise NotImplementedError

    def change_item(self, fake: Any, item_id: str) -> None:
        raise NotImplementedError

    def delete_item(self, fake: Any, item_id: str) -> None:
        raise NotImplementedError

    # -- helpers -------------------------------------------------------------------------

    def _setup(self) -> tuple[Any, AnyConnector]:
        fake = self.make_fake()
        assert isinstance(fake, FakeService), "make_fake() must return a FakeService"
        return fake, self.make_connector(fake)

    @staticmethod
    def _full(connector: AnyConnector) -> tuple[list[Item], str | None]:
        items: list[Item] = []
        cursor = None
        for event in connector.full_sync():
            assert isinstance(event, Item | Checkpoint | Bookmark), f"full_sync() yielded {event!r}"
            if isinstance(event, Checkpoint):
                cursor = event.cursor
            elif isinstance(event, Item):
                items.append(event)
        return items, cursor

    @staticmethod
    def _changes(
        connector: AnyConnector, cursor: str, known: set[str] | None = None
    ) -> tuple[list[Item | Delete], str]:
        """Changes since ``cursor``; a :class:`Reconcile` counts as a Delete of every id in
        ``known`` that it leaves out."""
        changes: list[Item | Delete] = []
        new_cursor = None
        for event in connector.changes(cursor):
            assert isinstance(event, Item | Delete | Checkpoint | Reconcile), (
                f"changes() yielded {event!r}"
            )
            if isinstance(event, Checkpoint):
                new_cursor = event.cursor
            elif isinstance(event, Reconcile):
                changes.extend(Delete(gone) for gone in sorted((known or set()) - event.ids))
            else:
                changes.append(event)
        assert new_cursor is not None, "changes() must end with a Checkpoint"
        return changes, new_cursor

    def _cursor_after_full_sync(self, connector: AnyConnector) -> str:
        _, cursor = self._full(connector)
        assert cursor is not None, "full_sync() must yield a Checkpoint so changes() can start"
        return cursor

    # -- the contract --------------------------------------------------------------------

    def test_full_sync_yields_the_fakes_items(self) -> None:
        _, connector = self._setup()
        items, _ = self._full(connector)
        assert len(items) >= 2, "the fake should start with at least two items"
        for item in items:
            assert item.title.strip(), f"item {item.id!r} has an empty title"

    def test_ids_are_unique_and_stable(self) -> None:
        _, connector = self._setup()
        first, _ = self._full(connector)
        second, _ = self._full(connector)
        ids = [i.id for i in first]
        assert len(ids) == len(set(ids)), f"duplicate ids: {ids}"
        assert set(ids) == {i.id for i in second}, (
            "two full syncs of the same data must give the same ids"
        )

    def test_dates_are_real_or_absent(self) -> None:
        _, connector = self._setup()
        items, _ = self._full(connector)
        for item in items:
            if item.date is not None:
                assert item.date.timestamp() > 0, (
                    f"item {item.id!r}: date is the Unix epoch; leave it None when unknown"
                )

    def test_deep_links_open_the_item(self) -> None:
        fake, connector = self._setup()
        items, _ = self._full(connector)
        for item in items:
            assert item.url is not None or connector.links_optional, (
                f"item {item.id!r} has no deep link; only a connector with "
                "links_optional = True may leave it out"
            )
        linked = [i for i in items if i.url is not None]
        urls = [i.url for i in linked]
        assert len(urls) == len(set(urls)), "every item needs its own deep link"
        for item in linked:
            assert item.url is not None
            assert item.url.rstrip("/") != fake.base_url.rstrip("/"), (
                f"item {item.id!r} links to the service's start page, not to the item"
            )
            assert fake.serves(item.url), (
                f"item {item.id!r}: the fake does not serve its deep link {item.url}"
            )

    def test_only_reads(self) -> None:
        fake, connector = self._setup()
        cursor = self._cursor_after_full_sync(connector)
        self._changes(connector, cursor)
        connector.health()
        writes = [
            f"{r.method} {r.url}"
            for r in fake.requests
            if r.method not in SAFE_METHODS
            and not (r.method == "POST" and r.url.path in self.readonly_posts)
        ]
        assert not writes, f"connectors must not write; sent: {writes}"

    def test_no_news_means_no_changes(self) -> None:
        _, connector = self._setup()
        cursor = self._cursor_after_full_sync(connector)
        changes, _ = self._changes(connector, cursor)
        assert changes == [], f"nothing changed, but changes() yielded {changes}"

    def test_changes_since_cursor(self) -> None:
        fake, connector = self._setup()
        items, cursor = self._full(connector)
        assert cursor is not None, "full_sync() must yield a Checkpoint"
        existing = [i.id for i in items]
        added = self.add_item(fake)
        self.change_item(fake, existing[0])
        self.delete_item(fake, existing[1])

        changes, new_cursor = self._changes(connector, cursor, known={i.id for i in items})
        upserted = {c.id for c in changes if isinstance(c, Item)}
        deleted = {c.id for c in changes if isinstance(c, Delete)}
        assert added in upserted, f"added item {added!r} not reported; got {changes}"
        assert existing[0] in upserted, f"changed item {existing[0]!r} not reported; got {changes}"
        if self.reports_deletes:
            assert existing[1] in deleted, (
                f"deleted item {existing[1]!r} not reported; got {changes}"
            )

        known = ({i.id for i in items} | upserted) - deleted
        again, _ = self._changes(connector, new_cursor, known=known)
        assert again == [], f"the new cursor must not report the same changes again: {again}"

    def test_a_bookmark_resumes_the_full_sync(self) -> None:
        """Connectors that bookmark a long first sync: the rest follows from a bookmark."""
        _, connector = self._setup()
        events = list(connector.full_sync())
        bookmarks = [e for e in events if isinstance(e, Bookmark)]
        if not bookmarks:
            return  # bookmarks are optional
        rest = list(connector.resume_full_sync(bookmarks[0].position))
        assert rest, "a resumed sync yields at least a Checkpoint"
        assert isinstance(rest[-1], Checkpoint), "a resumed sync ends with a Checkpoint"
        before = {e.id for e in events[: events.index(bookmarks[0])] if isinstance(e, Item)}
        after = {e.id for e in rest if isinstance(e, Item)}
        every = {e.id for e in events if isinstance(e, Item)}
        assert before | after == every, "items between the bookmark and the end went missing"

    def test_health_is_ok(self) -> None:
        _, connector = self._setup()
        health = connector.health()
        assert health.ok, f"health() failed against the fake: {health.detail}"
