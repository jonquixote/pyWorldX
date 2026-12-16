"""Tests for the transform chain end-to-end integration."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

import pandas as pd
import pytest

from data_pipeline.alignment.map import get_mappings
from data_pipeline.storage.metadata_db import init_db
from data_pipeline.transforms.chain import run_all_transforms, run_transform_chain


@pytest.fixture
def temp_pipeline():
    """Create a temporary pipeline workspace."""
    with tempfile.TemporaryDirectory() as tmpdir:
        tmpdir = Path(tmpdir)
        raw_dir = tmpdir / "raw"
        aligned_dir = tmpdir / "aligned"
        db_path = tmpdir / "metadata.db"
        raw_dir.mkdir()
        aligned_dir.mkdir()
        init_db(db_path)
        yield raw_dir, aligned_dir, db_path


class TestTransformChainIntegration:
    """Integration tests for the full transform chain."""
    
    def test_gcp_through_chain(self, temp_pipeline):
        """GCP data should flow through normalization → transform → aligned."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        # Create GCP-style raw data
        df = pd.DataFrame({
            "country": ["World", "World", "World"],
            "country_code": ["World", "World", "World"],
            "year": [2020, 2021, 2022],
            "co2_mt": [34000.0, 35000.0, 36000.0],
            "source_id": ["gcp_fossil_co2"] * 3,
            "source_variable": ["fossil_co2_emissions"] * 3,
            "unit": ["Mt_CO2"] * 3,
        })
        df.to_parquet(raw_dir / "gcp_fossil_co2.parquet", index=False)
        
        # Run transform chain
        paths = run_transform_chain("gcp_fossil_co2", raw_dir, aligned_dir, db_path)
        
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        assert len(result) == 3
        assert "year" in result.columns
        assert "value" in result.columns
        assert result["year"].tolist() == [2020, 2021, 2022]
    
    def test_fred_through_chain(self, temp_pipeline):
        """FRED quarterly data should be aggregated to annual."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        # Create FRED-style quarterly data
        dates = pd.date_range("2020-01-01", periods=8, freq="QE")
        df = pd.DataFrame({
            "date": dates,
            "value": [100.0, 102.0, 104.0, 106.0, 108.0, 110.0, 112.0, 114.0],
            "source_id": ["fred_GDPDEF"] * 8,
            "source_variable": ["GDPDEF"] * 8,
        })
        df.to_parquet(raw_dir / "fred_GDPDEF.parquet", index=False)
        
        # Run transform chain
        paths = run_transform_chain("fred_GDPDEF", raw_dir, aligned_dir, db_path)
        
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        # Should have 2 years (2020, 2021) with quarterly means
        assert len(result) == 2
        assert result[result["year"] == 2020]["value"].iloc[0] == pytest.approx(103.0)
        assert result[result["year"] == 2021]["value"].iloc[0] == pytest.approx(111.0)
    
    def test_primap_through_chain(self, temp_pipeline):
        """PRIMAP wide format should be melted and aggregated."""
        raw_dir, aligned_dir, db_path = temp_pipeline

        # Create PRIMAP-style wide data
        df = pd.DataFrame({
            "area_(iso3)": ["EARTH", "EARTH"],
            "unit": ["CO2 * gigagram / a"] * 2,
            "1990": [1000.0, 500.0],
            "1991": [1100.0, 550.0],
            "source_id": ["primap_hist"] * 2,
            "source_variable": ["ghg_emissions_multi_gas"] * 2,
        })
        df.to_parquet(raw_dir / "primap_hist.parquet", index=False)

        # Run transform chain — PRIMAP now produces 2 entities (CO2 and CH4)
        # since duplicate key fix in ONTOLOGY_MAP
        paths = run_transform_chain("primap_hist", raw_dir, aligned_dir, db_path)

        assert len(paths) == 2  # emissions_co2_fossil + emissions_ch4
        # Find the CO2 file
        co2_paths = [p for p in paths if "co2_fossil" in p.name]
        assert len(co2_paths) == 1
        result = pd.read_parquet(co2_paths[0])
        assert len(result) == 2  # 2 years
        assert result[result["year"] == 1990]["value"].iloc[0] == pytest.approx(1.5)  # kt → Mt
    
    def test_ceds_through_chain(self, temp_pipeline):
        """CEDS wide format should be melted and aggregated."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        # Create CEDS-style wide data
        df = pd.DataFrame({
            "em": ["SO2"] * 3,
            "sector": ["1A1a", "1A1a", "1A1a"],
            "fuel": ["biomass", "coal", "oil"],
            "units": ["ktSO2"] * 3,
            "x2020": [10.0, 100.0, 200.0],
            "x2021": [12.0, 110.0, 210.0],
            "source_id": ["ceds_so2"] * 3,
            "source_variable": ["so2_emissions"] * 3,
        })
        df.to_parquet(raw_dir / "ceds_so2.parquet", index=False)
        
        # Run transform chain
        paths = run_transform_chain("ceds_so2", raw_dir, aligned_dir, db_path)
        
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        assert len(result) == 2  # 2 years
        assert result[result["year"] == 2020]["value"].iloc[0] == pytest.approx(310.0)

    def test_imf_weo_wide_raw_through_chain(self, temp_pipeline):
        """WEO raw metadata melts into aligned values without changing raw parquet."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        raw = pd.DataFrame({
            "DATASET": ["IMF.RES:WEO(9.0.0)"] * 3,
            "SERIES_CODE": [
                "AND.NGDP_RPCH.A",
                "USA.NGDPD.A",
                "G001.PALLFNFW.A",
            ],
            "COUNTRY.ID": ["AND", "USA", "G001"],
            "COUNTRY": ["Andorra", "United States", "World"],
            "UNIT": ["Percent", "Billions USD", "Index"],
            "2024": [1.5, 100.0, 100.0],
            "2025": [2.5, None, 110.0],
            "sheet_name": ["Countries", "Countries", "Commodity Prices"],
            "source_id": ["imf_weo"] * 3,
            "source_variable": ["imf_weo"] * 3,
        })
        raw_path = raw_dir / "imf_weo.parquet"
        raw.to_parquet(raw_path, index=False)
        raw_checksum = hashlib.sha256(raw_path.read_bytes()).hexdigest()

        paths = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)

        mapping = get_mappings("imf_weo")[0]
        assert mapping.year_col == "year"
        assert mapping.value_col == "value"
        assert mapping.country_col == "country_code"
        assert mapping.unit is None
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        observations = result.sort_values(["country_code", "year"])[
            ["country_code", "year", "value", "unit"]
        ].to_dict("records")
        assert observations == [
            {"country_code": "AND", "year": 2024, "value": 1.5, "unit": "Percent"},
            {"country_code": "AND", "year": 2025, "value": 2.5, "unit": "Percent"},
            {"country_code": "G001", "year": 2024, "value": 100.0, "unit": "Index"},
            {"country_code": "G001", "year": 2025, "value": 110.0, "unit": "Index"},
            {
                "country_code": "USA",
                "year": 2024,
                "value": 100.0,
                "unit": "Billions USD",
            },
        ]
        assert paths[0].name == "imf_weo_raw.parquet"
        assert set(result["entity"]) == {"imf.weo_raw"}
        assert set(result["source_variable"]) == {
            "AND.NGDP_RPCH.A", "USA.NGDPD.A", "G001.PALLFNFW.A",
        }
        assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == raw_checksum
        pd.testing.assert_frame_equal(pd.read_parquet(raw_path), raw)

    def test_imf_weo_two_series_same_country_year_stay_distinguishable(
        self, temp_pipeline
    ):
        """Multi-series aligned rows keep their series discriminator."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        raw = pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A", "AND.NGDP_RPCH.A"],
            "COUNTRY.ID": ["AND", "AND"],
            "COUNTRY": ["Andorra", "Andorra"],
            "UNIT": ["Billions USD", "Percent"],
            "2024": [10.0, 2.0],
            "sheet_name": ["Countries", "Countries"],
            "source_id": ["imf_weo"] * 2,
        })
        raw.to_parquet(raw_dir / "imf_weo.parquet", index=False)

        paths = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        assert set(result["entity"]) == {"imf.weo_raw"}
        rows = result.sort_values("source_variable")[
            ["source_variable", "value", "unit", "sheet_name"]
        ].to_dict("records")
        assert rows == [
            {"source_variable": "AND.NGDPD.A", "value": 10.0,
             "unit": "Billions USD", "sheet_name": "Countries"},
            {"source_variable": "AND.NGDP_RPCH.A", "value": 2.0,
             "unit": "Percent", "sheet_name": "Countries"},
        ]

        # Re-running into the same aligned dir must not collapse series
        # on the write_aligned merge dedup.
        paths2 = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert len(paths2) == 1
        rerun = pd.read_parquet(paths2[0])
        assert len(rerun) == 2
        assert set(rerun["source_variable"]) == {"AND.NGDPD.A", "AND.NGDP_RPCH.A"}

    def test_imf_weo_fetch_normalize_chain_divergent_workbook(
        self, temp_pipeline, tmp_path
    ):
        """Fetch divergent real-shaped workbook -> normalize -> chain."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        local = tmp_path / "WEOOct2026all.xlsx"
        with pd.ExcelWriter(local, engine="openpyxl") as writer:
            pd.DataFrame({
                "DATASET": ["IMF.RES:WEO(9.0.0)"],
                "SERIES_CODE": ["AND.NGDPD.A"],
                "COUNTRY.ID": ["AND"],
                "COUNTRY": ["Andorra"],
                "METHODOLOGY.ID": ["WEO"],
                "UNIT": ["Billions USD"],
                2024: [10.0],
                "2025": [11.0],
            }).to_excel(writer, sheet_name="Countries", index=False)
            pd.DataFrame({
                "DATASET": ["IMF.RES:WEO(9.0.0)"],
                "SERIES_CODE": ["G001.NGDP_RPCH.A"],
                "COUNTRY.ID": ["G001"],
                "COUNTRY": ["World"],
                "METHODOLOGY": ["WEO"],
                "2025": [3.3],
            }).to_excel(writer, sheet_name="Country Groups", index=False)
            pd.DataFrame({
                "DATASET": ["IMF.RES:WEO(9.0.0)"],
                "SERIES_CODE": ["G001.PALLFNFW.A"],
                "COUNTRY.ID": ["G001"],
                "COUNTRY": ["World"],
                "METHODOLOGY": ["WEO"],
                "UNIT": ["Index"],
                "2025": [105.0],
            }).to_excel(writer, sheet_name="Commodity Prices", index=False)

        from data_pipeline.config import PipelineConfig
        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw
        from data_pipeline.transforms.normalize import normalize_source

        config = PipelineConfig(
            raw_dir=raw_dir, aligned_dir=aligned_dir,
            cache_dir=tmp_path / "cache", metadata_db=db_path,
            imf_weo_url="https://example.test/WEOOct2026all.xlsx",
        )
        fetched = fetch_imf_weo(config, local_file=local)
        assert fetched.status == "success"
        raw_path = raw_dir / "imf_weo.parquet"
        raw_checksum = hashlib.sha256(raw_path.read_bytes()).hexdigest()

        normalized = normalize_source(read_raw("imf_weo", raw_dir), "imf_weo")
        assert not any(c.startswith("METHODOLOGY") for c in normalized.columns)
        assert set(normalized["year"]) == {2024, 2025}
        groups = normalized[normalized["sheet_name"] == "Country Groups"]
        assert set(groups["unit"]) == {"unknown"}  # UNIT absent on that sheet

        paths = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert len(paths) == 1
        result = pd.read_parquet(paths[0])
        assert set(result["entity"]) == {"imf.weo_raw"}
        assert {(r.country_code, r.year) for r in result.itertuples()} == {
            ("AND", 2024), ("AND", 2025), ("G001", 2025),
        }
        assert len(result) == 4  # both distinct G001/2025 series retained
        exact = result.sort_values(["country_code", "source_variable", "year"])[
            ["country_code", "year", "value", "unit", "source_variable", "sheet_name"]
        ].to_dict("records")
        assert exact == [
            {"country_code": "AND", "year": 2024, "value": 10.0,
             "unit": "Billions USD", "source_variable": "AND.NGDPD.A",
             "sheet_name": "Countries"},
            {"country_code": "AND", "year": 2025, "value": 11.0,
             "unit": "Billions USD", "source_variable": "AND.NGDPD.A",
             "sheet_name": "Countries"},
            {"country_code": "G001", "year": 2025, "value": 3.3,
             "unit": "unknown", "source_variable": "G001.NGDP_RPCH.A",
             "sheet_name": "Country Groups"},
            {"country_code": "G001", "year": 2025, "value": 105.0,
             "unit": "Index", "source_variable": "G001.PALLFNFW.A",
             "sheet_name": "Commodity Prices"},
        ]
        assert hashlib.sha256(raw_path.read_bytes()).hexdigest() == raw_checksum

        # Rerun into the same aligned dir: rows must not collapse/duplicate.
        paths2 = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert len(paths2) == 1
        rerun = pd.read_parquet(paths2[0])
        assert len(rerun) == 4
        assert set(rerun["source_variable"]) == {
            "AND.NGDPD.A", "G001.NGDP_RPCH.A", "G001.PALLFNFW.A",
        }

    def test_normalize_failure_in_chain_returns_empty_and_logs(
        self, temp_pipeline, monkeypatch
    ):
        """A normalizer crash is contained per-source, not propagated."""
        import sqlite3

        raw_dir, aligned_dir, db_path = temp_pipeline
        pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        }).to_parquet(raw_dir / "imf_weo.parquet", index=False)

        def boom(df, source_id):  # noqa: ANN001 - fake signature
            raise RuntimeError("normalize exploded")

        monkeypatch.setattr(
            "data_pipeline.transforms.normalize.normalize_source", boom
        )
        paths = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert paths == []
        conn = sqlite3.connect(str(db_path))
        try:
            rows = conn.execute(
                "SELECT transform_name, status FROM transform_log"
            ).fetchall()
        finally:
            conn.close()
        assert ("normalize:imf_weo", "error") in rows

    def test_standardize_failure_is_contained_per_entity(
        self, temp_pipeline, monkeypatch
    ):
        """A _standardize_aligned crash skips the entity, not the run."""
        import sqlite3

        raw_dir, aligned_dir, db_path = temp_pipeline
        pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        }).to_parquet(raw_dir / "imf_weo.parquet", index=False)

        def boom(df, mapping, source_id):  # noqa: ANN001 - fake signature
            raise RuntimeError("standardize exploded")

        monkeypatch.setattr(
            "data_pipeline.transforms.chain._standardize_aligned", boom
        )
        paths = run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path)
        assert paths == []
        conn = sqlite3.connect(str(db_path))
        try:
            rows = conn.execute(
                "SELECT transform_name, status FROM transform_log"
            ).fetchall()
        finally:
            conn.close()
        assert ("chain:imf_weo", "error") in rows

    def test_run_all_continues_after_source_failure(
        self, temp_pipeline, monkeypatch
    ):
        """run_all_transforms isolates per-source failures."""
        raw_dir, aligned_dir, db_path = temp_pipeline

        import data_pipeline.transforms.chain as chain_module

        real_run = chain_module.run_transform_chain
        calls: list[str] = []

        def flaky(source_id, *args, **kwargs):
            calls.append(source_id)
            if source_id == "bad_source":
                raise RuntimeError("boom")
            return real_run(source_id, *args, **kwargs)

        pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        }).to_parquet(raw_dir / "imf_weo.parquet", index=False)
        monkeypatch.setattr(chain_module, "run_transform_chain", flaky)
        results = chain_module.run_all_transforms(
            raw_dir, aligned_dir, db_path,
            source_ids=["bad_source", "imf_weo"],
        )
        assert calls == ["bad_source", "imf_weo"]
        assert "bad_source" not in results
        assert "imf_weo" in results
        import sqlite3

        conn = sqlite3.connect(str(db_path))
        try:
            rows = conn.execute(
                "SELECT transform_name, status, input_sources FROM transform_log"
            ).fetchall()
        finally:
            conn.close()
        assert ("chain:bad_source", "error", "bad_source") in rows

    def test_corrupt_raw_and_db_are_contained_for_direct_callers(
        self, temp_pipeline
    ):
        """read_raw/init_db failures return [] for direct callers too."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        (raw_dir / "imf_weo.parquet").parent.mkdir(parents=True, exist_ok=True)
        (raw_dir / "imf_weo.parquet").write_bytes(b"not parquet")
        assert run_transform_chain("imf_weo", raw_dir, aligned_dir, db_path) == []

        pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        }).to_parquet(raw_dir / "imf_weo.parquet", index=False)
        db_as_dir = aligned_dir / "db-is-a-dir"
        db_as_dir.mkdir(parents=True, exist_ok=True)
        assert (
            run_transform_chain("imf_weo", raw_dir, aligned_dir, db_as_dir) == []
        )

    def test_best_effort_record_warns_cleanly(self, temp_pipeline, monkeypatch, caplog):
        """A failing record_transform warns (no logging-formatter error)."""
        import logging

        import data_pipeline.transforms.chain as chain_module

        _raw_dir, _aligned_dir, db_path = temp_pipeline

        def boom(*args: object, **kwargs: object) -> None:
            raise RuntimeError("db exploded")

        monkeypatch.setattr(chain_module, "record_transform", boom)
        with caplog.at_level(logging.WARNING, logger=chain_module.__name__):
            chain_module._record_transform_best_effort(  # noqa: SLF001 - private helper under test
                db_path,
                transform_name="chain:imf_weo",
                status="error",
                input_sources="imf_weo",
                output_entities="imf.weo_raw",
                error_message="x",
            )
        assert "record_transform failed" in caplog.text
        assert "chain:imf_weo" in caplog.text
        assert "Logging error" not in caplog.text

    def test_empty_raw_returns_empty(self, temp_pipeline):
        """Empty raw file should return no aligned output."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        # Create empty DataFrame
        df = pd.DataFrame()
        df.to_parquet(raw_dir / "test_empty.parquet", index=False)
        
        paths = run_transform_chain("test_empty", raw_dir, aligned_dir, db_path)
        assert len(paths) == 0
    
    def test_no_mapping_returns_empty(self, temp_pipeline):
        """Source without ontology mapping should return no aligned output."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        df = pd.DataFrame({
            "year": [2020, 2021],
            "value": [100.0, 200.0],
            "source_id": ["unknown_source"] * 2,
        })
        df.to_parquet(raw_dir / "unknown_source.parquet", index=False)
        
        paths = run_transform_chain("unknown_source", raw_dir, aligned_dir, db_path)
        assert len(paths) == 0


