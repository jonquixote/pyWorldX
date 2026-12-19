"""Berkeley Earth Surface Temperature connector.

Source: https://berkeleyearth.org/data/
Auth: None. Direct text file download from Google Cloud Storage.
Format: Plain text, whitespace-separated, with ``%`` comment lines. Each
    data row has 12 fields: Year, Month, then five (Anomaly, Unc.) pairs
    for the monthly value and the centered annual, five-year, ten-year
    and twenty-year moving averages. ``NaN`` marks an unavailable moving
    average (early rows); it is kept as a missing value, not dropped.
Coverage: 1850-present, Celsius anomalies relative to the Jan 1951-Dec
    1980 average, 95% confidence intervals.
License: Creative Commons Attribution-NonCommercial 4.0 International
    (CC BY-NC 4.0), non-commercial use only, attribution to Berkeley
    Earth / www.berkeleyearth.org.

Product: the global land-and-ocean series (``Land_and_Ocean_complete.txt``),
the Berkeley Earth headline product and the closest match to the global
``temperature.anomaly`` series already supplied by ``nasa_giss`` (1850-
vs 1880-present). The file contains two sections that differ only in how
sea-ice temperatures are inferred ("air" above sea ice, Berkeley Earth's
preferred version, and "water" below sea ice); both are ingested and
distinguished by ``sea_ice_method``. The land-only
``Complete_TAVG_complete.txt`` (1750-present) is not the default product,
but its rows parse with the same fixed-width schema (``sea_ice_method``
is null when no section marker is present).

Local-file-first: pass ``local_file`` explicitly, or place the file at
``raw_dir / "berkeley_earth_land_and_ocean_complete.txt"``; otherwise the
file is downloaded via ``fetch_with_cache``. This connector is raw-only
(no normalizer or ontology alignment entry) in this pass.
"""

from __future__ import annotations

import hashlib
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.cache import fetch_with_cache, scrub_secrets
from data_pipeline.storage.metadata_db import init_db, record_fetch, record_source_version
from data_pipeline.storage.parquet_store import write_raw

DATA_URL = (
    "https://storage.googleapis.com/berkeley-earth-temperature/Global/"
    "Land_and_Ocean_complete.txt"
)
PORTAL_URL = "https://berkeleyearth.org/data/"
DEFAULT_LOCAL_NAME = "berkeley_earth_land_and_ocean_complete.txt"
ALTERNATIVE = "Use NASA GISS data (nasa_giss connector) as alternative."
UNIT = "degC_anomaly"
SOURCE_VARIABLE = "temperature_anomaly"

# Numeric fields after Year, Month: monthly, annual, five-year, ten-year
# and twenty-year (Anomaly, Unc.) pairs, in the file's column order.
NUMERIC_COLUMNS: tuple[str, ...] = (
    "anomaly",
    "uncertainty",
    "annual_anomaly",
    "annual_uncertainty",
    "five_year_anomaly",
    "five_year_uncertainty",
    "ten_year_anomaly",
    "ten_year_uncertainty",
    "twenty_year_anomaly",
    "twenty_year_uncertainty",
)
_OUTPUT_COLUMNS: tuple[str, ...] = (
    "year", "month", *NUMERIC_COLUMNS, "sea_ice_method",
)
_FIELD_COUNT = 2 + len(NUMERIC_COLUMNS)

_AIR_MARKER = "inferred from air temperatures"
_WATER_MARKER = "inferred from water temperatures"


def parse_berkeley_earth(text: str) -> pd.DataFrame:
    """Parse Berkeley Earth ``*_complete.txt`` text into monthly rows.

    Comment lines (starting with ``%``) and blank lines are skipped.
    Section headers naming the sea-ice treatment set ``sea_ice_method``
    to ``"air"`` or ``"water"`` for subsequent rows (null in single-
    section land-only files). Every data line must contain exactly 12
    whitespace-separated fields; anything else raises ``ValueError``.

    Args:
        text: Decoded file contents.

    Returns:
        DataFrame with year, month, the ten numeric anomaly/uncertainty
        columns and ``sea_ice_method`` (one row per input data line).
    """
    rows: list[dict[str, Any]] = []
    sea_ice_method: Optional[str] = None

    for line_no, raw_line in enumerate(text.splitlines(), start=1):
        line = raw_line.strip()
        if not line:
            continue
        if line.startswith("%"):
            lowered = line.lower()
            if _AIR_MARKER in lowered:
                sea_ice_method = "air"
            elif _WATER_MARKER in lowered:
                sea_ice_method = "water"
            continue

        parts = line.split()
        if len(parts) != _FIELD_COUNT:
            raise ValueError(
                f"Expected {_FIELD_COUNT} columns on line {line_no}, "
                f"got {len(parts)}: {raw_line!r}"
            )
        try:
            year = int(parts[0])
            month = int(parts[1])
        except ValueError as exc:
            raise ValueError(
                f"Invalid year/month on line {line_no}: {raw_line!r}"
            ) from exc
        if not 1 <= month <= 12:
            raise ValueError(
                f"Month out of range on line {line_no}: {raw_line!r}"
            )
        try:
            values = [float(token) for token in parts[2:]]
        except ValueError as exc:
            raise ValueError(
                f"Invalid numeric value on line {line_no}: {raw_line!r}"
            ) from exc

        row: dict[str, Any] = {"year": year, "month": month}
        row.update(zip(NUMERIC_COLUMNS, values, strict=True))
        row["sea_ice_method"] = sea_ice_method
        rows.append(row)

    if not rows:
        raise ValueError("No data rows found in Berkeley Earth file")

    return pd.DataFrame(rows, columns=list(_OUTPUT_COLUMNS))


