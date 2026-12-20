"""Offline (mocked-network) tests for connectors with live network tests.

Counterparts to the 20 ``@pytest.mark.network`` tests (19 new here plus the
pre-existing IMF WEO unit tests in test_remaining_connectors.py) in
test_connectors.py, test_edgar.py, test_ihme_hmd_gapminder.py, test_owid.py
and test_remaining_connectors*.py: the live versions stay network-marked,
these run by default with fakes at the requests / fetch_with_cache boundary
asserting parsed records, raw-parquet read-back, and error logging on a
fresh metadata DB (no explicit init_db, per the ensure-init contract).
"""

from __future__ import annotations

import hashlib
import io
import json
import os
import sqlite3
import zipfile
from pathlib import Path
from typing import ClassVar

import pandas as pd
import pytest
import requests

from data_pipeline.config import PipelineConfig
from data_pipeline.storage.parquet_store import read_raw


def _config(tmp_path: Path, **kwargs: object) -> PipelineConfig:
    return PipelineConfig(
        raw_dir=tmp_path / "raw",
        aligned_dir=tmp_path / "aligned",
        cache_dir=tmp_path / "cache",
        metadata_db=tmp_path / "metadata.db",
        **kwargs,  # type: ignore[arg-type]
    )


def _fetch_rows(db_path: Path) -> list[tuple]:
    conn = sqlite3.connect(str(db_path))
    try:
        return conn.execute(
            "SELECT source_id, status, error_message FROM fetch_log ORDER BY id"
        ).fetchall()
    finally:
        conn.close()


class _FakeResponse:
    def __init__(self, json_data: object = None, content: bytes = b"") -> None:
        self._json_data = json_data
        self.content = content

    def raise_for_status(self) -> None:
        pass

    def json(self) -> object:
        return self._json_data

    def close(self) -> None:
        pass


def _fake_cache(monkeypatch: pytest.MonkeyPatch, module: str, content: bytes) -> None:
    def fake(url: object = None, **kwargs: object) -> tuple[bytes, str, bool]:
        return content, hashlib.sha256(content).hexdigest(), False

    monkeypatch.setattr(f"data_pipeline.connectors.{module}.fetch_with_cache", fake)


def _wb_payload(records: list[dict]) -> bytes:
    return json.dumps([{"page": 1, "pages": 1, "name": "test-indicator"}, records]).encode()


class TestWorldBankOffline:
    def test_fetch_indicator_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_cache(monkeypatch, "world_bank", _wb_payload([
            {"countryiso3code": "USA", "date": "2020", "value": "100"},
            {"countryiso3code": "USA", "date": "2021", "value": None},
            {"countryiso3code": "USA", "date": "2022", "value": "300"},
        ]))
        from data_pipeline.connectors.world_bank import fetch_indicator

        result = fetch_indicator("SP.POP.TOTL", _config(tmp_path))
        assert result.status == "success"
        assert result.records_fetched == 2  # null-value row dropped
        df = read_raw("world_bank_SP.POP.TOTL", tmp_path / "raw")
        assert df is not None and len(df) == 2
        assert set(df["date"]) == {2020, 2022}
        assert set(df["value"]) == {100, 300}

    def test_fetch_all_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_cache(monkeypatch, "world_bank", _wb_payload([
            {"countryiso3code": "USA", "date": "2020", "value": "100"},
        ]))
        from data_pipeline.connectors.world_bank import INDICATORS, fetch_all

        results = fetch_all(_config(tmp_path))
        assert len(results) == len(INDICATORS)
        assert all(r.status == "success" for r in results)
        assert {r.source_id for r in results} == {
            f"world_bank_{code}" for code in INDICATORS.values()
        }

    def test_fetch_indicator_error_is_logged(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def failing(url: object = None, **kwargs: object) -> tuple[bytes, str, bool]:
            raise requests.ConnectionError("down")

        monkeypatch.setattr(
            "data_pipeline.connectors.world_bank.fetch_with_cache", failing
        )
        from data_pipeline.connectors.world_bank import fetch_indicator

        config = _config(tmp_path)
        result = fetch_indicator("SP.POP.TOTL", config)
        assert result.status == "error"
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"


class TestNoaaOffline:
    def test_annual_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        text = "# comment\n2020 414.2 0.1\n2021 416.5 0.1\nbad 1 2\n"
        _fake_cache(monkeypatch, "noaa", text.encode())
        from data_pipeline.connectors.noaa import fetch_noaa_co2

        result = fetch_noaa_co2(_config(tmp_path))
        assert result.status == "success"
        assert result.records_fetched == 2
        df = read_raw("noaa_co2_annual", tmp_path / "raw")
        assert df is not None and set(df["year"]) == {2020, 2021}
        assert set(df["co2_ppm"]) == {414.2, 416.5}


class TestGcpOffline:
    # Real GCB flat-file header (verified against Zenodo record 14106218).
    CSV = (
        '"Country","ISO 3166-1 alpha-3","UN M49","Year","Total"\n'
        '"United States","USA",840,2020,5000\n'
        '"China","CHN",156,2020,10000\n'
    )

    def test_success_and_country_filter(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "gcp", self.CSV.encode())
        from data_pipeline.connectors.gcp import fetch_gcp

        config = _config(tmp_path)
        result = fetch_gcp(config)
        assert result.status == "success" and result.records_fetched == 2
        unfiltered = read_raw("gcp_fossil_co2", tmp_path / "raw")
        assert unfiltered is not None
        assert set(unfiltered["country_code"]) == {"USA", "CHN"}  # not UNK

        filtered = fetch_gcp(config, country="USA")
        assert filtered.status == "success" and filtered.records_fetched == 1
        df = read_raw("gcp_fossil_co2", tmp_path / "raw")
        assert df is not None and df["country_code"].tolist() == ["USA"]

    def test_unexpected_columns_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "gcp", b"foo,bar\n1,2\n")
        from data_pipeline.connectors.gcp import fetch_gcp

        config = _config(tmp_path)
        result = fetch_gcp(config)
        assert result.status == "error"
        assert "expected columns" in (result.error_message or "")


