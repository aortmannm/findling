"""``SnapshotConnector``: for services that can only list everything.

Many small self-hosted apps have no "changed since" filter and no change feed.
A snapshot connector implements one method, :meth:`SnapshotConnector.snapshot`,
which yields every item. Findling keeps a fingerprint of each item in the cursor
and turns the next snapshot into exactly the upserts and deletions that happened.
"""

import hashlib
import json
from abc import abstractmethod
from collections.abc import Iterator
from dataclasses import asdict

from findling.sdk.connector import Connector, ConnectorConfig
from findling.sdk.models import Checkpoint, Delete, Item


class SnapshotConnector[C: ConnectorConfig](Connector[C]):
    """Implement :meth:`snapshot`; ``full_sync`` and ``changes`` come for free.

    An item counts as changed when anything but its ``updated`` time differs.
    """

    @abstractmethod
    def snapshot(self) -> Iterator[Item]:
        """Yield every item the service currently has."""

    def full_sync(self) -> Iterator[Item | Checkpoint]:
        seen: dict[str, str] = {}
        for item in self.snapshot():
            seen[item.id] = _fingerprint(item)
            yield item
        yield Checkpoint(json.dumps(seen, separators=(",", ":")))

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        before: dict[str, str] = json.loads(cursor)
        seen: dict[str, str] = {}
        for item in self.snapshot():
            seen[item.id] = _fingerprint(item)
            if before.get(item.id) != seen[item.id]:
                yield item
        for gone in before.keys() - seen.keys():
            yield Delete(gone)
        yield Checkpoint(json.dumps(seen, separators=(",", ":")))


def _fingerprint(item: Item) -> str:
    """Hash of everything but ``updated``, which some services bump without a real change."""
    fields = asdict(item)
    del fields["updated"]
    data = json.dumps(fields, sort_keys=True, default=str)
    return hashlib.sha256(data.encode()).hexdigest()[:16]
