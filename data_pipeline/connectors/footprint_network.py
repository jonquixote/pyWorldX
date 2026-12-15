"""Footprint Network connector — National Footprint Accounts 2025.

Source: https://www.footprintnetwork.org/licenses/public-data-package-free/
Auth: None. Free public data package.
Format: CSV.
Coverage: 200+ countries, 1961-2022 (Ecological Footprint, biocapacity).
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


# Footprint Network free public data package download
# The free license page has a download link that requires form submission,
# but the data is also available via OWID's ecological footprint indicators.
OWID_INDICATOR = 819339  # Cropland/ecological footprint data


def fetch_footprint_network(
    config: PipelineConfig,
) -> FetchResult:
    """Download Footprint Network data via OWID API."""
    source_id = "footprint_network"
    url = f"https://api.ourworldindata.org/v1/indicators/{OWID_INDICATOR}.data.json"
    t0 = time.time()

    try:
        records = fetch_owid_indicator_points(OWID_INDICATOR)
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
    df["source_variable"] = "ecological_footprint"
    records_count = len(df)

    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, "footprint_network", "2025",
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
