"""What a connector yields: items, deletions and checkpoints."""

from dataclasses import dataclass, field
from datetime import datetime
from urllib.parse import urlsplit

type Scalar = str | int | float | bool


@dataclass(frozen=True, slots=True)
class Item:
    """One searchable thing in a source service: a document, a note, a recipe, ...

    ``id`` must stay the same when the item is renamed or edited, so an edit is an
    update and not a delete plus an add. ``url`` must open the item itself in its own
    app, never a list or a search page. It is ``None`` only where the link depends on
    a setting the owner left empty (an IMAP server's webmail, ``link_template``); the
    result is then shown without a link. ``extra`` holds small, filterable metadata.

    ``updated`` is when the item last changed in the service; Seekloft uses it to
    notice changes. ``date`` is when the thing itself happened, if the service knows:
    a document's date, a mail's Date header, a photo album's first day. Leave it
    ``None`` otherwise; search then uses ``updated``.
    """

    id: str
    kind: str
    title: str
    text: str
    url: str | None
    updated: datetime
    tags: list[str] = field(default_factory=list)
    extra: dict[str, Scalar] = field(default_factory=dict)
    date: datetime | None = None
    #: Short words that say what the item is or who it is from, when the title may not:
    #: a document's correspondent and type, say. Keyword search weighs them right after
    #: the title. Not embedded: in the eval that blurred the text's meaning.
    keywords: list[str] = field(default_factory=list)

    def __post_init__(self) -> None:
        if not self.id:
            raise ValueError("Item.id must not be empty")
        if self.url is not None:
            parts = urlsplit(self.url)
            if parts.scheme not in ("http", "https") or not parts.netloc:
                raise ValueError(
                    f"Item {self.id!r}: url must be absolute http(s) or None, got {self.url!r}"
                )
        if self.updated.tzinfo is None:
            raise ValueError(f"Item {self.id!r}: updated must be timezone-aware")
        if self.date is not None and self.date.tzinfo is None:
            raise ValueError(f"Item {self.id!r}: date must be timezone-aware")

    @property
    def effective_date(self) -> datetime | None:
        """``date``, else ``updated``; None if neither is known. Connectors that have no
        time at all put the Unix epoch in ``updated``, which is no date to show."""
        if self.date is not None:
            return self.date
        return self.updated if self.updated.timestamp() > 0 else None


@dataclass(frozen=True, slots=True)
class Delete:
    """The item with this id no longer exists in the source."""

    id: str


@dataclass(frozen=True, slots=True)
class Checkpoint:
    """A sync position. Seekloft stores it and passes it to the next ``changes()`` call.

    The cursor is opaque to Seekloft: a timestamp, an ETag, a sync token, ...
    """

    cursor: str


@dataclass(frozen=True, slots=True)
class Bookmark:
    """A position inside a long full sync, for :meth:`Connector.resume_full_sync`.

    Yield one every few hundred items. If the sync stops (crash, restart), the next
    full sync continues from the last bookmark instead of starting over, and items
    yielded before it still count for reconcile. Opaque to Seekloft, like a cursor.
    """

    position: str


@dataclass(frozen=True, slots=True)
class Reconcile:
    """Every id the source has right now; ``changes()`` may yield it once per run.

    Seekloft removes indexed items whose id is not in ``ids``. For services that can
    list ids cheaply but can't report deletions.
    """

    ids: frozenset[str]


type Change = Item | Delete


@dataclass(frozen=True, slots=True)
class Original:
    """An item's original file, for keeping it on the phone (``Connector.original``)."""

    data: bytes
    mime: str
    filename: str
