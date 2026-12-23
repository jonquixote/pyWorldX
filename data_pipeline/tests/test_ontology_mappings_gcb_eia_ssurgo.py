"""Mapping and transform-chain tests for GCB, EIA international, and SSURGO."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from data_pipeline.alignment.map import get_mappings
from data_pipeline.storage.metadata_db import init_db
from data_pipeline.storage.parquet_store import write_raw
from data_pipeline.transforms.chain import run_transform_chain


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[Path, Path, Path]:
    """Create isolated raw/aligned/db paths for transform-chain tests."""
    raw_dir = tmp_path / "raw"
    aligned_dir = tmp_path / "aligned"
    db_path = tmp_path / "metadata.db"
    raw_dir.mkdir()
    aligned_dir.mkdir()
    init_db(db_path)
    return raw_dir, aligned_dir, db_path


class TestGcbMapping:
    """GCB carbon-budget mapping and chain output."""

    def test_mapping_entries(self) -> None:
        mappings = {m.entity: m for m in get_mappings("gcb_carbon_budget")}
        assert set(mappings) == {
            "emissions.co2_fossil",
            "emissions.land_use_co2",
        }
        assert mappings["emissions.co2_fossil"].value_col == "fossil_emissions"
        assert (
            mappings["emissions.land_use_co2"].value_col
            == "land_use_change_emissions"
        )
        for mapping in mappings.values():
            assert mapping.unit == "Mt_CO2"
            assert mapping.country_filter is None
            assert len(mapping.transforms) == 1
            assert mapping.transforms[0].name == "unit_conversion"
            assert mapping.transforms[0].kwargs["factor"] == pytest.approx(1000.0)

    def test_chain_converts_gtco2_to_mtco2(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        raw = pd.DataFrame({
            "year": [2020, 2021],
            "fossil_emissions": [10.0, 11.0],
            "land_use_change_emissions": [2.0, 2.5],
            "atmospheric_growth": [5.0, 5.2],
            "ocean_sink": [2.5, 2.6],
            "land_sink": [3.0, 3.1],
            "fossil_including_carbonation": [10.0, 11.0],
            "source_id": ["gcb_carbon_budget", "gcb_carbon_budget"],
            "source_variable": [
                "carbon_flux_partitioning_gtco2",
                "carbon_flux_partitioning_gtco2",
            ],
        })
        write_raw(raw, "gcb_carbon_budget", raw_dir)

        paths = run_transform_chain(
            "gcb_carbon_budget", raw_dir, aligned_dir, db_path
        )

        assert len(paths) == 2
        by_entity = {
            str(pd.read_parquet(path)["entity"].iloc[0]): pd.read_parquet(path)
            for path in paths
        }
        fossil = by_entity["emissions.co2_fossil"]
        assert fossil["year"].tolist() == [2020, 2021]
        assert fossil["value"].tolist() == pytest.approx([10000.0, 11000.0])
        assert set(fossil["unit"]) == {"Mt_CO2"}
        assert set(fossil["source_id"]) == {"gcb_carbon_budget"}

        land_use = by_entity["emissions.land_use_co2"]
        assert land_use["year"].tolist() == [2020, 2021]
        assert land_use["value"].tolist() == pytest.approx([2000.0, 2500.0])
        assert set(land_use["unit"]) == {"Mt_CO2"}
