"""Versioned SQLite schemas: an ordered list of migrations per database.

A database's ``PRAGMA user_version`` counts the migrations applied to it. At start,
:func:`migrate` applies the missing ones in order, all in one transaction, so a
failed upgrade leaves the file as it was. Migration 1 creates the schema every
database had before versioning, with ``IF NOT EXISTS``, so files from then (version
0) are adopted as they are.

To change a schema, append a migration; never edit one that has shipped.
"""

import logging
import sqlite3
from collections.abc import Callable, Sequence

from findling.errors import FindlingError

log = logging.getLogger("findling.migrations")

#: SQL statements (one per string; no ``executescript``, which would commit
#: half-way) or a function that runs on the connection inside the transaction.
Migration = Sequence[str] | Callable[[sqlite3.Connection], None]


def migrate(db: sqlite3.Connection, migrations: Sequence[Migration], *, name: str) -> int:
    """Bring ``db`` up to ``len(migrations)``; returns the version it was at."""
    target = len(migrations)
    current = int(db.execute("PRAGMA user_version").fetchone()[0])
    if current > target:
        raise FindlingError(
            f"The {name} database is at schema version {current}, but this Findling only "
            f"knows {target}. It was opened by a newer Findling: update Findling, or "
            "restore the backup made before the upgrade."
        )
    if current == target:
        return current
    db.commit()  # close any transaction the module opened implicitly
    db.execute("BEGIN IMMEDIATE")
    try:
        for migration in migrations[current:]:
            if callable(migration):
                migration(db)
            else:
                for statement in migration:
                    db.execute(statement)
        db.execute(f"PRAGMA user_version = {target}")
    except BaseException:
        db.rollback()
        raise
    db.commit()
    log.info("database schema migrated", extra={"db": name, "from": current, "to": target})
    return current
