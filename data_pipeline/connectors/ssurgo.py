"""USDA NRCS SSURGO / STATSGO2 connector via Soil Data Access (SDA).

Source: https://sdmdataaccess.nrcs.usda.gov/
Auth: None.
Format: JSON.

Fetches macroscopic biophysical limits of soil: organic matter (used as
the SOC proxy), pH, and total/Bray-1 extractable phosphorus.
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

PAGE_SIZE = 50000
MAX_PAGES = 20

COLUMNS = [
    "areasymbol",
    "mukey",
    "cokey",
    "component_pct",
    "mapunit_acres",
    "chkey",
    "hzname",
    "hzdept_r",
    "hzdepb_r",
    "organic_matter_pct",
    "ph_water",
    "total_phosphorus",
    "bray1_phosphorus",
]
_CHKEY_INDEX = COLUMNS.index("chkey")

QUERY_TEMPLATE = """
SELECT TOP {page_size}
    sa.areasymbol,
    mu.mukey,
    comp.cokey,
    comp.comppct_r AS component_pct,
    mu.muacres AS mapunit_acres,
    c.chkey,
    c.hzname,
    c.hzdept_r,
    c.hzdepb_r,
    c.om_r as organic_matter_pct,
    c.ph1to1h2o_r as ph_water,
    c.ptotal_r as total_phosphorus,
    c.pbray1_r as bray1_phosphorus
FROM sacatalog sa
JOIN legend l ON sa.areasymbol = l.areasymbol
JOIN mapunit mu ON l.lkey = mu.lkey
JOIN component comp ON mu.mukey = comp.mukey
JOIN chorizon c ON comp.cokey = c.cokey
WHERE (
    c.ptotal_r IS NOT NULL OR c.om_r IS NOT NULL
    OR c.ph1to1h2o_r IS NOT NULL OR c.pbray1_r IS NOT NULL
)
{keyset_filter}
ORDER BY c.chkey
"""


def fetch_ssurgo(config: PipelineConfig) -> FetchResult:
    source_id = "usda_ssurgo_phosphorus_soc"
    t0 = time.time()

    table_rows: list[list[object]] = []
    last_chkey: int | None = None
    requests_made = 0
    completed = False

    try:
        while requests_made < MAX_PAGES:
            keyset_filter = (
                ""
                if last_chkey is None
                else f"    AND c.chkey > {last_chkey}\n"
            )
            query = QUERY_TEMPLATE.format(
                page_size=PAGE_SIZE,
                keyset_filter=keyset_filter,
            )
            payload = {"query": query, "format": "JSON"}
            headers = {"Content-Type": "application/x-www-form-urlencoded"}
            payload_encoded = urllib.parse.urlencode(payload)
            r = requests.post(
                URL,
                data=payload_encoded,
                headers=headers,
                timeout=config.request_timeout_seconds,
            )
            r.raise_for_status()
            data = r.json()
            page = data.get("Table") or []
            if not page:
                completed = True
                break
            table_rows.extend(page)
            requests_made += 1
            if len(page) < PAGE_SIZE:
                completed = True
                break
            last_chkey = int(page[-1][_CHKEY_INDEX])
    except (requests.RequestException, TypeError, ValueError) as e:
        duration = time.time() - t0
        error_message = str(e)
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=error_message, duration=duration,
        )
        return FetchResult(
            source_id=source_id, status="error",
            error_message=error_message, cache_hit=False,
        )

    if not completed:
        duration = time.time() - t0
        error_message = (
            f"SSURGO response truncated after {requests_made} pages "
            f"({len(table_rows)} rows); raise MAX_PAGES or narrow query."
        )
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=error_message, duration=duration,
        )
        return FetchResult(
            source_id=source_id, status="error",
            error_message=error_message, cache_hit=False,
        )

    if not table_rows:
        return FetchResult(
            source_id=source_id, status="skipped",
            error_message="No data returned from SDA.",
        )

    # In 'JSON' format, the SDA API just returns rows, not headers
    fetched_at = datetime.now(UTC).isoformat()
    df = pd.DataFrame(table_rows, columns=COLUMNS)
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
