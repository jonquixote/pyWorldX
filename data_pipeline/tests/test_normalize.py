"""Tests for the connector normalization layer."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pandas as pd
import pytest

from data_pipeline.transforms.normalize import (
    normalize_fred,
    normalize_imf_weo,
    normalize_source,
    normalize_world_bank,
)


@pytest.fixture
def world_bank_raw():
    """Simulate raw World Bank API output."""
    return pd.DataFrame({
        "indicator": [{"id": "SP.POP.TOTL", "value": "Population, total"}] * 5,
        "country": [{"id": "1W", "value": "World"}] * 5,
        "countryiso3code": ["WLD"] * 5,
        "date": [2020, 2019, 2018, 2017, 2016],
        "value": [7.85e9, 7.78e9, 7.70e9, 7.62e9, 7.55e9],
        "unit": ["persons"] * 5,
        "obs_status": [""] * 5,
        "decimal": [0] * 5,
        "source_id": ["world_bank_SP.POP.TOTL"] * 5,
        "source_variable": ["SP.POP.TOTL"] * 5,
    })


@pytest.fixture
def fred_raw():
    """Simulate raw FRED quarterly data."""
    return pd.DataFrame({
        "realtime_start": ["2025-01-01"] * 8,
        "realtime_end": ["2025-01-01"] * 8,
        "date": [
            "2024-01-01", "2024-04-01", "2024-07-01", "2024-10-01",
            "2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01",
        ],
        "value": [125.0, 126.0, 127.0, 128.0, 129.0, 130.0, 131.0, 132.0],
        "source_id": ["fred_GDPDEF"] * 8,
        "source_variable": ["GDPDEF"] * 8,
    })


@pytest.fixture
def wide_data():
    """Simulate wide format data with year columns."""
    return pd.DataFrame({
        "country": ["USA", "China"],
        "x2020": [100.0, 200.0],
        "x2021": [110.0, 220.0],
        "x2022": [120.0, 240.0],
        "units": ["kt"] * 2,
        "source_id": ["ceds_so2"] * 2,
        "value": [1.0, 2.0],  # Conflicting column
    })


# ── World Bank Normalizer Tests ───────────────────────────────────

class TestNormalizeWorldBank:
    def test_extracts_year_and_value(self, world_bank_raw):
        """Should extract year and value from World Bank format."""
        result = normalize_world_bank(world_bank_raw)
        assert "year" in result.columns
        assert "value" in result.columns
        assert len(result) == 5
        assert result["year"].iloc[0] == 2020
        assert result["value"].iloc[0] == pytest.approx(7.85e9)

    def test_extracts_country_code(self, world_bank_raw):
        """Should extract countryiso3code as country_code."""
        result = normalize_world_bank(world_bank_raw)
        assert "country_code" in result.columns
        assert all(result["country_code"] == "WLD")

    def test_drops_missing_values(self):
        """Should drop rows with NaN value."""
        df = pd.DataFrame({
            "countryiso3code": ["WLD", "WLD", "WLD"],
            "date": [2020, 2019, 2018],
            "value": [100.0, None, 300.0],
            "source_id": ["test"] * 3,
        })
        result = normalize_world_bank(df)
        assert len(result) == 2
        assert all(result["value"].notna())


# ── FRED Normalizer Tests ──────────────────────────────────────────

class TestNormalizeFred:
    def test_aggregates_quarterly_to_annual(self, fred_raw):
        """Should aggregate quarterly data to annual mean."""
        result = normalize_fred(fred_raw)
        assert len(result) == 2  # 2024 and 2025
        # Check annual mean for 2024
        val_2024 = result[result["year"] == 2024]["value"].values[0]
        assert val_2024 == pytest.approx(126.5)

    def test_handles_date_format(self, fred_raw):
        """Should parse date strings correctly."""
        result = normalize_fred(fred_raw)
        assert "year" in result.columns
        assert result["year"].dtype in [int, "int32", "int64"]

    def test_drops_missing_values(self):
        """Should drop rows with NaN value."""
        df = pd.DataFrame({
            "date": ["2024-01-01", "2024-04-01", "2024-07-01"],
            "value": [100.0, None, 300.0],
        })
        result = normalize_fred(df)
        assert len(result) == 1
        assert result["value"].iloc[0] == pytest.approx(200.0)


# ── IMF WEO Normalizer Tests ────────────────────────────────────────


def _weo_wide_raw() -> pd.DataFrame:
    """Two series for two countries, with two annual observations each."""
    return pd.DataFrame({
        "DATASET": ["IMF.RES:WEO(9.0.0)"] * 4,
        "SERIES_CODE": [
            "AND.NGDP_RPCH.A",
            "AND.NGDPD.A",
            "USA.NGDP_RPCH.A",
            "USA.NGDPD.A",
        ],
        "COUNTRY.ID": ["AND", "AND", "USA", "USA"],
        "COUNTRY": ["Andorra", "Andorra", "United States", "United States"],
        "INDICATOR": ["Real GDP growth", "GDP", "Real GDP growth", "GDP"],
        "METHODOLOGY.ID": ["WEO"] * 4,
        "UNIT": ["Percent", "Billions USD", "Percent", "Billions USD"],
        "2024": [1.0, 10.0, 3.0, 100.0],
        "2025": [2.0, 11.0, "4.5", 110.0],
        "sheet_name": ["Countries"] * 4,
        "source_id": ["imf_weo-vintage"] * 4,
        "source_variable": ["imf_weo"] * 4,
    })


class TestNormalizeIMFWEO:
    def test_melts_wide_series_to_standard_long_rows(self):
        raw = _weo_wide_raw()
        original = raw.copy(deep=True)

        result = normalize_imf_weo(raw)

        assert len(result) == 8
        assert set(result.columns) == {
            "country_code",
            "country",
            "year",
            "value",
            "source_variable",
            "unit",
            "source_id",
            "sheet_name",
        }
        assert pd.api.types.is_integer_dtype(result["year"])
        assert pd.api.types.is_numeric_dtype(result["value"])
        observations = result.sort_values(
            ["country_code", "source_variable", "year"]
        ).apply(
            lambda row: (
                row["country_code"],
                row["source_variable"],
                row["year"],
                row["value"],
            ),
            axis=1,
        ).tolist()
        assert observations == [
            ("AND", "AND.NGDPD.A", 2024, 10.0),
            ("AND", "AND.NGDPD.A", 2025, 11.0),
            ("AND", "AND.NGDP_RPCH.A", 2024, 1.0),
            ("AND", "AND.NGDP_RPCH.A", 2025, 2.0),
            ("USA", "USA.NGDPD.A", 2024, 100.0),
            ("USA", "USA.NGDPD.A", 2025, 110.0),
            ("USA", "USA.NGDP_RPCH.A", 2024, 3.0),
            ("USA", "USA.NGDP_RPCH.A", 2025, 4.5),
        ]
        assert result["unit"].tolist().count("Percent") == 4
        assert result["unit"].tolist().count("Billions USD") == 4
        assert set(result["source_id"]) == {"imf_weo-vintage"}
        assert set(result["sheet_name"]) == {"Countries"}
        pd.testing.assert_frame_equal(raw, original)

    def test_drops_null_and_non_numeric_cells_and_ignores_mangled_year(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["AND.NGDP_RPCH.A", "USA.NGDP_RPCH.A"],
            "COUNTRY.ID": ["AND", "USA"],
            "UNIT": ["Percent", "Percent"],
            "2024": [1.0, "not available"],
            "2025": [None, "2.25"],
            "2025.1": [999.0, 999.0],
            "INDICATOR.ID": [1, 1],
        })

        result = normalize_imf_weo(raw)

        assert len(result) == 2
        assert result[["country_code", "year", "value"]].to_dict("records") == [
            {"country_code": "AND", "year": 2024, "value": 1.0},
            {"country_code": "USA", "year": 2025, "value": 2.25},
        ]
        assert "2025.1" not in result.columns
        assert "INDICATOR.ID" not in result.columns
        assert 999.0 not in result["value"].tolist()

    def test_defaults_missing_source_and_unit(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["G001.NGDP_RPCH.A"],
            "COUNTRY.ID": ["G001"],
            "1980": ["7.25"],
            "sheet_name": ["Country Groups"],
        })

        result = normalize_imf_weo(raw)

        assert result.to_dict("records") == [{
            "country_code": "G001",
            "year": 1980,
            "value": 7.25,
            "source_variable": "G001.NGDP_RPCH.A",
            "unit": "unknown",
            "source_id": "imf_weo",
            "sheet_name": "Country Groups",
        }]

    def test_retains_commodity_prices_with_group_code_and_provenance(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["G001.PALLFNFW.A"],
            "COUNTRY.ID": ["G001"],
            "COUNTRY": ["World"],
            "UNIT": ["Index"],
            "2025": [100.0],
            "2026": [110.0],
            "sheet_name": ["Commodity Prices"],
        })

        result = normalize_imf_weo(raw)

        assert len(result) == 2
        assert result["year"].tolist() == [2025, 2026]
        assert result["value"].tolist() == [100.0, 110.0]
        assert set(result["country_code"]) == {"G001"}
        assert set(result["source_variable"]) == {"G001.PALLFNFW.A"}
        assert set(result["sheet_name"]) == {"Commodity Prices"}

    def test_already_long_input_is_unchanged(self):
        raw = pd.DataFrame({
            "country_code": ["AND"],
            "year": [2025],
            "value": [2.0],
            "custom_metadata": ["keep"],
        })

        result = normalize_imf_weo(raw)

        pd.testing.assert_frame_equal(result, raw)
        assert result is not raw

    def test_hybrid_value_and_wide_columns_melt(self):
        raw = pd.DataFrame({
            "value": [999.0],
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["value"].tolist() == [1.0]

    def test_duplicate_column_labels_raise(self):
        raw = pd.DataFrame(
            [["AND.NGDPD.A", "AND", 1.0, 2.0]],
            columns=["SERIES_CODE", "COUNTRY.ID", "2025", "2025"],
        )
        with pytest.raises(ValueError, match="duplicate column"):
            normalize_imf_weo(raw)

    def test_float_year_header_melts(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "COUNTRY.ID": ["AND"],
            2025.0: [3.5],
        })
        result = normalize_imf_weo(raw)
        assert result["year"].tolist() == [2025]
        assert result["value"].tolist() == [3.5]

    def test_country_code_fallback_id_var(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["AND.NGDPD.A"],
            "country_code": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["country_code"].tolist() == ["AND"]

    def test_all_null_series_code_falls_back_to_source_variable(self):
        raw = pd.DataFrame({
            "SERIES_CODE": [None],
            "source_variable": ["myvar"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["source_variable"].tolist() == ["myvar"]

    def test_comma_currency_inf_and_empty_defaults(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["A", "B", "C"],
            "COUNTRY.ID": ["AND", "AND", "AND"],
            "UNIT": ["", "Percent", "Percent"],
            "source_id": ["", "x", "x"],
            "2024": ["1,234.5", float("inf"), "$2.50"],
        })
        result = normalize_imf_weo(raw)
        assert set(result["value"]) == {1234.5, 2.5}
        by_series = dict(zip(result["source_variable"], result["unit"]))
        assert by_series["A"] == "unknown"
        assert set(result.loc[result["source_variable"] == "A", "source_id"]) == {"imf_weo"}

    def test_already_long_takes_precedence_over_wide(self):
        raw = pd.DataFrame({
            "year": [2020],
            "value": [5.0],
            "SERIES_CODE": ["S"],
            "COUNTRY.ID": ["AND"],
            "2024": [999.0],
        })
        result = normalize_imf_weo(raw)
        pd.testing.assert_frame_equal(result, raw)

    def test_semantic_duplicate_years_raise(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["S"],
            "COUNTRY.ID": ["AND"],
            "2025": [1.0],
            2025.0: [2.0],
        })
        with pytest.raises(ValueError, match="duplicate"):
            normalize_imf_weo(raw)

    def test_preexisting_temp_value_column_does_not_collide(self):
        raw = pd.DataFrame({
            "_weo_melted_value": [999.0],
            "SERIES_CODE": ["S"],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["value"].tolist() == [1.0]

    def test_categorical_unit_and_source_do_not_crash(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["S"],
            "COUNTRY.ID": ["AND"],
            "UNIT": pd.Categorical(["Percent"]),
            "source_id": pd.Categorical(["imf_weo"]),
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["unit"].tolist() == ["Percent"]
        assert result["source_id"].tolist() == ["imf_weo"]

    def test_partially_null_series_code_fills_from_source_variable(self):
        raw = pd.DataFrame({
            "SERIES_CODE": [None, "S2"],
            "source_variable": ["V1", "V2"],
            "COUNTRY.ID": ["AND", "AND"],
            "2024": [1.0, 2.0],
        })
        result = normalize_imf_weo(raw)
        assert set(result["source_variable"]) == {"V1", "S2"}

    def test_all_null_series_code_keeps_source_variable_column(self):
        raw = pd.DataFrame({
            "SERIES_CODE": [None],
            "COUNTRY.ID": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert "source_variable" in result.columns
        assert result["source_variable"].isna().all()

    def test_all_null_country_id_falls_back_to_country_code(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["S"],
            "COUNTRY.ID": [None],
            "country_code": ["AND"],
            "2024": [1.0],
        })
        result = normalize_imf_weo(raw)
        assert result["country_code"].tolist() == ["AND"]

    def test_year_00_header_and_bytes_bool_coercion(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["A", "B", "C"],
            "COUNTRY.ID": ["AND"] * 3,
            "2025.00": [b"2.5", True, "3.5"],
        })
        result = normalize_imf_weo(raw)
        assert set(result["year"]) == {2025}
        assert set(result["value"]) == {2.5, 3.5}  # bool cell dropped

    def test_categorical_series_code_partial_null_fill(self):
        raw = pd.DataFrame({
            "SERIES_CODE": pd.Categorical([None, "S2"]),
            "source_variable": ["V1", "V2"],
            "COUNTRY.ID": ["AND", "AND"],
            "2024": [1.0, 2.0],
        })
        result = normalize_imf_weo(raw)
        assert set(result["source_variable"]) == {"V1", "S2"}

    def test_semantic_dup_years_series_only_raises(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["S"],
            "2025": [1.0],
            2025.0: [2.0],
        })
        with pytest.raises(ValueError, match="duplicate"):
            normalize_imf_weo(raw)

    def test_pure_bool_and_categorical_values(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["A", "B"],
            "COUNTRY.ID": ["AND", "AND"],
            "2024": pd.Categorical(["1,234.5", "2.5"]),
        })
        result = normalize_imf_weo(raw)
        assert set(result["value"]) == {1234.5, 2.5}
        bools = normalize_imf_weo(pd.DataFrame({
            "SERIES_CODE": ["A"],
            "COUNTRY.ID": ["AND"],
            "2024": pd.Series([True], dtype=bool),
        }))
        assert len(bools) == 0

    def test_partial_null_country_id_fills_from_country_code(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["S", "S"],
            "COUNTRY.ID": [None, "AND"],
            "country_code": ["USA", "AND"],
            "2024": [1.0, 2.0],
        })
        result = normalize_imf_weo(raw)
        assert set(result["country_code"]) == {"USA", "AND"}

    def test_bare_semantic_duplicate_years_raise(self):
        raw = pd.DataFrame({"2025": [1.0], 2025.0: [2.0]})
        with pytest.raises(ValueError, match="duplicate year"):
            normalize_imf_weo(raw)

    def test_string_dtype_values_are_cleaned(self):
        raw = pd.DataFrame({
            "SERIES_CODE": ["A", "B"],
            "COUNTRY.ID": ["AND", "AND"],
            "2024": pd.Series(["1,234.5", "2.5"], dtype="string"),
        })
        result = normalize_imf_weo(raw)
        assert set(result["value"]) == {1234.5, 2.5}
        assert pd.api.types.is_float_dtype(result["value"])

    def test_legacy_date_input_keeps_metadata_and_adds_year(self):
        raw = pd.DataFrame({
            "Date": ["2020", "2021"],
            "value": [100.0, 110.0],
            "custom_metadata": ["keep", "keep"],
        })

        result = normalize_imf_weo(raw)

        expected = raw.copy()
        expected["year"] = [2020, 2021]
        pd.testing.assert_frame_equal(result, expected)


# ── Generic Source Tests ───────────────────────────────────────────

class TestNormalizeSource:
    def test_falls_through_without_normalizer(self):
        """Unknown source should return data as-is."""
        df = pd.DataFrame({"year": [2020, 2021], "value": [100.0, 200.0]})
        result = normalize_source(df, "unknown_source")
        assert len(result) == 2

    def test_prefix_matching(self):
        """Should match by prefix (e.g. fred_ matches fred_GDPDEF)."""
        df = pd.DataFrame({
            "date": ["2024-01-01", "2024-04-01"],
            "value": [100.0, 200.0],
        })
        result = normalize_source(df, "fred_GDPDEF")
        assert "year" in result.columns
        assert "value" in result.columns
        assert len(result) == 1  # Aggregated to annual mean


# ── USGS Normalizer / Proxy Tests ─────────────────────────────────────
#
# Phase 1 of docs/plans/PLAN_USGS_NORMALIZE.md. All dispatch goes through
# normalize_source (the entry point the transform chain uses), for BOTH
# "usgs_mcs" and "usgs_nonrenewable_proxy".

USGS_STANDARD_COLUMNS = [
    "country_code",
    "year",
    "value",
    "unit",
    "source_id",
    "source_variable",
]


def _usgs_proxy_raw() -> pd.DataFrame:
    """Proxy-shaped raw frame as written from the GCP connector output."""
    return pd.DataFrame({
        "country": ["World", "United States", "World", "World", "Nowhere"],
        "country_code": ["WLD", "USA", "WLD", "WLD", "Nowhere"],
        "year": [2020, 2020, 2021, 2022, "n/a"],
        "value": ["100", 200.0, None, 300.0, 999.0],
        "unit": ["resource_units"] * 5,
        "source_id": ["usgs_nonrenewable_proxy"] * 5,
        "source_variable": ["nonrenewable_resource_proxy"] * 5,
        "co2_mt": [0.1, 0.2, 0.3, 0.3, 9.9],
    })


def _usgs_metadata_raw() -> pd.DataFrame:
    """Real connector metadata frame: 1 row, year present, no value."""
    return pd.DataFrame({
        "source_id": ["usgs_mcs"],
        "source_variable": ["mineral_commodity_summaries"],
        "year": [2026],
        "url": ["https://pubs.usgs.gov/periodicals/mcs2026/mcs2026.pdf"],
        "file_size_mb": [12.5],
        "fetched_at": ["2026-04-08T00:00:00+00:00"],
    })


def _gcp_shaped_frame() -> pd.DataFrame:
    """GCP connector output shape: country name AND ISO country_code."""
    return pd.DataFrame({
        "country": ["World", "United States"],
        "country_code": ["WLD", "USA"],
        "year": [2020, 2021],
        "co2_mt": [34000.0, 35000.0],
        "source_id": ["gcp_fossil_co2"] * 2,
        "source_variable": ["fossil_co2_emissions"] * 2,
        "unit": ["Mt_CO2"] * 2,
    })


def _usgs_config(tmp_path: Path):
    from data_pipeline.config import PipelineConfig

    return PipelineConfig(
        raw_dir=tmp_path / "raw",
        aligned_dir=tmp_path / "aligned",
        cache_dir=tmp_path / "cache",
        metadata_db=tmp_path / "metadata.db",
    )


def _fake_fetch_with_cache(**kwargs):
    return (b"%PDF-1.4 fake", "f" * 64, True)


def _fetch_log_rows(db_path: Path, source_id: str) -> list[tuple]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT source_id, status, error_message FROM fetch_log "
            "WHERE source_id = ? ORDER BY id",
            (source_id,),
        ).fetchall()
    finally:
        conn.close()


class TestNormalizeUSGS:
    """Merged usgs_ normalizer: proxy shape vs metadata shape."""

    @pytest.mark.parametrize(
        "source_id", ["usgs_mcs", "usgs_nonrenewable_proxy"]
    )
    def test_proxy_shape_dispatch_coerces_and_drops_nulls(self, source_id):
        result = normalize_source(_usgs_proxy_raw(), source_id)

        assert list(result.columns) == USGS_STANDARD_COLUMNS
        assert result["country_code"].tolist() == ["WLD", "USA", "WLD"]
        assert [int(y) for y in result["year"]] == [2020, 2020, 2022]
        assert result["value"].tolist() == [100.0, 200.0, 300.0]
        assert set(result["unit"]) == {"resource_units"}
        assert set(result["source_id"]) == {"usgs_nonrenewable_proxy"}
        assert set(result["source_variable"]) == {"nonrenewable_resource_proxy"}

    def test_proxy_shape_without_country_code_uses_country_name(self):
        df = pd.DataFrame({
            "country": ["World", "United States"],
            "year": [2020, 2020],
            "value": [10.0, 20.0],
            "unit": ["resource_units"] * 2,
            "source_id": ["usgs_nonrenewable_proxy"] * 2,
            "source_variable": ["nonrenewable_resource_proxy"] * 2,
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert result["country_code"].tolist() == ["World", "United States"]
        assert result["value"].tolist() == [10.0, 20.0]

    def test_proxy_shape_defaults_unit_and_provenance(self):
        df = pd.DataFrame({
            "country_code": ["WLD"],
            "year": [2020],
            "value": [5.0],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert list(result.columns) == USGS_STANDARD_COLUMNS
        assert result["unit"].tolist() == ["resource_units"]
        assert result["source_id"].tolist() == ["usgs_nonrenewable_proxy"]
        assert result["source_variable"].tolist() == [
            "nonrenewable_resource_proxy"
        ]

    @pytest.mark.parametrize(
        "source_id", ["usgs_mcs", "usgs_nonrenewable_proxy"]
    )
    def test_metadata_only_returns_empty_with_schema(self, source_id):
        """Metadata-only input (no value) -> empty frame, standard columns."""
        result = normalize_source(_usgs_metadata_raw(), source_id)
        assert len(result) == 0
        assert list(result.columns) == USGS_STANDARD_COLUMNS

    def test_fetched_at_year_fallback_for_value_rows(self):
        """No year column but a value: year derives from fetched_at."""
        df = pd.DataFrame({
            "country_code": ["WLD"],
            "value": [42.0],
            "fetched_at": ["2020-03-15T00:00:00+00:00"],
            "unit": ["resource_units"],
            "source_id": ["usgs_nonrenewable_proxy"],
            "source_variable": ["nonrenewable_resource_proxy"],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert len(result) == 1
        assert [int(y) for y in result["year"]] == [2020]
        assert result["value"].tolist() == [42.0]

    def test_invalid_fetched_at_value_row_is_dropped(self):
        """errors='coerce' on fetched_at: bad dates drop, no crash."""
        df = pd.DataFrame({
            "country_code": ["WLD", "WLD"],
            "value": [42.0, 43.0],
            "fetched_at": ["2020-03-15T00:00:00+00:00", "not-a-date"],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert result["value"].tolist() == [42.0]

    def test_null_country_code_rows_dropped(self):
        df = pd.DataFrame({
            "country_code": [None, "AND"],
            "year": [2020, 2020],
            "value": [1.0, 2.0],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert result["country_code"].tolist() == ["AND"]

    def test_partial_null_country_code_fills_from_country_name(self):
        df = pd.DataFrame({
            "country_code": [None, "AND"],
            "country": ["United States", "Andorra"],
            "year": [2020, 2020],
            "value": [1.0, 2.0],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert result["country_code"].tolist() == ["United States", "AND"]

    def test_empty_string_defaults(self):
        df = pd.DataFrame({
            "country_code": ["AND"],
            "year": [2020],
            "value": [1.0],
            "unit": [""],
            "source_id": [""],
            "source_variable": [""],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert result["unit"].tolist() == ["resource_units"]
        assert result["source_id"].tolist() == ["usgs_nonrenewable_proxy"]
        assert result["source_variable"].tolist() == [
            "nonrenewable_resource_proxy"
        ]

    def test_fetched_at_fills_null_year(self):
        df = pd.DataFrame({
            "country_code": ["WLD"],
            "year": [None],
            "value": [42.0],
            "fetched_at": ["2020-03-15T00:00:00+00:00"],
        })
        result = normalize_source(df, "usgs_nonrenewable_proxy")
        assert [int(y) for y in result["year"]] == [2020]

    def test_duplicate_column_labels_raise(self):
        df = pd.DataFrame(
            [["AND", 2020, 1.0, 2.0]],
            columns=["country_code", "year", "value", "value"],
        )
        with pytest.raises(ValueError, match="duplicate column labels"):
            normalize_source(df, "usgs_nonrenewable_proxy")

    def test_fetched_at_only_metadata_keeps_year_column_in_schema(self):
        """Existing fetched_at-only fixture: empty output still has year."""
        df = pd.DataFrame({
            "source_id": ["usgs_mcs"],
            "fetched_at": ["2026-04-08T00:00:00+00:00"],
        })
        result = normalize_source(df, "usgs_mcs")
        assert "year" in result.columns
        assert list(result.columns) == USGS_STANDARD_COLUMNS
        assert len(result) == 0

    def test_registry_has_only_the_merged_usgs_prefix(self):
        from data_pipeline.transforms.normalize import NORMALIZER_REGISTRY

        assert "usgs_" in NORMALIZER_REGISTRY
        assert "usgs_nonrenewable_proxy" not in NORMALIZER_REGISTRY

    def test_usgs_proxy_mapping_uses_iso_world_code(self):
        from data_pipeline.alignment.map import get_mappings

        mapping = get_mappings("usgs_nonrenewable_proxy")[0]
        assert mapping.country_col == "country_code"
        assert mapping.world_country_code == "WLD"
        assert mapping.transforms[0].kwargs["world_value"] == "WLD"


class TestUSGSProxyConnector:
    """Offline connector tests; patch target is the cache module.

    fetch_usgs lazy-imports fetch_with_cache inside the function, so
    fakes must patch data_pipeline.storage.cache.fetch_with_cache.
    """

    def test_proxy_generation_from_gcp_shaped_frame(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(
            "data_pipeline.storage.cache.fetch_with_cache",
            _fake_fetch_with_cache,
        )
        config = _usgs_config(tmp_path)

        from data_pipeline.connectors.usgs import fetch_usgs
        from data_pipeline.storage.parquet_store import read_raw, write_raw

        write_raw(_gcp_shaped_frame(), "gcp_fossil_co2", config.raw_dir)

        result = fetch_usgs(config)

        assert result.status == "success"
        assert result.source_id == "usgs_mcs"
        assert result.records_fetched == 1
        metadata = read_raw("usgs_mcs", config.raw_dir)
        assert metadata is not None and len(metadata) == 1
        assert metadata["year"].tolist() == [2026]

        proxy = read_raw("usgs_nonrenewable_proxy", config.raw_dir)
        assert proxy is not None
        assert list(proxy.columns).count("country_code") == 1
        assert "country" not in proxy.columns
        assert proxy["country_code"].tolist() == ["WLD", "USA"]
        assert proxy["value"].tolist() == [34000.0 * 1e6, 35000.0 * 1e6]
        assert set(proxy["source_id"]) == {"usgs_nonrenewable_proxy"}
        assert set(proxy["source_variable"]) == {"nonrenewable_resource_proxy"}
        assert set(proxy["unit"]) == {"resource_units"}

    def test_proxy_failure_is_logged_and_main_fetch_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        monkeypatch.setattr(
            "data_pipeline.storage.cache.fetch_with_cache",
            _fake_fetch_with_cache,
        )
        config = _usgs_config(tmp_path)  # fresh DB, no init_db pre-call

        from data_pipeline.connectors.usgs import fetch_usgs
        from data_pipeline.storage.parquet_store import read_raw
        from data_pipeline.storage.parquet_store import (
            write_raw as real_write_raw,
        )

        def flaky_write_raw(df, source_id, raw_dir):
            if source_id == "usgs_nonrenewable_proxy":
                raise OSError("proxy parquet disk full")
            return real_write_raw(df, source_id, raw_dir)

        monkeypatch.setattr(
            "data_pipeline.storage.parquet_store.write_raw", flaky_write_raw
        )
        write_raw = real_write_raw
        write_raw(_gcp_shaped_frame(), "gcp_fossil_co2", config.raw_dir)

        result = fetch_usgs(config)

        assert result.status == "success"
        assert result.source_id == "usgs_mcs"
        assert read_raw("usgs_nonrenewable_proxy", config.raw_dir) is None
        main_rows = _fetch_log_rows(config.metadata_db, "usgs_mcs")
        assert len(main_rows) == 1 and main_rows[0][1] == "success"
        proxy_rows = _fetch_log_rows(
            config.metadata_db, "usgs_nonrenewable_proxy"
        )
        assert len(proxy_rows) == 1
        assert proxy_rows[0][1] == "error"
        assert "proxy parquet disk full" in (proxy_rows[0][2] or "")


    def test_proxy_double_failure_logs_warning_and_main_succeeds(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog
    ):
        """record_fetch itself failing must not escape fetch_usgs."""
        import logging

        monkeypatch.setattr(
            "data_pipeline.storage.cache.fetch_with_cache",
            _fake_fetch_with_cache,
        )
        config = _usgs_config(tmp_path)

        from data_pipeline.connectors.usgs import fetch_usgs
        from data_pipeline.storage.metadata_db import (
            record_fetch as real_record_fetch,
        )
        from data_pipeline.storage.parquet_store import write_raw
        from data_pipeline.storage.parquet_store import (
            write_raw as real_write_raw,
        )

        def flaky_write_raw(df, source_id, raw_dir):
            if source_id == "usgs_nonrenewable_proxy":
                raise OSError("proxy parquet disk full")
            return real_write_raw(df, source_id, raw_dir)

        def flaky_record_fetch(db_path, source_id, *args, **kwargs):
            if source_id == "usgs_nonrenewable_proxy":
                raise RuntimeError("db exploded")
            return real_record_fetch(db_path, source_id, *args, **kwargs)

        monkeypatch.setattr(
            "data_pipeline.storage.parquet_store.write_raw", flaky_write_raw
        )
        monkeypatch.setattr(
            "data_pipeline.storage.metadata_db.record_fetch", flaky_record_fetch
        )
        write_raw(_gcp_shaped_frame(), "gcp_fossil_co2", config.raw_dir)

        with caplog.at_level(logging.WARNING, logger="data_pipeline.connectors.usgs"):
            result = fetch_usgs(config)
        assert result.status == "success"
        assert "proxy failure logging failed" in caplog.text


class TestUSGSChain:
    """Chain-level: proxy produces aligned world rows; metadata -> []."""

    def test_chain_proxy_produces_aligned_world_output(self, tmp_path: Path):
        from data_pipeline.storage.parquet_store import write_raw
        from data_pipeline.transforms.chain import run_transform_chain

        raw_dir = tmp_path / "raw"
        aligned_dir = tmp_path / "aligned"
        raw_dir.mkdir()
        aligned_dir.mkdir()
        df = pd.DataFrame({
            "country_code": ["WLD", "USA", "WLD", "USA"],
            "year": [2020, 2020, 2021, 2021],
            "value": [100.0, 900.0, 110.0, 990.0],
            "unit": ["resource_units"] * 4,
            "source_id": ["usgs_nonrenewable_proxy"] * 4,
            "source_variable": ["nonrenewable_resource_proxy"] * 4,
        })
        write_raw(df, "usgs_nonrenewable_proxy", raw_dir)

        paths = run_transform_chain(
            "usgs_nonrenewable_proxy",
            raw_dir,
            aligned_dir,
            tmp_path / "metadata.db",
        )

        assert len(paths) == 1
        aligned = pd.read_parquet(paths[0])
        assert set(aligned["entity"]) == {"resources.nonrenewable_stock"}
        assert aligned["country_code"].tolist() == ["WLD", "WLD"]
        assert [int(y) for y in aligned["year"]] == [2020, 2021]
        assert aligned["value"].tolist() == [100.0, 110.0]
        assert set(aligned["unit"]) == {"resource_units"}
        assert set(aligned["source_id"]) == {"usgs_nonrenewable_proxy"}
        assert set(aligned["source_variable"]) == {
            "nonrenewable_resource_proxy"
        }

    def test_chain_without_wld_row_sums_and_labels_wld(self, tmp_path: Path):
        """No WLD row in real GCB data: fallback sums, labels 'WLD'."""
        from data_pipeline.storage.parquet_store import write_raw
        from data_pipeline.transforms.chain import run_transform_chain

        raw_dir = tmp_path / "raw"
        aligned_dir = tmp_path / "aligned"
        raw_dir.mkdir()
        aligned_dir.mkdir()
        df = pd.DataFrame({
            "country_code": ["USA", "CHN", "USA", "CHN"],
            "year": [2020, 2020, 2021, 2021],
            "value": [10.0, 20.0, 11.0, 22.0],
            "unit": ["resource_units"] * 4,
            "source_id": ["usgs_nonrenewable_proxy"] * 4,
            "source_variable": ["nonrenewable_resource_proxy"] * 4,
        })
        write_raw(df, "usgs_nonrenewable_proxy", raw_dir)
        paths = run_transform_chain(
            "usgs_nonrenewable_proxy", raw_dir, aligned_dir, tmp_path / "metadata.db"
        )
        assert len(paths) == 1
        aligned = pd.read_parquet(paths[0])
        assert aligned["country_code"].tolist() == ["WLD", "WLD"]
        assert aligned["value"].tolist() == [30.0, 33.0]

    def test_chain_mixed_year_world_row_and_summed_fallback(self, tmp_path: Path):
        """Years with a WLD row keep it; other years are summed to WLD."""
        from data_pipeline.storage.parquet_store import write_raw
        from data_pipeline.transforms.chain import run_transform_chain

        raw_dir = tmp_path / "raw"
        aligned_dir = tmp_path / "aligned"
        raw_dir.mkdir()
        aligned_dir.mkdir()
        df = pd.DataFrame({
            "country_code": ["WLD", "USA", "CHN", "USA", "CHN"],
            "year": [2020, 2020, 2020, 2021, 2021],
            "value": [100.0, 900.0, 800.0, 11.0, 22.0],
            "unit": ["resource_units"] * 5,
            "source_id": ["usgs_nonrenewable_proxy"] * 5,
            "source_variable": ["nonrenewable_resource_proxy"] * 5,
        })
        write_raw(df, "usgs_nonrenewable_proxy", raw_dir)
        paths = run_transform_chain(
            "usgs_nonrenewable_proxy", raw_dir, aligned_dir, tmp_path / "metadata.db"
        )
        assert len(paths) == 1
        aligned = pd.read_parquet(paths[0]).sort_values("year")
        assert aligned["country_code"].tolist() == ["WLD", "WLD"]
        assert aligned["value"].tolist() == [100.0, 33.0]

    def test_chain_metadata_only_returns_empty_without_error(
        self, tmp_path: Path
    ):
        from data_pipeline.storage.parquet_store import write_raw
        from data_pipeline.transforms.chain import run_transform_chain

        raw_dir = tmp_path / "raw"
        aligned_dir = tmp_path / "aligned"
        raw_dir.mkdir()
        aligned_dir.mkdir()
        write_raw(_usgs_metadata_raw(), "usgs_mcs", raw_dir)

        paths = run_transform_chain(
            "usgs_mcs", raw_dir, aligned_dir, tmp_path / "metadata.db"
        )

        assert paths == []
        assert list(aligned_dir.glob("*.parquet")) == []
