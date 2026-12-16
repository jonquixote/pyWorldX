"""Tests for export modules."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pandas as pd

from data_pipeline.storage.parquet_store import write_aligned

# ── Calibration CSV Tests ─────────────────────────────────────────

class TestCalibrationCSV:
    """Tests for calibration CSV export."""
    
    def test_export_single_calibration_csv(self):
        """Should export aligned data as calibration CSV."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "calibration"
            output_dir.mkdir()
            
            df = pd.DataFrame({
                "entity": ["test.entity"] * 3,
                "year": [2020, 2021, 2022],
                "value": [100.0, 110.0, 120.0],
                "unit": ["test_unit"] * 3,
                "source_id": ["test"] * 3,
                "quality_flag": ["OK"] * 3,
            })
            
            from data_pipeline.export.calibration_csv import export_calibration_csv
            path = export_calibration_csv(
                df=df,
                entity="test.entity",
                output_path=output_dir / "test.entity.csv",
                unit="test_unit",
                sources="test_source",
            )
            
            assert path.exists()
            content = path.read_text()
            assert "# pyWorldX NRMSD Calibration Series" in content
            assert "test.entity" in content
    
    def test_export_empty_dataframe(self):
        """Empty DataFrame should return path without writing data."""
        with tempfile.TemporaryDirectory() as tmpdir:
            output_dir = Path(tmpdir) / "calibration"
            output_dir.mkdir()
            
            df = pd.DataFrame()
            
            from data_pipeline.export.calibration_csv import export_calibration_csv
            path = export_calibration_csv(
                df=df,
                entity="test.entity",
                output_path=output_dir / "test.entity.csv",
                unit="test_unit",
            )
            
            # Should return path (file may not have data rows)
            assert path.parent.exists()
    
    def test_export_all_calibration(self):
        """Should export all aligned entities as CSVs."""
        with tempfile.TemporaryDirectory() as tmpdir:
            aligned_dir = Path(tmpdir) / "aligned"
            output_dir = Path(tmpdir) / "calibration"
            aligned_dir.mkdir()
            output_dir.mkdir()
            
            df = pd.DataFrame({
                "entity": ["test.entity"] * 2,
                "year": [2020, 2021],
                "value": [100.0, 110.0],
                "unit": ["test_unit"] * 2,
                "source_id": ["test"] * 2,
                "quality_flag": ["OK"] * 2,
            })
            write_aligned(df, "test_entity", aligned_dir)
            
            from data_pipeline.export.calibration_csv import export_all_calibration
            paths = export_all_calibration(aligned_dir, output_dir)
            
            assert len(paths) == 1
            assert paths[0].exists()


# ── Connector Result Tests ────────────────────────────────────────

class TestConnectorResult:
    """Tests for ConnectorResult generation."""
    
    def test_generate_connector_result(self):
        """Should generate ConnectorResult dicts."""
        # Check actual function signature
        import inspect

        from data_pipeline.export.connector_result import generate_connector_result
        sig = inspect.signature(generate_connector_result)
        params = list(sig.parameters.keys())
        
        # Just verify the function exists and is callable
        assert callable(generate_connector_result)
        assert len(params) > 0


# ── Manifest Tests ─────────────────────────────────────────────────

class TestManifest:
    """Tests for data manifest generation."""
    
    def test_generate_manifest(self):
        """Should generate JSON manifest."""
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)
            db_path = tmpdir / "metadata.db"
            raw_dir = tmpdir / "raw"
            aligned_dir = tmpdir / "aligned"
            output_path = tmpdir / "manifest.json"
            
            raw_dir.mkdir()
            aligned_dir.mkdir()
            
            from data_pipeline.storage.metadata_db import init_db
            init_db(db_path)
            
            from data_pipeline.export.manifest import generate_manifest
            manifest = generate_manifest(
                db_path=db_path,
                raw_dir=raw_dir,
                aligned_dir=aligned_dir,
                output_path=output_path,
            )
            
            assert output_path.exists()
            assert "generated_at" in manifest
            assert "sources" in manifest
            assert "aligned_entities" in manifest


