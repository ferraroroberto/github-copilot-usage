"""Settings, Data structure: this app's own SQLite files, as the vendored viewer reads them.

Each path is resolved the way the code that writes the file resolves it, on every call. Copilot CLI's
``session-store.db`` is not listed: it is Copilot's file, not this app's. The reading is the vendored
``schema_routes``: read-only, nothing created beside a file, structure only.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List

from src.schema_routes import NEEDS_RECOVERY, SchemaDatabase, database_payload
from src.store import read_model, usage_store

# While its writer opens or closes it, a WAL database has for an instant a -wal without its -shm, which
# reads as needs-recovery. The read model is opened and closed on every rescan, so that one answer is asked
# again; a file a crash left half-recovered keeps giving it.
_ATTEMPTS = 3
_PAUSE_S = 0.05


def _payload(database: SchemaDatabase) -> Dict[str, Any]:
    payload = database_payload(database)
    for _ in range(_ATTEMPTS - 1):
        if payload["reason"] != NEEDS_RECOVERY:
            break
        time.sleep(_PAUSE_S)
        payload = database_payload(database)
    return payload


def payloads() -> List[Dict[str, Any]]:
    """One entry per database: its tables and links, or ``unknown`` and why."""
    databases = (
        SchemaDatabase("read-model", "Read model", read_model.db_path()),
        SchemaDatabase("usage-log", "Usage log", usage_store.usage_db_path()),
    )
    return [_payload(database) for database in databases]
