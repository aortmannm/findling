"""In-memory fake of the Paperless-ngx REST API (the parts Findling reads). Invented data."""

from datetime import UTC, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode

import httpx

from findling.testing import FakeService, route

T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)
TOKEN = "paperless-test-token"
_CET = timezone(timedelta(hours=1))


class FakePaperless(FakeService):
    base_url = "http://paperless.example:8000"

    def __init__(self, page_size: int = 2) -> None:
        super().__init__()
        self.page_size = page_size
        self.clock = T0
        self.next_id = 1
        self.documents: dict[int, dict[str, Any]] = {}
        self.tags = {1: "Versicherung", 2: "Fahrrad"}
        self.correspondents = {1: "Muster Versicherung AG"}
        self.document_types = {1: "Rechnung"}
        self.add("Rechnung Fahrradservice", "Federgabel Service, 89,00 EUR.", tags=[2])
        self.add(
            "Police Hausrat", "Versicherungsschein Nr. 4711", tags=[1], correspondent=1, doc_type=1
        )
        self.add("Garantie Fahrradschloss", "Garantiekarte, 5 Jahre.", tags=[2])

    # -- what a user would do in Paperless --

    def tick(self) -> str:
        self.clock += timedelta(minutes=1)
        # Paperless reports local time with an offset; the connector must not compare strings.
        return self.clock.astimezone(_CET).isoformat()

    def add(
        self,
        title: str,
        content: str,
        *,
        tags: list[int] | None = None,
        correspondent: int | None = None,
        doc_type: int | None = None,
    ) -> int:
        doc_id, self.next_id = self.next_id, self.next_id + 1
        self.documents[doc_id] = {
            "id": doc_id,
            "title": title,
            "content": content,
            "tags": tags or [],
            "correspondent": correspondent,
            "document_type": doc_type,
            "created": "2026-01-02",
            "modified": self.tick(),
            "original_file_name": f"{title}.pdf",
        }
        return doc_id

    def edit(self, doc_id: int, **fields: Any) -> None:
        self.documents[doc_id] |= {**fields, "modified": self.tick()}

    def remove(self, doc_id: int) -> None:
        del self.documents[doc_id]

    # -- the API --

    def _authorized(self, request: httpx.Request) -> bool:
        return bool(request.headers.get("Authorization") == f"Token {TOKEN}")

    @route("GET", r"/api/documents/")
    def list_documents(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401, json={"detail": "Invalid token."})
        params = request.url.params
        docs = sorted(self.documents.values(), key=lambda d: d["modified"])
        if after := params.get("modified__gt"):
            docs = [
                d
                for d in docs
                if datetime.fromisoformat(d["modified"]) > datetime.fromisoformat(after)
            ]
        page = int(params.get("page", "1"))
        size = int(params.get("page_size", str(self.page_size)))
        rows = docs[(page - 1) * size : page * size]
        more = page * size < len(docs)
        next_url = (
            f"{self.base_url}/api/documents/?{urlencode({**params, 'page': page + 1})}"
            if more
            else None
        )
        return httpx.Response(200, json={"count": len(docs), "next": next_url, "results": rows})

    @route("GET", r"/api/documents/(?P<doc_id>\d+)/")
    def get_document(self, request: httpx.Request, doc_id: str) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        doc = self.documents.get(int(doc_id))
        return httpx.Response(200, json=doc) if doc else httpx.Response(404)

    @route("GET", r"/api/(?P<kind>tags|correspondents|document_types)/")
    def names(self, request: httpx.Request, kind: str) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        table: dict[int, str] = getattr(self, kind)
        rows = [{"id": i, "name": n} for i, n in table.items()]
        return httpx.Response(200, json={"count": len(rows), "next": None, "results": rows})

    # -- the web UI page a deep link opens --

    @route("GET", r"/documents/(?P<doc_id>\d+)/details")
    def details_page(self, request: httpx.Request, doc_id: str) -> httpx.Response:
        found = int(doc_id) in self.documents
        return httpx.Response(200, html="<app-root></app-root>") if found else httpx.Response(404)

    @route("GET", r"/accounts/login/")
    def login_page(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, html="<title>Paperless-ngx sign in</title>")

    @route("GET", r"/api/documents/(?P<doc_id>\d+)/download/")
    def download(self, request: httpx.Request, doc_id: str) -> httpx.Response:
        if not self._authorized(request) or int(doc_id) not in self.documents:
            return httpx.Response(404)
        headers = {"Content-Disposition": f'inline; filename="document-{doc_id}.pdf"'}
        return httpx.Response(
            200, content=b"%PDF-1.4 invented", headers=headers | {"Content-Type": "application/pdf"}
        )
