"""Who may find which source's items.

Visibility is per source, not per item: every source has an owner and is either
private (the owner only), shared with chosen users, or visible to everyone with an
account. :meth:`SourceAccessPolicy.visible` is the one place that decides it; search,
Ask, the offline copy and originals all filter by its answer.

A source Findling has not recorded yet is adopted on first sight: its owner and
visibility come from ``findling.toml`` if set there, else it belongs to the first
admin and is private. Without any account (no-login mode, or before the first admin
exists) nothing is recorded, and a source without a record is visible to nobody.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass

from findling.auth.service import Principal
from findling.auth.store import AuthStore, SourceAccess, User, Visibility

log = logging.getLogger("findling.access")


@dataclass(frozen=True, slots=True)
class Pinned:
    """Owner and visibility a source's ``findling.toml`` section sets (``None``: not set)."""

    owner: str | None = None
    visibility: Visibility | None = None


def can_see(access: SourceAccess, user: User) -> bool:
    """Whether ``user`` finds the source's items. Admins are no exception."""
    if access.owner_id is None:
        return False
    return (
        access.visibility == "everyone"
        or access.owner_id == user.id
        or (access.visibility == "users" and user.id in access.users)
    )


def can_manage(access: SourceAccess | None, user: User) -> bool:
    """Whether ``user`` may change who sees the source: its owner or an admin."""
    return user.role == "admin" or (access is not None and access.owner_id == user.id)


class SourceAccessPolicy:
    def __init__(self, store: AuthStore) -> None:
        self.store = store

    def records(self, sources: Mapping[str, Pinned]) -> dict[str, SourceAccess]:
        """Every source's access record, adopting the sources in ``sources`` not
        recorded yet and applying what ``findling.toml`` pins."""
        records = self.store.source_access()
        for source, pinned in sources.items():
            current = records.get(source)
            wanted = self._wanted(source, current, pinned)
            if wanted is not None and wanted != current:
                action = "source.adopted" if current is None else "source.pinned"
                if wanted.owner_id is None:
                    log.warning(
                        "the owner set for a source in findling.toml has no account; "
                        "nobody finds its items",
                        extra={"source": source},
                    )
                self.store.set_source_access(wanted, actor_id=None, action=action)
                records[source] = wanted
        return records

    def visible(self, principal: Principal, sources: Mapping[str, Pinned]) -> frozenset[str]:
        """The sources whose items ``principal`` may find."""
        if principal.via == "open":  # no accounts: whoever gets in sees everything
            return frozenset(sources) | frozenset(self.store.source_access())
        return frozenset(
            source
            for source, access in self.records(sources).items()
            if can_see(access, principal.user)
        )

    def _wanted(
        self, source: str, current: SourceAccess | None, pinned: Pinned
    ) -> SourceAccess | None:
        if current is not None and pinned.owner is None and pinned.visibility is None:
            return current
        owner_id = current.owner_id if current else None
        if pinned.owner is not None:
            user = self.store.user_by_name(pinned.owner)
            owner_id = user.id if user else None
        elif current is None:
            admin = self.store.first_admin()
            if admin is None:
                return None  # nobody to own it yet; adopted once an admin exists
            owner_id = admin.id
        visibility: Visibility = pinned.visibility or (current.visibility if current else "private")
        users = current.users if current else frozenset[int]()
        return SourceAccess(source, owner_id, visibility, users)
