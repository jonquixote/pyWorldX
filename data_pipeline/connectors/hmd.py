"""Human Mortality Database connector via OWID API.

Source: https://www.mortality.org/
Auth: None via OWID. Direct JSON data API.
Format: JSON.
Coverage: 40+ countries, 1751-2023 (life expectancy, mortality rates).

Note: HMD requires registration for direct access, but OWID provides
HMD-sourced life expectancy and mortality data via their public API.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.metadata_db import init_db, record_fetch, record_source_version
from data_pipeline.storage.parquet_store import write_raw


# OWID indicators sourced from HMD data
INDICATORS = {
    "life_expectancy": 3281,  # Life expectancy at birth
    "healthy_life_expectancy": 4000,  # Healthy life expectancy
}


def fetch_hmd(
    config: PipelineConfig,
    indicator: str = "life_expectancy",
) -> FetchResult:
    """Download HMD data via OWID API."""
    indicator_id = INDICATORS.get(indicator)
    if not indicator_id:
        return FetchResult(
            source_id=f"hmd_{indicator}", status="error",
            error_message=f"Unknown indicator: {indicator}",
        )

    source_id = f"hmd_{indicator}"
    url = f"https://api.ourworldindata.org/v1/indicators/{indicator_id}.data.json"
    t0 = time.time()

    try:
        r = requests.get(url, timeout=60)
        r.raise_for_status()
        data = r.json()
        # Entity IDs in the data payload are ints; names live in metadata.
        meta_r = requests.get(
            f"https://api.ourworldindata.org/v1/indicators/{indicator_id}.metadata.json",
            timeout=60,
        )
        meta_r.raise_for_status()
        entity_names = {
            v["id"]: v.get("name", str(v["id"]))
            for v in meta_r.json().get("dimensions", {}).get("entities", {}).get("values", [])
        }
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

    # Parse OWID data format: {values, years, entities}
    values = data.get("values", [])
    years = data.get("years", [])
    entities = data.get("entities", [])

    if not values or not years or not entities:
        return FetchResult(
            source_id=source_id, status="skipped",
            error_message="No data in OWID response.",
        )

    # Real OWID payloads are parallel arrays (values/years/entities equal
    # length, entities are int IDs, years repeat per entity).
    records = [
        {
            "entity": entity_names.get(ent, ent) if isinstance(ent, int) else ent,
            "year": year,
            "value": val,
        }
        for val, year, ent in zip(values, years, entities)
    ]

    df = pd.DataFrame(records)
    df["source_id"] = source_id
    df["source_variable"] = indicator
    records_count = len(df)

    write_raw(df, source_id, config.raw_dir)

    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, "hmd", f"2024_{indicator}",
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