def _missing_local_result(
    source_id: str, local_path: Path, default_local_path: Path
) -> FetchResult:
    return FetchResult(
        source_id=source_id,
        status="skipped",
        error_message=(
            f"Local Berkeley Earth file not found or not a regular file: "
            f"{local_path}. Download {DATA_URL} or place it at "
            f"{default_local_path}. {ALTERNATIVE}"
        ),
    )


def fetch_berkeley_earth(
    config: PipelineConfig,
    local_file: Optional[Path] = None,
) -> FetchResult:
    """Fetch or ingest the Berkeley Earth land-and-ocean temperature series.

    Args:
        config: Pipeline configuration.
        local_file: Optional explicit path to a Berkeley Earth text file.
            If supplied it must exist (no silent fallthrough to network).
            If omitted, the default file in ``raw_dir`` is used when
            present, otherwise the file is auto-downloaded from GCS.

    Returns:
        FetchResult with status and metadata. Auto-download failures
        return ``skipped`` with manual-download instructions and are
        recorded in ``fetch_log``.
    """
    source_id = "berkeley_earth"
    t0 = time.time()
    default_local_path = config.raw_dir / DEFAULT_LOCAL_NAME

    local_path: Optional[Path]
    if local_file is not None:
        local_path = Path(local_file)
        if not local_path.is_file():
            return _missing_local_result(source_id, local_path, default_local_path)
    elif default_local_path.is_file():
        local_path = default_local_path
    else:
        local_path = None

    if local_path is not None:
        try:
            content = local_path.read_bytes()
        except OSError as e:
            message = f"Could not read local Berkeley Earth file {local_path}: {e}"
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
    else:
        try:
            content, sha, cache_hit = fetch_with_cache(
                url=DATA_URL,
                cache_dir=config.cache_dir,
                source_id=source_id,
                ttl_days=config.cache_ttl_days,
                timeout=config.request_timeout_seconds,
            )
        except requests.RequestException as e:
            duration = time.time() - t0
            message = (
                f"Berkeley Earth download failed for {DATA_URL}: "
                f"{scrub_secrets(str(e))}. Download the file manually from "
                f"{PORTAL_URL} and place it at {default_local_path}. "
                f"{ALTERNATIVE}"
            )
            record_fetch(
                config.metadata_db, source_id, "skipped",
                error_message=message, duration=duration,
            )
            return FetchResult(
                source_id=source_id, status="skipped",
                error_message=message, cache_hit=False,
            )
        source_url = DATA_URL

    try:
        df = parse_berkeley_earth(content.decode("utf-8-sig", errors="replace"))
    except ValueError as e:
        duration = time.time() - t0
        message = f"Could not parse Berkeley Earth data from {source_url}: {e}"
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=message, checksum=sha, cache_hit=cache_hit,
            duration=duration,
        )
        return FetchResult(
            source_id=source_id, status="error", error_message=message,
            checksum_sha256=sha, cache_hit=cache_hit,
        )

    df["source_id"] = source_id
    df["source_variable"] = SOURCE_VARIABLE
    df["unit"] = UNIT
    records = len(df)

    # Write to raw store
    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, source_id, "land_and_ocean_complete",
        checksum=sha, records=records,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        url=source_url, fmt="txt",
    )
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "success",
        records=records, checksum=sha, cache_hit=cache_hit, duration=duration,
    )

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records, checksum_sha256=sha,
        source_version="land_and_ocean_complete", cache_hit=cache_hit,
    )
