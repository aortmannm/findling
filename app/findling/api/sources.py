"""Saving a source from the setup page; shared by the form and the sign-in flow."""

import time
from typing import Any

from findling import setup
from findling.api.errors import ApiError, Code
from findling.auth.store import SourceAccess
from findling.runtime import Runtime
from findling.scheduler import RELOAD_KEY


def keep_secrets(
    runtime: Runtime, type_name: str, source: str, settings: dict[str, Any]
) -> dict[str, Any]:
    """Editing a saved source: an empty secret field keeps the stored secret."""
    saved = runtime.saved.load().get(source)
    cls = runtime.registry.types.get(type_name)
    if saved is None or saved.get("type") != type_name or cls is None:
        return settings
    merged = dict(settings)
    for key in setup.secret_fields(cls):
        if merged.get(key) in (None, "") and saved.get("settings", {}).get(key):
            merged[key] = saved["settings"][key]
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
