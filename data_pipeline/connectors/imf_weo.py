"""IMF World Economic Outlook connector.

Source: IMF Data portal, WEO dataset (IMF.RES:WEO) — since October 2025 the
WEO database is disseminated via https://data.imf.org/en/datasets/IMF.RES:WEO
instead of the legacy imf.org media URLs (the April 2025 file now 404s).
Auth: None. Direct Excel download of the entire-dataset workbook.

The download URL is configuration, not logic: it comes from
``PipelineConfig.imf_weo_url`` (overridable via the ``IMF_WEO_URL`` env var).
The portal re-pins its GUID media URL each Apr/Oct release, so re-pinning is
a config/env change. No release URL is hard-coded in this module.

Coverage: 190+ countries; annual columns from 1980 through the current
vintage's final projection year.
"""

from __future__ import annotations

import hashlib
import io
import os
import random
import re
import shutil
import stat as stat_module
import time
import uuid
from collections.abc import Callable
from contextlib import suppress
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional, cast
from urllib.parse import unquote, urlparse

import numpy as np
import pandas as pd
import requests  # type: ignore[import-untyped]

from data_pipeline.config import PipelineConfig
from data_pipeline.schema import FetchResult
from data_pipeline.storage.cache import (
    _close_quietly,
    _is_retryable_error,
    _response_status_code,
    _retry_delay,
    scrub_secrets,
)
from data_pipeline.storage.metadata_db import (
    delete_source_version,
    get_source_info,
    record_fetch,
    record_source_version,
)
from data_pipeline.storage.parquet_store import write_raw

# Data sheets selected by name from the entire-dataset workbook. The first
# sheet of that workbook is a cover/title sheet and must never be read as data.
DATA_SHEETS = ("Countries", "Country Groups", "Commodity Prices")

MAX_DOWNLOAD_BYTES = 100 * 1024 * 1024  # 100 MB safety cap on the xlsx download

# Header sentinels every data sheet must carry, and column names this
# connector assigns itself (a sheet carrying its own would be overwritten).
REQUIRED_COLUMNS = {"DATASET", "SERIES_CODE", "COUNTRY.ID"}
RESERVED_COLUMNS = {"sheet_name", "source_id", "source_variable"}

_MONTH_ABBR = {
    "january": "Jan", "jan": "Jan", "february": "Feb", "feb": "Feb",
    "march": "Mar", "mar": "Mar", "april": "Apr", "apr": "Apr",
    "may": "May", "june": "Jun", "jun": "Jun", "july": "Jul", "jul": "Jul",
    "august": "Aug", "aug": "Aug", "september": "Sep", "sep": "Sep",
    "sept": "Sep", "october": "Oct", "oct": "Oct", "november": "Nov",
    "nov": "Nov", "december": "Dec", "dec": "Dec",
}

_FULL_MONTH_YEAR_RE = re.compile(
    r"\b(January|February|March|April|May|June|July|August|"
    r"September|October|November|December)\s+(20\d{2})\b",
    re.IGNORECASE,
)
# Lookahead so finditer retries at every offset (e.g. the Oct inside
# "WEOOct2026", where the greedy token at offset 0 is not a month).
_ABBR_YEAR_RE = re.compile(r"(?=([A-Za-z]{3,9})[\s_-]?(20\d{2})(?!\d))", re.IGNORECASE)
_FILENAME_VINTAGE_RE = re.compile(
    r"(?<![A-Za-z])WEO[\s_.\-/]*([A-Za-z]{3,9})[\s_.\-]*(20\d{2})(?!\d)",
    re.IGNORECASE,
)


