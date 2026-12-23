"""FastAPI application."""

import hmac
import json
import logging
import sys
import time
from collections.abc import AsyncIterator, Callable, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Any, Literal
from urllib.parse import quote

import httpx
from fastapi import Body, FastAPI, Header, Query, Request, Response
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from findling import __version__, setup
from findling.answer.base import Passage
from findling.api import account, errors, notes, oauth, sources, workspaces
from findling.api.auth import Client, guard, inline_script_hashes, security_headers
from findling.api.errors import ApiError, Code, ErrorOut
from findling.api.filters import (
    FROM_DESCRIPTION,
    TO_DESCRIPTION,
    UNDATED_DESCRIPTION,
    WORKSPACE_DESCRIPTION,
    FiltersOut,
    search_filters,
)
from findling.api.ratelimit import RateLimiter, enforce
from findling.api.web import web_files
from findling.auth.access import can_manage
from findling.auth.service import Principal
from findling.auth.store import SourceAccess, Visibility
from findling.connectors.registry import connector_types as installed_types
from findling.display import display_type, source_label
from findling.embed.builtin import BuiltinEmbedder
from findling.errors import FindlingError
from findling.index.base import SearchHit, SearchQuery
from findling.index.scoring import final_scores
from findling.offline import model_file
from findling.runtime import Runtime
from findling.scheduler import RELOAD_KEY, Scheduler
from findling.sdk.connector import WebhooksNotSupportedError
from findling.sync import Progress, SyncReport
from findling.workspaces import PART_LABELS, Part, text_matches, text_passages

log = logging.getLogger("findling.api")
#: The deepest page a search reaches; the index returns at most 1,000 hits.
MAX_OFFSET = 900


class HealthOut(BaseModel):
    status: str
    version: str


class ComponentOut(BaseModel):
    ok: bool
    detail: str = ""


class ProgressOut(BaseModel):
    mode: str
    done: int = Field(description="Items processed in this run so far.")
    total: int | None = Field(description="Expected items; None when unknown.")
    rate_per_minute: float
    eta_seconds: float | None


class SourceOut(BaseModel):
    name: str
    type: str
    label: str = Field(description='The name to show, e.g. "Paperless" or "Paperless work".')
    saved: bool = Field(False, description="Saved from the setup page (not in findling.toml).")
    enabled: bool = True
    error: str | None = Field(None, description="Why the source could not start.")
    has_originals: bool = False
    progress: ProgressOut | None = Field(None, description="Set while a sync is running.")
    last_sync: datetime | None = None
    last_error: str | None = None
    owner: str | None = Field(
        None, description="User name of the owner; null if the owner's account is gone."
    )
    visibility: Visibility = Field(
        "private",
        description="Who finds its items: the owner only, the owner and `shared_with`, "
        "or everyone with an account.",
    )
    shared_with: list[str] = Field(
        default_factory=list,
        description="Users it is shared with (visibility 'users'); shown to those who "
        "may manage the source.",
    )
    can_manage: bool = Field(False, description="The caller may change who sees it.")
    pinned: bool = Field(
        False, description="Owner or visibility is set in findling.toml and can't be changed."
    )


class SourceAccessIn(BaseModel):
    visibility: Visibility
    shared_with: list[str] = Field(
        default_factory=list, max_length=500, description="User names (visibility 'users')."
    )
    owner: str | None = Field(None, description="New owner's user name (admins only).")


class LoadErrorOut(BaseModel):
    origin: str
    message: str


class SaveSourceIn(BaseModel):
    type: str = Field(min_length=1, max_length=64)
    source: str = Field(pattern=r"^[a-z][a-z0-9_]*$", max_length=64)
    settings: dict[str, Any]


class SourceSettingsOut(BaseModel):
    type: str
    settings: dict[str, Any] = Field(description="The saved settings, without secrets.")
    secrets_set: list[str] = Field(
        description="Secret settings with a stored value. Sent back empty, they keep it."
    )


class SourceSwitchIn(BaseModel):
    enabled: bool


class StatusOut(BaseModel):
    ok: bool
    version: str
    index: ComponentOut
    embedder: str
    ask: bool = False
    sources: list[SourceOut]
    load_errors: list[LoadErrorOut] = []


class AppLinkOut(BaseModel):
    url: str = Field(description="Opens the item in the service's own app.")
    android_package: str | None = Field(
        description="The app's Android package name. Never null now; older servers sent "
        "null for an installed web app."
    )


class HitOut(BaseModel):
    source: str
    id: str
    kind: str = Field(description="The connector's own kind, e.g. file, document, recipe.")
    type_label: str = Field(
        description="What to show as the type: the file format if known (PDF, "
        "Spreadsheet, ...), else the kind in words (Recipe)."
    )
    file_type: str | None = Field(description="The file format, if the item is a known file.")
    doc_type: str | None = Field(description="The owner's category, e.g. Invoice, if any.")
    title: str
    snippet: str
    url: str | None = Field(
        description="Opens the item itself; null when the source has no link for it (an "
        "IMAP server without a `link_template`), so the hit is shown without one."
    )
    updated: datetime
    date: datetime | None = Field(
        description="When the thing happened (document date, mail date), else `updated`; "
        "None if unknown."
    )
    score: float = Field(
        ge=0,
        le=1,
        description="How well the hit matches, 0..1 (1 = best). Never higher than the "
        "score of a hit ranked above it, on this page or an earlier one. When listing a "
        "date range without a query (newest first), every hit scores the same.",
    )
    score_details: dict[str, Any] | None = Field(
        None,
        description="With `explain=true`: the index's breakdown of the score, in its own "
        "terms (Meilisearch ranking rules). For debugging; the shape may change.",
    )
    app: AppLinkOut | None = Field(
        None,
        description="The item in the service's own app, if it has one; `url` stays the "
        "link to fall back to.",
    )


