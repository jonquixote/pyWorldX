"""Mapping and transform-chain tests for GCB, EIA international, and SSURGO."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pytest

from data_pipeline.alignment.map import get_mappings
from data_pipeline.storage.metadata_db import init_db
from data_pipeline.storage.parquet_store import write_raw
from data_pipeline.transforms.chain import run_transform_chain
from data_pipeline.transforms.normalize import normalize_source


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


def _eia_international_frame() -> pd.DataFrame:
    """Real-shaped EIA v2 international rows spanning multiple series."""
    base = {
        "productId": "44",
        "productName": "Primary energy",
        "activityId": "2",
        "activityName": "Consumption",
        "countryRegionName": "World",
        "countryRegionTypeId": "r",
        "countryRegionTypeName": "Region",
        "unitName": "quadrillion Btu",
        "unit": "QBTU",
        "source_id": "eia_international",
        "source_variable": "international",
    }
    rows = [
        {**base, "period": "2020", "countryRegionId": "WORL", "value": "100.0"},
        {**base, "period": "2021", "countryRegionId": "WORL", "value": "110.0"},
        {
            **base, "period": "2020", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "value": "20.0",
        },
        {
            **base, "period": "2021", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "value": "21.0",
        },
        {
            **base, "period": "2020", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "productId": "5",
            "productName": "Petroleum", "value": "30.0",
        },
        {
            **base, "period": "2020", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "activityId": "1",
            "activityName": "Production", "value": "25.0",
        },
        {
            **base, "period": "2020", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "unitName": "million tonnes of oil equivalent",
            "unit": "MTOE", "value": "5.0",
        },
        {
            **base, "period": "2020", "countryRegionId": "OECD",
            "countryRegionName": "OECD", "value": "50.0",
        },
        {
            **base, "period": "2020", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "value": None,
        },
        {
            **base, "period": "not-a-year", "countryRegionId": "USA",
            "countryRegionName": "United States", "countryRegionTypeId": "c",
            "countryRegionTypeName": "Country", "value": "10.0",
        },
    ]
    return pd.DataFrame(rows)


class TestEiaInternationalMapping:
    """EIA international mapping and chain output."""

    def test_mapping_entry(self) -> None:
        mappings = get_mappings("eia_international")
        assert len(mappings) == 1
        mapping = mappings[0]
        assert mapping.entity == "energy.primary_consumption"
        assert mapping.year_col == "year"
        assert mapping.value_col == "value"
        assert mapping.country_col == "country_code"
        assert mapping.unit == "TWh"
        assert mapping.country_filter == "world"
        assert mapping.world_country_code == "World"
        assert [t.name for t in mapping.transforms] == [
            "filter_rows",
            "filter_rows",
            "filter_rows",
            "unit_conversion",
            "aggregate_world",
        ]

    def test_normalizer_preserves_series_and_drops_region_aggregates(
        self,
    ) -> None:
        result = normalize_source(
            _eia_international_frame(), "eia_international"
        )
        assert len(result) == 7
        assert set(result["country_code"]) == {"World", "USA"}
        assert "OECD" not in set(result["country_code"])
        assert set(result["productName"]) == {"Primary energy", "Petroleum"}
        assert set(result["activityName"]) == {"Consumption", "Production"}
        assert set(result["unit"]) == {"QBTU", "MTOE"}
        world = result[result["country_code"] == "World"].sort_values("year")
        assert world["year"].tolist() == [2020, 2021]
        assert world["value"].tolist() == pytest.approx([100.0, 110.0])

    def test_normalizer_without_region_type_keeps_rows(self) -> None:
        raw = pd.DataFrame({
            "period": ["2020", "2021"],
            "countryRegionId": ["WORL", "USA"],
            "productName": ["Primary energy", "Primary energy"],
            "activityName": ["Consumption", "Consumption"],
            "value": ["1.0", "2.0"],
            "unit": ["QBTU", "QBTU"],
            "source_id": ["eia_international", "eia_international"],
        })
        result = normalize_source(raw, "eia_international")
        assert result["country_code"].tolist() == ["World", "USA"]
        assert result["value"].tolist() == pytest.approx([1.0, 2.0])

    def test_chain_outputs_primary_energy_consumption_twh(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        write_raw(
            _eia_international_frame(), "eia_international", raw_dir
        )

        paths = run_transform_chain(
            "eia_international", raw_dir, aligned_dir, db_path
        )

        assert len(paths) == 1
        result = pd.read_parquet(paths[0]).sort_values("year")
        assert set(result["entity"]) == {"energy.primary_consumption"}
        assert result["country_code"].tolist() == ["World", "World"]
        assert result["year"].tolist() == [2020, 2021]
        assert result["value"].tolist() == pytest.approx([
            100.0 * 293.0710701722222,
            110.0 * 293.0710701722222,
        ])
        assert set(result["unit"]) == {"TWh"}
        assert set(result["source_id"]) == {"eia_international"}
        assert set(result["source_variable"]) == {"international"}
