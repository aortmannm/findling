"""Runs connectors: full sync with reconcile, incremental sync from the stored cursor.

Errors are contained: one failing item is logged and skipped, one failing connector
is reported and never stops the others.
"""

import logging
import time
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from recallo.ingest.pipeline import Pipeline
from recallo.sdk.connector import Connector
from recallo.sdk.models import Checkpoint, Delete, Item
from recallo.state import StateStore

log = logging.getLogger("recallo.sync")

AnyConnector = Connector[Any]


@dataclass
class SyncReport:
    source: str
    mode: str = ""
    indexed: int = 0
    unchanged: int = 0
    deleted: int = 0
    failed_items: int = 0
    error: str | None = None
    seconds: float = 0.0
    finished: datetime | None = None
    failed_ids: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.error is None


class SyncEngine:
    def __init__(self, pipeline: Pipeline, state: StateStore) -> None:
        self.pipeline = pipeline
        self.state = state

    def sync(self, source: str, connector: AnyConnector, *, full: bool = False) -> SyncReport:
        """Incremental if a cursor is stored, otherwise (or with ``full``) a full sync."""
        report = SyncReport(source)
        started = time.monotonic()
        cursor = None if full else self.state.cursor(source)
        try:
            if cursor is None:
                report.mode = "full"
                self._full(source, connector, report)
            else:
                report.mode = "incremental"
                self._incremental(source, connector, cursor, report)
        except Exception as exc:
            log.exception("sync failed", extra={"source": source})
            report.error = f"{type(exc).__name__}: {exc}"
        report.seconds = round(time.monotonic() - started, 3)
        report.finished = datetime.now(UTC)
        log.info("sync finished", extra={"source": source, **_summary(report)})
        return report

    def apply(self, source: str, changes: Iterable[Item | Delete], report: SyncReport) -> None:
        """Apply changes from a webhook or an incremental sync."""
        for change in changes:
            if isinstance(change, Delete):
                self.pipeline.delete(source, change.id)
                report.deleted += 1
            else:
                self._upsert(source, change, report)

    def _full(self, source: str, connector: AnyConnector, report: SyncReport) -> None:
        seen: set[str] = set()
        cursor: str | None = None
        for event in connector.full_sync():
            if isinstance(event, Checkpoint):
                cursor = event.cursor  # only valid once the whole pass is through
                continue
            seen.add(event.id)
            self._upsert(source, event, report)
        for gone in self.state.item_ids(source) - seen:
            self.pipeline.delete(source, gone)
            report.deleted += 1
        self.state.set_cursor(source, cursor)

    def _incremental(
        self, source: str, connector: AnyConnector, cursor: str, report: SyncReport
    ) -> None:
        for event in connector.changes(cursor):
            if isinstance(event, Checkpoint):
                self.state.set_cursor(source, event.cursor)
            else:
                self.apply(source, [event], report)

    def _upsert(self, source: str, item: Item, report: SyncReport) -> None:
        try:
            changed = self.pipeline.upsert(source, item)
        except Exception:
            log.exception("item failed", extra={"source": source, "item": item.id})
            report.failed_items += 1
            report.failed_ids.append(item.id)
            return
        if changed:
            report.indexed += 1
        else:
            report.unchanged += 1


def _summary(report: SyncReport) -> dict[str, object]:
    return {
        "mode": report.mode,
        "indexed": report.indexed,
        "unchanged": report.unchanged,
        "deleted": report.deleted,
        "failed_items": report.failed_items,
        "error": report.error,
        "seconds": report.seconds,
    }