class WorkspaceMatchOut(BaseModel):
    part: Part
    snippet: str = Field(description="Text around the match, with `<mark>` tags like a hit's.")


class SearchOut(BaseModel):
    query: str
    took_ms: float
    hits: list[HitOut]
    filters: FiltersOut = Field(description="The filters applied to this search.")
    offset: int = Field(0, description="Where this page starts in the ranked list.")
    has_more: bool = Field(False, description="Another page follows at offset + len(hits).")
    totals: dict[str, int] | None = Field(
        None,
        description="Matching items per source over all pages, for the queried sources; "
        "null if the index can't count them.",
    )
    total: int | None = Field(None, description="The sum of `totals`.")
    total_is_lower_bound: bool = Field(
        False,
        description="The totals are lower bounds: more hits found only by meaning may "
        "follow further down the list.",
    )
    workspace_matches: list[WorkspaceMatchOut] = Field(
        default_factory=list,
        description="With `workspace`, on the first page: its own texts (job ad, notes) that "
        "contain every word of the query. Not part of `hits` or `totals`; left out while a "
        "source or date filter is active, as the texts have neither.",
    )


class OAuthInfoOut(BaseModel):
    provider: str = Field(description='Shown as "Sign in with <provider>".')
    token_field: str = Field(description="The setting the sign-in fills; not a form field.")


class ConnectorInfoOut(BaseModel):
    type: str
    summary: str
    docs: str
    settings_schema: dict[str, Any]
    oauth: OAuthInfoOut | None = Field(None, description="Set when the source signs in.")
    user_addable: bool = Field(False, description="Users who aren't admins may add one.")
    sensitive: bool = Field(
        False, description="Private data such as mail: ask before sharing it with everyone."
    )


class UserNameOut(BaseModel):
    username: str


class CheckIn(BaseModel):
    source: str = Field(pattern=r"^[a-z][a-z0-9_]*$")
    settings: dict[str, Any]


class CheckOut(BaseModel):
    ok: bool
    detail: str
    toml: str
    public_url: str | None = None


class DiscoverIn(BaseModel):
    hosts: list[str] = Field(default_factory=list, max_length=64)


class SuggestionOut(BaseModel):
    network: str | None


class FoundOut(BaseModel):
    type: str
    url: str


class DiscoveredOut(BaseModel):
    type: str
    url: str
    first_seen: datetime
    last_seen: datetime
    seen_in_last_scan: bool = Field(description="False: not found by the latest scan.")


class ScanJobOut(BaseModel):
    id: str
    status: Literal["running", "done", "timed_out", "cancelled", "failed"]
    checked: int = Field(description="Hosts checked so far.")
    total: int = Field(description="Hosts in this scan.")
    seconds: float
    found: list[FoundOut]
    error: str | None = None


class OfflineItemOut(BaseModel):
    source: str
    id: str
    kind: str
    title: str
    text: str
    url: str | None
    updated: str
    date: str | None = None
    tags: list[str]
    extra: dict[str, Any] = {}
    vector: str  # base64 of int8 values


class OfflineDeleteOut(BaseModel):
    source: str
    id: str


class BundleOut(BaseModel):
    format: int = Field(description="Version of the item shape; part of the epoch.")
    epoch: str = Field(
        description="Identifies this copy; new when the server rebuilds its state or "
        "when the sources the user may see change."
    )
    user: str = Field(
        description="Whose copy this is. A device that holds another user's copy "
        "must delete it before storing this one."
    )
    sources: list[str] = Field(
        description="The sources the user may see; drop items of any other source."
    )
    seq: int
    model: str
    items: list[OfflineItemOut]
    deleted: list[OfflineDeleteOut]
    more: bool