def _derive_vintage(url: str, sheet_names: list[str]) -> str:
    """Derive the WEO vintage label (e.g. ``WEO_Oct2026``) from the release.

    Prefers the release encoded in the download filename
    (``WEOOct2026all.xlsx``, ``WEO_Oct2026all.xlsx``); falls back to a
    month/year in a WEO sheet title (e.g. the cover sheet
    ``October 2026 WEO``), preferring the match nearest a ``WEO`` token;
    else ``WEO_unknown`` (callers record that provenance gap in notes).
    """
    # Filename only: searching the whole URL would let the hostname, an
    # earlier path segment, or a query parameter win over the actual file.
    # Split the raw path first, then unquote the segment (%2F stays data).
    try:
        segment = unquote(urlparse(url).path.rsplit("/", 1)[-1])
    except ValueError:
        segment = url
    for match in _FILENAME_VINTAGE_RE.finditer(segment):
        if abbr := _MONTH_ABBR.get(match.group(1).lower()):
            return f"WEO_{abbr}{match.group(2)}"
    for name in sheet_names:
        # Eligible titles carry WEO as its own token, or compactly before
        # a month token (WEOOct2026); "Somewhere"-style substrings don't count.
        if not re.search(
            r"(?<![A-Za-z])WEO(?![A-Za-z])"
            r"|(?<![A-Za-z])WEO[\s_.\-]*[A-Za-z]{3,9}[\s_.\-]*20\d{2}",
            name, re.IGNORECASE,
        ):
            continue
        candidates: list[tuple[int, str]] = []
        for match in _FULL_MONTH_YEAR_RE.finditer(name):
            abbr = _MONTH_ABBR[match.group(1).lower()]
            candidates.append((match.start(), f"WEO_{abbr}{match.group(2)}"))
        for match in _ABBR_YEAR_RE.finditer(name):
            if abbr := _MONTH_ABBR.get(match.group(1).lower()):
                candidates.append((match.start(), f"WEO_{abbr}{match.group(2)}"))
        candidates.sort(key=lambda c: c[0])
        if not candidates:
            continue
        for start, label in candidates:
            if "weo" in name[max(0, start - 15):start + 20].lower():
                return label
        return candidates[0][1]
    return "WEO_unknown"


