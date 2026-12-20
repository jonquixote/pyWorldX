"""Climate Watch / WRI historical GHG emissions connector (raw-only).

Source: https://www.climatewatchdata.org/data/historical-emissions
Download endpoint:
    https://www.climatewatchdata.org/api/v1/data/historical_emissions/download
Auth: None. Official unauthenticated REST ZIP download.
Format: ZIP (in-memory) containing ``historical_emissions.csv`` (UTF-8
    BOM) and ``sources.csv`` (source/license metadata). The matrix has
    columns ``ISO, Country, Data source, Sector, Gas, Unit`` plus
    descending year columns; ``N/A`` cells mark missing values and are
    dropped. The connector parses only ``historical_emissions.csv``.
Coverage: 1850-2024 in the current (2026) vintage; annual updates. Real
    file has 23,457 matrix rows across six ``Data source`` families
    (Climate Watch, PIK, UNFCCC_NAI, UNFCCC_AI, GCP, US), 30 sectors and
    8 gases. ``ISO`` codes include aggregates (``WORLD``, ``ANNEXI``,
    ...) and dotted US state codes (``USA.GA``, ...), so codes are kept
    as source strings and never coerced to three-letter ISO.
Unit: ``MtCO₂e`` (U+2082 subscript two).
License: Climate Watch data from WRI. The bundled ``sources.csv`` license
    metadata is internally inconsistent: ``Summary of License`` says
    Creative Commons Attribution-NonCommercial 4.0 International
    (CC BY-NC 4.0), while ``Link to License or Terms of Service`` points
    to https://creativecommons.org/licenses/by/4.0/. Both statements are
    recorded here and flagged for owner/legal review; PIK and UNFCCC
    have separate attribution/license metadata in ``sources.csv``.

Auto-download is the primary path: the ZIP is fetched via
``fetch_with_cache`` with a generous timeout (the endpoint runs ~22 s
server-side), unzipped in memory, melted to long-form raw rows, and
written to the raw store. Pass ``local_file`` to ingest a previously
downloaded ZIP (or extracted CSV) instead; an explicit missing path is
reported as ``skipped`` rather than silently falling through to network.

Raw-only scope: there is no normalizer or alignment entry for
``climate_watch`` in this pass, so
``run_transform_chain("climate_watch", ...)`` returns ``[]``. Mapping
the six ``data_source`` families, 30 overlapping sectors and 8 gases to
pyWorldX ontology entities requires an owner mapping decision first.
"""

from __future__ import annotations

import hashlib
import io
import re
import time
import zipfile
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.cache import fetch_with_cache, scrub_secrets
from data_pipeline.storage.metadata_db import (
    init_db,
    record_fetch,
    record_source_version,
)
from data_pipeline.storage.parquet_store import write_raw

DATA_URL = (
    "https://www.climatewatchdata.org/api/v1/data/"
    "historical_emissions/download"
)
SOURCE_ID = "climate_watch"
SOURCE_VERSION = "historical_emissions"
CSV_ENTRY_NAME = "historical_emissions.csv"
# Endpoint takes ~22 s server-side; fetch_with_cache's 30 s default is
# deliberately overridden with a generous timeout.
DOWNLOAD_TIMEOUT_SECONDS = 180

METADATA_COLUMNS: tuple[str, ...] = (
    "ISO", "Country", "Data source", "Sector", "Gas", "Unit",
)
_PARSED_COLUMNS: tuple[str, ...] = (
    "country_code", "country", "data_source", "sector", "gas", "unit",
    "year", "value",
)
OUTPUT_COLUMNS: tuple[str, ...] = (*_PARSED_COLUMNS, "source_id", "fetched_at")
_RENAME_COLUMNS = {
    "ISO": "country_code",
    "Country": "country",
    "Data source": "data_source",
    "Sector": "sector",
    "Gas": "gas",
    "Unit": "unit",
}
_YEAR_COLUMN_RE = re.compile(r"\d{4}")


def parse_climate_watch_csv(content: bytes) -> pd.DataFrame:
    """Parse and melt ``historical_emissions.csv`` bytes into long form.

    Accepts UTF-8 BOM content, validates the six metadata columns and at
    least one four-digit year column, then melts every year column to a
    ``year``/``value`` pair. Literal ``N/A`` cells (and other missing
    values) are dropped, so absence of a row means the source reported
    no value for that series-year. Negative values are preserved.
    ``ISO`` codes stay strings, preserving aggregates and dotted codes.

    Args:
        content: Raw CSV bytes (with or without UTF-8 BOM).

    Returns:
        DataFrame with columns ``country_code, country, data_source,
        sector, gas, unit, year, value``; ``year`` is int and ``value``
        is float.

    Raises:
        ValueError: If the CSV is empty, lacks required metadata
            columns, has no year columns, or contains a non-numeric
            non-NA value.
    """
    df = pd.read_csv(
        io.BytesIO(content),
        encoding="utf-8-sig",
        dtype={column: str for column in METADATA_COLUMNS},
    )

    missing = [column for column in METADATA_COLUMNS if column not in df.columns]
    if missing:
        raise ValueError(
            f"Missing required column(s) in Climate Watch CSV: {missing}"
        )

    year_columns = [
        column
        for column in df.columns
        if _YEAR_COLUMN_RE.fullmatch(str(column))
    ]
    if not year_columns:
        raise ValueError(
            "No year columns found in Climate Watch CSV; expected columns "
            "named by four-digit year"
        )

    melted = pd.melt(
        df,
        id_vars=list(METADATA_COLUMNS),
        value_vars=year_columns,
        var_name="year",
        value_name="value",
    )
    melted = melted.dropna(subset=["value"])
    melted = melted.rename(columns=_RENAME_COLUMNS)
    melted["year"] = melted["year"].astype(int)
    melted["value"] = pd.to_numeric(melted["value"], errors="raise").astype(float)
    return melted[list(_PARSED_COLUMNS)].reset_index(drop=True)


