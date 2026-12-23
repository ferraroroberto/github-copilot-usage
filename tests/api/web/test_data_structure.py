"""Settings, Data structure: the route over the app's own databases sends structure, never a row, and writes nothing."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.server import app
from src.store import data_structure, read_model, usage_store


def _closed_wal_database(path: Path) -> None:
    """A WAL database no process has open: the case where a plain read-only open writes -wal and -shm beside it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path))) as conn:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("CREATE TABLE visits (id INTEGER PRIMARY KEY)")
        conn.execute("CREATE TABLE taps (visit_id INTEGER, control TEXT)")
        conn.execute("INSERT INTO taps VALUES (1, 'a-value-from-a-row')")
        conn.commit()


def _files(folder: Path) -> dict:
    return {path.name: path.read_bytes() for path in folder.iterdir()}


def test_the_route_sends_both_databases_without_a_row_a_path_or_a_new_file(settings_file: Path) -> None:
    usage = usage_store.usage_db_path()
    _closed_wal_database(usage)
    before = _files(usage.parent)
    assert list(before) == ["usage.sqlite3"]

    reply = TestClient(app).get("/api/schema")

    assert reply.status_code == 200 and reply.headers["cache-control"] == "no-store"
    model, log = reply.json()["databases"]
    assert (model["label"], model["state"], model["reason"], model["tables"]) == ("Read model", "unknown", "missing", None)
    assert (log["label"], log["state"]) == ("Usage log", "ok")
    assert [table["name"] for table in log["tables"]] == ["taps", "visits"]
    assert [(link["from"], link["to"], link["kind"]) for link in log["links"]] == [("taps", "visits", "inferred")]
    assert "a-value-from-a-row" not in reply.text and json.dumps(str(usage.parent))[1:-1] not in reply.text
    assert _files(usage.parent) == before


def test_the_route_reads_the_read_model_the_app_writes(settings_file: Path) -> None:
    _closed_wal_database(read_model.db_path())
    before = _files(read_model.db_path().parent)

    model = TestClient(app).get("/api/schema").json()["databases"][0]

    assert model["state"] == "ok" and [table["name"] for table in model["tables"]] == ["taps", "visits"]
    assert _files(read_model.db_path().parent) == before


def test_a_writer_mid_close_is_asked_again_and_a_half_recovered_file_stays_unknown(
    settings_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    usage = usage_store.usage_db_path()
    _closed_wal_database(usage)
    wal = usage.with_name(usage.name + "-wal")
    wal.write_bytes(b"")  # a -wal with no -shm
    monkeypatch.setattr(data_structure.time, "sleep", lambda _seconds: None)
    assert data_structure.payloads()[1]["reason"] == "needs-recovery"

    monkeypatch.setattr(data_structure.time, "sleep", lambda _seconds: wal.unlink())  # the writer finishes closing
    assert data_structure.payloads()[1]["state"] == "ok"
