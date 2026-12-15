"""IMF World Economic Outlook connector.

Source: IMF Data portal, WEO dataset (IMF.RES:WEO) — since October 2025 the
WEO database is disseminated via https://data.imf.org/en/datasets/IMF.RES:WEO
instead of the legacy imf.org media URLs (the April 2025 file now 404s).
Auth: None. Direct Excel download of the entire-dataset workbook.

The download URL is configuration, not logic: it comes from
``PipelineConfig.imf_weo_url`` (overridable via the ``IMF_WEO_URL`` env var).
The portal re-pins its GUID media URL each Apr/Oct release, so re-pinning is
a config/env change. No release URL is hard-coded in this module.

Coverage: 1980-2031, 190+ countries (current vintage).
"""

from __future__ import annotations

import hashlib
import io
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.metadata_db import init_db, record_fetch, record_source_version
from data_pipeline.storage.parquet_store import write_raw


# Data sheets selected by name from the entire-dataset workbook. The first
# sheet of that workbook is a cover/title sheet and must never be read as data.
DATA_SHEETS = ("Countries", "Country Groups", "Commodity Prices")

_MONTH_ABBR = {
    "january": "Jan", "february": "Feb", "march": "Mar", "april": "Apr",
    "may": "May", "june": "Jun", "july": "Jul", "august": "Aug",
    "september": "Sep", "october": "Oct", "november": "Nov", "december": "Dec",
}


def _derive_vintage(url: str, sheet_names: list[str]) -> str:
    """Derive the WEO vintage label (e.g. ``WEO_Oct2026``) from the release.

    Prefers the release encoded in the download filename
    (``WEOOct2026all.xlsx``); falls back to a month/year in a sheet title
    (e.g. the cover sheet ``October 2026 WEO``); else ``WEO_unknown``.
    """
    match = re.search(r"WEO(Apr|Oct)(20\d{2})", url, re.IGNORECASE)
    if match:
        return f"WEO_{match.group(1).title()}{match.group(2)}"
    for name in sheet_names:
        match = re.search(
            r"\b(January|February|March|April|May|June|July|August|September|October|November|December)\s+(20\d{2})\b",
            name, re.IGNORECASE,
        )
        if match:
            return f"WEO_{_MONTH_ABBR[match.group(1).lower()]}{match.group(2)}"
        match = re.search(r"\b(Apr|Oct)(20\d{2})\b", name, re.IGNORECASE)
        if match:
            return f"WEO_{match.group(1).title()}{match.group(2)}"
    return "WEO_unknown"


def _stringify_mixed_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Stringify object columns mixing text and non-text values.

    The WEO sheets disagree on types (e.g. ``LATEST_ACTUAL_ANNUAL_DATA`` is
    mixed ``2025``/``FY2025/26`` in Countries but numeric in other sheets);
    concatenating them can yield an object column pyarrow tries to store as
    int64 and fails on the strings. Mixed text/non-text columns are stored
    as text (nulls preserved); homogeneous columns are left untouched.
    """
    for col in df.columns:
        series = df[col]
        if series.dtype != object:
            continue
        non_null = series.dropna()
        has_text = non_null.map(lambda v: isinstance(v, str)).any()
        has_other = non_null.map(lambda v: not isinstance(v, str)).any()
        if has_text and has_other:
            df[col] = series.map(lambda v: None if pd.isna(v) else str(v))
    return df


def _error_result(
    config: PipelineConfig, source_id: str, message: str, t0: float,
) -> FetchResult:
    """Log a failed fetch and return its (non-raising) error result."""
    record_fetch(
        config.metadata_db, source_id, "error",
        error_message=message, duration=time.time() - t0,
    )
    return FetchResult(
        source_id=source_id, status="error",
        error_message=message, cache_hit=False,
    )


def fetch_imf_weo(
    config: PipelineConfig,
    local_file: Optional[Path] = None,
) -> FetchResult:
    """Download IMF World Economic Outlook database."""
    source_id = "imf_weo"
    t0 = time.time()

    # Try local file first
    if local_file and local_file.exists():
        return _process_weo_file(config, local_file)

    # Auto-download from the configured URL (no release URL in logic).
    url = (getattr(config, "imf_weo_url", None) or "").strip()
    if not url:
        return _error_result(
            config, source_id,
            "IMF WEO download URL is not configured: set "
            "PipelineConfig.imf_weo_url or the IMF_WEO_URL environment variable.",
            t0,
        )

    try:
        r = requests.get(url, timeout=120)
        r.raise_for_status()
    except requests.HTTPError as e:
        status = e.response.status_code if e.response is not None else "unknown"
        return _error_result(
            config, source_id,
            f"IMF WEO download failed with HTTP {status} for {url}: {e}",
            t0,
        )
    except requests.RequestException as e:
        return _error_result(
            config, source_id,
            f"IMF WEO download failed for {url}: {e}",
            t0,
        )

    content = r.content

    # Verify it's actually an Excel file
    if content[:4] != b'PK\x03\x04':
        return _error_result(
            config, source_id,
            f"Downloaded file from {url} is not a valid Excel file.",
            t0,
        )

    sha = hashlib.sha256(content).hexdigest()
    return _process_weo_content(config, content, sha, False, url)


def _process_weo_file(config: PipelineConfig, local_file: Path) -> FetchResult:
    with open(local_file, "rb") as f:
        content = f.read()
    sha = hashlib.sha256(content).hexdigest()
    return _process_weo_content(config, content, sha, False, str(local_file))


def _process_weo_content(
    config: PipelineConfig,
    content: bytes,
    sha: str,
    cache_hit: bool,
    url: str,
) -> FetchResult:
    source_id = "imf_weo"
    t0 = time.time()
    checksum = sha or hashlib.sha256(content).hexdigest()

    # Parse Excel — select data sheets by name; never read the cover sheet.
    try:
        workbook = pd.ExcelFile(io.BytesIO(content))
        sheet_names = workbook.sheet_names
        selected = [s for s in DATA_SHEETS if s in sheet_names]
        if not selected:
            return _error_result(
                config, source_id,
                f"WEO workbook has none of the expected data sheets "
                f"{list(DATA_SHEETS)}; found {sheet_names}. "
                f"Refusing to read the first/cover sheet as data.",
                t0,
            )
        frames = []
        for sheet in selected:
            df = pd.read_excel(workbook, sheet_name=sheet)
            if df.empty:
                continue
            df = df.copy()
            df["sheet_name"] = sheet
            frames.append(df)
        if not frames:
            return _error_result(
                config, source_id,
                f"WEO data sheets {selected} are all empty.",
                t0,
            )
        df = pd.concat(frames, ignore_index=True)
        df = _stringify_mixed_columns(df)
    except Exception as e:
        return _error_result(
            config, source_id,
            f"Could not parse WEO file: {e}",
            t0,
        )

    df["source_id"] = source_id
    df["source_variable"] = "imf_weo"
    records = len(df)

    write_raw(df, source_id, config.raw_dir)

    vintage = _derive_vintage(url, sheet_names)
    init_db(config.metadata_db)
    record_source_version(
        config.metadata_db, "imf", vintage,
        checksum=checksum, records=records,
        fetched_at=datetime.now(timezone.utc).isoformat(),
        url=url, fmt="xlsx",
    )
    duration = time.time() - t0
    record_fetch(
        config.metadata_db, source_id, "success",
        records=records, checksum=checksum, cache_hit=cache_hit, duration=duration,
    )

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records, checksum_sha256=checksum,
        cache_hit=cache_hit, source_version=vintage,
    )