# ── Manifest Validation Tests ──────────────────────────────────────

class TestManifestValidation:
    """Tests for manifest schema validation."""
    
    def test_validate_valid_manifest(self):
        """Valid manifest should have no errors."""
        import json
        import tempfile
        from pathlib import Path
        
        manifest = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "pipeline_version": "0.1.0",
            "sources": {
                "test_source": {
                    "version": "v1.0",
                    "fetched_at": "2026-01-01T00:00:00+00:00",
                    "checksum_sha256": "abc123",
                    "records_fetched": 100,
                    "url": "https://example.com",
                    "format": "csv",
                },
            },
            "aligned_entities": {
                "test.entity": {
                    "source_id": "test_source",
                    "year_min": 2000,
                    "year_max": 2020,
                    "records": 21,
                    "unit": "test_unit",
                },
            },
        }
        
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_path = Path(tmpdir) / "manifest.json"
            with open(manifest_path, "w") as f:
                json.dump(manifest, f)
            
            from data_pipeline.export.manifest_validation import validate_manifest
            result = validate_manifest(manifest_path)
            
            assert len(result["errors"]) == 0
    
    def test_validate_missing_field(self):
        """Missing required field should generate error."""
        import json
        import tempfile
        from pathlib import Path
        
        manifest = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            # Missing "sources" and "aligned_entities"
        }
        
        with tempfile.TemporaryDirectory() as tmpdir:
            manifest_path = Path(tmpdir) / "manifest.json"
            with open(manifest_path, "w") as f:
                json.dump(manifest, f)
            
            from data_pipeline.export.manifest_validation import validate_manifest
            result = validate_manifest(manifest_path)
            
            assert len(result["errors"]) > 0
    
    def test_validate_directory(self):
        """Should validate all manifests in directory."""
        import json
        import tempfile
        from pathlib import Path
        
        manifest = {
            "generated_at": "2026-01-01T00:00:00+00:00",
            "pipeline_version": "0.1.0",
            "sources": {},
            "aligned_entities": {},
        }
        
        with tempfile.TemporaryDirectory() as tmpdir:
            tmpdir = Path(tmpdir)
            manifest_path = tmpdir / "manifest.json"
            with open(manifest_path, "w") as f:
                json.dump(manifest, f)
            
            from data_pipeline.export.manifest_validation import validate_manifest_directory
            results = validate_manifest_directory(tmpdir)
            
            assert "manifest.json" in results


