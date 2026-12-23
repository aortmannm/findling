"""Workspaces — /api/v1/workspaces. Each belongs to one user; nobody else sees it.

Items are listed only while their source is visible to the user, so a source that is no
longer shared takes its titles with it.
"""

from collections.abc import Callable
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, Query, Request
from pydantic import AfterValidator, BaseModel, Field, StringConstraints

from findling.api.errors import ApiError, Code
from findling.api.sources import principal_of
from findling.errors import FindlingError
from findling.index.base import SearchFilters, SearchQuery
from findling.runtime import Runtime
from findling.workspaces import ItemRole, Workspace, WorkspaceFullError, WorkspaceStore

router = APIRouter(prefix="/api/v1/workspaces", tags=["workspaces"])


def _web_address(value: str) -> str:
    """Shown as a link, so nothing but http(s) (never ``javascript:``)."""
    if value and (urlsplit(value).scheme not in ("http", "https") or not urlsplit(value).netloc):
        raise ValueError("must be an http:// or https:// address")
    return value


Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
WebAddress = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000), AfterValidator(_web_address)
]
LongText = Annotated[str, StringConstraints(max_length=50_000)]


class WorkspaceIn(BaseModel):
    name: Name
    job_url: WebAddress = Field("", description="Where the job ad was found.")
    job_ad: LongText = Field("", description="The ad's text; ads vanish from the web.")
    notes: LongText = Field("", description="Company notes.")


class WorkspaceUpdate(BaseModel):
    """Fields left out keep their value."""

    name: Name | None = None
    job_url: WebAddress | None = None
    job_ad: LongText | None = None
    notes: LongText | None = None


class WorkspaceItemIn(BaseModel):
    source: str = Field(min_length=1, max_length=64)
    id: str = Field(min_length=1, max_length=2000, description="A hit's `id`.")
    role: ItemRole = "other"


class SavedSearchIn(BaseModel):
    name: Name
    params: str = Field(
        min_length=1,
        max_length=2000,
        description="The search page's URL parameters, e.g. `q=acme&range=30d`.",
    )


class WorkspaceItemOut(BaseModel):
    source: str
    id: str
    role: ItemRole
    title: str = Field(description="As of when it was added; a search has the current one.")
    added_at: float


class SavedSearchOut(BaseModel):
    id: str
    name: str
    params: str


class WorkspaceOut(BaseModel):
    id: str
    name: str
    job_url: str
    job_ad: str
    notes: str
    created_at: float
    updated_at: float
    items: list[WorkspaceItemOut]
    searches: list[SavedSearchOut]


def signed_in(request: Request) -> None:
    """API tokens only read: a token made for searching must not delete anything."""
    if principal_of(request).via == "token":
        raise ApiError(403, Code.TOKEN_NOT_ALLOWED, "API tokens can't change workspaces; sign in")


_CHANGES = [Depends(signed_in)]


def _runtime(request: Request) -> Runtime:
    runtime: Runtime = request.app.state.runtime
    return runtime


def _store(request: Request) -> WorkspaceStore:
    return _runtime(request).auth.store.workspaces


def _missing() -> ApiError:
    return ApiError(404, Code.NOT_FOUND, "no such workspace")


def require(request: Request, workspace_id: str) -> Workspace:
    """The caller's workspace, or 404 (also for someone else's)."""
    workspace = _store(request).get(workspace_id, principal_of(request).user.id)
    if workspace is None:
        raise _missing()
    return workspace


def _out(request: Request, *workspaces: Workspace) -> list[WorkspaceOut]:
    visible = _runtime(request).visible_sources(principal_of(request))
    return [
        WorkspaceOut(
            id=w.id,
            name=w.name,
            job_url=w.job_url,
            job_ad=w.job_ad,
            notes=w.notes,
            created_at=w.created_at,
            updated_at=w.updated_at,
            items=[
                WorkspaceItemOut(
                    source=i.source,
                    id=i.item_id,
                    role=i.role,
                    title=i.title,
                    added_at=i.added_at,
                )
                for i in w.items
                if i.source in visible
            ],
            searches=[SavedSearchOut(id=s.id, name=s.name, params=s.params) for s in w.searches],
        )
        for w in workspaces
    ]