def _stringify_mixed_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Stringify object columns mixing text and non-text values.

    The WEO sheets disagree on types (e.g. ``LATEST_ACTUAL_ANNUAL_DATA`` is
    mixed ``2025``/``FY2025/26`` in Countries but numeric in other sheets);
    concatenating them can yield an object column pyarrow tries to store as
    int64 and fails on the strings. Mixed text/non-text columns are stored
    as text (nulls preserved); homogeneous columns are left untouched.
    """
    # Positional (isetitem), not label-based: duplicate-labelled columns
    # must not broadcast one column's conversion onto another.
    for i in range(df.shape[1]):
        series = df.iloc[:, i]
        if series.dtype != object:
            continue
        present = series[series.map(lambda v: not _is_null(v))]
        has_text = present.map(lambda v: isinstance(v, str)).any()
        has_other = present.map(lambda v: not isinstance(v, str)).any()
        has_non_scalar = present.map(
            lambda v: isinstance(v, (list, dict, set, tuple, np.ndarray))
        ).any()
        if (has_text and has_other) or has_non_scalar:
            # Cast only: pandas-stubs isetitem rejects Series values,
            # runtime alignment by index is the intended behaviour.
            df.isetitem(
                i, cast(Any, series.map(lambda v: None if _is_null(v) else str(v)))
            )
    return df


def _is_null(value: object) -> bool:
    """Scalar-safe null check (``pd.isna`` returns arrays for list cells)."""
    try:
        # Cast only: pd.isna stubs reject `object`; array results raise
        # in bool() below and are caught, preserving scalar-safety.
        return bool(pd.isna(cast(Any, value)))
    except (TypeError, ValueError):
        return False


def _scrub_userinfo(text: str) -> str:
    """Strip secrets from any URL embedded in free text.

    Delegates to the shared ``scrub_secrets`` helper: ``requests``
    exception messages embed the raw URL, userinfo included (and
    possibly query credentials), so scrubbing must apply to
    exception text too, not just our own URL. Userinfo stripping
    behaviour is unchanged from the previous local regex.
    """
    return scrub_secrets(text)


def _public_url(url: str) -> str:
    """URL safe for logs/records: userinfo and query secrets stripped."""
    try:
        parsed = urlparse(url)
        if not parsed.netloc:
            return _scrub_userinfo(url)
        host = parsed.hostname or ""
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        netloc = f"{host}:{parsed.port}" if parsed.port else host
        return scrub_secrets(parsed._replace(netloc=netloc).geturl())
    except (ValueError, AttributeError, TypeError):
        return _scrub_userinfo(url if isinstance(url, str) else str(url))


def _error_result(
    config: PipelineConfig, source_id: str, message: str, t0: float,
) -> FetchResult:
    """Best-effort log of a failed fetch; return its error result.

    Logging/storage failures are swallowed so they can never mask the
    original fetch error by raising in place of the FetchResult.
    """
    try:
        record_fetch(
            config.metadata_db, source_id, "error",
            error_message=message, duration=time.time() - t0,
        )
    except Exception:
        pass
    return FetchResult(
        source_id=source_id, status="error",
        error_message=message, cache_hit=False,
    )


def fetch_imf_weo(
    config: PipelineConfig,
    local_file: Optional[Path] = None,
    *,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    sleep: Optional[Callable[[float], None]] = None,
    rng: Optional[random.Random] = None,
) -> FetchResult:
    """Download IMF World Economic Outlook database.

    Only the connect/status phase is retried (bounded, same policy
    as ``fetch_with_cache``: ConnectionError/Timeout and HTTP
    429/5xx, never 403/other 4xx, ValueError, or post-200 streaming
    failures). ``sleep``/``rng`` are injectable for deterministic
    tests; ``sleep=None`` resolves to ``time.sleep`` at call time.
    """
    source_id = "imf_weo"
    t0 = time.time()

    # Try local file first. An explicitly-passed local path that is
    # missing/not a regular file is a clear local error — never a
    # silent fallthrough to a network download.
    if local_file is not None:
        local_path = Path(local_file)
        try:
            local_stat = local_path.stat()
        except OSError:
            return _error_result(
                config, source_id,
                f"Local WEO file not found or not a regular file: {local_path}",
                t0,
            )
        if not stat_module.S_ISREG(local_stat.st_mode):
            return _error_result(
                config, source_id,
                f"Local WEO file not found or not a regular file: {local_path}",
                t0,
            )
        if local_stat.st_size > MAX_DOWNLOAD_BYTES:
            return _error_result(
                config, source_id,
                f"Local WEO file {local_path} exceeds the "
                f"{MAX_DOWNLOAD_BYTES}-byte size limit.",
                t0,
            )
        return _process_weo_file(config, local_path, t0)

    # Auto-download from the configured URL (no release URL in logic).
    # Tolerate bytes/non-string values smuggled in via model_copy(update=...)
    # (which bypasses validation): decode or error, never raise TypeError.
    raw_url = getattr(config, "imf_weo_url", None)
    if isinstance(raw_url, bytes):
        try:
            raw_url = raw_url.decode()
        except UnicodeDecodeError:
            return _error_result(
                config, source_id,
                f"IMF WEO download URL is not valid UTF-8: "
                f"{_scrub_userinfo(repr(raw_url))}",
                t0,
            )
    if raw_url is not None and not isinstance(raw_url, str):
        return _error_result(
            config, source_id,
            f"IMF WEO download URL must be a string, "
            f"got {type(raw_url).__name__}.",
            t0,
        )
    url = (raw_url or "").strip()
    if not url:
        return _error_result(
            config, source_id,
            "IMF WEO download URL is not configured: set "
            "PipelineConfig.imf_weo_url or the IMF_WEO_URL environment variable.",
            t0,
        )

    public_url = _public_url(url)
    try:
        scheme = urlparse(url).scheme.lower()
    except ValueError:
        return _error_result(
            config, source_id,
            f"IMF WEO download URL is invalid: {_scrub_userinfo(url)}",
            t0,
        )
    if scheme not in {"http", "https"}:
        return _error_result(
            config, source_id,
            f"IMF WEO download URL must use http(s): {public_url}",
            t0,
        )

    # Connect/status phase only, with bounded retry. The response of
    # every failed attempt is closed before retrying or returning;
    # URL validation above and streaming below are never retried.
    attempts = max(1, int(max_attempts))
    sleep_fn = sleep if sleep is not None else time.sleep
    jitter_rng = rng if rng is not None else random.Random()
    r = None
    for attempt in range(attempts):
        try:
            r = requests.get(url, timeout=120, stream=True)
            r.raise_for_status()
            break
        except requests.HTTPError as e:
            _close_quietly(r)
            err_resp = getattr(e, "response", None)
            if err_resp is not None and err_resp is not r:
                _close_quietly(err_resp)
            r = None
            if attempt < attempts - 1 and _is_retryable_error(e):
                delay = _retry_delay(e, attempt, base_delay, max_delay, jitter_rng)
                sleep_fn(delay)
                continue
            status = _response_status_code(getattr(e, "response", None))
            return _error_result(
                config, source_id,
                f"IMF WEO download failed with HTTP "
                f"{status if status is not None else 'unknown'} for "
                f"{public_url}: {_scrub_userinfo(str(e))}",
                t0,
            )
        except ValueError as e:
            if r is not None:
                with suppress(Exception):
                    r.close()
                r = None
            return _error_result(
                config, source_id,
                f"IMF WEO download failed for {public_url}: "
                f"{_scrub_userinfo(str(e))}",
                t0,
            )
        except requests.RequestException as e:
            _close_quietly(r)
            err_resp = getattr(e, "response", None)
            if err_resp is not None and err_resp is not r:
                _close_quietly(err_resp)
            r = None
            if attempt < attempts - 1 and _is_retryable_error(e):
                delay = _retry_delay(e, attempt, base_delay, max_delay, jitter_rng)
                sleep_fn(delay)
                continue
            return _error_result(
                config, source_id,
                f"IMF WEO download failed for {public_url}: "
                f"{_scrub_userinfo(str(e))}",
                t0,
            )

    # Stream with a size cap: the workbook is ~5 MB; never materialise an
    # unbounded response body from a (mis)configured endpoint. The
    # response is always closed, including on oversize/error returns.
    assert r is not None  # loop exits only via a successful response
    try:
        chunks: list[bytes] = []
        total = 0
        for chunk in r.iter_content(chunk_size=1024 * 1024):
            if not chunk:
                continue
            if isinstance(chunk, str):
                return _error_result(
                    config, source_id,
                    f"IMF WEO download from {public_url} returned a "
                    f"text chunk instead of bytes.",
                    t0,
                )
            total += len(chunk)
            if total > MAX_DOWNLOAD_BYTES:
                return _error_result(
                    config, source_id,
                    f"IMF WEO download from {public_url} exceeds the "
                    f"{MAX_DOWNLOAD_BYTES}-byte size limit.",
                    t0,
                )
            chunks.append(chunk)
    except (requests.RequestException, ValueError) as e:
        return _error_result(
            config, source_id,
            f"IMF WEO download failed for {public_url}: {_scrub_userinfo(str(e))}",
            t0,
        )
    finally:
        with suppress(Exception):
            r.close()

    content = b"".join(chunks)

    # Verify it's actually an Excel file
    if content[:4] != b'PK\x03\x04':
        return _error_result(
            config, source_id,
            f"Downloaded file from {public_url} is not a valid Excel file.",
            t0,
        )

    return _process_weo_content(config, content, public_url, t0)


def _process_weo_file(
    config: PipelineConfig, local_file: Path, t0: float
) -> FetchResult:
    try:
        with open(local_file, "rb") as f:
            content = f.read()
    except OSError as e:
        return _error_result(
            config, "imf_weo",
            f"Could not read local WEO file {local_file}: {e}",
            t0,
        )
    return _process_weo_content(config, content, str(local_file), t0)


def _process_weo_content(
    config: PipelineConfig,
    content: bytes,
    url: str,
    t0: float,
) -> FetchResult:
    source_id = "imf_weo"
    # Always recompute: never trust a caller-supplied checksum.
    checksum = hashlib.sha256(content).hexdigest()

    # Parse Excel — select data sheets by name; never read the cover sheet.
    # Start with a dummy closer so the finally below is branch-free even
    # when ExcelFile construction itself raises.
    workbook: io.BytesIO | pd.ExcelFile = io.BytesIO()
    try:
        workbook = pd.ExcelFile(io.BytesIO(content))
        # Cast only: sheet names are str at runtime (stubs widen to int|str).
        sheet_names = cast(list[str], workbook.sheet_names)
        missing = [s for s in DATA_SHEETS if s not in sheet_names]
        if missing:
            return _error_result(
                config, source_id,
                f"WEO workbook is missing expected data sheet(s) {missing}; "
                f"found {sheet_names}. Refusing partial data and refusing "
                f"to read the first/cover sheet as data.",
                t0,
            )
        frames = []
        for sheet in DATA_SHEETS:
            df = pd.read_excel(workbook, sheet_name=sheet)
            if df.empty:
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} is empty.",
                    t0,
                )
            # Normalise header labels to str: Excel header cells are typed,
            # so one sheet may use int years (2025) and another strings
            # ("2025"); concat would then emit duplicate parquet fields
            # that read_raw cannot read back. Duplicates WITHIN a sheet
            # after str() (2025 and "2025" side by side) are a parse error.
            df.columns = [str(c) for c in df.columns]
            if df.columns.duplicated().any():
                dups = sorted({c for c in df.columns if list(df.columns).count(c) > 1})
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} has duplicate column "
                    f"label(s) after normalisation: {dups}.",
                    t0,
                )
            reserved = RESERVED_COLUMNS & set(df.columns)
            if reserved:
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} contains reserved "
                    f"column(s) {sorted(reserved)}.",
                    t0,
                )
            missing_cols = REQUIRED_COLUMNS - set(df.columns)
            if missing_cols:
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} is missing expected "
                    f"column(s) {sorted(missing_cols)}; "
                    f"found {list(df.columns)[:10]}.",
                    t0,
                )
            all_null_required = [
                c for c in sorted(REQUIRED_COLUMNS) if df[c].isna().all()
            ]
            if all_null_required:
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} has all-null required "
                    f"column(s) {all_null_required}.",
                    t0,
                )
            if not (set(df.columns) - REQUIRED_COLUMNS):
                return _error_result(
                    config, source_id,
                    f"WEO data sheet {sheet!r} has no data columns "
                    f"beyond the required sentinels {sorted(REQUIRED_COLUMNS)}.",
                    t0,
                )
            df = df.copy()
            df["sheet_name"] = sheet
            frames.append(df)
        # NOTE: column sets are NOT required to be identical across sheets —
        # the live workbook itself differs (Countries carries
        # ``METHODOLOGY.ID`` where the other sheets carry ``METHODOLOGY``).
        # Concat below unions them (missing entries become null); the
        # sentinel-column check above guards against a shifted header row.
        # Drop per-frame all-NA columns before concat (deprecated pandas
        # behaviour otherwise). No explicit reindex: concat unions columns
        # itself, and reindexing would upcast sheet-only bool columns to
        # float (True -> 1.0).
        frames = [f.dropna(axis=1, how="all") for f in frames]
        df = pd.concat(frames, ignore_index=True, sort=False)
        df = _stringify_mixed_columns(df)
        # (Required sentinels cannot vanish here: per-sheet checks above
        # reject missing/all-null sentinels, and dropna(how="all") only
        # drops columns that are entirely null in a frame.)
        if not (set(df.columns) - REQUIRED_COLUMNS - RESERVED_COLUMNS - {"sheet_name"}):
            return _error_result(
                config, source_id,
                "WEO data has no data columns beyond the required "
                "sentinels after concat.",
                t0,
            )
    except Exception as e:
        return _error_result(
            config, source_id,
            f"Could not parse WEO file: {e}",
            t0,
        )
    finally:
        with suppress(Exception):
            workbook.close()

    df["source_id"] = source_id
    df["source_variable"] = "imf_weo"
    records = len(df)
    vintage = _derive_vintage(url, sheet_names)

    # Publish with compensation. Filesystem + SQLite cannot be jointly
    # atomic (no shared transaction), so: snapshot the prior DB row,
    # write a unique temp parquet, hardlink-backup any prior parquet,
    # rename into place, then record metadata. On any failure —
    # Exception or BaseException (e.g. KeyboardInterrupt) — the prior
    # parquet and DB row are restored best-effort and temp files
    # removed, so a fetch that did not report success exposes no new
    # data. Residual windows: a hard kill (power loss / SIGKILL)
    # between rename and metadata commit, and concurrent publishes
    # racing on final_path/DB snapshot, can leave DB and parquet
    # briefly describing different vintages until the next successful
    # fetch; the parquet body itself is never partially visible.
    unique = uuid.uuid4().hex
    tmp_source_id = f".{source_id}.tmp{unique}"
    tmp_path = config.raw_dir / f"{tmp_source_id}.parquet"
    backup_path = config.raw_dir / f".{source_id}.bak{unique}.parquet"
    final_path = config.raw_dir / f"{source_id}.parquet"
    published = False
    backed_up = False
    prior_row = None

    def _compensate() -> None:
        with suppress(OSError):
            tmp_path.unlink(missing_ok=True)
        if published:
            with suppress(OSError):
                if backed_up:
                    os.replace(backup_path, final_path)
                else:
                    final_path.unlink(missing_ok=True)
            with suppress(Exception):
                if prior_row is not None:
                    record_source_version(
                        config.metadata_db, "imf", prior_row["version"],
                        checksum=prior_row["checksum_sha256"] or "",
                        records=prior_row["records_fetched"] or 0,
                        fetched_at=prior_row["fetched_at"],
                        url=prior_row["url"],
                        fmt=prior_row["format"] or "xlsx",
                        notes=prior_row["notes"],
                    )
                else:
                    delete_source_version(config.metadata_db, "imf")
        else:
            # Also removes a partial backup left by a failed copy2.
            with suppress(OSError):
                backup_path.unlink(missing_ok=True)

    try:
        prior_row = get_source_info(config.metadata_db, "imf")
        write_raw(df, tmp_source_id, config.raw_dir)
        if final_path.exists():
            try:
                os.link(final_path, backup_path)
            except OSError:
                shutil.copy2(final_path, backup_path)
            backed_up = True
        os.replace(tmp_path, final_path)
        published = True
        record_source_version(
            config.metadata_db, "imf", vintage,
            checksum=checksum, records=records,
            fetched_at=datetime.now(timezone.utc).isoformat(),
            url=url, fmt="xlsx",
            notes=(
                "vintage could not be derived from URL or sheet titles"
                if vintage == "WEO_unknown" else None
            ),
        )
        duration = time.time() - t0
        record_fetch(
            config.metadata_db, source_id, "success",
            records=records, checksum=checksum,
            cache_hit=False, duration=duration,
        )
        if backed_up:
            with suppress(OSError):
                backup_path.unlink(missing_ok=True)
    except Exception as e:
        _compensate()
        return _error_result(
            config, source_id,
            f"Could not store WEO data: {e}",
            t0,
        )
    except BaseException:
        _compensate()
        raise

    return FetchResult(
        source_id=source_id, status="success",
        records_fetched=records, checksum_sha256=checksum,
        cache_hit=False, source_version=vintage,
    )
