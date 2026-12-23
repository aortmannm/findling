"""Paperless-ngx: documents with their OCR text, tags, correspondent and type.

API: ``GET /api/documents/`` (the OCR text is in ``content``), filtered by
``modified__gt`` for incremental syncs. Paperless has no list of deleted
documents, so deletions are caught by the daily full sync. A Paperless workflow
with a webhook action makes new and edited documents appear within seconds.

Use a dedicated Paperless user with view permissions only, and its API token.
"""

import re
from collections.abc import Iterator, Mapping
from datetime import UTC, datetime
from functools import cached_property
from typing import Any

import httpx
from pydantic import Field

from seekloft.health import Health
from seekloft.sdk import (
    Checkpoint,
    Connector,
    Delete,
    HeaderAuth,
    HttpClient,
    HttpConnectorConfig,
    Item,
    Original,
)

_PAGE_SIZE = 100


class PaperlessConfig(HttpConnectorConfig):
    exclude_tags: list[str] = Field(
        default_factory=list, description="Documents with any of these tags are not indexed."
    )


class PaperlessConnector(Connector[PaperlessConfig]):
    name = "paperless"
    Config = PaperlessConfig
    default_ports = (8000,)

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        return "Paperless-ngx" in http.get("/accounts/login/").text

    def auth(self) -> httpx.Auth | None:
        token = self.config.token
        return HeaderAuth(token.get_secret_value(), "Token") if token else None

    def full_sync(self) -> Iterator[Item | Checkpoint]:
        latest = datetime.min.replace(tzinfo=UTC)
        for doc in self._documents({}):
            latest = max(latest, _modified(doc))
            if item := self._item(doc):
                yield item
        yield Checkpoint(latest.isoformat())

    def changes(self, cursor: str) -> Iterator[Item | Delete | Checkpoint]:
        latest = datetime.fromisoformat(cursor)
        for doc in self._documents({"modified__gt": cursor}):
            latest = max(latest, _modified(doc))
            item = self._item(doc)
            # A document that gained an excluded tag has to leave the index.
            yield item if item else Delete(str(doc["id"]))
        yield Checkpoint(latest.isoformat())

    has_originals = True

    def original(self, item_id: str, extra: Mapping[str, Any]) -> Original:
        """The archived PDF (with OCR text layer) Paperless serves for download."""
        response = self.http.get(f"/api/documents/{item_id}/download/")
        mime = response.headers.get("Content-Type", "application/pdf").split(";")[0]
        return Original(response.content, mime, _filename(response, f"document-{item_id}.pdf"))

    def handle_webhook(self, payload: dict[str, Any]) -> Iterator[Item | Delete]:
        """Paperless workflow webhook. Send a body like ``{"id": "{doc_id}"}``."""
        doc_id = str(payload.get("id") or payload.get("doc_id") or "")
        if not doc_id.isdigit():
            raise ValueError("webhook body needs the document id as 'id'")
        try:
            doc = self.http.get_json(f"/api/documents/{doc_id}/")
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 404:
                yield Delete(doc_id)
                return
            raise
        item = self._item(doc)
        yield item if item else Delete(doc_id)

    def estimated_total(self) -> int | None:
        count = self.http.get_json("/api/documents/", params={"page_size": 1}).get("count")
        return int(count) if isinstance(count, int) else None

    def health(self) -> Health:
        try:
            self.http.get_json("/api/documents/", params={"page_size": 1})
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code in (401, 403):
                return Health.failing("Paperless rejected the token; check [connectors] token.")
            return Health.failing(f"Paperless answered {exc.response.status_code}.")
        except httpx.HTTPError as exc:
            return Health.failing(f"Paperless at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    # -- helpers ---------------------------------------------------------------------------

    def _documents(self, params: dict[str, str]) -> Iterator[dict[str, Any]]:
        query = {"page_size": str(_PAGE_SIZE), "ordering": "modified", **params}
        yield from self.http.paginate("/api/documents/", params=query)

    @cached_property
    def _names(self) -> dict[str, dict[int, str]]:
        return {
            kind: {row["id"]: row["name"] for row in self.http.paginate(f"/api/{kind}/")}
            for kind in ("tags", "correspondents", "document_types")
        }

    def _item(self, doc: dict[str, Any]) -> Item | None:
        names = self._names
        tags = [names["tags"].get(t, str(t)) for t in doc.get("tags", [])]
        if set(tags) & set(self.config.exclude_tags):
            return None
        extra: dict[str, str | int | float | bool] = {}
        if (correspondent := doc.get("correspondent")) is not None:
            extra["correspondent"] = names["correspondents"].get(correspondent, "")
        if (doc_type := doc.get("document_type")) is not None:
            extra["document_type"] = names["document_types"].get(doc_type, "")
        if created := doc.get("created"):
            extra["created"] = str(created)[:10]
        return Item(
            id=str(doc["id"]),
            kind="document",
            title=doc.get("title") or doc.get("original_file_name") or f"Document {doc['id']}",
            text=doc.get("content") or "",
            url=f"{self.config.url}/documents/{doc['id']}/details",
            updated=_modified(doc),
            tags=tags,
            extra=extra,
            date=_created(doc),
            keywords=[str(extra[k]) for k in ("correspondent", "document_type") if extra.get(k)],
        )


def _filename(response: httpx.Response, fallback: str) -> str:
    disposition = response.headers.get("Content-Disposition", "")
    match = re.search(r'filename="?([^";]+)"?', disposition)
    return match.group(1) if match else fallback


def _modified(doc: dict[str, Any]) -> datetime:
    return datetime.fromisoformat(doc["modified"]).astimezone(UTC)


def _created(doc: dict[str, Any]) -> datetime | None:
    """The document's own date. Paperless sends a plain date (newer) or a datetime."""
    value = doc.get("created")
    if not isinstance(value, str) or not value:
        return None
    try:
        created = datetime.fromisoformat(value)
    except ValueError:
        return None
    return created if created.tzinfo else created.replace(tzinfo=UTC)
