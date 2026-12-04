"""Saving a source from the setup page; shared by the form and the sign-in flow.

Admins manage every source. Other users manage their own, and add sources only of
connector types marked ``user_addable``, with ``admin_only_settings`` left at their
defaults. A source someone may not manage answers like one that doesn't exist.
"""

import time
from typing import Any

from fastapi import Request

from findling import setup
from findling.api.errors import ApiError, Code
from findling.auth.access import can_manage
from findling.auth.service import Principal
from findling.auth.store import SourceAccess
from findling.connectors.registry import connector_types
from findling.runtime import Runtime
from findling.scheduler import RELOAD_KEY
from findling.sdk.connector import Connector


def principal_of(request: Request) -> Principal:
    principal: Principal = request.state.principal
    return principal


def is_admin(principal: Principal) -> bool:
    return principal.user.role == "admin"


def exists(runtime: Runtime, name: str) -> bool:
    return (
        name in runtime.settings.connectors
        or name in runtime.saved.load()
        or name in runtime.auth.store.source_access()
    )


def may_manage(runtime: Runtime, principal: Principal, name: str) -> bool:
    if is_admin(principal):
        return True
    return can_manage(runtime.access_records().get(name), principal.user)


def require_manage(runtime: Runtime, principal: Principal, name: str) -> None:
    """404 unless ``principal`` may manage the source (the same answer as a missing one)."""
    if not may_manage(runtime, principal, name) or not exists(runtime, name):
        raise ApiError(404, Code.NOT_FOUND, f"no source {name!r}")


def require_free_or_managed(runtime: Runtime, principal: Principal, name: str) -> None:
    """A new name, or a source the caller manages (editing it)."""
    if exists(runtime, name) and not may_manage(runtime, principal, name):
        raise ApiError(409, Code.CONFLICT, f"the name {name!r} is taken; choose another")


def addable_type(runtime: Runtime, principal: Principal, type_name: str) -> type[Connector[Any]]:
    """The connector type, if the caller may add sources of it."""
    cls = (runtime.registry.types or connector_types()).get(type_name)
    if cls is None or not (is_admin(principal) or cls.user_addable):
        raise ApiError(404, Code.NOT_FOUND, f"no connector {type_name!r}")
    return cls


def user_settings(
    cls: type[Connector[Any]], principal: Principal, settings: dict[str, Any]
) -> dict[str, Any]:
    """``settings`` without what only admins may set (those keep their defaults)."""
    if is_admin(principal):
        return settings
    return {k: v for k, v in settings.items() if k not in cls.admin_only_settings}


def owner_id(principal: Principal) -> int | None:
    """Who owns what ``principal`` adds; None without accounts (no-login mode)."""
    return principal.user.id if principal.via != "open" else None


def keep_secrets(
    runtime: Runtime, type_name: str, source: str, settings: dict[str, Any]
) -> dict[str, Any]:
    """Editing a saved source: an empty secret field keeps the stored secret, and a
    setting the form doesn't send (one only admins may change) keeps its value."""
    saved = runtime.saved.load().get(source)
    cls = runtime.registry.types.get(type_name)
    if saved is None or saved.get("type") != type_name or cls is None:
        return settings
    stored: dict[str, Any] = saved.get("settings", {})
    merged = dict(settings)
    for key in setup.secret_fields(cls):
        if merged.get(key) in (None, "") and stored.get(key):
            merged[key] = stored[key]
    for key in cls.admin_only_settings:
        if key not in merged and key in stored:
            merged[key] = stored[key]
    return merged


def store(
    runtime: Runtime,
    type_name: str,
    source: str,
    settings: dict[str, Any],
    *,
    owner_id: int | None = None,
) -> None:
    """Test the settings and, if they work, save them (secrets encrypted) and sync now.

    A new source is private to ``owner_id`` (default: the first admin).
    """
    if source in runtime.settings.connectors:
        raise ApiError(
            409, Code.DEFINED_IN_CONFIG, f"{source!r} is already defined in findling.toml"
        )
    result = setup.check_connection(type_name, source, settings, types=runtime.registry.types)
    if not result.ok:
        raise ApiError(400, Code.INVALID_REQUEST, result.detail)
    cls = runtime.registry.types[type_name]
    runtime.saved.save(source, type_name, settings, setup.secret_fields(cls))
    if owner_id is not None and source not in runtime.auth.store.source_access():
        runtime.auth.store.set_source_access(
            SourceAccess(source, owner_id, "private"), actor_id=owner_id, action="source.added"
        )
    runtime.reload_connectors()
    runtime.state.set_meta(RELOAD_KEY, str(time.time()))  # the scheduler syncs it now