def _zip_csv_bytes(content: bytes) -> bytes:
    """Return ``historical_emissions.csv`` bytes from a ZIP in memory."""
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            try:
                return zf.read(CSV_ENTRY_NAME)
            except KeyError as exc:
                raise ValueError(
                    f"ZIP archive missing {CSV_ENTRY_NAME}"
                ) from exc
    except zipfile.BadZipFile as exc:
        raise ValueError(f"Invalid ZIP archive: {exc}") from exc


def _missing_local_result(source_id: str, local_path: Path) -> FetchResult:
    return FetchResult(
        source_id=source_id,
        status="skipped",
        error_message=(
            f"Local Climate Watch file not found or not a regular file: "
            f"{local_path}. Download historical_emissions.zip from "
            f"{DATA_URL} and pass it via local_file, or omit local_file "
            "to auto-download."
        ),
    )


def fetch_climate_watch(
    config: PipelineConfig,
    local_file: Path | None = None,
) -> FetchResult:
    """Fetch or ingest Climate Watch historical GHG emissions.

    Args:
        config: Pipeline configuration.
        local_file: Optional explicit path to a downloaded ZIP or
            extracted CSV. If supplied it must exist (no silent
            fallthrough to network). If omitted, the ZIP is downloaded
            from ``DATA_URL`` via ``fetch_with_cache``.

    Returns:
        FetchResult with status and metadata. Missing explicit local
        files return ``skipped``; download, read and parse failures
        return ``error`` and are recorded in ``fetch_log``.
    """
    source_id = SOURCE_ID
    t0 = time.time()
    local_path = Path(local_file) if local_file is not None else None
    if local_path is not None and not local_path.is_file():
        return _missing_local_result(source_id, local_path)

    if local_path is not None:
        try:
            content = local_path.read_bytes()
        except OSError as e:
            message = (
                f"Could not read local Climate Watch file {local_path}: {e}"
            )
            record_fetch(
                config.metadata_db, source_id, "error",
                error_message=message, duration=time.time() - t0,
            )
            return FetchResult(
                source_id=source_id, status="error", error_message=message,
            )
        sha = hashlib.sha256(content).hexdigest()
        cache_hit = False
        source_url = str(local_path)
        is_zip = local_path.suffix.lower() != ".csv"
    else:
        try:
            content, sha, cache_hit = fetch_with_cache(
                url=DATA_URL,
                cache_dir=config.cache_dir,
                source_id=source_id,
                ttl_days=config.cache_ttl_days,
                timeout=DOWNLOAD_TIMEOUT_SECONDS,
            )
        except requests.RequestException as e:
            duration = time.time() - t0
            message = (
                f"Climate Watch download failed for {DATA_URL}: "
                f"{scrub_secrets(str(e))}. Download historical_emissions.zip "
                "manually and pass it via local_file, or use EDGAR/PRIMAP "
                "data as alternatives."
            )
            record_fetch(
                config.metadata_db, source_id, "error",
                error_message=message, duration=duration,
            )
            return FetchResult(
                source_id=source_id, status="error",
                error_message=message, cache_hit=False,
            )
        source_url = DATA_URL
        is_zip = True

    try:
        csv_bytes = _zip_csv_bytes(content) if is_zip else content
        df = parse_climate_watch_csv(csv_bytes)
    except ValueError as e:
        duration = time.time() - t0
        message = (
            f"Could not parse Climate Watch data from {source_url}: {e}"
        )
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=message, checksum=sha, cache_hit=cache_hit,
            duration=duration,
        )
        return FetchResult(
            source_id=source_id, status="error", error_message=message,
            checksum_sha256=sha, cache_hit=cache_hit,
        )

    fetched_at = datetime.now(UTC).isoformat()
    df["source_id"] = source_id
    df["fetched_at"] = fetched_at
    records = len(df)
    fmt = "zip/csv" if is_zip else "csv"

    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, source_id, SOURCE_VERSION,
        checksum=sha, records=records, fetched_at=fetched_at,
        url=source_url, fmt=fmt,
    )
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "success",
        records=records, checksum=sha, cache_hit=cache_hit, duration=duration,
    )

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records, checksum_sha256=sha,
        source_version=SOURCE_VERSION, cache_hit=cache_hit,
    )
