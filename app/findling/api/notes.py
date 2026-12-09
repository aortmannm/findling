"""CRUD API for notes — /api/v1/notes."""

from __future__ import annotations

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from findling.api.errors import ApiError, Code
from findling.api.sources import principal_of
from findling.notes import CheckItem, Note, NoteStore
from findling.runtime import Runtime

router = APIRouter(prefix="/api/v1/notes", tags=["notes"])


class CheckItemIn(BaseModel):
    text: str = Field(max_length=500)
    checked: bool = False


class NoteIn(BaseModel):
    id: str | None = Field(None, max_length=32)
    title: str = Field("", max_length=200)
    items: list[CheckItemIn] = Field(default_factory=list, max_length=200)
    pinned: bool = False


class NoteUpdate(BaseModel):
    title: str | None = Field(None, max_length=200)
    items: list[CheckItemIn] | None = Field(None, max_length=200)
    pinned: bool | None = None


class CheckItemOut(BaseModel):
    text: str
    checked: bool


class NoteOut(BaseModel):
    id: str
    title: str
    items: list[CheckItemOut]
    pinned: bool
    created_at: float
    updated_at: float


class SyncOut(BaseModel):
    notes: list[NoteOut]
    deleted: list[str]


def _store(request: Request) -> NoteStore:
    runtime: Runtime = request.app.state.runtime
    return runtime.auth.store.notes


def _out(note: Note) -> NoteOut:
    return NoteOut(
        id=note.id,
        title=note.title,
        items=[CheckItemOut(text=i.text, checked=i.checked) for i in note.items],
        pinned=note.pinned,
        created_at=note.created_at,
        updated_at=note.updated_at,
    )


@router.get("")
def list_notes(request: Request) -> list[NoteOut]:
    principal = principal_of(request)
    return [_out(n) for n in _store(request).list_for(principal.user.id)]


@router.post("", status_code=201)
def create_note(request: Request, body: NoteIn) -> NoteOut:
    principal = principal_of(request)
    items = [CheckItem(text=i.text, checked=i.checked) for i in body.items]
    note = _store(request).create(
        principal.user.id, body.title, items, pinned=body.pinned, note_id=body.id
    )
    return _out(note)


@router.get("/sync")
def sync_notes(request: Request, since: float = 0) -> SyncOut:
    """Changes since a timestamp, for offline sync."""
    principal = principal_of(request)
    changed = _store(request).changes_since(principal.user.id, since)
    notes = [_out(n) for n in changed if n.deleted_at is None]
    deleted = [n.id for n in changed if n.deleted_at is not None]
    return SyncOut(notes=notes, deleted=deleted)


@router.get("/suggestions")
def suggestions(request: Request) -> list[str]:
    """All distinct checklist item texts for fuzzy matching suggestions."""
    principal = principal_of(request)
    return _store(request).all_items_text(principal.user.id)


@router.get("/{note_id}")
def get_note(request: Request, note_id: str) -> NoteOut:
    principal = principal_of(request)
    note = _store(request).get(note_id, principal.user.id)
    if note is None:
        raise ApiError(404, Code.NOT_FOUND, "note not found")
    return _out(note)


@router.put("/{note_id}")
def update_note(request: Request, note_id: str, body: NoteUpdate) -> NoteOut:
    principal = principal_of(request)
    items = (
        [CheckItem(text=i.text, checked=i.checked) for i in body.items]
        if body.items is not None
        else None
    )
    note = _store(request).update(
        note_id,
        principal.user.id,
        title=body.title,
        items=items,
        pinned=body.pinned,
    )
    if note is None:
        raise ApiError(404, Code.NOT_FOUND, "note not found")
    return _out(note)


@router.delete("/{note_id}", status_code=204)
def delete_note(request: Request, note_id: str) -> None:
    principal = principal_of(request)
    if not _store(request).delete(note_id, principal.user.id):
        raise ApiError(404, Code.NOT_FOUND, "note not found")
