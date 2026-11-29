"""FastAPI application."""

import hmac
import logging
import time
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Annotated, Any

from fastapi import Body, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from recallo import __version__, setup
from recallo.api.auth import token_guard
from recallo.errors import RecalloError
from recallo.index.base import SearchQuery
from recallo.runtime import Runtime
from recallo.scheduler import Scheduler
from recallo.sdk.connector import WebhooksNotSupportedError
from recallo.sync import SyncReport

log = logging.getLogger("recallo.api")


class HealthOut(BaseModel):
    status: str
    version: str


class ComponentOut(BaseModel):
    ok: bool
    detail: str = ""


class SourceOut(BaseModel):
    name: str
    type: str
    last_sync: datetime | None = None
    last_error: str | None = None


class StatusOut(BaseModel):
    ok: bool
    version: str
    index: ComponentOut
    embedder: str
    sources: list[SourceOut]


class HitOut(BaseModel):
    source: str
    id: str
    kind: str
    title: str
    snippet: str
    url: str
    updated: datetime
    score: float | None


class SearchOut(BaseModel):
    query: str
    took_ms: float
    hits: list[HitOut]


class ConnectorInfoOut(BaseModel):
    type: str
    summary: str
    docs: str
    settings_schema: dict[str, Any]


class CheckIn(BaseModel):
    source: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    settings: dict[str, Any]


class CheckOut(BaseModel):
    ok: bool
    detail: str
    toml: str


class DiscoverIn(BaseModel):
    hosts: list[str] = Field(default_factory=list, max_length=64)


class FoundOut(BaseModel):
    type: str
    url: str


class HookOut(BaseModel):
    indexed: int
    deleted: int
    failed: int