def _changed(request: Request, workspace_id: str, change: Callable[[], bool]) -> WorkspaceOut:
    """Run ``change`` and answer the workspace as it is now; 404 if there was nothing."""
    try:
        done = change()
    except WorkspaceFullError as exc:
        raise ApiError(409, Code.CONFLICT, str(exc)) from None
    if not done:
        raise _missing()
    return _out(request, require(request, workspace_id))[0]


@router.get("")
def list_workspaces(request: Request) -> list[WorkspaceOut]:
    """The caller's workspaces, newest first."""
    return _out(request, *_store(request).list_for(principal_of(request).user.id))


@router.post("", status_code=201, dependencies=_CHANGES)
def create_workspace(request: Request, body: WorkspaceIn) -> WorkspaceOut:
    try:
        workspace = _store(request).create(
            principal_of(request).user.id,
            body.name,
            job_url=body.job_url,
            job_ad=body.job_ad,
            notes=body.notes,
        )
    except WorkspaceFullError as exc:
        raise ApiError(409, Code.CONFLICT, str(exc)) from None
    return _out(request, workspace)[0]


@router.get("/{workspace_id}")
def get_workspace(request: Request, workspace_id: str) -> WorkspaceOut:
    return _out(request, require(request, workspace_id))[0]


@router.put("/{workspace_id}", dependencies=_CHANGES)
def update_workspace(request: Request, workspace_id: str, body: WorkspaceUpdate) -> WorkspaceOut:
    user_id = principal_of(request).user.id
    changes: dict[str, str] = body.model_dump(exclude_none=True)
    return _changed(
        request, workspace_id, lambda: _store(request).update(workspace_id, user_id, changes)
    )


@router.delete("/{workspace_id}", status_code=204, dependencies=_CHANGES)
def delete_workspace(request: Request, workspace_id: str) -> None:
    """Delete the workspace with its texts and saved searches. Its items stay as they are."""
    if not _store(request).delete(workspace_id, principal_of(request).user.id):
        raise _missing()


@router.put("/{workspace_id}/items", dependencies=_CHANGES)
def put_item(request: Request, workspace_id: str, body: WorkspaceItemIn) -> WorkspaceOut:
    """Add an indexed item, or change its role. Only a reference is kept."""
    principal = principal_of(request)
    require(request, workspace_id)
    title = _title(request, body.source, body.id)
    return _changed(
        request,
        workspace_id,
        lambda: _store(request).put_item(
            workspace_id,
            principal.user.id,
            source=body.source,
            item_id=body.id,
            role=body.role,
            title=title,
        ),
    )


def _title(request: Request, source: str, item_id: str) -> str:
    """The item's title from the index; 404 if the caller can't find such an item."""
    runtime = _runtime(request)
    query = SearchQuery(
        text="",
        limit=1,
        filters=SearchFilters(items={(source, item_id)}),
        visible=runtime.visible_sources(principal_of(request)),
    )
    try:
        hits = runtime.index.search(query).hits
    except FindlingError:
        raise ApiError(
            503, Code.INDEX_NOT_READY, "The index is not ready; see /api/v1/status."
        ) from None
    if not hits:
        raise ApiError(404, Code.NOT_FOUND, "no such item")
    return hits[0].title


@router.delete("/{workspace_id}/items", dependencies=_CHANGES)
def remove_item(
    request: Request,
    workspace_id: str,
    source: Annotated[str, Query()],
    item_id: Annotated[str, Query(alias="id")],
) -> WorkspaceOut:
    """Take an item out of the workspace. The item itself is not touched."""
    user_id = principal_of(request).user.id
    return _changed(
        request,
        workspace_id,
        lambda: _store(request).remove_item(workspace_id, user_id, source, item_id),
    )


@router.post("/{workspace_id}/searches", status_code=201, dependencies=_CHANGES)
def save_search(request: Request, workspace_id: str, body: SavedSearchIn) -> WorkspaceOut:
    user_id = principal_of(request).user.id
    return _changed(
        request,
        workspace_id,
        lambda: _store(request).add_search(workspace_id, user_id, body.name, body.params),
    )


@router.delete("/{workspace_id}/searches/{search_id}", dependencies=_CHANGES)
def remove_search(request: Request, workspace_id: str, search_id: str) -> WorkspaceOut:
    user_id = principal_of(request).user.id
    return _changed(
        request,
        workspace_id,
        lambda: _store(request).remove_search(workspace_id, user_id, search_id),
    )