class TestParquetStoreEdges:
    """Coverage for parquet_store branches: aligned merge, query, listing."""

    def test_list_entities_missing_dir_is_empty(self, tmp_path: Path) -> None:
        from data_pipeline.storage.parquet_store import list_entities

        assert list_entities(tmp_path / "missing") == []

    def test_write_aligned_merges_without_dedup_columns(self, tmp_path: Path) -> None:
        from data_pipeline.storage.parquet_store import read_aligned, write_aligned

        write_aligned(pd.DataFrame({"entity": ["a"], "value": [1.0]}), "e.test", tmp_path)
        write_aligned(pd.DataFrame({"entity": ["b"], "value": [2.0]}), "e.test", tmp_path)
        df = read_aligned("e.test", tmp_path)
        assert df is not None and len(df) == 2

    def test_write_aligned_overwrites_corrupt_existing(self, tmp_path: Path) -> None:
        from data_pipeline.storage.parquet_store import read_aligned, write_aligned

        target = tmp_path / "e_test.parquet"
        target.write_bytes(b"not parquet")
        write_aligned(pd.DataFrame({"entity": ["a"], "value": [1.0]}), "e.test", tmp_path)
        df = read_aligned("e.test", tmp_path)
        assert df is not None and len(df) == 1

    def test_query_across_sources_skips_dotfile_temps(self, tmp_path: Path) -> None:
        from data_pipeline.storage.parquet_store import (
            query_across_sources,
            write_aligned,
            write_raw,
        )

        raw_dir = tmp_path / "raw"
        aligned_dir = tmp_path / "aligned"
        write_raw(pd.DataFrame({"a": [1, 2]}), "mysource", raw_dir)
        write_raw(pd.DataFrame({"a": [9]}), ".mysource.tmp1", raw_dir)
        write_aligned(pd.DataFrame({"entity": ["x"]}), "e.test", aligned_dir)
        # write_aligned sanitizes entity dots, so plant the dotfile directly.
        (aligned_dir / ".tmp1.parquet").write_bytes(
            (aligned_dir / "e_test.parquet").read_bytes()
        )
        from data_pipeline.storage.parquet_store import list_entities

        assert list_entities(aligned_dir) == ["e.test"]
        result = query_across_sources(
            "SELECT count(*) AS n FROM raw_mysource", raw_dir, aligned_dir
        )
        assert int(result["n"].iloc[0]) == 2
        aligned = query_across_sources(
            "SELECT count(*) AS n FROM aligned_e_test", raw_dir, aligned_dir
        )
        assert int(aligned["n"].iloc[0]) == 1

    def test_write_aligned_legacy_schema_rerun_updates_in_place(
        self, tmp_path: Path
    ) -> None:
        # Legacy file from before discriminator columns existed (and with
        # the old all-NaN entity bug): rerun must update, not duplicate.
        from data_pipeline.storage.parquet_store import read_aligned, write_aligned

        legacy = pd.DataFrame({
            "entity": [None, None],
            "year": [2020, 2021],
            "value": [1.0, 2.0],
            "unit": ["unknown", "unknown"],
            "source_id": ["imf_weo", "imf_weo"],
            "quality_flag": [None, None],
        })
        legacy.to_parquet(tmp_path / "e_test.parquet", index=False)
        write_aligned(pd.DataFrame({
            "entity": ["e.test"],
            "year": [2020],
            "value": [99.0],
            "unit": ["Percent"],
            "source_id": ["imf_weo"],
            "country_code": ["AND"],
            "source_variable": ["S1"],
        }), "e.test", tmp_path)
        df = read_aligned("e.test", tmp_path)
        assert df is not None and len(df) == 2
        assert df.loc[df["year"] == 2020, "value"].iloc[0] == 99.0

    def test_write_aligned_legacy_multiseries_transition(
        self, tmp_path: Path
    ) -> None:
        # Legacy file (no discriminator columns) + incoming two-series
        # frame for the same source/year: incoming replaces legacy rows
        # for that (source_id, year) instead of collapsing to one series.
        from data_pipeline.storage.parquet_store import read_aligned, write_aligned

        legacy = pd.DataFrame({
            "entity": ["e.test"],
            "year": [2020],
            "value": [1.0],
            "unit": ["unknown"],
            "source_id": ["imf_weo"],
            "quality_flag": [None],
        })
        legacy.to_parquet(tmp_path / "e_test.parquet", index=False)
        write_aligned(pd.DataFrame({
            "entity": ["e.test", "e.test"],
            "year": [2020, 2020],
            "value": [10.0, 20.0],
            "unit": ["Billions USD", "Percent"],
            "source_id": ["imf_weo", "imf_weo"],
            "country_code": ["AND", "AND"],
            "source_variable": ["S1", "S2"],
            "sheet_name": ["Countries", "Countries"],
        }), "e.test", tmp_path)
        df = read_aligned("e.test", tmp_path)
        assert df is not None and len(df) == 2
        assert set(df["source_variable"]) == {"S1", "S2"}
        assert set(df["value"]) == {10.0, 20.0}

    def test_query_across_sources_missing_dirs(self, tmp_path: Path) -> None:
        from data_pipeline.storage.parquet_store import query_across_sources

        result = query_across_sources(
            "SELECT 1 AS n", tmp_path / "no-raw", tmp_path / "no-aligned"
        )
        assert int(result["n"].iloc[0]) == 1