def create_app(
    make_runtime: Callable[[], Runtime],
    *,
    background_sync: bool = True,
    web_dir: Path | None = None,
) -> FastAPI:
    """The API, and the web app from ``web_dir`` at ``/`` if it has been built.

    With ``background_sync`` the connectors run on their intervals meanwhile.
    """

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        runtime = make_runtime()
        app.state.runtime = runtime
        scheduler = Scheduler(runtime) if background_sync else None
        if scheduler:
            scheduler.start()
        try:
            yield
        finally:
            if scheduler:
                scheduler.stop()
            runtime.close()

    app = FastAPI(
        title="Recallo",
        version=__version__,
        lifespan=lifespan,
        docs_url="/api/docs",
        openapi_url="/api/v1/openapi.json",
    )

    app.middleware("http")(token_guard(lambda r: runtime_of(r).settings.access_token))

    def runtime_of(request: Request) -> Runtime:
        runtime: Runtime = request.app.state.runtime
        return runtime

    @app.get("/api/v1/health")
    def health() -> HealthOut:
        """Liveness: the process is up. Use /api/v1/status for dependencies."""
        return HealthOut(status="ok", version=__version__)

    @app.get("/api/v1/status")
    def status(request: Request) -> StatusOut:
        runtime = runtime_of(request)
        index = runtime.index.health()
        sources = []
        for name, connector in runtime.connectors.items():
            report = runtime.last_reports.get(name)
            sources.append(
                SourceOut(
                    name=name,
                    type=connector.name,
                    last_sync=report.finished if report else None,
                    last_error=report.error if report else None,
                )
            )
        return StatusOut(
            ok=index.ok and all(s.last_error is None for s in sources),
            version=__version__,
            index=ComponentOut(ok=index.ok, detail=index.detail),
            embedder=runtime.embedder.id,
            sources=sources,
        )

    @app.get("/api/v1/search")
    def search(
        request: Request,
        response: Response,
        q: Annotated[str, Query(max_length=500)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        source: Annotated[list[str] | None, Query()] = None,
        semantic_ratio: Annotated[float, Query(ge=0, le=1)] = 0.5,
    ) -> SearchOut:
        """Hybrid search as you type: one query embedding plus one index query, no LLM."""
        runtime = runtime_of(request)
        started = time.perf_counter()
        text = q.strip()
        if not text:
            return SearchOut(query=q, took_ms=0.0, hits=[])
        vector = runtime.embedder.embed_query(text) if semantic_ratio > 0 else None
        embedded = time.perf_counter()
        try:
            hits = runtime.index.search(
                SearchQuery(
                    text=text,
                    vector=vector,
                    limit=limit,
                    sources=tuple(source or ()),
                    semantic_ratio=semantic_ratio,
                )
            )
        except RecalloError as exc:
            log.warning("search failed", extra={"error": str(exc)})
            raise HTTPException(503, "The index is not ready; see /api/v1/status.") from None
        done = time.perf_counter()
        response.headers["Server-Timing"] = (
            f"embed;dur={(embedded - started) * 1000:.1f}, index;dur={(done - embedded) * 1000:.1f}"
        )
        return SearchOut(
            query=q,
            took_ms=round((done - started) * 1000, 1),
            hits=[
                HitOut(
                    source=h.source,
                    id=h.item_id,
                    kind=h.kind,
                    title=h.title,
                    snippet=h.snippet,
                    url=h.url,
                    updated=h.updated,
                    score=h.score,
                )
                for h in hits
            ],
        )

    @app.post("/api/v1/hooks/{source}")
    def hook(
        request: Request,
        source: str,
        payload: Annotated[dict[str, Any], Body()],
        secret: Annotated[str | None, Query()] = None,
        x_recallo_secret: Annotated[str | None, Header()] = None,
    ) -> HookOut:
        """Webhook for a source: the service reports a change, Recallo indexes it right away."""
        runtime = runtime_of(request)
        connector = runtime.connectors.get(source)
        expected = connector.config.webhook_secret if connector else None
        given = x_recallo_secret or secret or ""
        if connector is None or expected is None:
            raise HTTPException(404, f"no webhook for source {source!r}")
        if not hmac.compare_digest(given.encode(), expected.get_secret_value().encode()):
            raise HTTPException(403, "wrong or missing webhook secret")
        report = SyncReport(source, mode="webhook")
        try:
            changes = list(connector.handle_webhook(payload))
        except WebhooksNotSupportedError:
            raise HTTPException(404, f"{connector.name} has no webhook support") from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        runtime.engine.apply(source, changes, report)
        return HookOut(indexed=report.indexed, deleted=report.deleted, failed=report.failed_items)

    def setup_allowed(request: Request) -> None:
        if not runtime_of(request).settings.setup_enabled:
            raise HTTPException(404, "the setup API is disabled (setup_enabled = false)")

    @app.get("/api/v1/connectors")
    def connector_types(request: Request) -> list[ConnectorInfoOut]:
        """Installed connector types with their docs and settings schema (for the setup page)."""
        setup_allowed(request)
        return [
            ConnectorInfoOut(type=i.type, summary=i.summary, docs=i.docs, settings_schema=i.schema)
            for i in setup.describe()
        ]

    @app.post("/api/v1/connectors/{type_name}/check")
    def check_connector(request: Request, type_name: str, body: CheckIn) -> CheckOut:
        """Validate settings and run the connector's health check. Writes no configuration."""
        setup_allowed(request)
        result = setup.check_connection(type_name, body.source, body.settings)
        return CheckOut(ok=result.ok, detail=result.detail, toml=result.toml)

    @app.post("/api/v1/discover")
    def discover(request: Request, body: DiscoverIn) -> list[FoundOut]:
        """Probe the configured (and given) hosts for services Recallo can connect."""
        setup_allowed(request)
        hosts = [*runtime_of(request).settings.discovery_hosts, *body.hosts]
        return [FoundOut(type=f.type, url=f.url) for f in setup.discover(dict.fromkeys(hosts))]

    if web_dir is not None and (web_dir / "index.html").is_file():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")
    return app
