"""Maddison Project Database connector via OWID API.

Source: https://ourworldindata.org/grapher/gdp-per-capita-maddison-project-database
Auth: None. Direct JSON data API.
Format: JSON.
Coverage: 190+ countries, 1900-2023 (GDP per capita, population).
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.connectors.owid import fetch_owid_indicator_points
from data_pipeline.schema import FetchResult
from data_pipeline.storage.metadata_db import init_db, record_fetch, record_source_version
from data_pipeline.storage.parquet_store import write_raw


# OWID indicator for Maddison GDP per capita
INDICATOR_ID = 900793


def fetch_maddison(
    config: PipelineConfig,
) -> FetchResult:
    """Download Maddison Project Database via OWID API."""
    source_id = "maddison"
    url = f"https://api.ourworldindata.org/v1/indicators/{INDICATOR_ID}.data.json"
    t0 = time.time()

    try:
        records = fetch_owid_indicator_points(INDICATOR_ID)
    except (requests.RequestException, ValueError) as e:
        duration = time.time() - t0
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=str(e), duration=duration,
        )
        return FetchResult(
            source_id=source_id, status="error",
            error_message=str(e), cache_hit=False,
        )

    if not records:
        return FetchResult(
            source_id=source_id, status="skipped",
            error_message="No data in OWID response.",
        )

    df = pd.DataFrame(records)
    df["source_id"] = source_id
    df["source_variable"] = "maddison_gdp_pc"
    records_count = len(df)

    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, "maddison", "2023",
        checksum="", records=records_count,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        url=url, fmt="json",
    )
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "success",
        records=records_count, checksum="", cache_hit=False, duration=duration,
    )

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records_count,
    )
