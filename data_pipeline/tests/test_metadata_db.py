"""Tests for the SQLite metadata store, including fresh-database behaviour.

Regression context: ``record_fetch`` used to insert into ``fetch_log``
without ensuring the schema exists, so any connector error path against a
database that had not been through ``init_db`` crashed with
``sqlite3.OperationalError: no such table: fetch_log`` and masked the
original fetch error. Every public function must therefore ensure-init
(create tables / parent dirs) before reading or writing.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from data_pipeline.storage.metadata_db import (
    delete_source_version,
    get_source_info,
    init_db,
    list_all_sources,
    record_fetch,
    record_source_version,
    record_transform,
)


def _rows(db: Path, table: str) -> list[tuple]:
    conn = sqlite3.connect(str(db))
    try:
        # Test-only helper: table names are literals at the call sites.
        return conn.execute(f"SELECT * FROM {table}").fetchall()
    finally:
        conn.close()


class TestRecordFetchFreshDb:
    def test_record_fetch_creates_table_on_fresh_db(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_fetch(db, "imf_weo", "error", error_message="404", duration=1.5)
        record_fetch(db, "imf_weo", "success", records=3)
        rows = _rows(db, "fetch_log")
        assert [r[2] for r in rows] == ["error", "success"]
        assert rows[0][6] == "404"  # error_message column

    def test_record_fetch_creates_missing_parent_dir(self, tmp_path: Path) -> None:
        db = tmp_path / "nested" / "deeper" / "metadata.db"
        record_fetch(db, "imf_weo", "error", error_message="boom")
        assert db.exists()
        assert len(_rows(db, "fetch_log")) == 1

    def test_record_source_version_visible_via_get_source_info(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_source_version(db, "imf", "WEO_Oct2026", checksum="abc", records=10)
        info = get_source_info(db, "imf")
        assert info is not None
        assert info["version"] == "WEO_Oct2026"
        assert info["checksum_sha256"] == "abc"


class TestOtherRecordFunctionsFreshDb:
    def test_record_source_version_on_fresh_db(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_source_version(db, "imf", "WEO_Oct2026", checksum="x", records=1)
        rows = _rows(db, "source_versions")
        assert len(rows) == 1 and rows[0][1] == "WEO_Oct2026"

    def test_record_transform_on_fresh_db(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_transform(db, "imf_weo_parse", "ok", "imf_weo", "entities", records_written=2)
        rows = _rows(db, "transform_log")
        assert len(rows) == 1 and rows[0][1] == "imf_weo_parse" and rows[0][2] == "ok"

    def test_get_source_info_on_fresh_db_returns_none(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        assert get_source_info(db, "missing") is None

    def test_list_all_sources_on_fresh_db_returns_empty(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        assert list_all_sources(db) == []

    def test_corrupt_db_raises_database_error(self, tmp_path: Path) -> None:
        db = tmp_path / "corrupt.db"
        db.write_bytes(b"not a sqlite database")
        with pytest.raises(sqlite3.DatabaseError):
            record_fetch(db, "imf_weo", "error", error_message="x")
        with pytest.raises(sqlite3.DatabaseError):
            get_source_info(db, "imf")
        with pytest.raises(sqlite3.DatabaseError):
            list_all_sources(db)

    def test_str_path_accepted(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_fetch(str(db), "imf_weo", "error", error_message="x")
        assert get_source_info(str(db), "imf") is None
        assert len(_rows(db, "fetch_log")) == 1

    def test_memory_db_rejected(self) -> None:
        with pytest.raises(ValueError, match=":memory:"):
            record_fetch(Path(":memory:"), "imf_weo", "error", error_message="x")

    def test_delete_source_version(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        record_source_version(db, "imf", "WEO_Oct2026", checksum="x")
        delete_source_version(db, "imf")
        assert get_source_info(db, "imf") is None
        # Deleting from a fresh DB is a no-op (ensure-init), not an error.
        delete_source_version(tmp_path / "fresh.db", "imf")

    def test_bare_relative_path(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        record_fetch(Path("meta.db"), "imf_weo", "success", records=1)
        assert (tmp_path / "meta.db").exists()
        assert len(_rows(tmp_path / "meta.db", "fetch_log")) == 1


class TestInitDbCompatibility:
    def test_init_db_is_idempotent(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        init_db(db)
        init_db(db)
        record_fetch(db, "imf_weo", "success", records=1)
        assert len(_rows(db, "fetch_log")) == 1

    def test_explicit_init_then_record_still_works(self, tmp_path: Path) -> None:
        db = tmp_path / "metadata.db"
        init_db(db)
        record_fetch(db, "imf_weo", "error", error_message="x")
        record_source_version(db, "imf", "WEO_Oct2026", checksum="y")
        info = get_source_info(db, "imf")
        assert info is not None and info["checksum_sha256"] == "y"
        assert len(_rows(db, "fetch_log")) == 1
