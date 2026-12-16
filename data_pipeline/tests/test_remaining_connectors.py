"""Tests for remaining connectors without dedicated test files."""

from __future__ import annotations

import hashlib
import io
import os
import random
import sqlite3
import tempfile
from pathlib import Path

import pandas as pd
import pytest
import requests

from data_pipeline.config import PipelineConfig
from data_pipeline.storage.metadata_db import init_db
from data_pipeline.transforms.normalize import (
    NORMALIZER_REGISTRY,
    normalize_imf_weo,
    normalize_nebel_2023,
    normalize_source,
    normalize_usgs,
)

# ── Normalizer Tests ──────────────────────────────────────────────────

class TestIMFWEONormalizer:
    """Tests for IMF WEO normalization."""
    
    def test_passes_through_metadata(self):
        """WEO metadata should pass through unchanged."""
        df = pd.DataFrame({
            "source_id": ["imf_weo"],
            "source_variable": ["imf_weo"],
            "sheet_name": ["Historical"],
        })
        result = normalize_imf_weo(df)
        assert len(result) == 1
        assert "source_id" in result.columns
    
    def test_handles_date_column(self):
        """Should convert Date column to year."""
        df = pd.DataFrame({
            "Date": [2020, 2021, 2022],
            "value": [100.0, 110.0, 120.0],
        })
        result = normalize_imf_weo(df)
        assert "year" in result.columns


class TestNebel2023Normalizer:
    """Tests for Nebel 2023 normalization."""
    
    def test_passes_through_metadata(self):
        """Nebel metadata should pass through unchanged."""
        df = pd.DataFrame({
            "source_id": ["nebel_2023_supplement"],
            "source_variable": ["supplement"],
            "url": ["https://example.com"],
        })
        result = normalize_nebel_2023(df)
        assert len(result) == 1
        assert result["source_id"].iloc[0] == "nebel_2023_supplement"


class TestUSGSNormalizer:
    """Tests for USGS normalization."""
    
    def test_metadata_only_returns_empty_with_schema(self):
        """USGS metadata-only input -> empty frame with standard columns.

        Supersedes the old pass-through expectation (Phase 1 of
        PLAN_USGS_NORMALIZE.md): a 1-row metadata frame carries no
        observation, so normalization yields zero rows on the standard
        schema instead of passing the metadata row through.
        """
        df = pd.DataFrame({
            "source_id": ["usgs_mcs"],
            "url": ["https://example.com"],
            "fetched_at": ["2026-04-08T00:00:00+00:00"],
        })
        result = normalize_usgs(df)
        assert len(result) == 0
        assert list(result.columns) == [
            "country_code",
            "year",
            "value",
            "unit",
            "source_id",
            "source_variable",
        ]
    
    def test_extracts_year_from_fetched_at(self):
        """Should extract year from fetched_at."""
        df = pd.DataFrame({
            "source_id": ["usgs_mcs"],
            "fetched_at": ["2026-04-08T00:00:00+00:00"],
        })
        result = normalize_usgs(df)
        assert "year" in result.columns


# ── Connector Fetch Tests ─────────────────────────────────────────────

WEO_COLUMNS = [
    "DATASET", "SERIES_CODE", "COUNTRY.ID", "COUNTRY",
    "2025", "2026", "LATEST_ACTUAL_ANNUAL_DATA",
]