class TestRunAllTransforms:
    """Test the run_all_transforms function."""
    
    def test_processes_multiple_sources(self, temp_pipeline):
        """Should process all sources in raw store."""
        raw_dir, aligned_dir, db_path = temp_pipeline
        
        # Create multiple raw sources
        gcp = pd.DataFrame({
            "country": ["World"],
            "country_code": ["World"],
            "year": [2020],
            "co2_mt": [34000.0],
            "source_id": ["gcp_fossil_co2"],
            "source_variable": ["fossil_co2_emissions"],
            "unit": ["Mt_CO2"],
        })
        gcp.to_parquet(raw_dir / "gcp_fossil_co2.parquet", index=False)
        
        noaa = pd.DataFrame({
            "year": [2020],
            "co2_ppm": [414.0],
            "source_id": ["noaa_co2_annual"],
            "source_variable": ["co2_annual"],
        })
        noaa.to_parquet(raw_dir / "noaa_co2_annual.parquet", index=False)
        
        # Run all transforms
        results = run_all_transforms(raw_dir, aligned_dir, db_path)
        
        assert "gcp_fossil_co2" in results
        assert "noaa_co2_annual" in results
        assert len(results["gcp_fossil_co2"]) == 1
        assert len(results["noaa_co2_annual"]) == 1
