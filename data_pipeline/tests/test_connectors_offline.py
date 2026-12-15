"""Offline (mocked-network) tests for connectors with live network tests.

Counterparts to the 19 ``@pytest.mark.network`` tests in test_connectors.py,
test_edgar.py, test_ihme_hmd_gapminder.py, test_owid.py and
test_remaining_connectors*.py: the live versions stay network-marked, these
run by default with fakes at the requests / fetch_with_cache boundary
asserting parsed records, raw-parquet read-back, and error logging on a
fresh metadata DB (no explicit init_db, per the ensure-init contract).
"""

from __future__ import annotations

import hashlib
import io
import json
import sqlite3
import zipfile
from pathlib import Path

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


class TestGcpOffline:
    CSV = "Country,ISO3,Year,Total\nUnited States,USA,2020,5000\nChina,CHN,2020,10000\n"

    def test_success_and_country_filter(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "gcp", self.CSV.encode())
        from data_pipeline.connectors.gcp import fetch_gcp

        config = _config(tmp_path)
        result = fetch_gcp(config)
        assert result.status == "success" and result.records_fetched == 2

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
    PAYLOAD = {"observations": [
        {"date": "2020-01-01", "value": "100.5"},
        {"date": "2021-01-01", "value": "200.5"},
        {"date": "2022-01-01", "value": "."},
    ]}

    def test_success(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.fred.requests.get",
            lambda url, params=None, timeout=None: _FakeResponse(self.PAYLOAD),
        )
        from data_pipeline.connectors.fred import fetch_fred_series

        config = _config(tmp_path, fred_api_key="test-key")
        result = fetch_fred_series(config, series_key="gdp_deflator")
        assert result.status == "success"
        assert result.records_fetched == 2  # "." observation coerced away
        df = read_raw("fred_GDPDEF", tmp_path / "raw")
        assert df is not None and set(df["year"]) == {2020, 2021}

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


class TestEdgarOffline:
    def _zip_csv(self) -> bytes:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("data.csv", "Name,Year,CO2\nUSA,2020,5.0\nCHN,2020,10.0\n")
        return buf.getvalue()

    def test_co2_success_from_zip_csv(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _fake_cache(monkeypatch, "edgar", self._zip_csv())
        from data_pipeline.connectors.edgar import fetch_edgar

        result = fetch_edgar(_config(tmp_path), gas="co2")
        assert result.status == "success"
        assert result.records_fetched == 2
        df = read_raw("edgar_co2", tmp_path / "raw")
        assert df is not None and set(df["name"]) == {"USA", "CHN"}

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

    def test_bad_zip_is_error(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        _fake_cache(monkeypatch, "edgar", b"not a zip")
        from data_pipeline.connectors.edgar import fetch_edgar

        result = fetch_edgar(_config(tmp_path), gas="co2")
        assert result.status == "error"
        assert "Could not parse" in (result.error_message or "")


def _owid_indicator_payload() -> dict:
    return {
        "values": [1.0, 2.0, 3.0, 4.0],
        "years": [2020, 2021],
        "entities": ["USA", "CHN"],
    }


class TestIhmeHmdOffline:
    def test_ihme_success_maps_entities_years(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "data_pipeline.connectors.ihme_gbd.requests.get",
            lambda url, timeout=None: _FakeResponse(_owid_indicator_payload()),
        )
        from data_pipeline.connectors.ihme_gbd import fetch_ihme_gbd

        result = fetch_ihme_gbd(_config(tmp_path), indicator="dalys")
        assert result.status == "success"
        assert result.records_fetched == 4
        df = read_raw("ihme_gbd_dalys", tmp_path / "raw")
        assert df is not None
        pairs = {(r.entity, r.year, r.value) for r in df.itertuples()}
        assert pairs == {
            ("USA", 2020, 1.0), ("USA", 2021, 2.0),
            ("CHN", 2020, 3.0), ("CHN", 2021, 4.0),
        }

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
            "data_pipeline.connectors.hmd.requests.get",
            lambda url, timeout=None: _FakeResponse(_owid_indicator_payload()),
        )
        from data_pipeline.connectors.hmd import fetch_hmd

        result = fetch_hmd(_config(tmp_path), indicator="life_expectancy")
        assert result.status == "success"
        assert result.records_fetched == 4
        assert read_raw("hmd_life_expectancy", tmp_path / "raw") is not None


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
        assert df is not None and set(df["year"]) == {"2020", "2021"}
        assert set(df["country_code"]) == {"USA"}

    def test_unido_success_extracts_indicator_name(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payload = [{"page": 1, "name": "x"}, [{
            "countryiso3code": "DEU", "date": "2020", "value": "700",
            "indicator": {"id": "NV.IND.MANF.CD", "value": "Manufacturing"},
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
    RESULTS = [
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


class TestManualConnectorsOffline:
    def test_berkeley_local_file_success(self, tmp_path: Path) -> None:
        local = tmp_path / "Global_complete.txt"
        local.write_text(
            "% Berkeley Earth\n2020 1 2020.0 1.20 0.05\n2021 1 2021.0 1.30 0.05\n",
            encoding="utf-8",
        )
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        result = fetch_berkeley_earth(_config(tmp_path), local_file=local)
        assert result.status == "success"
        assert result.records_fetched == 2
        df = read_raw("berkeley_earth", tmp_path / "raw")
        assert df is not None and set(df["year"]) == {2020, 2021}

    def test_berkeley_missing_file_skipped(self, tmp_path: Path) -> None:
        from data_pipeline.connectors.berkeley_earth import fetch_berkeley_earth

        result = fetch_berkeley_earth(
            _config(tmp_path), local_file=tmp_path / "absent.txt"
        )
        assert result.status == "skipped"

    def test_climate_watch_skipped_without_network(self, tmp_path: Path) -> None:
        from data_pipeline.connectors.climate_watch import fetch_climate_watch

        result = fetch_climate_watch(_config(tmp_path))
        assert result.status == "skipped"
        assert "manually" in (result.error_message or "")

    def test_comtrade_success_and_empty(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        payloads = iter([
            {"results": [{"period": "2020", "tradeValue": 123.0}]},
            {"results": []},
        ])
        monkeypatch.setattr(
            "data_pipeline.connectors.un_comtrade.requests.get",
            lambda url, params=None, timeout=None: _FakeResponse(next(payloads)),
        )
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        config = _config(tmp_path)
        ok = fetch_comtrade(config)
        assert ok.status == "success" and ok.records_fetched == 1
        empty = fetch_comtrade(config)
        assert empty.status == "skipped"

    def test_comtrade_error_is_logged_on_fresh_db(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        def fail_get(url: object, **kwargs: object) -> None:
            raise requests.ConnectionError("down")

        monkeypatch.setattr("data_pipeline.connectors.un_comtrade.requests.get", fail_get)
        from data_pipeline.connectors.un_comtrade import fetch_comtrade

        config = _config(tmp_path)  # fresh DB, no init_db
        result = fetch_comtrade(config)
        assert result.status == "error"
        rows = _fetch_rows(config.metadata_db)
        assert len(rows) == 1 and rows[0][1] == "error"