class AskIn(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    sources: list[str] = Field(default_factory=list)
    date_from: str | None = Field(None, alias="from", description=FROM_DESCRIPTION)
    date_to: str | None = Field(None, alias="to", description=TO_DESCRIPTION)
    undated: bool = Field(False, description=UNDATED_DESCRIPTION)
    passages: int = Field(6, ge=1, le=12)
    workspace: str | None = Field(None, max_length=64, description=WORKSPACE_DESCRIPTION)


class HookOut(BaseModel):
    indexed: int
    deleted: int
    failed: int


def _hit(
    h: SearchHit,
    url: str | None,
    app: tuple[str, str | None] | None = None,
    *,
    explain: bool = False,
) -> HitOut:
    shown = display_type(h.kind, h.title, h.extra)
    return HitOut(
        source=h.source,
        id=h.item_id,
        kind=h.kind,
        type_label=shown.label,
        file_type=shown.file_type,
        doc_type=shown.doc_type,
        title=h.title,
        snippet=h.snippet,
        url=url,
        updated=h.updated,
        date=h.date,
        score=h.score if h.score is not None else 0.0,
        score_details=dict(h.score_details) if explain and h.score_details else None,
        app=AppLinkOut(url=app[0], android_package=app[1]) if app else None,
    )


def _progress(progress: Progress | None) -> ProgressOut | None:
    if progress is None:
        return None
    eta = progress.eta_seconds()
    return ProgressOut(
        mode=progress.mode,
        done=progress.done,
        total=progress.total,
        rate_per_minute=round(progress.rate_per_minute(), 1),
        eta_seconds=None if eta is None else round(eta),
    )


def _connected(runtime: Runtime) -> set[tuple[str, str]]:
    """``(type, url)`` of every configured source, to hide found services already set up."""
    pairs = set()
    for connector in runtime.connectors.values():
        url = getattr(connector.config, "url", None)
        if isinstance(url, str):
            pairs.add((connector.name, url.rstrip("/")))
    return pairs


def _without(schema: dict[str, Any], fields: frozenset[str]) -> dict[str, Any]:
    """A settings schema without ``fields`` (settings the caller may not change)."""
    out = dict(schema)
    out["properties"] = {k: v for k, v in schema.get("properties", {}).items() if k not in fields}
    if "required" in schema:
        out["required"] = [k for k in schema["required"] if k not in fields]
    return out


def _line(data: dict[str, Any]) -> bytes:
    return (json.dumps(data, ensure_ascii=False) + "\n").encode()


#: Syncing runs in this process. Its Python work (parsing mail, chunking, building
#: index writes) holds the GIL, and a request thread waiting for the GIL gets it only
#: after the switch interval, at each of the many points a request gives it up (every
#: socket read, every hop between the event loop and the thread pool). Python's 5 ms
#: default turned a 2 ms call into about 40 ms while a sync ran; 1 ms brings it to
#: under 10 ms, at the cost of a few more thread switches for the sync.
_SWITCH_INTERVAL_WHILE_SYNCING = 0.001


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
        if code := runtime.auth.setup_code():
            log.warning(
                "Findling is not set up yet. Open it in a browser to choose how it is "
                "protected. From outside this machine's private networks (or always, with "
                "auth.require_setup_code) the wizard asks for this one-time setup code: %s",
                code,
            )
        scheduler = Scheduler(runtime) if background_sync else None
        switch_interval = sys.getswitchinterval()
        if scheduler:
            sys.setswitchinterval(_SWITCH_INTERVAL_WHILE_SYNCING)
            scheduler.start()
        try:
            yield
        finally:
            if scheduler:
                scheduler.stop()
                sys.setswitchinterval(switch_interval)
            runtime.close()

    app = FastAPI(
        title="Findling",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,  # the interactive docs load scripts from a CDN; the schema is enough
        redoc_url=None,
        openapi_url="/api/v1/openapi.json",  # admins only (see api/auth.py)
        responses={"4XX": {"model": ErrorOut}, "5XX": {"model": ErrorOut}},
    )
    errors.install(app)

    # Registered last runs first: headers wrap everything, then the sign-in check.
    app.middleware("http")(
        guard(lambda r: runtime_of(r).auth, lambda r: runtime_of(r).auth.settings.trusted_proxies)
    )
    app.middleware("http")(security_headers(inline_script_hashes(web_dir)))
    app.include_router(account.router)
    app.include_router(notes.router)
    app.include_router(oauth.router)
    app.include_router(workspaces.router)

    limiter = RateLimiter()

    def runtime_of(request: Request) -> Runtime:
        runtime: Runtime = request.app.state.runtime
        return runtime

    @app.get("/api/v1/health")
    def health() -> HealthOut:
        """Liveness: the process is up. Use /api/v1/status for dependencies."""
        return HealthOut(status="ok", version=__version__)

    principal_of = sources.principal_of

    def visible(request: Request) -> frozenset[str]:
        return runtime_of(request).visible_sources(principal_of(request))

    def with_access(
        runtime: Runtime, principal: Principal, listed: list[SourceOut]
    ) -> list[SourceOut]:
        """Owner and visibility on each source; only the sources the caller may see,
        or all of them for an admin. Errors only for those who manage the source."""
        user = principal.user
        if principal.via == "open":
            return [s.model_copy(update={"can_manage": True}) for s in listed]
        records = runtime.access_records()
        pinned = runtime.pinned_access()
        names = {u.id: u.username for u in runtime.auth.store.users()}
        seen = runtime.visible_sources(principal)
        out: list[SourceOut] = []
        for source in listed:
            access = records.get(source.name)
            manage = can_manage(access, user)
            if not manage and source.name not in seen:
                continue
            update: dict[str, Any] = {
                "owner": names.get(access.owner_id) if access and access.owner_id else None,
                "visibility": access.visibility if access else "private",
                "can_manage": manage,
                "pinned": source.name in runtime.settings.connectors
                and (
                    pinned[source.name].owner is not None
                    or pinned[source.name].visibility is not None
                ),
            }
            if manage:
                update["shared_with"] = sorted(
                    names[u] for u in (access.users if access else ()) if u in names
                )
            else:
                update |= {"error": None, "last_error": None}
            out.append(source.model_copy(update=update))
        return out

    @app.get("/api/v1/status")
    def status(request: Request) -> StatusOut:
        runtime = runtime_of(request)
        index = runtime.index.health()
        disabled = runtime.state.disabled_sources()
        sources = []
        for name, connector in runtime.connectors.items():
            report = runtime.last_reports.get(name)
            sources.append(
                SourceOut(
                    name=name,
                    type=connector.name,
                    label=source_label(name, connector.name, connector.title),
                    enabled=name not in disabled,
                    has_originals=connector.has_originals,
                    progress=_progress(runtime.engine.progress.get(name)),
                    last_sync=report.finished if report else None,
                    last_error=report.error if report else None,
                )
            )
        saved = runtime.saved.load()
        for source in sources:
            source.saved = source.name in saved and source.name not in runtime.settings.connectors
        for name, problem in runtime.source_errors.items():
            section = runtime.settings.connectors.get(name)
            type_name = (section.type if section else saved.get(name, {}).get("type")) or name
            cls = runtime.registry.types.get(type_name)
            sources.append(
                SourceOut(
                    name=name,
                    type=type_name,
                    label=source_label(name, type_name, cls.title if cls else ""),
                    enabled=False,
                    error=problem,
                    saved=name in saved and name not in runtime.settings.connectors,
                )
            )
        sources = with_access(runtime, principal_of(request), sources)
        return StatusOut(
            ok=index.ok and all(s.last_error is None and s.error is None for s in sources),
            version=__version__,
            index=ComponentOut(ok=index.ok, detail=index.detail),
            embedder=runtime.embedder.id,
            ask=runtime.answerer is not None,
            sources=sources,
            load_errors=[
                LoadErrorOut(origin=e.origin, message=e.message) for e in runtime.registry.errors
            ],
        )

    @app.get("/api/v1/search")
    def search(
        request: Request,
        response: Response,
        q: Annotated[str, Query(max_length=500)] = "",
        limit: Annotated[int, Query(ge=1, le=100)] = 20,
        offset: Annotated[int, Query(ge=0, le=MAX_OFFSET)] = 0,
        source: Annotated[list[str] | None, Query()] = None,
        semantic_ratio: Annotated[float, Query(ge=0, le=1)] = 0.5,
        date_from: Annotated[str | None, Query(alias="from", description=FROM_DESCRIPTION)] = None,
        date_to: Annotated[str | None, Query(alias="to", description=TO_DESCRIPTION)] = None,
        undated: Annotated[bool, Query(description=UNDATED_DESCRIPTION)] = False,
        workspace: Annotated[
            str | None, Query(max_length=64, description=WORKSPACE_DESCRIPTION)
        ] = None,
        explain: Annotated[
            bool, Query(description="Add each hit's `score_details`, for debugging.")
        ] = False,
    ) -> SearchOut:
        """Hybrid search as you type: one query embedding plus one index query, no LLM.

        An empty `q` with a date range or a workspace lists the items in it, newest first.
        """
        runtime = runtime_of(request)
        enforce(limiter, "search", request, runtime.settings.limits.search_per_minute)
        started = time.perf_counter()
        text = q.strip()
        chosen = workspaces.require(request, workspace) if workspace else None
        filters = search_filters(
            source, date_from, date_to, undated, chosen.item_refs() if chosen else None
        )
        allowed = visible(request)
        applied = FiltersOut.of(filters, allowed, workspace or None)
        browsing = not text and (filters.has_date_range or chosen is not None)
        if not text and not browsing:
            return SearchOut(
                query=q, took_ms=0.0, hits=[], filters=applied, offset=offset, totals={}, total=0
            )
        vector = runtime.embedder.embed_query(text) if text and semantic_ratio > 0 else None
        embedded = time.perf_counter()
        try:
            found = runtime.index.search(
                SearchQuery(
                    text=text,
                    vector=vector,
                    limit=limit,
                    offset=offset,
                    filters=filters,
                    newest_first=browsing,
                    semantic_ratio=semantic_ratio,
                    min_similarity=runtime.settings.search.min_similarity,
                    max_semantic=runtime.settings.search.max_semantic,
                    visible=allowed,
                )
            )
        except FindlingError as exc:
            log.warning("search failed", extra={"error": str(exc)})
            raise ApiError(
                503, Code.INDEX_NOT_READY, "The index is not ready; see /api/v1/status."
            ) from None
        done = time.perf_counter()
        response.headers["Server-Timing"] = (
            f"embed;dur={(embedded - started) * 1000:.1f}, index;dur={(done - embedded) * 1000:.1f}"
        )
        return SearchOut(
            query=q,
            took_ms=round((done - started) * 1000, 1),
            hits=[
                _hit(
                    h,
                    runtime.item_link(h.source, h.item_id, h.url, h.extra),
                    runtime.app_link(h.source, h.url),
                    explain=explain,
                )
                # Last step before the answer: any re-ranking must happen above.
                for h in final_scores(found.hits, ranked=not browsing)
            ],
            filters=applied,
            offset=offset,
            has_more=found.has_more,
            totals=None if found.totals is None else dict(found.totals),
            total=None if found.totals is None else sum(found.totals.values()),
            total_is_lower_bound=found.totals_are_lower_bounds,
            workspace_matches=[
                WorkspaceMatchOut(part=part, snippet=snippet)
                for part, snippet in text_matches(chosen, text)
            ]
            if chosen and offset == 0 and not (filters.sources or filters.has_date_range)
            else [],
        )

    @app.post("/api/v1/hooks/{source}")
    def hook(
        request: Request,
        source: str,
        payload: Annotated[dict[str, Any], Body()],
        secret: Annotated[
            str | None,
            Query(
                deprecated=True,
                description="Deprecated: send the X-Findling-Secret header instead. A "
                "secret in the URL ends up in proxy and access logs.",
            ),
        ] = None,
        x_findling_secret: Annotated[str | None, Header()] = None,
        x_recallo_secret: Annotated[
            str | None, Header(deprecated=True, description="The pre-rename X-Findling-Secret.")
        ] = None,
    ) -> HookOut:
        """Webhook for a source: the service reports a change, Findling indexes it right away."""
        runtime = runtime_of(request)
        enforce(limiter, "hook", request, runtime.settings.limits.webhook_per_minute)
        connector = runtime.connectors.get(source)
        expected = connector.config.webhook_secret if connector else None
        given = x_findling_secret or x_recallo_secret or secret or ""
        if secret and not (x_findling_secret or x_recallo_secret):
            log.warning(
                "webhook secret sent in the URL (?secret=) is deprecated and will stop "
                "working in a later minor release; send the X-Findling-Secret header",
                extra={"source": source},
            )
        if connector is None or expected is None:
            raise ApiError(404, Code.NOT_FOUND, f"no webhook for source {source!r}")
        if not hmac.compare_digest(given.encode(), expected.get_secret_value().encode()):
            raise ApiError(403, Code.WRONG_WEBHOOK_SECRET, "wrong or missing webhook secret")
        report = SyncReport(source, mode="webhook")
        try:
            changes = list(connector.handle_webhook(payload))
        except WebhooksNotSupportedError:
            raise ApiError(
                404, Code.NOT_FOUND, f"{connector.name} has no webhook support"
            ) from None
        except ValueError as exc:
            raise ApiError(422, Code.INVALID_REQUEST, str(exc)) from None
        runtime.engine.apply(source, changes, report)
        return HookOut(indexed=report.indexed, deleted=report.deleted, failed=report.failed_items)

    @app.post("/api/v1/ask")
    def ask(request: Request, body: AskIn) -> StreamingResponse:
        """Answer a question from the best-matching items, citing them as [n].

        Streams newline-delimited JSON: first ``{"sources": [...]}``, then
        ``{"text": "..."}`` fragments, then ``{"done": true}`` (or ``{"error": ...}``).
        Slow by nature; search never waits for it.
        """
        runtime = runtime_of(request)
        enforce(limiter, "ask", request, runtime.settings.limits.ask_per_minute)
        answerer = runtime.answerer
        if answerer is None:
            raise ApiError(
                404,
                Code.FEATURE_DISABLED,
                "no answer model configured ([answerer] in findling.toml)",
            )
        question = body.question.strip()
        chosen = workspaces.require(request, body.workspace) if body.workspace else None
        scope = search_filters(
            body.sources,
            body.date_from,
            body.date_to,
            body.undated,
            chosen.item_refs() if chosen else None,
        )
        allowed = visible(request)
        hybrid = runtime.index.search(
            SearchQuery(
                text=question,
                vector=runtime.embedder.embed_query(question),
                limit=body.passages,
                filters=scope,
                visible=allowed,
            )
        )
        # A question is mostly filler words, which pushes a rare exact term ("Kaltmiete")
        # down the hybrid ranking. The best keyword hits always get a place too.
        keyword = runtime.index.search(
            SearchQuery(text=question, limit=2, filters=scope, semantic_ratio=0.0, visible=allowed)
        )
        hits = list({(h.source, h.item_id): h for h in (*keyword.hits, *hybrid.hits)}.values())
        # A workspace's own texts (job ad, notes) come first; they have no source or date.
        own = (
            [
                (PART_LABELS[part], "workspace", f"/workspaces/?id={chosen.id}", text)
                for part, text in text_passages(chosen, question)
            ]
            if chosen and not (scope.sources or scope.has_date_range)
            else []
        )
        found = [
            *own,
            *(
                (
                    h.title,
                    h.source,
                    runtime.item_link(h.source, h.item_id, h.url, h.extra),
                    h.text or h.snippet,
                )
                for h in hits
            ),
        ][: body.passages]
        passages = [
            Passage(number=n, title=title, source=source, text=text)
            for n, (title, source, _, text) in enumerate(found, start=1)
        ]
        cited = [
            {"number": n, "title": title, "source": source, "url": url}
            for n, (title, source, url, _) in enumerate(found, start=1)
        ]

        def stream() -> Iterator[bytes]:
            yield _line({"sources": cited})
            if not passages:
                yield _line({"text": "Nothing in the index matches this question."})
            else:
                try:
                    for fragment in answerer.answer(question, passages):
                        yield _line({"text": fragment})
                except httpx.HTTPError as exc:
                    log.warning("answer failed", extra={"error": str(exc)})
                    yield _line({"error": f"The answer model is not reachable: {exc}"})
                    return
            yield _line({"done": True})

        return StreamingResponse(stream(), media_type="application/x-ndjson")

    @app.get("/api/v1/offline/bundle")
    def offline_bundle(
        request: Request,
        since: Annotated[int, Query(ge=0)] = 0,
        epoch: str | None = None,
        limit: Annotated[int, Query(ge=1, le=2000)] = 500,
    ) -> BundleOut:
        """What changed in the offline copy after ``since`` (all of it for a new ``epoch``)."""
        runtime = runtime_of(request)
        if runtime.offline is None:
            raise ApiError(
                404,
                Code.FEATURE_DISABLED,
                "the offline copy is disabled (offline.enabled = false)",
            )
        principal = principal_of(request)
        allowed = visible(request)
        bundle = runtime.offline.bundle(
            epoch=epoch, since=since, limit=limit, user=str(principal.user.id), sources=allowed
        )
        return BundleOut(
            format=bundle.format,
            epoch=bundle.epoch,
            user=str(principal.user.id),
            sources=sorted(allowed),
            seq=bundle.seq,
            model=runtime.settings.offline.model,
            items=[
                OfflineItemOut(
                    **{
                        **i,
                        "url": runtime.item_link(
                            i["source"], i["id"], i["url"], i.get("extra") or {}
                        ),
                    }
                )
                for i in bundle.items
            ],
            deleted=[OfflineDeleteOut(**d) for d in bundle.deleted],
            more=bundle.more,
        )

    @app.get("/api/v1/offline/model/{path:path}")
    def offline_model(request: Request, path: str) -> FileResponse:
        """The browser's query model, served from the server's cache (no third-party host)."""
        runtime = runtime_of(request)
        embedder = runtime.offline.embedder if runtime.offline else None
        if not isinstance(embedder, BuiltinEmbedder):
            raise ApiError(404, Code.NOT_FOUND, "no offline model")
        found = model_file(embedder.model_dir, path)
        if found is None:
            raise ApiError(404, Code.NOT_FOUND, f"{path} is not part of the offline model")
        return FileResponse(found, headers={"Cache-Control": "public, max-age=604800"})

    @app.get("/api/v1/items/{source}/{item_id}/original")
    def original(request: Request, source: str, item_id: str) -> Response:
        """The item's original file, read from its service (for keeping it on the phone)."""
        runtime = runtime_of(request)
        connector = runtime.connectors.get(source)
        if source not in visible(request):
            connector = None  # the same answer as for a source that doesn't exist
        if connector is None or not connector.has_originals:
            raise ApiError(404, Code.NOT_FOUND, f"{source!r} has no originals to download")
        extra = runtime.offline.item_extra(source, item_id) if runtime.offline else None
        if extra is None:
            raise ApiError(404, Code.NOT_FOUND, f"{source}:{item_id} is not in the offline copy")
        try:
            file = connector.original(item_id, extra)
        except (httpx.HTTPStatusError, ValueError) as exc:
            raise ApiError(
                404, Code.ORIGINAL_UNAVAILABLE, f"could not fetch the original: {exc}"
            ) from None
        disposition = f"inline; filename*=UTF-8''{quote(file.filename)}"
        return Response(
            file.data, media_type=file.mime, headers={"Content-Disposition": disposition}
        )

    @app.post("/api/v1/sources/{name}/enabled")
    def switch_source(request: Request, name: str, body: SourceSwitchIn) -> StatusOut:
        """Switch a source on or off (admins). Off: it isn't synced; its items stay found."""
        runtime = runtime_of(request)
        sources.require_manage(runtime, principal_of(request), name)
        if name not in runtime.settings.connectors and name not in runtime.saved.load():
            raise ApiError(404, Code.NOT_FOUND, f"no source {name!r}")
        runtime.state.set_source_enabled(name, body.enabled)
        return status(request)

    @app.post("/api/v1/sources")
    def save_source(request: Request, body: SaveSourceIn) -> StatusOut:
        """Test a source and, if it works, save it and start syncing (admins).

        Secrets are stored on the server only, encrypted, and never returned.
        """
        runtime = runtime_of(request)
        principal = principal_of(request)
        cls = sources.addable_type(runtime, principal, body.type)
        sources.require_free_or_managed(runtime, principal, body.source)
        settings = sources.keep_secrets(
            runtime, body.type, body.source, sources.user_settings(cls, principal, body.settings)
        )
        sources.store(
            runtime, body.type, body.source, settings, owner_id=sources.owner_id(principal)
        )
        return status(request)

    @app.put("/api/v1/sources/{name}/access")
    def set_source_access(request: Request, name: str, body: SourceAccessIn) -> StatusOut:
        """Set who finds a source's items: its owner only, chosen users, or everyone.

        Its owner or an admin; only an admin hands a source to another owner.
        """
        runtime = runtime_of(request)
        principal = principal_of(request)
        if principal.via == "open":
            raise ApiError(404, Code.NO_ACCOUNTS, "there are no accounts in no-login mode")
        current = runtime.access_records().get(name)
        if current is None or not can_manage(current, principal.user):
            raise ApiError(404, Code.NOT_FOUND, f"no source {name!r}")
        pinned = runtime.pinned_access()[name] if name in runtime.settings.connectors else None
        store = runtime.auth.store
        owner_id = current.owner_id
        if body.owner is not None:
            if principal.user.role != "admin":
                raise ApiError(403, Code.MISSING_PERMISSION, "only admins change the owner")
            new_owner = store.user_by_name(body.owner)
            if new_owner is None:
                raise ApiError(400, Code.INVALID_REQUEST, f"no user {body.owner!r}")
            owner_id = new_owner.id
        if pinned and (
            (pinned.owner is not None and owner_id != current.owner_id)
            or (pinned.visibility is not None and body.visibility != current.visibility)
        ):
            raise ApiError(
                409,
                Code.DEFINED_IN_CONFIG,
                f"findling.toml sets who sees {name!r}; change it there",
            )
        users: set[int] = set()
        for username in body.shared_with if body.visibility == "users" else []:
            user = store.user_by_name(username)
            if user is None:
                raise ApiError(400, Code.INVALID_REQUEST, f"no user {username!r}")
            users.add(user.id)
        store.set_source_access(
            SourceAccess(name, owner_id, body.visibility, frozenset(users)),
            actor_id=principal.user.id,
            action="source.access",
        )
        log.info(
            "source access changed",
            extra={"source": name, "visibility": body.visibility, "by": principal.user.id},
        )
        return status(request)

    @app.get("/api/v1/sources/{name}/settings")
    def source_settings(request: Request, name: str) -> SourceSettingsOut:
        """A saved source's settings for editing (admins). Secrets are never returned."""
        runtime = runtime_of(request)
        sources.require_manage(runtime, principal_of(request), name)
        saved = runtime.saved.load().get(name)
        cls = runtime.registry.types.get(saved["type"]) if saved else None
        if saved is None or cls is None:
            raise ApiError(404, Code.NOT_FOUND, f"no saved source {name!r} with a loaded connector")
        secrets = setup.secret_fields(cls)
        settings: dict[str, Any] = saved.get("settings", {})
        return SourceSettingsOut(
            type=saved["type"],
            settings={k: v for k, v in settings.items() if k not in secrets},
            secrets_set=sorted(k for k in secrets if settings.get(k)),
        )

    @app.delete("/api/v1/sources/{name}")
    def remove_source(request: Request, name: str) -> StatusOut:
        """Remove a source saved from the setup page, and its items from the index (admins)."""
        runtime = runtime_of(request)
        sources.require_manage(runtime, principal_of(request), name)
        if not runtime.saved.remove(name):
            raise ApiError(
                404, Code.NOT_FOUND, f"no saved source {name!r} (sources in findling.toml stay)"
            )
        for item_id in runtime.state.item_ids(name):
            runtime.engine.pipeline.delete(name, item_id)
        runtime.engine.pipeline.flush(name)
        runtime.state.set_cursor(name, None)
        runtime.state.clear_bookmark(name)
        principal = principal_of(request)
        runtime.auth.store.forget_source(name, actor_id=principal.user.id)
        runtime.reload_connectors()
        runtime.state.set_meta(RELOAD_KEY, str(time.time()))
        return status(request)

    @app.post("/api/v1/connectors/reload")
    def reload_connectors(request: Request) -> StatusOut:
        """Load the connectors folder again, e.g. after editing a local connector (admins)."""
        runtime = runtime_of(request)
        runtime.reload_connectors()
        runtime.state.set_meta(RELOAD_KEY, str(time.time()))  # the scheduler follows
        return status(request)

    def setup_allowed(request: Request) -> None:
        if not runtime_of(request).settings.setup_enabled:
            raise ApiError(
                404, Code.FEATURE_DISABLED, "the setup API is disabled (setup_enabled = false)"
            )

    @app.get("/api/v1/connectors")
    def connector_types(request: Request) -> list[ConnectorInfoOut]:
        """Installed connector types with their docs and settings schema (for the setup page)."""
        setup_allowed(request)
        principal = principal_of(request)
        types = runtime_of(request).registry.types or installed_types()
        out = []
        for i in setup.describe(types):
            cls = types[i.type]
            if not (sources.is_admin(principal) or cls.user_addable):
                continue
            schema = i.schema
            if not sources.is_admin(principal) and cls.admin_only_settings:
                schema = _without(schema, cls.admin_only_settings)
            out.append(
                ConnectorInfoOut(
                    type=i.type,
                    summary=i.summary,
                    docs=i.docs,
                    settings_schema=schema,
                    oauth=OAuthInfoOut(provider=i.oauth.provider, token_field=i.oauth.token_field)
                    if i.oauth
                    else None,
                    user_addable=cls.user_addable,
                    sensitive=cls.sensitive,
                )
            )
        return out

    @app.get("/api/v1/users")
    def user_names(request: Request) -> list[UserNameOut]:
        """Every account's user name, to share a source with."""
        return [UserNameOut(username=u.username) for u in runtime_of(request).auth.store.users()]

    @app.post("/api/v1/connectors/{type_name}/check")
    def check_connector(request: Request, type_name: str, body: CheckIn) -> CheckOut:
        """Validate settings and run the connector's health check. Writes no configuration."""
        setup_allowed(request)
        runtime = runtime_of(request)
        principal = principal_of(request)
        cls = sources.addable_type(runtime, principal, type_name)
        sources.require_free_or_managed(runtime, principal, body.source)
        settings = sources.keep_secrets(
            runtime, type_name, body.source, sources.user_settings(cls, principal, body.settings)
        )
        result = setup.check_connection(
            type_name, body.source, settings, types=runtime.registry.types
        )
        return CheckOut(
            ok=result.ok, detail=result.detail, toml=result.toml, public_url=result.public_url
        )

    @app.get("/api/v1/discover/suggestion")
    def discover_suggestion(request: Request) -> SuggestionOut:
        """A network to scan: the /24 of the admin's own device, if it is a private one."""
        setup_allowed(request)
        client: Client = request.state.client
        return SuggestionOut(network=setup.suggested_network(client.address))

    @app.post("/api/v1/discover")
    def discover(request: Request, body: DiscoverIn) -> list[FoundOut]:
        """Look for known services on hosts and private networks (CIDR, at most 1024
        addresses). Read-only, sends no credentials; one scan at a time."""
        setup_allowed(request)
        hosts = [*runtime_of(request).settings.discovery_hosts, *body.hosts]
        try:
            found = setup.discover(hosts, types=runtime_of(request).registry.types)
        except setup.ScanBusyError as exc:
            raise ApiError(429, Code.SCAN_RUNNING, str(exc)) from None
        except setup.ScanError as exc:
            raise ApiError(400, Code.INVALID_REQUEST, str(exc)) from None
        return [FoundOut(type=f.type, url=f.url) for f in found]

    def scan_out(job: setup.ScanJob) -> ScanJobOut:
        end = job.finished if job.finished is not None else time.monotonic()
        return ScanJobOut(
            id=job.id,
            status=job.status,
            checked=job.checked,
            total=len(job.hosts),
            seconds=round(end - job.started, 1),
            found=[FoundOut(type=f.type, url=f.url) for f in job.found],
            error=job.error or None,
        )

    @app.post("/api/v1/discover/jobs")
    def start_scan(request: Request, body: DiscoverIn) -> ScanJobOut:
        """Start a scan in the background; poll it for progress (at most 60 s)."""
        setup_allowed(request)
        hosts = [*runtime_of(request).settings.discovery_hosts, *body.hosts]
        try:
            state = runtime_of(request).state
            job = setup.SCANNER.start(
                hosts,
                runtime_of(request).registry.types,
                on_done=lambda j: state.record_scan(
                    ((f.type, f.url) for f in j.found), time.time()
                ),
            )
        except setup.ScanBusyError as exc:
            raise ApiError(429, Code.SCAN_RUNNING, str(exc)) from None
        except setup.ScanError as exc:
            raise ApiError(400, Code.INVALID_REQUEST, str(exc)) from None
        return scan_out(job)

    @app.get("/api/v1/discover/jobs/{job_id}")
    def scan_status(request: Request, job_id: str) -> ScanJobOut:
        setup_allowed(request)
        job = setup.SCANNER.get(job_id)
        if job is None:
            raise ApiError(
                404, Code.NOT_FOUND, "no such scan (finished scans are kept for ten minutes)"
            )
        return scan_out(job)

    @app.get("/api/v1/discover/found")
    def found_services(request: Request) -> list[DiscoveredOut]:
        """Services earlier scans found that aren't connected yet (and weren't dismissed)."""
        setup_allowed(request)
        runtime = runtime_of(request)
        connected = _connected(runtime)
        last_scan = float(runtime.state.meta("last_scan") or 0)
        return [
            DiscoveredOut(
                type=type_name,
                url=url,
                first_seen=datetime.fromtimestamp(first, UTC),
                last_seen=datetime.fromtimestamp(last, UTC),
                seen_in_last_scan=last >= last_scan,
            )
            for type_name, url, first, last in runtime.state.discovered()
            if (type_name, url.rstrip("/")) not in connected
        ]

    @app.post("/api/v1/discover/found/dismiss")
    def dismiss_found(request: Request, body: FoundOut) -> dict[str, bool]:
        """Hide a found service from the list for good (a new scan won't bring it back)."""
        setup_allowed(request)
        if not runtime_of(request).state.dismiss_discovered(body.type, body.url):
            raise ApiError(404, Code.NOT_FOUND, "no such found service")
        return {"ok": True}

    @app.delete("/api/v1/discover/jobs/{job_id}")
    def cancel_scan(request: Request, job_id: str) -> ScanJobOut:
        setup_allowed(request)
        job = setup.SCANNER.get(job_id)
        if job is None:
            raise ApiError(404, Code.NOT_FOUND, "no such scan")
        job.cancel.set()
        return scan_out(job)

    if web_dir is not None and (web_dir / "index.html").is_file():
        app.mount("/", web_files(web_dir), name="web")
    return app
