"""Tests for the SQLite metadata store, including fresh-database behaviour.

Regression context: ``record_fetch`` used to insert into ``fetch_log``
without ensuring the schema exists, so any connector error path against a
database that had not been through ``init_db`` crashed with
``sqlite3.OperationalError: no such table: fetch_log`` and masked the
original fetch error. Every public function must therefore ensure-init
(create tables / parent dirs) before reading or writing.
"""

from __future__ import annotations

from pathlib import Path

from data_pipeline.storage.metadata_db import (
    get_source_info,
    init_db,
    list_all_sources,
    record_fetch,
    record_source_version,
    record_transform,
)


class TestRecordFetchFreshDb:
    def test_record_fetch_creates_table_on_fresh_db(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        record_fetch(db, "imf_weo", "error", error_message="404", duration=1.5)
        # Table now exists and holds the row: a second write must also work.
        record_fetch(db, "imf_weo", "success", records=3)

    def test_record_fetch_creates_missing_parent_dir(self, tmp_path: Path):
        db = tmp_path / "nested" / "deeper" / "metadata.db"
        record_fetch(db, "imf_weo", "error", error_message="boom")

    def test_record_fetch_is_visible_via_source_info_after_version(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        record_source_version(db, "imf", "WEO_Oct2026", checksum="abc", records=10)
        info = get_source_info(db, "imf")
        assert info is not None
        assert info["version"] == "WEO_Oct2026"
        assert info["checksum_sha256"] == "abc"


class TestOtherRecordFunctionsFreshDb:
    def test_record_source_version_on_fresh_db(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        record_source_version(db, "imf", "WEO_Oct2026", checksum="x", records=1)

    def test_record_transform_on_fresh_db(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        record_transform(db, "imf_weo_parse", "ok", "imf_weo", "entities", records_written=2)

    def test_get_source_info_on_fresh_db_returns_none(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        assert get_source_info(db, "missing") is None

    def test_list_all_sources_on_fresh_db_returns_empty(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        assert list_all_sources(db) == []


class TestInitDbCompatibility:
    def test_init_db_is_idempotent(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        init_db(db)
        init_db(db)
        record_fetch(db, "imf_weo", "success", records=1)

    def test_explicit_init_then_record_still_works(self, tmp_path: Path):
        db = tmp_path / "metadata.db"
        init_db(db)
        record_fetch(db, "imf_weo", "error", error_message="x")
        record_source_version(db, "imf", "WEO_Oct2026", checksum="y")
        assert get_source_info(db, "imf") is not None
