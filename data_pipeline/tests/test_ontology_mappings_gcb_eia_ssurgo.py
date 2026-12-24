"""Mapping and transform-chain tests for GCB, EIA international, and SSURGO."""

from __future__ import annotations

import urllib.parse
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import pytest
import requests

from data_pipeline.alignment.map import get_mappings
from data_pipeline.config import PipelineConfig
from data_pipeline.connectors.eia import fetch_all, fetch_eia
from data_pipeline.connectors.gcb import fetch_gcb
from data_pipeline.connectors.ssurgo import fetch_ssurgo
from data_pipeline.schema import FetchResult
from data_pipeline.storage.metadata_db import init_db
from data_pipeline.storage.parquet_store import read_raw, write_raw
from data_pipeline.transforms.chain import run_transform_chain
from data_pipeline.transforms.normalize import normalize_source
from pyworldx.data.bridge import DataBridge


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
            assert mapping.country_col == "country_code"
            assert mapping.country_filter is None
            assert len(mapping.transforms) == 1
            assert mapping.transforms[0].name == "unit_conversion"
            assert mapping.transforms[0].kwargs["factor"] == pytest.approx(1000.0)

    def test_normalizer_stamps_world_country_code(self) -> None:
        raw = pd.DataFrame({
            "year": [2020, 2021],
            "fossil_emissions": [10.0, 11.0],
            "source_id": ["gcb_carbon_budget", "gcb_carbon_budget"],
        })
        result = normalize_source(raw, "gcb_carbon_budget")
        assert result["country_code"].tolist() == ["World", "World"]

        existing = raw.assign(country_code=[None, "World"])
        filled = normalize_source(existing, "gcb_carbon_budget")
        assert filled["country_code"].tolist() == ["World", "World"]

    def test_connector_stamps_world_country_code(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        csv_bytes = (
            b"Year,fossil_carbon,land-use_change,atmosphere,ocean,land\n"
            b"2020,10.0,2.0,5.0,2.5,3.0\n"
        )

        def fake_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            return csv_bytes, "sha", False

        monkeypatch.setattr(
            "data_pipeline.connectors.gcb.fetch_with_cache", fake_cache
        )
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        result = fetch_gcb(config)
        assert result.status == "success"
        raw = read_raw("gcb_carbon_budget", config.raw_dir)
        assert raw is not None
        assert raw["country_code"].tolist() == ["World"]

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
        assert fossil["country_code"].tolist() == ["World", "World"]
        assert set(fossil["unit"]) == {"Mt_CO2"}
        assert set(fossil["source_id"]) == {"gcb_carbon_budget"}

        land_use = by_entity["emissions.land_use_co2"]
        assert land_use["year"].tolist() == [2020, 2021]
        assert land_use["value"].tolist() == pytest.approx([2000.0, 2500.0])
        assert land_use["country_code"].tolist() == ["World", "World"]
        assert set(land_use["unit"]) == {"Mt_CO2"}

    def test_gcb_rows_survive_mixed_source_world_filter(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        gcb_raw = pd.DataFrame({
            "year": [2019, 2020, 2021],
            "fossil_emissions": [10.0, 11.0, 12.0],
            "land_use_change_emissions": [2.0, 2.1, 2.2],
            "source_id": ["gcb_carbon_budget"] * 3,
            "source_variable": ["carbon_flux_partitioning_gtco2"] * 3,
        })
        gcp_raw = pd.DataFrame({
            "country": ["World", "World", "World"],
            "country_code": ["World", "World", "World"],
            "year": [2010, 2011, 2012],
            "co2_mt": [30000.0, 31000.0, 32000.0],
            "source_id": ["gcp_fossil_co2"] * 3,
            "source_variable": ["fossil_co2_emissions"] * 3,
        })
        write_raw(gcb_raw, "gcb_carbon_budget", raw_dir)
        write_raw(gcp_raw, "gcp_fossil_co2", raw_dir)

        run_transform_chain("gcb_carbon_budget", raw_dir, aligned_dir, db_path)
        run_transform_chain("gcp_fossil_co2", raw_dir, aligned_dir, db_path)

        aligned = pd.read_parquet(aligned_dir / "emissions_co2_fossil.parquet")
        assert set(aligned["country_code"]) == {"World"}
        targets = DataBridge().load_targets(aligned_dir)
        target = next(
            t for t in targets if t.variable_name == "pollution_generation"
        )
        assert sorted(target.years.tolist()) == [
            2010, 2011, 2012, 2019, 2020, 2021,
        ]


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
        for transform in mapping.transforms[:3]:
            assert transform.kwargs["case_insensitive"] is True
            assert transform.kwargs["required"] is True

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

    def test_normalizer_without_region_type_drops_unclassified_rows(
        self,
    ) -> None:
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
        assert result["country_code"].tolist() == ["World"]
        assert result["value"].tolist() == pytest.approx([1.0])
        assert result["year"].tolist() == [2020]

    def test_normalizer_returns_empty_when_required_columns_missing(
        self,
    ) -> None:
        base = pd.DataFrame({
            "period": ["2020"],
            "countryRegionId": ["WORL"],
            "countryRegionTypeId": ["r"],
            "value": ["1.0"],
        })
        assert normalize_source(
            base.drop(columns=["period"]), "eia_international"
        ).empty
        assert normalize_source(
            base.drop(columns=["value"]), "eia_international"
        ).empty
        assert normalize_source(
            base.drop(columns=["countryRegionId"]), "eia_international"
        ).empty

    def test_normalizer_uses_region_name_when_id_missing(self) -> None:
        raw = pd.DataFrame({
            "period": ["2020", "2021"],
            "countryRegionName": ["World", "United States"],
            "countryRegionTypeId": ["r", "c"],
            "value": ["1.0", "2.0"],
            "source_id": ["eia_international", "eia_international"],
        })
        result = normalize_source(raw, "eia_international")
        assert result["country_code"].tolist() == ["World", "United States"]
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

    def test_chain_does_not_double_count_region_aggregates(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        base = {
            "productId": "44",
            "productName": "primary energy",
            "activityId": "2",
            "activityName": "consumption",
            "unit": "qbtu",
            "source_id": "eia_international",
            "source_variable": "international",
        }
        raw = pd.DataFrame([
            {
                **base, "period": "2020", "countryRegionId": "WORL",
                "countryRegionTypeId": "r", "value": "100.0",
            },
            {
                **base, "period": "2020", "countryRegionId": "USA",
                "countryRegionTypeId": "c", "value": "20.0",
            },
            {
                **base, "period": "2021", "countryRegionId": "USA",
                "countryRegionTypeId": "c", "value": "25.0",
            },
            {
                **base, "period": "2021", "countryRegionId": "FRA",
                "countryRegionTypeId": "c", "value": "10.0",
            },
            {
                **base, "period": "2021", "countryRegionId": "OECD",
                "countryRegionTypeId": "r", "value": "50.0",
            },
        ])
        write_raw(raw, "eia_international", raw_dir)

        paths = run_transform_chain(
            "eia_international", raw_dir, aligned_dir, db_path
        )

        assert len(paths) == 1
        result = pd.read_parquet(paths[0]).sort_values("year")
        assert result["country_code"].tolist() == ["World", "World"]
        assert result["year"].tolist() == [2020, 2021]
        assert result["value"].tolist() == pytest.approx([
            100.0 * 293.0710701722222,
            35.0 * 293.0710701722222,
        ])

    def test_chain_rejects_missing_filter_column(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        raw = pd.DataFrame({
            "period": ["2020"],
            "countryRegionId": ["WORL"],
            "countryRegionTypeId": ["r"],
            "value": ["1.0"],
            "source_id": ["eia_international"],
        })
        write_raw(raw, "eia_international", raw_dir)
        assert run_transform_chain(
            "eia_international", raw_dir, aligned_dir, db_path
        ) == []


class TestEiaConnectorFetches:
    """EIA connector pagination, facets, and truncation handling."""

    def test_fetch_eia_paginates_and_encodes_facets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[dict[str, object]] = []

        class _FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self._payload = payload

            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return self._payload

        def fake_get(
            url: str,
            params: dict[str, object] | None = None,
            timeout: object = None,
        ) -> _FakeResponse:
            call_params = dict(params or {})
            calls.append(call_params)
            offset = int(str(call_params.get("offset", 0)))
            row = {
                "period": str(2020 + offset),
                "value": str(1.0 + offset),
                "countryRegionId": "WORL",
            }
            return _FakeResponse({
                "response": {"total": 2, "data": [row]},
            })

        monkeypatch.setattr(
            "data_pipeline.connectors.eia.requests.get", fake_get
        )
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
            eia_api_key="test-key",
        )
        result = fetch_eia(
            config,
            route="international",
            facets={
                "productId": ["44"],
                "activityId": ["2"],
                "unit": ["QBTU"],
            },
            start_year=2020,
            end_year=2021,
        )

        assert result.status == "success"
        assert result.records_fetched == 2
        assert [call["offset"] for call in calls] == [0, 1]
        assert calls[0]["facets[productId][]"] == ["44"]
        assert calls[0]["facets[activityId][]"] == ["2"]
        assert calls[0]["facets[unit][]"] == ["QBTU"]
        assert calls[0]["sort[0][column]"] == "countryRegionId"
        assert calls[0]["sort[1][column]"] == "period"
        assert calls[0]["sort[0][direction]"] == "asc"
        raw = read_raw("eia_international", config.raw_dir)
        assert raw is not None
        assert raw["period"].tolist() == ["2020", "2021"]

    def test_fetch_eia_truncation_returns_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FakeResponse:
            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return {
                    "response": {
                        "total": 2,
                        "data": [{"period": "2020", "value": "1.0"}],
                    }
                }

        monkeypatch.setattr(
            "data_pipeline.connectors.eia.requests.get",
            lambda *args, **kwargs: _FakeResponse(),
        )
        monkeypatch.setattr("data_pipeline.connectors.eia.MAX_PAGES", 1)
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
            eia_api_key="test-key",
        )
        result = fetch_eia(config, route="international")

        assert result.status == "error"
        assert "truncated" in (result.error_message or "")
        assert read_raw("eia_international", config.raw_dir) is None

    def test_fetch_all_uses_international_mapping_facets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[dict[str, object]] = []

        def fake_fetch(
            config: PipelineConfig,
            route: str = "total_energy",
            facets: dict[str, object] | None = None,
            start_year: int = 1900,
            end_year: int = 2024,
        ) -> FetchResult:
            calls.append({
                "route": route,
                "facets": facets,
                "start_year": start_year,
                "end_year": end_year,
            })
            return FetchResult(source_id=f"eia_{route}", status="success")

        monkeypatch.setattr("data_pipeline.connectors.eia.fetch_eia", fake_fetch)
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        results = fetch_all(config)

        assert len(results) == 3
        international = next(
            call for call in calls if call["route"] == "international"
        )
        assert international["facets"] == {
            "productId": ["44"],
            "activityId": ["2"],
            "unit": ["QBTU"],
        }
        assert international["start_year"] == 1960
        assert international["end_year"] == 2024


def _ssurgo_frame() -> pd.DataFrame:
    """Real-shaped SSURGO horizon rows with weighting columns."""
    return pd.DataFrame({
        "areasymbol": ["US001", "US001", "US002"],
        "mukey": [1, 1, 2],
        "cokey": [1, 1, 2],
        "component_pct": [60.0, 60.0, 40.0],
        "mapunit_acres": [100.0, 100.0, 50.0],
        "chkey": [1, 2, 3],
        "hzname": ["Ap", "Bt", "A"],
        "hzdept_r": [0, 10, 0],
        "hzdepb_r": [10, 30, 15],
        "organic_matter_pct": [2.0, 4.0, None],
        "ph_water": [6.0, 7.0, 5.5],
        "total_phosphorus": [0.05, None, 0.15],
        "bray1_phosphorus": [10.0, 20.0, 30.0],
        "source_id": ["usda_ssurgo_phosphorus_soc"] * 3,
        "source_variable": ["soil_properties"] * 3,
        "fetched_at": ["2024-06-01T00:00:00+00:00"] * 3,
    })


def _ssurgo_row(chkey: int) -> list[object]:
    """Return an SDA Table row matching the connector select order."""
    return [
        "US001", 1, 1, 60.0, 100.0, chkey, "Ap", 0, 10,
        2.0, 6.0, 0.05, 10.0,
    ]


class TestSsurgoMapping:
    """SSURGO soil-property mapping and chain output."""

    def test_mapping_entries(self) -> None:
        mappings = {m.entity: m for m in get_mappings(
            "usda_ssurgo_phosphorus_soc"
        )}
        assert set(mappings) == {
            "soil.organic_matter_pct",
            "soil.ph_water",
            "soil.total_phosphorus",
            "soil.bray1_phosphorus",
        }
        expected = {
            "soil.organic_matter_pct": ("organic_matter_pct", "percent"),
            "soil.ph_water": ("ph_water", "pH"),
            "soil.total_phosphorus": ("total_phosphorus", "percent"),
            "soil.bray1_phosphorus": ("bray1_phosphorus", "mg/kg"),
        }
        for entity, (value_col, unit) in expected.items():
            mapping = mappings[entity]
            assert mapping.value_col == value_col
            assert mapping.year_col == "year"
            assert mapping.country_col == "country_code"
            assert mapping.unit == unit
            assert mapping.country_filter is None
            assert mapping.transforms == []

    def test_normalizer_weighted_horizon_snapshot(self) -> None:
        result = normalize_source(
            _ssurgo_frame(), "usda_ssurgo_phosphorus_soc"
        )
        assert len(result) == 1
        row = result.iloc[0]
        assert row["year"] == 2024
        assert row["country_code"] == "USA"
        assert row["source_id"] == "usda_ssurgo_phosphorus_soc"
        assert row["source_variable"] == "soil_properties"
        assert row["organic_matter_pct"] == pytest.approx(10.0 / 3.0)
        assert row["ph_water"] == pytest.approx(6.5)
        assert row["total_phosphorus"] == pytest.approx(1.0 / 12.0)
        assert row["bray1_phosphorus"] == pytest.approx(130.0 / 7.0)

    def test_normalizer_unweighted_when_weight_columns_absent(self) -> None:
        raw = _ssurgo_frame().drop(columns=[
            "component_pct", "mapunit_acres", "hzdept_r", "hzdepb_r",
        ])
        result = normalize_source(raw, "usda_ssurgo_phosphorus_soc")
        row = result.iloc[0]
        assert row["organic_matter_pct"] == pytest.approx(3.0)
        assert row["ph_water"] == pytest.approx((6.0 + 7.0 + 5.5) / 3)
        assert row["total_phosphorus"] == pytest.approx(0.10)
        assert row["bray1_phosphorus"] == pytest.approx(20.0)

    def test_normalizer_invalid_weights_and_missing_source_id(self) -> None:
        raw = _ssurgo_frame().iloc[[0]].copy()
        raw["component_pct"] = [0.0]
        raw["mapunit_acres"] = [None]
        raw["hzdept_r"] = [10.0]
        raw["hzdepb_r"] = [10.0]
        raw["source_id"] = [None]
        result = normalize_source(raw, "usda_ssurgo_phosphorus_soc")
        row = result.iloc[0]
        assert row["organic_matter_pct"] == pytest.approx(2.0)
        assert row["source_id"] == "usda_ssurgo_phosphorus_soc"

        raw_no_col = raw.drop(columns=["source_id"])
        result_no_col = normalize_source(
            raw_no_col, "usda_ssurgo_phosphorus_soc"
        )
        assert result_no_col["source_id"].iloc[0] == (
            "usda_ssurgo_phosphorus_soc"
        )

    def test_normalizer_returns_empty_for_empty_or_all_null(self) -> None:
        empty = normalize_source(
            _ssurgo_frame().iloc[0:0], "usda_ssurgo_phosphorus_soc"
        )
        assert empty.empty

        raw = _ssurgo_frame().copy()
        for col in (
            "organic_matter_pct", "ph_water",
            "total_phosphorus", "bray1_phosphorus",
        ):
            raw[col] = None
        all_null = normalize_source(raw, "usda_ssurgo_phosphorus_soc")
        assert all_null.empty

    def test_normalizer_falls_back_to_current_year(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FixedDateTime(datetime):
            @classmethod
            def now(cls, tz: object = None) -> datetime:
                return datetime(2025, 12, 31, tzinfo=UTC)

        monkeypatch.setattr(
            "data_pipeline.transforms.normalize.datetime", _FixedDateTime
        )
        raw = _ssurgo_frame().drop(columns=["fetched_at"])
        result = normalize_source(raw, "usda_ssurgo_phosphorus_soc")
        assert result["year"].iloc[0] == 2025

        invalid = _ssurgo_frame().assign(fetched_at=["bad"] * 3)
        result_invalid = normalize_source(
            invalid, "usda_ssurgo_phosphorus_soc"
        )
        assert result_invalid["year"].iloc[0] == 2025

    def test_normalizer_passes_through_without_property_columns(self) -> None:
        raw = pd.DataFrame({"areasymbol": ["US001"], "hzname": ["Ap"]})
        result = normalize_source(raw, "usda_ssurgo_phosphorus_soc")
        assert result is raw

    def test_chain_outputs_soil_entities(
        self, workspace: tuple[Path, Path, Path]
    ) -> None:
        raw_dir, aligned_dir, db_path = workspace
        write_raw(
            _ssurgo_frame(), "usda_ssurgo_phosphorus_soc", raw_dir
        )

        paths = run_transform_chain(
            "usda_ssurgo_phosphorus_soc", raw_dir, aligned_dir, db_path
        )

        assert len(paths) == 4
        by_entity = {
            str(pd.read_parquet(path)["entity"].iloc[0]): pd.read_parquet(path)
            for path in paths
        }
        expected = {
            "soil.organic_matter_pct": ("percent", 10.0 / 3.0),
            "soil.ph_water": ("pH", 6.5),
            "soil.total_phosphorus": ("percent", 1.0 / 12.0),
            "soil.bray1_phosphorus": ("mg/kg", 130.0 / 7.0),
        }
        for entity, (unit, value) in expected.items():
            aligned = by_entity[entity]
            assert len(aligned) == 1
            assert aligned["year"].iloc[0] == 2024
            assert aligned["value"].iloc[0] == pytest.approx(value)
            assert aligned["unit"].iloc[0] == unit
            assert aligned["country_code"].iloc[0] == "USA"
            assert aligned["source_id"].iloc[0] == (
                "usda_ssurgo_phosphorus_soc"
            )

    def test_connector_stamps_fetched_at_and_orders_query(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []

        class _FakeResponse:
            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return {"Table": [_ssurgo_row(1)]}

        def fake_post(
            url: str,
            data: str | None = None,
            headers: dict[str, str] | None = None,
            timeout: object = None,
        ) -> _FakeResponse:
            calls.append(data or "")
            return _FakeResponse()

        monkeypatch.setattr(
            "data_pipeline.connectors.ssurgo.requests.post", fake_post
        )
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        result = fetch_ssurgo(config)
        assert result.status == "success"
        query = urllib.parse.parse_qs(calls[0])["query"][0]
        assert "ORDER BY c.chkey" in query
        assert "c.pbray1_r IS NOT NULL" in query
        assert "c.ph1to1h2o_r IS NOT NULL" in query
        raw = read_raw("usda_ssurgo_phosphorus_soc", config.raw_dir)
        assert raw is not None
        assert raw["fetched_at"].notna().all()
        assert raw["component_pct"].tolist() == [60.0]
        assert raw["mapunit_acres"].tolist() == [100.0]
        assert raw["source_id"].tolist() == ["usda_ssurgo_phosphorus_soc"]

    def test_connector_paginates_with_keyset(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []

        class _FakeResponse:
            def __init__(self, table: list[list[object]]) -> None:
                self._table = table

            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return {"Table": self._table}

        pages = [
            [_ssurgo_row(1), _ssurgo_row(2)],
            [_ssurgo_row(3)],
        ]

        def fake_post(
            url: str,
            data: str | None = None,
            headers: dict[str, str] | None = None,
            timeout: object = None,
        ) -> _FakeResponse:
            calls.append(data or "")
            return _FakeResponse(pages[len(calls) - 1])

        monkeypatch.setattr(
            "data_pipeline.connectors.ssurgo.requests.post", fake_post
        )
        monkeypatch.setattr("data_pipeline.connectors.ssurgo.PAGE_SIZE", 2)
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        result = fetch_ssurgo(config)
        assert result.status == "success"
        assert result.records_fetched == 3
        assert len(calls) == 2
        second_query = urllib.parse.parse_qs(calls[1])["query"][0]
        assert "c.chkey > 2" in second_query
        raw = read_raw("usda_ssurgo_phosphorus_soc", config.raw_dir)
        assert raw is not None
        assert raw["chkey"].tolist() == [1, 2, 3]

    def test_connector_truncation_returns_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FakeResponse:
            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return {"Table": [_ssurgo_row(1)]}

        monkeypatch.setattr(
            "data_pipeline.connectors.ssurgo.requests.post",
            lambda *args, **kwargs: _FakeResponse(),
        )
        monkeypatch.setattr("data_pipeline.connectors.ssurgo.PAGE_SIZE", 1)
        monkeypatch.setattr("data_pipeline.connectors.ssurgo.MAX_PAGES", 1)
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        result = fetch_ssurgo(config)
        assert result.status == "error"
        assert "truncated" in (result.error_message or "")
        assert read_raw("usda_ssurgo_phosphorus_soc", config.raw_dir) is None

    def test_connector_empty_and_http_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _FakeResponse:
            def __init__(self, payload: dict[str, object]) -> None:
                self._payload = payload

            def raise_for_status(self) -> None:
                pass

            def json(self) -> dict[str, object]:
                return self._payload

        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )
        monkeypatch.setattr(
            "data_pipeline.connectors.ssurgo.requests.post",
            lambda *args, **kwargs: _FakeResponse({"Table": []}),
        )
        empty = fetch_ssurgo(config)
        assert empty.status == "skipped"
        assert read_raw("usda_ssurgo_phosphorus_soc", config.raw_dir) is None

        def failed_post(*args: object, **kwargs: object) -> object:
            raise requests.ConnectionError("sda down")

        monkeypatch.setattr(
            "data_pipeline.connectors.ssurgo.requests.post", failed_post
        )
        error = fetch_ssurgo(config)
        assert error.status == "error"
        assert "sda down" in (error.error_message or "")
