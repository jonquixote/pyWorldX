"""USDA NRCS SSURGO / STATSGO2 connector via Soil Data Access (SDA).

Source: https://sdmdataaccess.nrcs.usda.gov/
Auth: None.
Format: JSON.

Fetches a national weighted summary of soil properties: organic matter
(used as the SOC proxy), pH, and total/Bray-1 extractable phosphorus.
The SDA database has ~3.9M eligible horizon rows, so the map-unit acres ×
component percent × horizon thickness weighting is aggregated in SQL
rather than downloading millions of horizon rows. The SQL fallbacks match
``normalize_ssurgo``: missing or non-positive weights count as 1.0.
"""

from __future__ import annotations

import time
import urllib.parse
from datetime import UTC, datetime

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.metadata_db import init_db, record_fetch, record_source_version
from data_pipeline.storage.parquet_store import write_raw

URL = "https://sdmdataaccess.nrcs.usda.gov/Tabular/post.rest"

COLUMNS = [
    "eligible_horizons",
    "organic_matter_pct",
    "ph_water",
    "total_phosphorus",
    "bray1_phosphorus",
]

_WEIGHT_SQL = (
    "(CASE WHEN mu.muacres > 0 THEN mu.muacres ELSE 1.0 END)"
    " * (CASE WHEN comp.comppct_r > 0 THEN comp.comppct_r ELSE 1.0 END)"
    " * (CASE WHEN (c.hzdepb_r - c.hzdept_r) > 0"
    " THEN (c.hzdepb_r - c.hzdept_r) ELSE 1.0 END)"
)


def _weighted_mean_sql(column: str) -> str:
    """Build a SQL weighted-mean expression matching normalize_ssurgo."""
    valid = f"CASE WHEN {column} IS NOT NULL THEN"
    numerator = f"SUM({valid} ({_WEIGHT_SQL}) * {column} ELSE 0.0 END)"
    denominator = f"NULLIF(SUM({valid} ({_WEIGHT_SQL}) ELSE 0.0 END), 0)"
    return f"{numerator} / {denominator}"


QUERY = f"""
SELECT
    COUNT(*) AS eligible_horizons,
    {_weighted_mean_sql("c.om_r")} AS organic_matter_pct,
    {_weighted_mean_sql("c.ph1to1h2o_r")} AS ph_water,
    {_weighted_mean_sql("c.ptotal_r")} AS total_phosphorus,
    {_weighted_mean_sql("c.pbray1_r")} AS bray1_phosphorus
FROM sacatalog sa
JOIN legend l ON sa.areasymbol = l.areasymbol
JOIN mapunit mu ON l.lkey = mu.lkey
JOIN component comp ON mu.mukey = comp.mukey
JOIN chorizon c ON comp.cokey = c.cokey
WHERE (
    c.ptotal_r IS NOT NULL OR c.om_r IS NOT NULL
    OR c.ph1to1h2o_r IS NOT NULL OR c.pbray1_r IS NOT NULL
)
"""


def _error_result(
    config: PipelineConfig,
    source_id: str,
    error_message: str,
    t0: float,
) -> FetchResult:
    """Record and return a connector error result."""
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "error",
        error_message=error_message, duration=duration,
    )
    return FetchResult(
        source_id=source_id, status="error",
        error_message=error_message, cache_hit=False,
    )


def fetch_ssurgo(config: PipelineConfig) -> FetchResult:
    source_id = "usda_ssurgo_phosphorus_soc"
    t0 = time.time()

    try:
        payload_encoded = urllib.parse.urlencode({"query": QUERY, "format": "JSON"})
        response = requests.post(
            URL,
            data=payload_encoded,
            headers={"Content-Type": "application/x-www-form-urlencoded"},
            timeout=config.request_timeout_seconds,
        )
        response.raise_for_status()
        data = response.json()
        table_rows = data.get("Table") or []
    except (requests.RequestException, TypeError, ValueError) as e:
        return _error_result(config, source_id, str(e), t0)

    if not table_rows:
        return FetchResult(
            source_id=source_id, status="skipped",
            error_message="No data returned from SDA.",
        )

    try:
        df = pd.DataFrame(table_rows, columns=COLUMNS)
    except ValueError as e:
        return _error_result(config, source_id, str(e), t0)

    property_cols = COLUMNS[1:]
    if df[property_cols].isna().all().all():
        return FetchResult(
            source_id=source_id, status="skipped",
            error_message="No data returned from SDA.",
        )

    fetched_at = datetime.now(UTC).isoformat()
    df["source_id"] = source_id
    df["source_variable"] = "soil_properties"
    df["fetched_at"] = fetched_at

    records = len(df)
    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, "usda_ssurgo", "SDA_API",
        checksum="", records=records,
        fetched_at=fetched_at,
        url=URL, fmt="json",
    )
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "success",
        records=records, checksum="", cache_hit=False, duration=duration,
    )

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records,
    )
