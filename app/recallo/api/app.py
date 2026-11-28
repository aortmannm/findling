"""FastAPI application."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import FastAPI, Request
from pydantic import BaseModel

from recallo import __version__
from recallo.runtime import Runtime
from recallo.scheduler import Scheduler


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


def create_app(make_runtime: Callable[[], Runtime], *, background_sync: bool = True) -> FastAPI:
    """The API. With ``background_sync`` the connectors run on their intervals meanwhile."""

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

    return app