class TestFredOffline:
    PAYLOAD: ClassVar[dict] = {"observations": [
        {"date": "2020-01-01", "value": "100.5"},
        {"date": "2021-01-01", "value": "200.5"},
        {"date": "2022-01-01", "value": "."},
    ]}

    def test_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        calls: list[dict] = []

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> _FakeResponse:
            calls.append(params or {})
            return _FakeResponse(self.PAYLOAD)

        monkeypatch.setattr("data_pipeline.connectors.fred.requests.get", fake_get)
        from data_pipeline.connectors.fred import fetch_fred_series

        config = _config(tmp_path, fred_api_key="test-key")
        result = fetch_fred_series(config, series_key="gdp_deflator")
        assert result.status == "success"
        assert result.records_fetched == 2  # "." observation coerced away
        assert len(calls) == 1  # exactly one request (no duplicate fetch)
        assert calls[0]["series_id"] == "GDPDEF"
        assert calls[0]["api_key"] == "test-key"
        df = read_raw("fred_GDPDEF", tmp_path / "raw")
        assert df is not None and set(df["year"]) == {2020, 2021}
        assert set(df["value"]) == {100.5, 200.5}

    def test_missing_api_key_no_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("FRED_API_KEY", raising=False)

        def fail_get(url: object, **kwargs: object) -> None:
            raise AssertionError("network must not be called without a key")

        monkeypatch.setattr("data_pipeline.connectors.fred.requests.get", fail_get)
        from data_pipeline.connectors.fred import fetch_fred_series

        result = fetch_fred_series(_config(tmp_path), series_key="cpi")
        assert result.status == "error"
        assert "FRED_API_KEY" in (result.error_message or "")

    def test_fetch_all_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        seen_series: list[str] = []

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> _FakeResponse:
            seen_series.append((params or {})["series_id"])
            return _FakeResponse(self.PAYLOAD)

        monkeypatch.setattr("data_pipeline.connectors.fred.requests.get", fake_get)
        from data_pipeline.connectors.fred import SERIES, fetch_all

        results = fetch_all(_config(tmp_path, fred_api_key="test-key"))
        assert len(results) == len(SERIES)
        assert all(r.status == "success" for r in results)
        assert seen_series == list(SERIES.values())  # one call per series

    def test_error_message_scrubs_api_key_from_result_and_log(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret = "fred-secret-123"

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> None:
            raise requests.ConnectionError(
                "HTTPSConnectionPool(host='api.stlouisfed.org', port=443): "
                "Max retries exceeded with url: "
                "/fred/series/observations?series_id=GDPDEF"
                f"&api_key={secret}&file_type=json "
                "(Caused by NewConnectionError)"
            )

        monkeypatch.setattr("data_pipeline.connectors.fred.requests.get", fake_get)
        from data_pipeline.connectors.fred import fetch_fred_series

        config = _config(tmp_path, fred_api_key=secret)
        result = fetch_fred_series(config, series_key="gdp_deflator")
        assert result.status == "error"
        assert secret not in (result.error_message or "")
        assert "api_key=REDACTED" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert secret not in (rows[0][2] or "")
        assert "api_key=REDACTED" in (rows[0][2] or "")


class TestEiaOffline:
    def test_error_message_scrubs_api_key_from_result_and_log(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        secret = "eia-secret-456"

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> None:
            raise requests.ConnectionError(
                "HTTPSConnectionPool(host='api.eia.gov', port=443): "
                "Max retries exceeded with url: "
                f"https://user:pass@api.eia.gov/v2/total-energy/data"
                f"?api_key={secret}&frequency=annual "
                "(Caused by NewConnectionError)"
            )

        monkeypatch.setattr("data_pipeline.connectors.eia.requests.get", fake_get)
        from data_pipeline.connectors.eia import fetch_eia

        config = _config(tmp_path, eia_api_key=secret)
        result = fetch_eia(config, route="total_energy")
        assert result.status == "error"
        assert secret not in (result.error_message or "")
        assert "pass@" not in (result.error_message or "")
        assert "api_key=REDACTED" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert secret not in (rows[0][2] or "")
        assert "api_key=REDACTED" in (rows[0][2] or "")


class TestEdgarOffline:
    def _zip_xlsx_real_layout(self) -> bytes:
        # Mimics the real EDGAR workbook: citations sheet first, data
        # sheet ("TOTALS BY COUNTRY") with preamble rows, header at row 9.
        xlsx_buf = io.BytesIO()
        cols = [
            "IPCC_annex", "C_group_IM24_sh", "Country_code_A3",
            "Name", "Substance", "Y_2020",
        ]
        rows: list[list] = [[None] * len(cols) for _ in range(9)]
        rows[0] = [
            "Content:", "Emissions by country and main source category",
            None, None, None, None,
        ]
        rows[2][0] = "Name"  # preamble cell must not hijack header detection
        rows.append(cols)
        rows.append(["Non-Annex_I", "Rest Central America", "ABW", "Aruba", "CO2", 25.0])
        rows.append(["Non-Annex_I", "India +", "AFG", "Afghanistan", "CO2", 1732.0])
        with pd.ExcelWriter(xlsx_buf, engine="openpyxl") as writer:
            pd.DataFrame({"Conditions": ["© European Union 2025 ..."]}).to_excel(
                writer, sheet_name="Citations and references", index=False
            )
            pd.DataFrame(rows).to_excel(
                writer, sheet_name="TOTALS BY COUNTRY", index=False, header=False
            )
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("IEA_EDGAR_CO2_1970_2024.xlsx", xlsx_buf.getvalue())
            zf.writestr("_readme.html", "<html>readme</html>")
        return buf.getvalue()

    def test_co2_success_from_real_layout_xlsx(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "edgar", self._zip_xlsx_real_layout())
        from data_pipeline.connectors.edgar import fetch_edgar

        result = fetch_edgar(_config(tmp_path), gas="co2")
        assert result.status == "success"
        assert result.records_fetched == 2
        df = read_raw("edgar_co2", tmp_path / "raw")
        assert df is not None and set(df["name"]) == {"Aruba", "Afghanistan"}
        assert "© European Union" not in str(df.to_numpy().tolist())

    def test_empty_zip_is_logged_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("_readme.html", "<html>readme</html>")
        _fake_cache(monkeypatch, "edgar", buf.getvalue())
        from data_pipeline.connectors.edgar import fetch_edgar

        config = _config(tmp_path)
        result = fetch_edgar(config, gas="co2")
        assert result.status == "error"
        assert "No Excel or CSV" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"

    def test_unknown_gas_no_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("cache/network must not be called")

        monkeypatch.setattr("data_pipeline.connectors.edgar.fetch_with_cache", fail_cache)
        from data_pipeline.connectors.edgar import fetch_edgar

        result = fetch_edgar(_config(tmp_path), gas="unknown")
        assert result.status == "error"
        assert "Unknown gas" in (result.error_message or "")

    def test_bad_zip_with_corrupt_db_still_returns_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "edgar", b"not a zip")
        corrupt = tmp_path / "corrupt.db"
        corrupt.write_bytes(b"not a database")
        config = PipelineConfig(
            raw_dir=tmp_path / "raw",
            aligned_dir=tmp_path / "aligned",
            cache_dir=tmp_path / "cache",
            metadata_db=corrupt,
            imf_weo_url="https://example.test/x.xlsx",
        )
        from data_pipeline.connectors.edgar import fetch_edgar

        result = fetch_edgar(config, gas="co2")  # must not raise DatabaseError
        assert result.status == "error"
        assert "Could not parse" in (result.error_message or "")

    def test_bad_zip_is_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_cache(monkeypatch, "edgar", b"not a zip")
        from data_pipeline.connectors.edgar import fetch_edgar

        config = _config(tmp_path)
        result = fetch_edgar(config, gas="co2")
        assert result.status == "error"
        assert "Could not parse" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"


def _owid_indicator_payload() -> dict:
    # Real shape (verified against api.ourworldindata.org): parallel
    # arrays of equal length; entities are int IDs repeated per year.
    return {
        "values": [1.0, 2.0, 3.0, 4.0],
        "years": [2020, 2021, 2020, 2021],
        "entities": [28, 28, 211, 211],
    }


def _owid_fake_get(url: str, timeout: object = None) -> _FakeResponse:
    if url.endswith(".metadata.json"):
        return _FakeResponse({"dimensions": {"entities": {"values": [
            {"id": 28, "name": "Bangladesh", "code": "BGD"},
            {"id": 211, "name": "Maldives", "code": "MDV"},
        ]}}})
    return _FakeResponse(_owid_indicator_payload())


class TestIhmeHmdOffline:
    def test_ihme_success_maps_entities_years(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.ihme_gbd.requests.get", _owid_fake_get
        )
        from data_pipeline.connectors.ihme_gbd import fetch_ihme_gbd

        result = fetch_ihme_gbd(_config(tmp_path), indicator="dalys")
        assert result.status == "success"
        assert result.records_fetched == 4
        df = read_raw("ihme_gbd_dalys", tmp_path / "raw")
        assert df is not None
        pairs = {(r.entity, r.year, r.value) for r in df.itertuples()}
        assert pairs == {
            ("Bangladesh", 2020, 1.0), ("Bangladesh", 2021, 2.0),
            ("Maldives", 2020, 3.0), ("Maldives", 2021, 4.0),
        }

    def test_ihme_unknown_entity_ids_fall_back_to_str(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fake_get(url: str, timeout: object = None) -> _FakeResponse:
            if url.endswith(".metadata.json"):
                return _FakeResponse({"dimensions": {"entities": {"values": [
                    {"id": 28, "name": "Bangladesh", "code": "BGD"},
                ]}}})
            return _FakeResponse({
                "values": [1.0, 2.0], "years": [2020, 2020], "entities": [28, 999],
            })

        monkeypatch.setattr("data_pipeline.connectors.ihme_gbd.requests.get", fake_get)
        from data_pipeline.connectors.ihme_gbd import fetch_ihme_gbd

        result = fetch_ihme_gbd(_config(tmp_path), indicator="dalys")
        assert result.status == "success"  # mixed str/int labels must not crash write
        df = read_raw("ihme_gbd_dalys", tmp_path / "raw")
        assert df is not None and set(df["entity"]) == {"Bangladesh", "999"}

    def test_ihme_bad_metadata_degrades_to_ids(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        class _Meta404(_FakeResponse):
            def raise_for_status(self) -> None:
                raise requests.HTTPError("404", response=None)

        def fake_get(url: str, timeout: object = None) -> _FakeResponse:
            if url.endswith(".metadata.json"):
                return _Meta404()
            return _FakeResponse(_owid_indicator_payload())

        monkeypatch.setattr("data_pipeline.connectors.ihme_gbd.requests.get", fake_get)
        from data_pipeline.connectors.ihme_gbd import fetch_ihme_gbd

        result = fetch_ihme_gbd(_config(tmp_path), indicator="dalys")
        assert result.status == "success"
        assert result.records_fetched == 4
        df = read_raw("ihme_gbd_dalys", tmp_path / "raw")
        assert df is not None and set(df["entity"]) == {"28", "211"}

    def test_ihme_unknown_indicator_no_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: object, **kwargs: object) -> None:
            raise AssertionError("network must not be called")

        monkeypatch.setattr("data_pipeline.connectors.ihme_gbd.requests.get", fail_get)
        from data_pipeline.connectors.ihme_gbd import fetch_ihme_gbd

        result = fetch_ihme_gbd(_config(tmp_path), indicator="unknown")
        assert result.status == "error"

    def test_hmd_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.hmd.requests.get", _owid_fake_get
        )
        from data_pipeline.connectors.hmd import fetch_hmd

        result = fetch_hmd(_config(tmp_path), indicator="life_expectancy")
        assert result.status == "success"
        assert result.records_fetched == 4
        df = read_raw("hmd_life_expectancy", tmp_path / "raw")
        assert df is not None
        assert set(df["entity"]) == {"Bangladesh", "Maldives"}
        assert set(df["value"]) == {1.0, 2.0, 3.0, 4.0}


class TestGapminderUnidoOffline:
    def _wb_records(self) -> list:
        return [{"page": 1, "name": "x"}, [
            {"countryiso3code": "USA", "date": "2020", "value": "331"},
            {"countryiso3code": "USA", "date": "2021", "value": "332"},
        ]]

    def test_gapminder_success(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.gapminder.requests.get",
            lambda url, params=None, timeout=None: _FakeResponse(self._wb_records()),
        )
        from data_pipeline.connectors.gapminder import fetch_gapminder

        result = fetch_gapminder(_config(tmp_path), indicator="population")
        assert result.status == "success"
        assert result.records_fetched == 2
        df = read_raw("gapminder_population", tmp_path / "raw")
        assert df is not None and set(df["year"]) == {2020, 2021}
        assert set(df["country_code"]) == {"USA"}

    def test_unido_success_extracts_indicator_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = [{"page": 1, "name": "x"}, [{
            "countryiso3code": "DEU", "date": "2020", "value": "700",
            "indicator": {"id": "NV.IND.MANF.KD", "value": "Manufacturing"},
        }]]
        monkeypatch.setattr(
            "data_pipeline.connectors.unido.requests.get",
            lambda url, params=None, timeout=None: _FakeResponse(payload),
        )
        from data_pipeline.connectors.unido import fetch_unido

        result = fetch_unido(
            _config(tmp_path), indicator="manufacturing_value_added"
        )
        assert result.status == "success"
        assert result.records_fetched == 1
        df = read_raw("unido_manufacturing_value_added", tmp_path / "raw")
        assert df is not None and df["indicator_name"].iloc[0] == "Manufacturing"


class TestOwidOffline:
    RESULTS: ClassVar[list] = [
        {"title": "Primary energy", "indicator_id": 11,
         "metadata": {"parquet_url": "https://example.test/data.parquet",
                      "column": "primary_energy"}},
        {"title": "Other", "indicator_id": 12, "metadata": {}},
        {"title": "Third", "indicator_id": 13, "metadata": {}},
    ]

    def test_search_returns_results_and_limit(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        seen: dict[str, object] = {}

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> _FakeResponse:
            seen["params"] = params
            return _FakeResponse({"results": self.RESULTS})

        monkeypatch.setattr("data_pipeline.connectors.owid.requests.get", fake_get)
        from data_pipeline.connectors.owid import search_owid

        results = search_owid("primary energy", limit=2)
        assert len(results) == 2
        assert results[0]["title"] == "Primary energy"
        assert results[0]["metadata"]["parquet_url"]
        assert all("indicator_id" in r for r in results)
        assert seen["params"] == {"q": "primary energy", "kind": "indicator"}

    def test_fetch_owid_search_downloads_parquet_and_filters_world(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        parquet_buf = io.BytesIO()
        pd.DataFrame({
            "country": ["World", "USA", "World"],
            "year": [2020, 2020, 2021],
            "primary_energy": [100.0, 200.0, 110.0],
        }).to_parquet(parquet_buf, index=False)
        parquet_bytes = parquet_buf.getvalue()

        def fake_get(url: str, params: dict | None = None, timeout: object = None) -> _FakeResponse:
            if params and "q" in params:
                return _FakeResponse({"results": self.RESULTS})
            return _FakeResponse(content=parquet_bytes)

        monkeypatch.setattr("data_pipeline.connectors.owid.requests.get", fake_get)
        from data_pipeline.connectors.owid import fetch_owid_search

        result = fetch_owid_search(_config(tmp_path), search_key="primary_energy")
        assert result.status == "success"
        assert result.records_fetched == 2  # World rows only
        df = read_raw("owid_search_primary_energy", tmp_path / "raw")
        assert df is not None and set(df["country_code"]) == {"World"}


class TestUnPopulationOffline:
    def _xlsx(self) -> bytes:
        buf = io.BytesIO()
        with pd.ExcelWriter(buf, engine="openpyxl") as writer:
            pd.DataFrame({
                "country": ["USA", "CHN"], "year": [2020, 2020], "population": [1, 2],
            }).to_excel(writer, index=False)
        return buf.getvalue()

    def test_success_via_hdx_metadata(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        calls: list[str] = []

        def fake_get(url: str, timeout: object = None, stream: bool = False) -> _FakeResponse:
            calls.append(url)
            if "download_metadata" in url:
                return _FakeResponse({"download_url": "https://example.test/wpp.xlsx"})
            return _FakeResponse(content=self._xlsx())

        monkeypatch.setattr("data_pipeline.connectors.un_population.requests.get", fake_get)
        from data_pipeline.connectors.un_population import fetch_un_population

        result = fetch_un_population(_config(tmp_path))
        assert result.status == "success"
        assert result.records_fetched == 2
        assert len(calls) == 2
        assert calls[1] == "https://example.test/wpp.xlsx"
        assert read_raw("un_population", tmp_path / "raw") is not None

    def test_missing_download_url_is_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.un_population.requests.get",
            lambda url, timeout=None, stream=False: _FakeResponse({}),
        )
        from data_pipeline.connectors.un_population import fetch_un_population

        result = fetch_un_population(_config(tmp_path))
        assert result.status == "error"
        assert "download URL" in (result.error_message or "")


def _berkeley_text() -> str:
    return "\n".join([
        "% This file contains a detailed summary of the changes in Earth's",
        "% Global Average Temperature Anomaly with Sea Ice Temperature "
        "Inferred from Air Temperatures",
        "% Year, Month,  Anomaly, Unc.,   Anomaly, Unc.,   Anomaly, Unc.,"
        "   Anomaly, Unc.,   Anomaly, Unc.",
        "  2020     1     1.200  0.050       NaN    NaN       NaN    NaN"
        "       NaN    NaN       NaN    NaN",
        "  2020     2     1.300  0.060     1.250  0.045       NaN    NaN"
        "       NaN    NaN       NaN    NaN",
        "  2020     3     1.400  0.070     1.300  0.040     1.100  0.030"
        "       NaN    NaN       NaN    NaN",
        "% Global Average Temperature Anomaly with Sea Ice Temperature "
        "Inferred from Water Temperatures",
        "  2020     1     1.100  0.040       NaN    NaN       NaN    NaN"
        "       NaN    NaN       NaN    NaN",
        "  2021     1     1.500  0.080     1.450  0.050     1.200  0.035"
        "     1.000  0.025     0.900  0.020",
    ]) + "\n"


def _climate_watch_csv() -> str:
    return (
        "ISO,Country,Data source,Sector,Gas,Unit,2021,2020,2019\n"
        "USA,United States,Climate Watch,Energy,CO2,MtCO₂e,100.5,N/A,-0.5\n"
        "WORLD,World,PIK,Total including LULUCF,All GHG,MtCO₂e,N/A,200.25,300\n"
        "USA.GA,Georgia,US,Transportation,CH4,MtCO₂e,10,20.5,N/A\n"
        "GEO,Georgia,Climate Watch,Agriculture,N2O,MtCO₂e,N/A,N/A,-3\n"
    )


def _climate_watch_sources_csv() -> str:
    return (
        "Source,Property,Value\n"
        "historical_emissions_climate_watch,Summary of License,"
        "Creative Commons Attribution-NonCommercial 4.0 International\n"
        "historical_emissions_climate_watch,Link to License or Terms of Service,"
        "https://creativecommons.org/licenses/by/4.0/\n"
    )


def _climate_watch_zip() -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(
            "historical_emissions.csv",
            b"\xef\xbb\xbf" + _climate_watch_csv().encode("utf-8"),
        )
        zf.writestr(
            "sources.csv",
            b"\xef\xbb\xbf" + _climate_watch_sources_csv().encode("utf-8"),
        )
    return buf.getvalue()


class TestManualConnectorsOffline:
    def test_berkeley_local_file_success(self, tmp_path: Path) -> None:
        local = tmp_path / "Land_and_Ocean_complete.txt"
        text = _berkeley_text()
        local.write_text(text, encoding="utf-8")
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        config = _config(tmp_path)
        result = fetch_berkeley_earth(config, local_file=local)
        assert result.status == "success"
        assert result.records_fetched == 5
        expected_sha = hashlib.sha256(text.encode("utf-8")).hexdigest()
        assert result.checksum_sha256 == expected_sha
        assert result.source_version == "land_and_ocean_complete"
        df = read_raw("berkeley_earth", tmp_path / "raw")
        assert df is not None and len(df) == 5
        assert list(df.columns) == [
            "year", "month", "anomaly", "uncertainty",
            "annual_anomaly", "annual_uncertainty",
            "five_year_anomaly", "five_year_uncertainty",
            "ten_year_anomaly", "ten_year_uncertainty",
            "twenty_year_anomaly", "twenty_year_uncertainty",
            "sea_ice_method", "source_id", "source_variable", "unit",
        ]
        first = df.iloc[0]
        assert (first["year"], first["month"]) == (2020, 1)
        assert first["anomaly"] == pytest.approx(1.2)
        assert first["uncertainty"] == pytest.approx(0.05)
        assert pd.isna(first["annual_anomaly"])
        assert df.iloc[1]["annual_anomaly"] == pytest.approx(1.25)
        assert df.iloc[2]["five_year_anomaly"] == pytest.approx(1.1)
        assert df.iloc[4]["twenty_year_anomaly"] == pytest.approx(0.9)
        assert df["sea_ice_method"].tolist() == [
            "air", "air", "air", "water", "water",
        ]
        assert set(df["source_id"]) == {"berkeley_earth"}
        assert set(df["source_variable"]) == {"temperature_anomaly"}
        assert set(df["unit"]) == {"degC_anomaly"}
        assert _fetch_rows(config.metadata_db) == [
            ("berkeley_earth", "success", None)
        ]
        conn = sqlite3.connect(str(config.metadata_db))
        try:
            row = conn.execute(
                "SELECT version, checksum_sha256, records_fetched, url, format "
                "FROM source_versions WHERE source_id = 'berkeley_earth'"
            ).fetchone()
        finally:
            conn.close()
        assert row == (
            "land_and_ocean_complete", expected_sha, 5, str(local), "txt",
        )

    def test_berkeley_default_local_file_preferred_over_download(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        raw_dir = tmp_path / "raw"
        raw_dir.mkdir()
        (raw_dir / "berkeley_earth_land_and_ocean_complete.txt").write_text(
            _berkeley_text(), encoding="utf-8"
        )

        def fail_download(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("fetch_with_cache must not be called")

        monkeypatch.setattr(
            "data_pipeline.connectors.berkeley_earth.fetch_with_cache",
            fail_download,
        )
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        result = fetch_berkeley_earth(_config(tmp_path))
        assert result.status == "success"
        assert result.records_fetched == 5
        assert result.cache_hit is False

    def test_berkeley_auto_download_when_no_local_file(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        content = _berkeley_text().encode("utf-8")
        sha = hashlib.sha256(content).hexdigest()
        seen: dict[str, object] = {}

        def fake_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            seen.update(kwargs)
            return content, sha, True

        monkeypatch.setattr(
            "data_pipeline.connectors.berkeley_earth.fetch_with_cache",
            fake_cache,
        )
        from data_pipeline.connectors.berkeley_earth import (
            DATA_URL,
            fetch_berkeley_earth,
        )

        config = _config(tmp_path)
        result = fetch_berkeley_earth(config)
        assert result.status == "success"
        assert result.records_fetched == 5
        assert result.checksum_sha256 == sha
        assert result.cache_hit is True
        assert seen == {
            "url": DATA_URL,
            "cache_dir": config.cache_dir,
            "source_id": "berkeley_earth",
            "ttl_days": config.cache_ttl_days,
            "timeout": config.request_timeout_seconds,
        }
        assert read_raw("berkeley_earth", tmp_path / "raw") is not None
        assert _fetch_rows(config.metadata_db) == [
            ("berkeley_earth", "success", None)
        ]

    def test_berkeley_missing_explicit_file_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_download(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("explicit missing local file must not download")

        monkeypatch.setattr(
            "data_pipeline.connectors.berkeley_earth.fetch_with_cache",
            fail_download,
        )
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        config = _config(tmp_path)
        absent = tmp_path / "absent.txt"
        result = fetch_berkeley_earth(config, local_file=absent)
        assert result.status == "skipped"
        assert str(absent) in (result.error_message or "")
        directory_result = fetch_berkeley_earth(config, local_file=tmp_path)
        assert directory_result.status == "skipped"
        assert "not a regular file" in (directory_result.error_message or "")
        assert read_raw("berkeley_earth", tmp_path / "raw") is None
        assert not config.metadata_db.exists()

    def test_berkeley_auto_download_failure_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            raise requests.ConnectionError(
                "network down https://user:pass@example.test/?api_key=secret123"
            )

        monkeypatch.setattr(
            "data_pipeline.connectors.berkeley_earth.fetch_with_cache",
            fail_cache,
        )
        from data_pipeline.connectors.berkeley_earth import (
            DATA_URL,
            DEFAULT_LOCAL_NAME,
            fetch_berkeley_earth,
        )

        config = _config(tmp_path)
        result = fetch_berkeley_earth(config)
        assert result.status == "skipped"
        msg = result.error_message or ""
        assert DATA_URL in msg
        assert str(config.raw_dir / DEFAULT_LOCAL_NAME) in msg
        assert "nasa_giss" in msg
        assert "secret123" not in msg
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1
        assert rows[0][0] == "berkeley_earth"
        assert rows[0][1] == "skipped"
        assert "secret123" not in (rows[0][2] or "")
        assert read_raw("berkeley_earth", tmp_path / "raw") is None

    def test_berkeley_malformed_file_is_logged_error(self, tmp_path: Path) -> None:
        local = tmp_path / "bad.txt"
        local.write_text(
            "% Berkeley Earth\n2020 1 2020.0 1.20 0.05\n", encoding="utf-8"
        )
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        config = _config(tmp_path)
        result = fetch_berkeley_earth(config, local_file=local)
        assert result.status == "error"
        assert "Expected 12 columns on line 2" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert read_raw("berkeley_earth", tmp_path / "raw") is None

    def test_berkeley_unreadable_local_file_logged_error(
        self, tmp_path: Path
    ) -> None:
        local = tmp_path / "unreadable.txt"
        local.write_text(_berkeley_text(), encoding="utf-8")
        local.chmod(0o000)
        try:
            if os.access(local, os.R_OK):
                pytest.skip("chmod 0o000 not effective (running as root?)")
            from data_pipeline.connectors.berkeley_earth import (
                fetch_berkeley_earth,
            )

            config = _config(tmp_path)
            result = fetch_berkeley_earth(config, local_file=local)
            assert result.status == "error"
            assert "Could not read local Berkeley Earth file" in (
                result.error_message or ""
            )
            assert str(local) in (result.error_message or "")
            rows = _fetch_rows(config.metadata_db)
            assert len(rows) == 1
            assert rows[0][0] == "berkeley_earth"
            assert rows[0][1] == "error"
            assert read_raw("berkeley_earth", tmp_path / "raw") is None
        finally:
            local.chmod(0o644)

    def test_berkeley_file_with_bom_parses(self, tmp_path: Path) -> None:
        local = tmp_path / "bom.txt"
        local.write_bytes(b"\xef\xbb\xbf" + _berkeley_text().encode("utf-8"))
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        config = _config(tmp_path)
        result = fetch_berkeley_earth(config, local_file=local)
        assert result.status == "success"
        assert result.records_fetched == 5

    def test_berkeley_parse_validation_and_land_only_rows(self) -> None:
        from data_pipeline.connectors.berkeley_earth import parse_berkeley_earth

        land_only = (
            "% Complete TAVG\n"
            "\n"
            "  1750     1    -0.252  3.265       NaN    NaN"
            "       NaN    NaN       NaN    NaN       NaN    NaN\n"
        )
        df = parse_berkeley_earth(land_only)
        assert len(df) == 1
        assert pd.isna(df.iloc[0]["sea_ice_method"])
        assert df.iloc[0]["anomaly"] == pytest.approx(-0.252)
        assert pd.isna(df.iloc[0]["annual_anomaly"])

        with pytest.raises(ValueError, match="Month out of range"):
            parse_berkeley_earth("2020 13 1 1 1 1 1 1 1 1 1 1\n")
        with pytest.raises(ValueError, match="Invalid year/month"):
            parse_berkeley_earth("2020 1.5 1 1 1 1 1 1 1 1 1 1\n")
        with pytest.raises(ValueError, match="Invalid numeric value"):
            parse_berkeley_earth("2020 1 1 1 1 1 1 1 1 1 1 x\n")
        with pytest.raises(ValueError, match="No data rows"):
            parse_berkeley_earth("% only comments\n\n")

    def test_climate_watch_auto_download_melts_zip(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        content = _climate_watch_zip()
        sha = hashlib.sha256(content).hexdigest()
        seen: dict[str, object] = {}

        def fake_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            seen.update(kwargs)
            return content, sha, True

        monkeypatch.setattr(
            "data_pipeline.connectors.climate_watch.fetch_with_cache",
            fake_cache,
        )
        from data_pipeline.connectors.climate_watch import (
            DATA_URL,
            OUTPUT_COLUMNS,
            fetch_climate_watch,
        )

        config = _config(tmp_path)
        result = fetch_climate_watch(config)
        assert result.status == "success"
        assert result.records_fetched == 7
        assert result.checksum_sha256 == sha
        assert result.source_version == "historical_emissions"
        assert result.cache_hit is True
        assert seen == {
            "url": DATA_URL,
            "cache_dir": config.cache_dir,
            "source_id": "climate_watch",
            "ttl_days": config.cache_ttl_days,
            "timeout": 180,
        }

        df = read_raw("climate_watch", tmp_path / "raw")
        assert df is not None
        assert list(df.columns) == list(OUTPUT_COLUMNS)
        assert len(df) == 7
        assert set(df["source_id"]) == {"climate_watch"}
        assert df["fetched_at"].nunique() == 1
        assert isinstance(df["fetched_at"].iloc[0], str)
        assert pd.api.types.is_integer_dtype(df["year"])
        assert pd.api.types.is_float_dtype(df["value"])
        assert set(df["unit"]) == {"MtCO₂e"}
        assert df["country_code"].dtype == object

        ordered = df.sort_values(["country_code", "year"], kind="stable").reset_index(drop=True)
        assert list(zip(
            ordered["country_code"],
            ordered["country"],
            ordered["data_source"],
            ordered["sector"],
            ordered["gas"],
            ordered["year"],
            ordered["value"],
        )) == [
            ("GEO", "Georgia", "Climate Watch", "Agriculture", "N2O", 2019, -3.0),
            ("USA", "United States", "Climate Watch", "Energy", "CO2", 2019, -0.5),
            ("USA", "United States", "Climate Watch", "Energy", "CO2", 2021, 100.5),
            ("USA.GA", "Georgia", "US", "Transportation", "CH4", 2020, 20.5),
            ("USA.GA", "Georgia", "US", "Transportation", "CH4", 2021, 10.0),
            ("WORLD", "World", "PIK", "Total including LULUCF", "All GHG", 2019, 300.0),
            ("WORLD", "World", "PIK", "Total including LULUCF", "All GHG", 2020, 200.25),
        ]

        assert _fetch_rows(config.metadata_db) == [
            ("climate_watch", "success", None)
        ]
        conn = sqlite3.connect(str(config.metadata_db))
        try:
            row = conn.execute(
                "SELECT version, checksum_sha256, records_fetched, url, format "
                "FROM source_versions WHERE source_id = 'climate_watch'"
            ).fetchone()
        finally:
            conn.close()
        assert row == (
            "historical_emissions", sha, 7, DATA_URL, "zip/csv",
        )

    def test_climate_watch_local_zip_override_skips_download(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_download(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("local zip override must not download")

        monkeypatch.setattr(
            "data_pipeline.connectors.climate_watch.fetch_with_cache",
            fail_download,
        )
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        content = _climate_watch_zip()
        sha = hashlib.sha256(content).hexdigest()
        local = tmp_path / "historical_emissions.zip"
        local.write_bytes(content)
        config = _config(tmp_path)
        result = fetch_climate_watch(config, local_file=local)
        assert result.status == "success"
        assert result.records_fetched == 7
        assert result.checksum_sha256 == sha
        assert result.cache_hit is False
        assert result.source_version == "historical_emissions"
        assert read_raw("climate_watch", tmp_path / "raw") is not None
        conn = sqlite3.connect(str(config.metadata_db))
        try:
            row = conn.execute(
                "SELECT url, format FROM source_versions "
                "WHERE source_id = 'climate_watch'"
            ).fetchone()
        finally:
            conn.close()
        assert row == (str(local), "zip/csv")

    def test_climate_watch_local_csv_override_handles_bom(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_download(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("local csv override must not download")

        monkeypatch.setattr(
            "data_pipeline.connectors.climate_watch.fetch_with_cache",
            fail_download,
        )
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        content = b"\xef\xbb\xbf" + _climate_watch_csv().encode("utf-8")
        sha = hashlib.sha256(content).hexdigest()
        local = tmp_path / "historical_emissions.csv"
        local.write_bytes(content)
        config = _config(tmp_path)
        result = fetch_climate_watch(config, local_file=local)
        assert result.status == "success"
        assert result.records_fetched == 7
        assert result.checksum_sha256 == sha
        assert result.cache_hit is False
        assert read_raw("climate_watch", tmp_path / "raw") is not None
        conn = sqlite3.connect(str(config.metadata_db))
        try:
            row = conn.execute(
                "SELECT url, format FROM source_versions "
                "WHERE source_id = 'climate_watch'"
            ).fetchone()
        finally:
            conn.close()
        assert row == (str(local), "csv")

    def test_climate_watch_missing_explicit_file_skipped(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_download(**kwargs: object) -> tuple[bytes, str, bool]:
            raise AssertionError("explicit missing local file must not download")

        monkeypatch.setattr(
            "data_pipeline.connectors.climate_watch.fetch_with_cache",
            fail_download,
        )
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        config = _config(tmp_path)
        absent = tmp_path / "absent.zip"
        result = fetch_climate_watch(config, local_file=absent)
        assert result.status == "skipped"
        assert str(absent) in (result.error_message or "")
        directory_result = fetch_climate_watch(config, local_file=tmp_path)
        assert directory_result.status == "skipped"
        assert "not a regular file" in (directory_result.error_message or "")
        assert read_raw("climate_watch", tmp_path / "raw") is None
        assert not config.metadata_db.exists()

    def test_climate_watch_download_failure_logged_and_scrubbed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_cache(**kwargs: object) -> tuple[bytes, str, bool]:
            raise requests.ConnectionError(
                "network down https://user:pass@example.test/?api_key=secret123"
            )

        monkeypatch.setattr(
            "data_pipeline.connectors.climate_watch.fetch_with_cache",
            fail_cache,
        )
        from data_pipeline.connectors.climate_watch import (
            DATA_URL,
            fetch_climate_watch,
        )

        config = _config(tmp_path)
        result = fetch_climate_watch(config)
        assert result.status == "error"
        msg = result.error_message or ""
        assert DATA_URL in msg
        assert "local_file" in msg
        assert "secret123" not in msg
        assert "user:pass" not in msg
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1
        assert rows[0][0] == "climate_watch"
        assert rows[0][1] == "error"
        assert "secret123" not in (rows[0][2] or "")
        assert read_raw("climate_watch", tmp_path / "raw") is None

    def test_climate_watch_unreadable_local_file_logged_error(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        local = tmp_path / "historical_emissions.csv"
        local.write_text(_climate_watch_csv(), encoding="utf-8")

        def fail_read(self: Path) -> bytes:
            raise OSError("permission denied")

        monkeypatch.setattr(Path, "read_bytes", fail_read)
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        config = _config(tmp_path)
        result = fetch_climate_watch(config, local_file=local)
        assert result.status == "error"
        assert "Could not read local Climate Watch file" in (
            result.error_message or ""
        )
        assert str(local) in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert read_raw("climate_watch", tmp_path / "raw") is None

    def test_climate_watch_malformed_zip_and_missing_entry_errors(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        config = _config(tmp_path)
        bad_zip = tmp_path / "bad.zip"
        bad_zip.write_bytes(b"PK\x03\x04not-a-real-zip")
        result = fetch_climate_watch(config, local_file=bad_zip)
        assert result.status == "error"
        assert "Could not parse Climate Watch data" in (
            result.error_message or ""
        )
        assert "Invalid ZIP" in (result.error_message or "")
        assert str(bad_zip) in (result.error_message or "")

        missing_entry = tmp_path / "missing.csv.zip"
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("sources.csv", "Source,Property,Value\n")
        missing_entry.write_bytes(buf.getvalue())
        result = fetch_climate_watch(config, local_file=missing_entry)
        assert result.status == "error"
        assert "missing historical_emissions.csv" in (
            result.error_message or ""
        )
        rows = _fetch_rows(config.metadata_db)
        assert [r[1] for r in rows] == ["error", "error"]
        assert read_raw("climate_watch", tmp_path / "raw") is None

    def test_climate_watch_parse_validation(self) -> None:
        from data_pipeline.connectors.climate_watch import parse_climate_watch_csv

        with pytest.raises(ValueError, match="Missing required column"):
            parse_climate_watch_csv(b"ISO,Country,2020\nUSA,US,1\n")
        with pytest.raises(ValueError, match="No year columns"):
            parse_climate_watch_csv(
                (
                    "ISO,Country,Data source,Sector,Gas,Unit\n"
                    "USA,United States,Climate Watch,Energy,CO2,MtCO₂e\n"
                ).encode()
            )
        with pytest.raises(ValueError):
            parse_climate_watch_csv(
                (
                    "ISO,Country,Data source,Sector,Gas,Unit,2020\n"
                    "USA,United States,Climate Watch,Energy,CO2,MtCO₂e,bad\n"
                ).encode()
            )

        parsed = parse_climate_watch_csv(
            (
                "ISO,Country,Data source,Sector,Gas,Unit,2020,2019\n"
                "WORLD,World,GCP,Total,All GHG,MtCO₂e,N/A,N/A\n"
            ).encode()
        )
        assert parsed.empty
        assert list(parsed.columns) == [
            "country_code", "country", "data_source", "sector", "gas",
            "unit", "year", "value",
        ]

    def test_comtrade_success_and_empty(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Real Comtrade envelope: {"count": ..., "data": [...], "error": ""}.
        payloads = iter([
            {"count": 1, "data": [{"period": "2020", "primaryValue": 123.0}], "error": ""},
            {"count": 0, "data": [], "error": ""},
        ])
        calls: list[dict] = []

        def fake_get(
            url: str,
            params: dict | None = None,
            headers: dict | None = None,
            timeout: object = None,
        ) -> _FakeResponse:
            calls.append({"url": url, "params": params, "headers": headers})
            return _FakeResponse(next(payloads))

        monkeypatch.setattr(
            "data_pipeline.connectors.un_comtrade.requests.get", fake_get
        )
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        config = _config(tmp_path, comtrade_api_key="test-key")
        ok = fetch_comtrade(config)
        assert ok.status == "success" and ok.records_fetched == 1
        # Key travels only in the subscription-key header, never params.
        assert calls[0]["headers"] == {"Ocp-Apim-Subscription-Key": "test-key"}
        assert calls[0]["url"] == (
            "https://comtradeapi.un.org/data/v1/get/C/A/ALL"
        )
        assert calls[0]["params"] == {"period": "1990:2024", "reporterCode": "all"}
        df = read_raw("comtrade_ALL", tmp_path / "raw")
        assert df is not None and df["primaryValue"].iloc[0] == 123.0
        empty = fetch_comtrade(config)
        assert empty.status == "skipped"
        assert calls[1]["headers"] == {"Ocp-Apim-Subscription-Key": "test-key"}

    def test_comtrade_missing_key_no_network(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv("COMTRADE_API_KEY", raising=False)

        def fail_get(url: object, **kwargs: object) -> None:
            raise AssertionError("network must not be called without a key")

        monkeypatch.setattr("data_pipeline.connectors.un_comtrade.requests.get", fail_get)
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        result = fetch_comtrade(_config(tmp_path))
        assert result.status == "error"
        assert "COMTRADE_API_KEY" in (result.error_message or "")

    def test_comtrade_config_explicit_beats_env_and_env_fallback(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("COMTRADE_API_KEY", "env-key")
        explicit = _config(tmp_path, comtrade_api_key="explicit-key")
        assert explicit.comtrade_api_key == "explicit-key"
        from_env = _config(tmp_path)
        assert from_env.comtrade_api_key == "env-key"

        monkeypatch.delenv("COMTRADE_API_KEY", raising=False)
        assert _config(tmp_path).comtrade_api_key is None

        # FRED-identical falsiness semantics: explicit ""/None do NOT
        # disable an env key (init fallback and connector call-time
        # re-check both treat falsy config as unset).
        monkeypatch.setenv("COMTRADE_API_KEY", "env-key")
        assert _config(tmp_path, comtrade_api_key="").comtrade_api_key == "env-key"
        assert _config(tmp_path, comtrade_api_key=None).comtrade_api_key == "env-key"
        monkeypatch.setenv("COMTRADE_API_KEY", "")
        assert not _config(tmp_path).comtrade_api_key

        # Call-time rescue: env set AFTER construction is picked up by
        # the connector when the config value is falsy.
        monkeypatch.delenv("COMTRADE_API_KEY", raising=False)
        config = _config(tmp_path)
        assert config.comtrade_api_key is None
        monkeypatch.setenv("COMTRADE_API_KEY", "late-env-key")
        seen_headers: list[dict | None] = []

        def capture_get(url: str, params: dict | None = None,
                        headers: dict | None = None, timeout: object = None) -> _FakeResponse:
            seen_headers.append(headers)
            return _FakeResponse({"count": 1, "data": [{"primaryValue": 1.0}], "error": ""})

        monkeypatch.setattr(
            "data_pipeline.connectors.un_comtrade.requests.get", capture_get
        )
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        result = fetch_comtrade(config)
        assert result.status == "success"
        assert seen_headers == [{"Ocp-Apim-Subscription-Key": "late-env-key"}]

    def test_comtrade_error_message_scrubs_key_from_result_and_log(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # Defense in depth: the key is sent as a header (never in the
        # URL), but a 401 message embedding a credential must still be
        # scrubbed before it lands in the result or fetch_log.
        secret = "comtrade-secret-789"

        def fake_get(
            url: str,
            params: dict | None = None,
            headers: dict | None = None,
            timeout: object = None,
        ) -> None:
            raise requests.HTTPError(
                "401 Client Error: Unauthorized for url: "
                "https://comtradeapi.un.org/data/v1/get/C/A/ALL"
                f"?period=1990:2024&subscription-key={secret}"
            )

        monkeypatch.setattr("data_pipeline.connectors.un_comtrade.requests.get", fake_get)
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        config = _config(tmp_path, comtrade_api_key=secret)
        result = fetch_comtrade(config)
        assert result.status == "error"
        assert secret not in (result.error_message or "")
        assert "subscription-key=REDACTED" in (result.error_message or "")
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
        assert secret not in (rows[0][2] or "")
        assert "subscription-key=REDACTED" in (rows[0][2] or "")

    def test_comtrade_error_is_logged_on_fresh_db(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: object, **kwargs: object) -> None:
            raise requests.ConnectionError("down")

        monkeypatch.setattr("data_pipeline.connectors.un_comtrade.requests.get", fail_get)
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        config = _config(  # fresh DB, no init_db
            tmp_path, comtrade_api_key="test-key"
        )
        result = fetch_comtrade(config)
        assert result.status == "error"
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