def _make_weo_xlsx() -> bytes:
    """Synthetic WEO entire-dataset workbook: cover sheet + 3 data sheets."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        pd.DataFrame({
            "title": ["COVER_SENTINEL", "October 2026 World Economic Outlook"],
            "value": [12345, "x"],
        }).to_excel(writer, sheet_name="October 2026 WEO", index=False)
        pd.DataFrame([
            ["IMF.RES:WEO(9.0.0)", "AND.NGDP_R.A", "AND", "Andorra", 1.0, 2.0, 2025],
            ["IMF.RES:WEO(9.0.0)", "AND.NGDP_RPCH.A", "AND", "Andorra", 3.0, 4.0, "FY2025/26"],
        ], columns=WEO_COLUMNS
        ).to_excel(writer, sheet_name="Countries", index=False)
        pd.DataFrame([
            ["IMF.RES:WEO(9.0.0)", "G001.NGDP_RPCH.A", "G001", "World", 3.1, 3.2, 2024],
        ], columns=WEO_COLUMNS
        ).to_excel(writer, sheet_name="Country Groups", index=False)
        pd.DataFrame([
            ["IMF.RES:WEO(9.0.0)", "G001.PALLFNFW.A", "G001", "World", 100.0, 110.0, None],
        ], columns=WEO_COLUMNS
        ).to_excel(writer, sheet_name="Commodity Prices", index=False)
    return buf.getvalue()


def _sentinel_frame(value: float | None, year_col: object = "2025") -> pd.DataFrame:
    return pd.DataFrame(
        [["ds", "sc", "cid", value]],
        columns=["DATASET", "SERIES_CODE", "COUNTRY.ID", year_col],
    )


def _write_workbook(path: Path, sheets: dict[str, pd.DataFrame]) -> Path:
    with pd.ExcelWriter(path, engine="openpyxl") as writer:
        for name, frame in sheets.items():
            frame.to_excel(writer, sheet_name=name, index=False)
    return path


class _FakeResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content
        self.closed = False

    def raise_for_status(self) -> None:
        pass

    def iter_content(self, chunk_size: int = 8192):
        for i in range(0, len(self.content), chunk_size):
            yield self.content[i:i + chunk_size]

    def close(self) -> None:
        self.closed = True


class _Fake404Response:
    status_code = 404

    def __init__(self, url: str) -> None:
        self.url = url
        self.closed = False

    def raise_for_status(self) -> None:
        # Deliberately no "404" in the message: the connector must derive
        # the status code from the response, not echo the exception text.
        raise requests.HTTPError("Not Found", response=self)

    def close(self) -> None:
        self.closed = True


def _imf_config(
    tmp_path: Path, url: str = "https://example.test/WEOOct2026all.xlsx"
) -> PipelineConfig:
    return PipelineConfig(
        raw_dir=tmp_path / "raw",
        aligned_dir=tmp_path / "aligned",
        cache_dir=tmp_path / "cache",
        metadata_db=tmp_path / "metadata.db",
        imf_weo_url=url,
    )


def _fetch_log_rows(db_path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT source_id, status, error_message FROM fetch_log ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


class TestIMFWEOConnectorUnit:
    """Offline (mocked-network) tests for the IMF WEO connector."""

    def test_download_success_uses_config_url_and_data_sheets(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        content = _make_weo_xlsx()
        seen: dict[str, str] = {}

        def fake_get(
            url: str, timeout: int | None = None, stream: bool = False
        ) -> _FakeResponse:
            seen["url"] = url
            return _FakeResponse(content)

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path, url="https://example.test/custom/WEOOct2026all.xlsx")

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config)

        assert seen["url"] == "https://example.test/custom/WEOOct2026all.xlsx"
        assert result.status == "success"
        # 2 Countries + 1 Country Groups + 1 Commodity Prices data rows.
        assert result.records_fetched == 4
        assert result.checksum_sha256 == hashlib.sha256(content).hexdigest()
        assert result.source_version == "WEO_Oct2026"
        info = get_source_info(config.metadata_db, "imf")
        assert info is not None and info["version"] == "WEO_Oct2026"
        assert info["checksum_sha256"] == result.checksum_sha256
        df = read_raw("imf_weo", config.raw_dir)
        assert df is not None and len(df) == 4
        assert set(df["sheet_name"]) == {"Countries", "Country Groups", "Commodity Prices"}
        # Mixed int/text column is stringified, values preserved.
        assert set(df["LATEST_ACTUAL_ANNUAL_DATA"].dropna().astype(str)) == {
            "2025", "FY2025/26", "2024",
        }

    def test_characterizes_raw_wide_shape_for_normalization(self, tmp_path: Path) -> None:
        """Offline raw WEO keeps string year headers, numeric cells, and sheet provenance."""
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        raw = read_raw("imf_weo", config.raw_dir)

        assert result.status == "success"
        assert raw is not None
        assert list(raw.columns) == [
            "DATASET",
            "SERIES_CODE",
            "COUNTRY.ID",
            "COUNTRY",
            "2025",
            "2026",
            "LATEST_ACTUAL_ANNUAL_DATA",
            "sheet_name",
            "source_id",
            "source_variable",
        ]
        assert raw.dtypes.astype(str).to_dict() == {
            "DATASET": "object",
            "SERIES_CODE": "object",
            "COUNTRY.ID": "object",
            "COUNTRY": "object",
            "2025": "float64",
            "2026": "float64",
            "LATEST_ACTUAL_ANNUAL_DATA": "object",
            "sheet_name": "object",
            "source_id": "object",
            "source_variable": "object",
        }
        commodity = raw.loc[raw["sheet_name"] == "Commodity Prices"].iloc[0]
        assert commodity["COUNTRY.ID"] == "G001"
        assert commodity["SERIES_CODE"] == "G001.PALLFNFW.A"

    def test_cover_sheet_rows_never_reach_raw_parquet(self, tmp_path: Path) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)

        assert result.status == "success"
        assert result.records_fetched == 4
        assert result.checksum_sha256 == hashlib.sha256(local.read_bytes()).hexdigest()
        df = read_raw("imf_weo", config.raw_dir)
        assert df is not None
        assert "COVER_SENTINEL" not in df.astype(str).values.ravel().tolist()
        assert "October 2026 WEO" not in set(df["sheet_name"])

    def test_http_404_returns_clear_error_and_logs_without_crashing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        url = "https://example.test/WEOOct2026all.xlsx"

        seen_fakes: list[_Fake404Response] = []

        def fake_get(
            u: str, timeout: int | None = None, stream: bool = False
        ) -> _Fake404Response:
            fake = _Fake404Response(u)
            seen_fakes.append(fake)
            return fake

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path, url=url)  # fresh DB: no init_db call

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)  # must not raise OperationalError

        assert result.status == "error"
        assert result.records_fetched == 0
        assert "HTTP 404" in (result.error_message or "")
        assert url in (result.error_message or "")
        assert seen_fakes and seen_fakes[0].closed is True
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"

    def test_url_taken_from_env_var(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("IMF_WEO_URL", "https://example.test/env/WEOOct2026all.xlsx")
        seen: dict[str, str] = {}

        def fake_get(
            url: str, timeout: int | None = None, stream: bool = False
        ) -> _FakeResponse:
            seen["url"] = url
            return _FakeResponse(_make_weo_xlsx())

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=tmp_path / "metadata.db",
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        result = fetch_imf_weo(config)

        assert result.status == "success"
        assert seen["url"] == "https://example.test/env/WEOOct2026all.xlsx"

    def test_config_url_precedence(self, monkeypatch: pytest.MonkeyPatch) -> None:
        # Explicit beats env; explicit ""/None disables even with env set;
        # empty/whitespace env disables; no env keeps the config default.
        monkeypatch.setenv("IMF_WEO_URL", "https://env.example/WEOApr2027all.xlsx")
        explicit = PipelineConfig(imf_weo_url="https://explicit.example/x.xlsx")
        assert explicit.imf_weo_url == "https://explicit.example/x.xlsx"
        assert PipelineConfig(imf_weo_url="").imf_weo_url == ""
        assert PipelineConfig(imf_weo_url=None).imf_weo_url is None
        assert PipelineConfig().imf_weo_url == "https://env.example/WEOApr2027all.xlsx"
        monkeypatch.setenv("IMF_WEO_URL", "")
        assert PipelineConfig().imf_weo_url is None
        monkeypatch.setenv("IMF_WEO_URL", "   ")
        assert PipelineConfig().imf_weo_url is None
        monkeypatch.delenv("IMF_WEO_URL")
        assert str(PipelineConfig().imf_weo_url).startswith("https://data.imf.org/")
        # Explicit whitespace is stripped; env whitespace around a URL too.
        padded = PipelineConfig(imf_weo_url="  https://explicit.example/x.xlsx  ")
        assert padded.imf_weo_url == "https://explicit.example/x.xlsx"
        monkeypatch.setenv("IMF_WEO_URL", "  https://env.example/WEOApr2027all.xlsx  ")
        assert PipelineConfig().imf_weo_url == "https://env.example/WEOApr2027all.xlsx"
        # model_validate goes through the same __init__ precedence.
        assert PipelineConfig.model_validate({}).imf_weo_url == (
            "https://env.example/WEOApr2027all.xlsx"
        )
        # Bytes values are decoded and stripped too.
        assert PipelineConfig(imf_weo_url=b"  https://b.example/x  ").imf_weo_url == (
            "https://b.example/x"
        )
        # Invalid UTF-8 bytes are a pydantic ValidationError, not a bare decode error.
        from pydantic import ValidationError

        with pytest.raises(ValidationError):
            PipelineConfig(imf_weo_url=b"\xff\xfe")
        # Explicit API keys skip their env fallbacks entirely.
        keyed = PipelineConfig(
            fred_api_key="f", eia_api_key="e", faostat_token="t"
        )
        assert (keyed.fred_api_key, keyed.eia_api_key, keyed.faostat_token) == (
            "f", "e", "t",
        )

    def test_no_url_configured_is_a_clear_error_without_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Explicit "" must beat the env var (presence-based precedence).
        monkeypatch.setenv("IMF_WEO_URL", "https://env.example/WEOApr2027all.xlsx")

        def fail_get(  # pragma: no cover
            url: str, timeout: int | None = None, stream: bool = False
        ) -> None:
            raise AssertionError("network must not be called when no URL is configured")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fail_get)
        config = _imf_config(tmp_path, url="")

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        result = fetch_imf_weo(config)

        assert result.status == "error"
        assert "IMF_WEO_URL" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert "IMF_WEO_URL" in (rows[0][2] or "")

    def test_missing_data_sheet_is_an_error(self, tmp_path: Path) -> None:
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "October 2026 WEO": pd.DataFrame({"title": ["cover"]}),
            "Countries": pd.DataFrame([[1.0]], columns=["2025"]),
            "Country Groups": pd.DataFrame([[2.0]], columns=["2025"]),
            # Commodity Prices deliberately missing (future-rename guard).
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "Commodity Prices" in (result.error_message or "")
        assert read_raw("imf_weo", config.raw_dir) is None

    def test_empty_data_sheet_is_an_error(self, tmp_path: Path) -> None:
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": _sentinel_frame(1.0),
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0).iloc[0:0],  # header only
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "Commodity Prices" in (result.error_message or "")
        assert "empty" in (result.error_message or "")

        from data_pipeline.storage.parquet_store import read_raw

        assert read_raw("imf_weo", config.raw_dir) is None

    def test_int_and_str_year_headers_merge_into_one_column(
        self, tmp_path: Path
    ) -> None:
        # Excel header cells are typed: one sheet may carry 2025 as an int,
        # another as a string. They must land in ONE readable column.
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": _sentinel_frame(1.0, year_col=2025),
            "Country Groups": _sentinel_frame(2.0, year_col="2025"),
            "Commodity Prices": _sentinel_frame(3.0, year_col="2025"),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "success"
        df = read_raw("imf_weo", config.raw_dir)  # must not raise ArrowInvalid
        assert df is not None
        assert list(df.columns).count("2025") == 1
        assert sorted(df["2025"].dropna().astype(float)) == [1.0, 2.0, 3.0]

    def test_divergent_columns_across_sheets_union_with_nulls(
        self, tmp_path: Path
    ) -> None:
        # The live workbook's sheets differ by a column (METHODOLOGY.ID vs
        # METHODOLOGY), so divergent sets union with nulls, not an error.
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": _sentinel_frame(1.0, year_col="2025"),
            "Country Groups": _sentinel_frame(2.0, year_col="2026"),
            "Commodity Prices": _sentinel_frame(3.0, year_col="2025"),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "success"
        df = read_raw("imf_weo", config.raw_dir)
        assert df is not None and len(df) == 3
        assert {c for c in df.columns if c in ("2025", "2026")} == {"2025", "2026"}
        assert df["2025"].isna().sum() == 1  # the Country Groups row
        assert df["2026"].isna().sum() == 2

    def test_missing_sentinel_columns_is_an_error(self, tmp_path: Path) -> None:
        frame = pd.DataFrame([[1.0]], columns=["2025"])
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": frame,
            "Country Groups": frame,
            "Commodity Prices": frame,
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "DATASET" in (result.error_message or "")

    def test_reserved_column_in_sheet_is_an_error(self, tmp_path: Path) -> None:
        bad = _sentinel_frame(1.0)
        bad["sheet_name"] = "collision"
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": bad,
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "reserved" in (result.error_message or "")

    def test_duplicate_headers_after_normalisation_is_an_error(
        self, tmp_path: Path
    ) -> None:
        dup = pd.DataFrame(
            [["ds", "sc", "cid", 1.0, 2.0]],
            columns=["DATASET", "SERIES_CODE", "COUNTRY.ID", 2025, "2025"],
        )
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": dup,
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "duplicate" in (result.error_message or "")
        assert "Countries" in (result.error_message or "")

    def test_sentinel_only_sheet_is_an_error(self, tmp_path: Path) -> None:
        only = pd.DataFrame(
            [["ds", "sc", "cid"]],
            columns=["DATASET", "SERIES_CODE", "COUNTRY.ID"],
        )
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": only,
            "Country Groups": only,
            "Commodity Prices": only,
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "no data columns" in (result.error_message or "")

    def test_all_null_sentinels_is_an_error(
        self, tmp_path: Path
    ) -> None:
        frame = pd.DataFrame(
            [[None, None, None, 1.0]],
            columns=["DATASET", "SERIES_CODE", "COUNTRY.ID", "2025"],
        )
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": frame,
            "Country Groups": frame,
            "Commodity Prices": frame,
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "required column" in (result.error_message or "")
        assert read_raw("imf_weo", config.raw_dir) is None

    def test_one_sheet_all_null_sentinel_is_an_error(
        self, tmp_path: Path
    ) -> None:
        null_sentinel = _sentinel_frame(1.0)
        null_sentinel["DATASET"] = None
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": null_sentinel,
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "all-null required" in (result.error_message or "")
        assert "Countries" in (result.error_message or "")

    def test_all_null_data_column_fails_post_concat_check(
        self, tmp_path: Path
    ) -> None:
        frame = _sentinel_frame(None)  # sentinel ok, only data column null
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": frame,
            "Country Groups": frame,
            "Commodity Prices": frame,
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "no data columns" in (result.error_message or "")
        assert read_raw("imf_weo", config.raw_dir) is None

    def test_sheet_only_bool_column_stays_bool(self, tmp_path: Path) -> None:
        countries = _sentinel_frame(1.0)
        countries["ONLY_BOOL"] = True
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": countries,
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "success"
        df = read_raw("imf_weo", config.raw_dir)
        assert df is not None
        assert df["ONLY_BOOL"].dtype == object
        assert df["ONLY_BOOL"].iloc[0] is True
        assert df["ONLY_BOOL"].isna().sum() == 2

    def test_stringify_mixed_columns_handles_list_and_na(self) -> None:
        from data_pipeline.connectors.imf_weo import _stringify_mixed_columns

        df = pd.DataFrame({"c": pd.Series([2025, "FY2025/26", pd.NA, [1, 2]], dtype=object)})
        out = _stringify_mixed_columns(df)
        assert out["c"].tolist() == ["2025", "FY2025/26", None, "[1, 2]"]
        # All-list column (no text) is stringified too.
        lists = _stringify_mixed_columns(
            pd.DataFrame({"c": pd.Series([[1, 2], ["a"]], dtype=object)})
        )
        assert lists["c"].tolist() == ["[1, 2]", "['a']"]
        # ndarray cells count as non-scalar too.
        import numpy as np

        arrays = _stringify_mixed_columns(
            pd.DataFrame({"c": pd.Series([np.array([1, 2]), "x"], dtype=object)})
        )
        assert arrays["c"].tolist() == ["[1 2]", "x"]
        # Duplicate labels: conversion is positional, columns don't bleed.
        dup = pd.DataFrame(
            [[2025, 2025], ["FY2025/26", 999]], columns=["c", "c"]
        )
        out_dup = _stringify_mixed_columns(dup)
        assert out_dup.iloc[:, 0].tolist() == ["2025", "FY2025/26"]
        assert out_dup.iloc[:, 1].tolist() == [2025, 999]

    def test_derive_vintage_filename_variants(self) -> None:
        from data_pipeline.connectors.imf_weo import _derive_vintage

        assert _derive_vintage("https://x/WEOOct2026all.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/WEO_Oct2026all.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/WEO-Oct-2026.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/WEO.Oct2026all.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/WEO%20Oct2026.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/download.xlsx", ["October 2026 WEO"]) == "WEO_Oct2026"
        assert _derive_vintage("https://x/download.xlsx", ["Oct2026 WEO"]) == "WEO_Oct2026"
        assert _derive_vintage("https://x/download.xlsx", ["Countries"]) == "WEO_unknown"
        # Only the final path segment counts (not hostname/query/earlier dirs).
        assert _derive_vintage("https://weooct2026.example/download.xlsx", []) == "WEO_unknown"
        assert _derive_vintage("https://x/WEOApr2020/WEOOct2026all.xlsx", []) == "WEO_Oct2026"
        assert _derive_vintage("https://x/dl?next=WEOJan2019x.xlsx", []) == "WEO_unknown"
        # Invalid month in filename falls through to the sheet-title fallback.
        assert _derive_vintage("https://x/WEOFoo2026.xlsx", ["October 2026 WEO"]) == "WEO_Oct2026"
        # Non-WEO sheet titles don't count as a release title.
        assert _derive_vintage("https://x/download.xlsx", ["May 2026 data"]) == "WEO_unknown"
        # Document order, not full-month-first grouping, decides fallback.
        assert _derive_vintage(
            "https://x/download.xlsx",
            ["Oct2026 outlook and January 2020 archive edition of the WEO publication"],
        ) == "WEO_Oct2026"
        # Five-digit year and mid-word WEO don't match.
        assert _derive_vintage("https://x/WEOJan20265.xlsx", []) == "WEO_unknown"
        assert _derive_vintage("https://x/NOTWEOOct2026.xlsx", []) == "WEO_unknown"
        # Encoded slash in the filename survives segment-first splitting.
        assert _derive_vintage("https://x/WEO%2FOct2026.xlsx", []) == "WEO_Oct2026"
        # WEO-adjacent sheet-title match wins; invalid tokens are skipped.
        assert _derive_vintage(
            "https://x/download.xlsx", ["January 2020 data; October 2026 WEO"]
        ) == "WEO_Oct2026"
        assert _derive_vintage(
            "https://x/download.xlsx", ["Foo2026 Oct2026 WEO"]
        ) == "WEO_Oct2026"
        assert _derive_vintage("https://x/download.xlsx", ["WEOOct2026"]) == "WEO_Oct2026"
        # WEO sheet without a date is skipped for the next sheet; a
        # non-adjacent month falls back to the first candidate; an
        # unparseable URL falls back to searching the raw string.
        assert _derive_vintage(
            "https://x/download.xlsx", ["WEO notes", "October 2026 WEO"]
        ) == "WEO_Oct2026"
        assert _derive_vintage(
            "https://x/download.xlsx", ["May 2026 quarterly outlook document for the WEO"]
        ) == "WEO_May2026"
        assert _derive_vintage("https://[::1/WEOOct2026.xlsx", []) == "WEO_Oct2026"

    def test_non_excel_download_is_an_error_and_is_logged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _FakeResponse(b"<html>not excel</html>"),
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        result = fetch_imf_weo(config)

        assert result.status == "error"
        assert "not a valid Excel" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"

    def test_explicit_local_file_missing_or_directory_is_an_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: str, timeout: int | None = None, stream: bool = False) -> None:
            raise AssertionError("network must not be called for a bad local path")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fail_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        for bad_path in (tmp_path / "does-not-exist.xlsx", tmp_path):
            result = fetch_imf_weo(config, local_file=bad_path)
            assert result.status == "error"
            assert "not a regular file" in (result.error_message or "")
            assert str(bad_path) in (result.error_message or "")

    def test_local_file_str_path_and_unreadable_file(
        self, tmp_path: Path
    ) -> None:
        if hasattr(os, "geteuid") and os.geteuid() == 0:
            pytest.skip("chmod-unreadable test is meaningless as root")
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        # A plain str path is coerced to Path.
        ok = fetch_imf_weo(config, local_file=str(local))  # type: ignore[arg-type]
        assert ok.status == "success"

        local.chmod(0o000)
        try:
            result = fetch_imf_weo(config, local_file=local)
        finally:
            local.chmod(0o644)
        assert result.status == "error"
        assert "Could not read local WEO file" in (result.error_message or "")

    def test_record_fetch_failure_restores_prior_parquet_and_db(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info
        from data_pipeline.storage.metadata_db import record_fetch as real_record_fetch

        first = fetch_imf_weo(config, local_file=local)
        assert first.status == "success"
        final = config.raw_dir / "imf_weo.parquet"
        before = final.read_bytes()
        first_info = get_source_info(config.metadata_db, "imf")
        assert first_info is not None

        # Second fetch: different data, same vintage label. record_fetch
        # fails once (the success log), then delegates for the error log.
        local2 = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": _sentinel_frame(9.0),
            "Country Groups": _sentinel_frame(8.0),
            "Commodity Prices": _sentinel_frame(7.0),
        })
        calls = {"n": 0}

        def flaky_record_fetch(*args: object, **kwargs: object) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("db locked")
            real_record_fetch(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.record_fetch", flaky_record_fetch
        )
        second = fetch_imf_weo(config, local_file=local2)
        assert second.status == "error"
        assert final.read_bytes() == before  # prior parquet restored
        restored = get_source_info(config.metadata_db, "imf")
        assert restored is not None
        assert restored["checksum_sha256"] == first_info["checksum_sha256"]

    def test_record_fetch_failure_without_prior_leaves_nothing(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info
        from data_pipeline.storage.metadata_db import record_fetch as real_record_fetch
        from data_pipeline.storage.parquet_store import list_sources

        calls = {"n": 0}

        def flaky_record_fetch(*args: object, **kwargs: object) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise RuntimeError("db locked")
            real_record_fetch(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.record_fetch", flaky_record_fetch
        )
        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert not (config.raw_dir / "imf_weo.parquet").exists()
        assert list_sources(config.raw_dir) == []
        assert get_source_info(config.metadata_db, "imf") is None

    def test_replace_failure_preserves_prior_and_db(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info

        first = fetch_imf_weo(config, local_file=local)
        assert first.status == "success"
        final = config.raw_dir / "imf_weo.parquet"
        before = final.read_bytes()

        def failing_replace(*args: object, **kwargs: object) -> None:
            raise OSError("rename failed")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.os.replace", failing_replace)
        second = fetch_imf_weo(config, local_file=local)
        assert second.status == "error"
        assert final.read_bytes() == before
        info = get_source_info(config.metadata_db, "imf")
        assert info is not None
        assert info["checksum_sha256"] == first.checksum_sha256
        rows = _fetch_log_rows(config.metadata_db)
        assert [r[1] for r in rows] == ["success", "error"]

    def test_temp_path_directory_cleanup_does_not_mask_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        def fake_write_raw(df: object, tmp_source_id: str, raw_dir: Path) -> None:
            dest = raw_dir / f"{tmp_source_id}.parquet"
            dest.mkdir(parents=True)
            raise OSError("boom")

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.write_raw", fake_write_raw
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)  # must not raise
        assert result.status == "error"
        assert "boom" in (result.error_message or "")

    def test_list_sources_excludes_dotfile_temps(self, tmp_path: Path) -> None:
        import pandas as pd

        from data_pipeline.storage.parquet_store import list_sources, write_raw

        write_raw(pd.DataFrame({"a": [1]}), "real_source", tmp_path)
        write_raw(pd.DataFrame({"a": [2]}), ".real_source.tmp123", tmp_path)
        assert list_sources(tmp_path) == ["real_source"]

    def test_keyboard_interrupt_after_publish_restores_prior(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info
        from data_pipeline.storage.metadata_db import (
            record_source_version as real_record_source_version,
        )

        first = fetch_imf_weo(config, local_file=local)
        assert first.status == "success"
        final = config.raw_dir / "imf_weo.parquet"
        before = final.read_bytes()

        local2 = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "Countries": _sentinel_frame(9.0),
            "Country Groups": _sentinel_frame(8.0),
            "Commodity Prices": _sentinel_frame(7.0),
        })
        calls = {"n": 0}

        def interrupting_record(*args: object, **kwargs: object) -> None:
            calls["n"] += 1
            if calls["n"] == 1:
                raise KeyboardInterrupt
            real_record_source_version(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.record_source_version",
            interrupting_record,
        )
        with pytest.raises(KeyboardInterrupt):
            fetch_imf_weo(config, local_file=local2)
        # Compensation ran before re-raise: prior parquet bytes and DB
        # row restored, no temp/backup leftovers.
        assert final.read_bytes() == before
        info = get_source_info(config.metadata_db, "imf")
        assert info is not None
        assert info["checksum_sha256"] == first.checksum_sha256
        assert list(config.raw_dir.glob(".*.parquet")) == []

    def test_metadata_failure_publishes_no_parquet(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Corrupt metadata DB: storage must fail cleanly and atomically.
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        corrupt = tmp_path / "corrupt.db"
        corrupt.write_bytes(b"not a database")
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=corrupt,
            imf_weo_url="https://example.test/WEOOct2026all.xlsx",
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import list_sources, read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "Could not store" in (result.error_message or "")
        assert read_raw("imf_weo", config.raw_dir) is None
        assert list_sources(config.raw_dir) == []
        assert not (config.raw_dir / "imf_weo.parquet").exists()

    def test_prior_parquet_preserved_when_storage_fails(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        first = fetch_imf_weo(config, local_file=local)
        assert first.status == "success"
        final = config.raw_dir / "imf_weo.parquet"
        before = final.read_bytes()

        def failing_write(*args: object, **kwargs: object) -> None:
            raise OSError("disk full")

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.write_raw", failing_write
        )
        second = fetch_imf_weo(config, local_file=local)
        assert second.status == "error"
        assert "Could not store" in (second.error_message or "")
        assert final.read_bytes() == before
        # The storage-failure path is logged as a fetch error too.
        rows = _fetch_log_rows(config.metadata_db)
        assert [r[1] for r in rows] == ["success", "error"]

    def test_corrupt_db_on_download_error_still_returns_error_result(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # _error_result logging is best-effort: a corrupt DB must not
        # mask the original HTTP error by raising.
        corrupt = tmp_path / "corrupt.db"
        corrupt.write_bytes(b"not a database")
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _Fake404Response(url),
        )
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=corrupt,
            imf_weo_url="https://example.test/WEOOct2026all.xlsx",
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)  # must not raise DatabaseError
        assert result.status == "error"
        assert "HTTP 404" in (result.error_message or "")

    def test_oversize_download_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.MAX_DOWNLOAD_BYTES", 10
        )
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _FakeResponse(_make_weo_xlsx()),
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "size limit" in (result.error_message or "")
        assert len(_fetch_log_rows(config.metadata_db)) == 1

    def test_non_http_scheme_is_rejected_without_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: str, timeout: int | None = None, stream: bool = False) -> None:
            raise AssertionError("network must not be called for a bad scheme")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fail_get)
        config = _imf_config(tmp_path, url="ftp://example.test/WEOOct2026all.xlsx")

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "http(s)" in (result.error_message or "")

    def test_url_userinfo_is_not_logged_or_recorded(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _Fake404Response(url),
        )
        config = _imf_config(
            tmp_path, url="https://user:secret@example.test/WEOOct2026all.xlsx"
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "secret" not in (result.error_message or "")
        assert "example.test" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert rows and "secret" not in (rows[0][2] or "")

    def test_invalid_ipv6_url_is_an_error_not_an_exception(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: str, timeout: int | None = None, stream: bool = False) -> None:
            raise AssertionError("network must not be called for an invalid URL")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fail_get)
        config = _imf_config(
            tmp_path, url="https://user:secret@[::1/WEOOct2026all.xlsx"
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)  # must not raise ValueError
        assert result.status == "error"
        assert "invalid" in (result.error_message or "")
        assert "secret" not in (result.error_message or "")

    def test_userinfo_in_exception_text_is_scrubbed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Realistic404:
            status_code = 404

            def raise_for_status(self) -> None:
                raise requests.HTTPError(
                    "404 Client Error: Not Found for url: "
                    "https://user:secret@example.test/WEOOct2026all.xlsx",
                    response=self,
                )

            def close(self) -> None:
                pass

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _Realistic404(),
        )
        config = _imf_config(
            tmp_path, url="https://user:secret@example.test/WEOOct2026all.xlsx"
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "secret" not in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert rows and "secret" not in (rows[0][2] or "")

    def test_success_records_public_url_without_userinfo(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _FakeResponse(_make_weo_xlsx()),
        )
        config = _imf_config(
            tmp_path, url="https://user:secret@example.test/WEOOct2026all.xlsx"
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info

        result = fetch_imf_weo(config)
        assert result.status == "success"
        info = get_source_info(config.metadata_db, "imf")
        assert info is not None
        assert "secret" not in (info["url"] or "")
        assert "example.test" in (info["url"] or "")

    def test_public_url_invalid_port_scrubs_userinfo(self) -> None:
        from data_pipeline.connectors.imf_weo import _public_url

        out = _public_url("https://user:secret@example.test:99999/x.xlsx")
        assert "secret" not in out
        assert "example.test" in out

    def test_response_closed_and_empty_chunks_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        content = _make_weo_xlsx()

        class _ChunkyFake:
            closed = False

            def raise_for_status(self) -> None:
                pass

            def iter_content(self, chunk_size: int = 8192):
                yield b""
                yield content[:1024]
                yield b""
                yield content[1024:]

            def close(self) -> None:
                self.closed = True

        fake = _ChunkyFake()
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: fake,
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "success"
        assert fake.closed is True

    def test_midstream_error_returns_error_and_closes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _MidStreamFail:
            closed = False

            def raise_for_status(self) -> None:
                pass

            def iter_content(self, chunk_size: int = 8192):
                yield b"PK\x03\x04partial"
                raise requests.ConnectionError(
                    "dropped https://user:secret@example.test/x"
                )

            def close(self) -> None:
                self.closed = True

        fake = _MidStreamFail()
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: fake,
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "dropped" in (result.error_message or "")
        assert "secret" not in (result.error_message or "")
        assert fake.closed is True

    def test_timeout_returns_clear_error_and_logs(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_get(url: str, timeout: int | None = None, stream: bool = False) -> None:
            raise requests.Timeout("timed out")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "error"
        assert len(sleeps) == 2  # 3 attempts: Timeout is retryable
        assert "example.test" in (result.error_message or "")
        assert "timed out" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert "timed out" in (rows[0][2] or "")

    def test_distinct_error_response_is_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        other = _Fake404Response("https://example.test/other")

        class _MainResp:
            closed = False

            def raise_for_status(self) -> None:
                raise requests.HTTPError("404", response=other)

            def close(self) -> None:
                self.closed = True

        main_resp2 = _MainResp()
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=False: main_resp2,
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, sleep=lambda _: None, rng=random.Random(0))
        assert result.status == "error"
        assert main_resp2.closed is True
        assert other.closed is True

    def test_http_error_without_response_reports_unknown_status(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_get(url: str, timeout: int | None = None, stream: bool = False) -> None:
            raise requests.HTTPError("boom")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "HTTP unknown" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert "HTTP unknown" in (rows[0][2] or "")

    def test_corrupt_excel_after_pk_header_is_an_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _FakeResponse(b"PK\x03\x04garbage"),
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "Could not parse" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert "Could not parse" in (rows[0][2] or "")

    def test_only_cover_sheet_workbook_is_an_error(self, tmp_path: Path) -> None:
        local = _write_workbook(tmp_path / "WEOOct2026all.xlsx", {
            "October 2026 WEO": pd.DataFrame({"title": ["cover"]}),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.parquet_store import read_raw

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "Countries" in (result.error_message or "")
        assert read_raw("imf_weo", config.raw_dir) is None
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"

    def test_vintage_falls_back_to_cover_sheet_title(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _FakeResponse(_make_weo_xlsx()),
        )
        config = _imf_config(tmp_path, url="https://example.test/download.xlsx")

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "success"
        assert result.source_version == "WEO_Oct2026"

    def test_public_url_edge_cases(self) -> None:
        from data_pipeline.connectors.imf_weo import _public_url

        assert _public_url("WEOOct2026.xlsx") == "WEOOct2026.xlsx"
        assert _public_url("https://user:secret@[::1]:8080/x.xlsx") == (
            "https://[::1]:8080/x.xlsx"
        )
        assert _public_url(None) == "None"  # type: ignore[arg-type]

    def test_bytes_and_nonstring_urls_via_model_copy(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # model_copy(update=...) bypasses validation: fetch must decode
        # bytes or return a logged error, never raise TypeError.
        seen: dict[str, str] = {}

        def fake_get(url: str, timeout: int | None = None, stream: bool = False) -> _FakeResponse:
            seen["url"] = url
            return _FakeResponse(_make_weo_xlsx())

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        base = _imf_config(tmp_path)
        copied = base.model_copy(
            update={"imf_weo_url": b"https://example.test/WEOOct2026all.xlsx"}
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        ok = fetch_imf_weo(copied)
        assert ok.status == "success"
        assert seen["url"] == "https://example.test/WEOOct2026all.xlsx"

        bad_utf8 = base.model_copy(update={"imf_weo_url": b"\xff\xfe"})
        result = fetch_imf_weo(bad_utf8)  # must not raise
        assert result.status == "error"
        assert "UTF-8" in (result.error_message or "")

        non_string = base.model_copy(update={"imf_weo_url": 12345})
        result2 = fetch_imf_weo(non_string)  # must not raise
        assert result2.status == "error"
        assert "must be a string" in (result2.error_message or "")

    def test_raise_for_status_value_error_closes_response(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _BadStatus:
            closed = False

            def raise_for_status(self) -> None:
                raise ValueError("bad status line")

            def close(self) -> None:
                self.closed = True

        fake = _BadStatus()
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: fake,
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert fake.closed is True

    def test_text_chunk_is_an_error_and_closes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _TextChunkFake:
            closed = False

            def raise_for_status(self) -> None:
                pass

            def iter_content(self, chunk_size: int = 8192):
                yield "not bytes"

            def close(self) -> None:
                self.closed = True

        fake = _TextChunkFake()
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: fake,
        )
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "text chunk" in (result.error_message or "")
        assert fake.closed is True

    def test_local_file_oversize_is_rejected(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.MAX_DOWNLOAD_BYTES", 10
        )
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "error"
        assert "size limit" in (result.error_message or "")

    def test_link_failure_falls_back_to_copy_and_cleans_backup(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        first = fetch_imf_weo(config, local_file=local)
        assert first.status == "success"

        def failing_link(*args: object, **kwargs: object) -> None:
            raise OSError("hardlink not permitted")

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.os.link", failing_link)
        second = fetch_imf_weo(config, local_file=local)
        assert second.status == "success"
        leftovers = list(config.raw_dir.glob(".*.parquet"))
        assert leftovers == []

    def test_base_exception_cleans_temp_and_reraises(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "WEOOct2026all.xlsx"
        local.write_bytes(_make_weo_xlsx())
        config = _imf_config(tmp_path)

        def interrupting_write(df: object, tmp_source_id: str, raw_dir: Path) -> None:
            dest = raw_dir / f"{tmp_source_id}.parquet"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(b"partial")
            raise KeyboardInterrupt

        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.write_raw", interrupting_write
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        with pytest.raises(KeyboardInterrupt):
            fetch_imf_weo(config, local_file=local)
        assert list(config.raw_dir.glob("*.parquet")) == []

    def test_unknown_vintage_is_noted_in_metadata(self, tmp_path: Path) -> None:
        local = _write_workbook(tmp_path / "generic.xlsx", {
            "Countries": _sentinel_frame(1.0),
            "Country Groups": _sentinel_frame(2.0),
            "Commodity Prices": _sentinel_frame(3.0),
        })
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo
        from data_pipeline.storage.metadata_db import get_source_info

        result = fetch_imf_weo(config, local_file=local)
        assert result.status == "success"
        assert result.source_version == "WEO_unknown"
        info = get_source_info(config.metadata_db, "imf")
        assert info is not None
        assert "vintage could not be derived" in (info["notes"] or "")

    # ── Connect-phase retry (PLAN_EXTERNAL_FRAGILITY item 2) ──────

    def test_connect_403_single_attempt_and_logged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _StatusFake:
            status_code = 403

            def __init__(self) -> None:
                self.closed = False

            def raise_for_status(self) -> None:
                raise requests.HTTPError("403 Forbidden", response=self)

            def close(self) -> None:
                self.closed = True

        fakes: list[_StatusFake] = []

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            fake = _StatusFake()
            fakes.append(fake)
            return fake

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "error"
        assert "HTTP 403" in (result.error_message or "")
        assert len(fakes) == 1  # 403 is never retried
        assert fakes[0].closed is True
        assert sleeps == []
        rows = _fetch_log_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert "HTTP 403" in (rows[0][2] or "")

    def test_connect_5xx_then_success_closes_failed_attempt(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _UnavailableFake:
            status_code = 503

            def __init__(self) -> None:
                self.closed = False

            def raise_for_status(self) -> None:
                raise requests.HTTPError("503 Unavailable", response=self)

            def close(self) -> None:
                self.closed = True

        first = _UnavailableFake()
        calls = {"n": 0}

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            calls["n"] += 1
            if calls["n"] == 1:
                return first
            return _FakeResponse(_make_weo_xlsx())

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "success"
        assert result.records_fetched == 4
        assert calls["n"] == 2
        assert first.closed is True  # closed per failed attempt
        assert len(sleeps) == 1 and 0.5 <= sleeps[0] <= 1.5

    def test_connect_timeout_then_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls = {"n": 0}

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            calls["n"] += 1
            if calls["n"] == 1:
                raise requests.Timeout("timed out")
            return _FakeResponse(_make_weo_xlsx())

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "success"
        assert calls["n"] == 2 and len(sleeps) == 1

    def test_connect_retry_after_honoured(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _TooManyFake:
            status_code = 429
            headers = {"Retry-After": "3"}

            def __init__(self) -> None:
                self.closed = False

            def raise_for_status(self) -> None:
                raise requests.HTTPError("429 Too Many", response=self)

            def close(self) -> None:
                self.closed = True

        first = _TooManyFake()
        calls = {"n": 0}

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            calls["n"] += 1
            if calls["n"] == 1:
                return first
            return _FakeResponse(_make_weo_xlsx())

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "success"
        assert calls["n"] == 2
        assert first.closed is True
        assert sleeps == [3.0]

    def test_connect_exhaustion_closes_every_attempt(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _UnavailableFake:
            status_code = 500

            def __init__(self) -> None:
                self.closed = False

            def raise_for_status(self) -> None:
                raise requests.HTTPError("500 Error", response=self)

            def close(self) -> None:
                self.closed = True

        fakes: list[_UnavailableFake] = []

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            fake = _UnavailableFake()
            fakes.append(fake)
            return fake

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "error"
        assert "HTTP 500" in (result.error_message or "")
        assert len(fakes) == 3  # default: 3 total attempts
        assert all(f.closed for f in fakes)
        assert len(sleeps) == 2

    def test_midstream_failure_after_200_not_retried(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _MidStreamFail:
            closed = False

            def raise_for_status(self) -> None:
                pass

            def iter_content(self, chunk_size: int = 8192):
                yield b"PK\x03\x04partial"
                raise requests.ConnectionError("dropped mid-stream")

            def close(self) -> None:
                self.closed = True

        fake = _MidStreamFail()
        calls = {"n": 0}

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            calls["n"] += 1
            return fake

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "error"
        assert calls["n"] == 1  # content already consumed: no retry
        assert sleeps == []
        assert fake.closed is True

    def test_connect_value_error_not_retried(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _BadStatus:
            def __init__(self) -> None:
                self.closed = False

            def raise_for_status(self) -> None:
                raise ValueError("bad status line")

            def close(self) -> None:
                self.closed = True

        fakes: list[_BadStatus] = []

        def fake_get(url: str, timeout: int | None = None, stream: bool = False):
            fake = _BadStatus()
            fakes.append(fake)
            return fake

        monkeypatch.setattr("data_pipeline.connectors.imf_weo.requests.get", fake_get)
        config = _imf_config(tmp_path)

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        sleeps: list[float] = []
        result = fetch_imf_weo(
            config, sleep=sleeps.append, rng=random.Random(0)
        )
        assert result.status == "error"
        assert "bad status line" in (result.error_message or "")
        assert len(fakes) == 1
        assert fakes[0].closed is True
        assert sleeps == []

    def test_scrub_userinfo_delegates_to_scrub_secrets(self) -> None:
        from data_pipeline.connectors.imf_weo import _scrub_userinfo

        out = _scrub_userinfo(
            "https://user:pass@h.test/x?api_key=QUERYSECRET&subscription-key=SUBS"
            "&key=KEYSECRET&format=json"
        )
        assert "pass" not in out
        assert "QUERYSECRET" not in out
        assert "SUBS" not in out.replace("subscription-key", "")
        assert "KEYSECRET" not in out
        assert out == (
            "https://h.test/x?api_key=REDACTED"
            "&subscription-key=REDACTED&key=REDACTED&format=json"
        )

    def test_query_and_userinfo_secrets_not_logged_on_http_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.imf_weo.requests.get",
            lambda url, timeout=None, stream=True: _Fake404Response(url),
        )
        config = _imf_config(
            tmp_path,
            url="https://user:userinfo-secret@example.test/WEOOct2026all.xlsx"
            "?api_key=querysecret999",
        )

        from data_pipeline.connectors.imf_weo import fetch_imf_weo

        result = fetch_imf_weo(config)
        assert result.status == "error"
        assert "userinfo-secret" not in (result.error_message or "")
        assert "querysecret999" not in (result.error_message or "")
        assert "example.test" in (result.error_message or "")
        rows = _fetch_log_rows(config.metadata_db)
        assert rows and "userinfo-secret" not in (rows[0][2] or "")
        assert rows and "querysecret999" not in (rows[0][2] or "")


@pytest.mark.network
class TestIMFWEOConnector:
    """Tests for IMF WEO connector."""
    
    def test_auto_download_works(self):
        """IMF WEO should auto-download from the working URL."""
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            raw_dir.mkdir()
            
            config = PipelineConfig(
                raw_dir=raw_dir,
                aligned_dir=Path(tmpdir) / "aligned",
                cache_dir=Path(tmpdir) / "cache",
                metadata_db=Path(tmpdir) / "metadata.db",
            )
            
            from data_pipeline.connectors.imf_weo import DATA_SHEETS, fetch_imf_weo
            from data_pipeline.storage.metadata_db import get_source_info
            from data_pipeline.storage.parquet_store import read_raw

            result = fetch_imf_weo(config)
            # Live test (opt in with -m network): the configured IMF WEO
            # entire-dataset URL is reachable and yields real data rows
            # in a parquet that the pipeline itself can read back.
            assert result.status == "success"
            assert result.records_fetched > 0
            assert result.checksum_sha256 is not None
            assert len(result.checksum_sha256) == 64
            assert result.source_version is not None
            assert result.source_version.startswith("WEO_")
            assert result.source_version != "WEO_unknown"
            df = read_raw("imf_weo", config.raw_dir)
            assert df is not None and len(df) == result.records_fetched
            per_sheet = df["sheet_name"].value_counts()
            assert set(per_sheet.index) == set(DATA_SHEETS)
            for sheet in DATA_SHEETS:
                assert per_sheet.get(sheet, 0) > 0
            info = get_source_info(config.metadata_db, "imf")
            assert info is not None
            assert info["version"] == result.source_version
            assert info["checksum_sha256"] == result.checksum_sha256


class TestNasaEarthdataConnector:
    """Tests for NASA Earthdata connector."""
    
    def test_fetch_with_local_file(self):
        """Should process local NetCDF file."""
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            raw_dir.mkdir()
            
            # Create a dummy file
            dummy_file = raw_dir / "nasa_earthdata_merra2.nc"
            dummy_file.write_bytes(b"dummy content")
            
            config = PipelineConfig(
                raw_dir=raw_dir,
                aligned_dir=Path(tmpdir) / "aligned",
                cache_dir=Path(tmpdir) / "cache",
                metadata_db=Path(tmpdir) / "metadata.db",
            )
            
            from data_pipeline.connectors.nasa_earthdata import fetch_nasa_earthdata
            result = fetch_nasa_earthdata(config, dataset="merra2")
            assert result.status == "success"
            assert result.records_fetched == 1


@pytest.mark.network
class TestGapminderConnector:
    """Tests for Gapminder connector."""
    
    def test_auto_fetch_works(self):
        """Should fetch population data via World Bank."""
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            raw_dir.mkdir()
            
            config = PipelineConfig(
                raw_dir=raw_dir,
                aligned_dir=Path(tmpdir) / "aligned",
                cache_dir=Path(tmpdir) / "cache",
                metadata_db=Path(tmpdir) / "metadata.db",
            )
            init_db(config.metadata_db)
            
            from data_pipeline.connectors.gapminder import fetch_gapminder
            result = fetch_gapminder(config, indicator="population")
            assert result.status == "success"
            assert result.records_fetched > 0


@pytest.mark.network
class TestUNPopulationConnector:
    """Tests for UN Population connector."""
    
    def test_auto_fetch_works(self):
        """Should fetch population data via HDX."""
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            raw_dir.mkdir()
            
            config = PipelineConfig(
                raw_dir=raw_dir,
                aligned_dir=Path(tmpdir) / "aligned",
                cache_dir=Path(tmpdir) / "cache",
                metadata_db=Path(tmpdir) / "metadata.db",
            )
            init_db(config.metadata_db)
            
            from data_pipeline.connectors.un_population import fetch_un_population
            result = fetch_un_population(config)
            assert result.status == "success"
            assert result.records_fetched > 0


@pytest.mark.network
class TestUNIDOConnector:
    """Tests for UNIDO connector."""
    
    def test_auto_fetch_works(self):
        """Should fetch manufacturing data via World Bank."""
        with tempfile.TemporaryDirectory() as tmpdir:
            raw_dir = Path(tmpdir) / "raw"
            raw_dir.mkdir()
            
            config = PipelineConfig(
                raw_dir=raw_dir,
                aligned_dir=Path(tmpdir) / "aligned",
                cache_dir=Path(tmpdir) / "cache",
                metadata_db=Path(tmpdir) / "metadata.db",
            )
            init_db(config.metadata_db)
            
            from data_pipeline.connectors.unido import fetch_unido
            result = fetch_unido(config, indicator="manufacturing_value_added")
            assert result.status == "success"
            assert result.records_fetched > 0


class TestClimateTRACEConnector:
    """Tests for Climate TRACE connector."""
    
    def test_normalizer_exists(self):
        """Should have a normalizer registered."""
        assert "climate_trace" in NORMALIZER_REGISTRY
    
    def test_normalizer_handles_data(self):
        """Should normalize Climate TRACE data."""
        df = pd.DataFrame({
            "sector_name": ["Power", "Roads"],
            "subsector_name": ["Coal", "Passenger"],
            "jan._2026_total": [1000.0, 500.0],
            "prev._month": [900.0, 450.0],
            "jan._2025_total": [950.0, 480.0],
            "2026_ytd": [1000.0, 500.0],
            "2025_ytd": [950.0, 480.0],
            "2024_ytd": [900.0, 460.0],
            "2023_ytd": [850.0, 440.0],
            "2022_ytd": [800.0, 420.0],
            "source_id": ["climate_trace"] * 2,
            "source_variable": ["climate_trace_emissions"] * 2,
        })
        result = normalize_source(df, "climate_trace")
        assert "year" in result.columns
        assert "value" in result.columns
        assert "country_code" in result.columns


class TestEIAConnector:
    """Tests for EIA connector."""
    
    def test_normalizer_exists(self):
        """Should have a normalizer registered."""
        assert "eia_" in NORMALIZER_REGISTRY
    
    def test_normalizer_handles_string_values(self):
        """Should convert string values to numeric."""
        df = pd.DataFrame({
            "period": ["2020", "2020", "2021", "2021"],
            "msn": ["TOTCB", "TOTCB", "TOTCB", "TOTCB"],
            "seriesDescription": ["Total Energy"] * 4,
            "value": ["90.0", "100.0", "95.0", "105.0"],
            "unit": ["Quadrillion Btu"] * 4,
            "source_id": ["eia_total_energy"] * 4,
            "source_variable": ["total_energy"] * 4,
        })
        result = normalize_source(df, "eia_total_energy")
        assert "year" in result.columns
        assert "value" in result.columns
        # Should aggregate to 2 years
        assert len(result) == 2


class TestCarbonAtlasConnector:
    """Tests for Carbon Atlas connector."""
    
    def test_normalizer_exists(self):
        """Should have a normalizer registered."""
        assert "global_carbon_atlas" in NORMALIZER_REGISTRY
    
    def test_normalizer_aggregates_world(self):
        """Should aggregate to World total."""
        df = pd.DataFrame({
            "country": ["USA", "China", "India"],
            "year": [2020, 2020, 2020],
            "total": [5000.0, 10000.0, 2500.0],
            "source_id": ["global_carbon_atlas"] * 3,
            "source_variable": ["land_use_co2_flux"] * 3,
        })
        result = normalize_source(df, "global_carbon_atlas")
        assert len(result) == 1
        assert result["country_code"].iloc[0] == "World"
        assert result["value"].iloc[0] == pytest.approx(17500.0)


class TestOECDConnector:
    """Tests for OECD connector."""
    
    def test_normalizer_exists(self):
        """Should have a normalizer registered."""
        assert "oecd_" in NORMALIZER_REGISTRY
    
    def test_normalizer_maps_codes(self):
        """Should map REF_AREA codes to ISO3."""
        df = pd.DataFrame({
            "REF_AREA": ["0", "12", "37"],
            "TIME_PERIOD": ["70", "71", "72"],
            "OBS_VALUE": [1000.0, 2000.0, 3000.0],
            "source_id": ["oecd_sna_table4"] * 3,
            "source_variable": ["sna_table4"] * 3,
        })
        result = normalize_source(df, "oecd_sna_table4")
        assert result["country_code"].tolist() == ["AUS", "DEU", "USA"]
        assert result["year"].tolist() == [2019, 2020, 2021]
