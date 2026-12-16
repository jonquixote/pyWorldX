"""pyWorldX Data Pipeline — HTTP response cache with TTL + content-hash."""

from __future__ import annotations

import hashlib
import random
import re
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Optional

import requests  # type: ignore[import-untyped]

_RETRY_AFTER_CAP_SECONDS = 60.0

_USERINFO_RE = re.compile(r"://[^/\s?#]+@")
# Negative lookbehind (not a delimiter class) so fragments/semicolons
# are covered too, while names merely containing "key" (monkey=,
# keyboard=) are left alone. Note: names merely *ending* in a secret
# name (my_api_key=) are deliberately not matched.
_QUERY_SECRET_RE = re.compile(
    r"((?<![A-Za-z0-9_-])(?:api[-_]?key|subscription[-_]?key|key)=)[^&\s#;]*",
    re.IGNORECASE,
)
_HEADER_SECRET_RE = re.compile(
    r"((?:api[-_]?key|subscription[-_]?key|x-api-key)\s*:\s*)[^\s,;]+",
    re.IGNORECASE,
)
_AUTH_HEADER_RE = re.compile(
    r"((?:authorization)\s*:\s*(?:[A-Za-z][\w-]*\s+)?)[^\s,;]+",
    re.IGNORECASE,
)


def scrub_secrets(text: str) -> str:
    """Strip URL userinfo and credentials from free text.

    Removes ``scheme://user:pass@`` userinfo, redacts query
    parameters named ``api_key``/``subscription-key``/``key`` (and
    ``api-key`` variants), and redacts header-shaped credentials
    (``Api-Key: …``, ``Authorization: Bearer/Basic …``).
    ``requests`` exception messages embed the raw URL, so scrubbing
    must apply to exception text before it is logged into a
    ``FetchResult``/``fetch_log``. Note: ordinary prose containing
    e.g. ``authorization:`` can be over-redacted (fail-safe direction
    for a log scrubber).
    """
    scrubbed = _USERINFO_RE.sub("://", text)
    scrubbed = _QUERY_SECRET_RE.sub(r"\1REDACTED", scrubbed)
    scrubbed = _HEADER_SECRET_RE.sub(r"\1REDACTED", scrubbed)
    return _AUTH_HEADER_RE.sub(r"\1REDACTED", scrubbed)



def _response_status_code(response: object) -> Optional[int]:
    """Best-effort int status code from a response-like object."""
    status = getattr(response, "status_code", None)
    if isinstance(status, bool):
        return None
    if isinstance(status, int):
        return status
    if isinstance(status, str):
        try:
            return int(status.strip())
        except ValueError:
            return None
    return None


def _is_retryable_error(exc: BaseException) -> bool:
    """Retry policy: ConnectionError/Timeout, and HTTP 429/5xx only.

    403 and every other 4xx are deliberately not retried. An
    ``HTTPError`` without a response status is non-retryable here.
    """
    # Status as veto: a ConnectionError/Timeout carrying a 403 (or
    # other non-429/5xx status) response must not be retried. Status
    # alone never grants retry — the exception type must also qualify.
    status = _response_status_code(getattr(exc, "response", None))
    if status is not None and not (status == 429 or 500 <= status <= 599):
        return False
    if isinstance(exc, requests.HTTPError):
        return status is not None and (status == 429 or 500 <= status <= 599)
    # ChunkedEncodingError is listed explicitly: in current ``requests``
    # it derives from RequestException, not ConnectionError, yet a
    # mid-body chunk failure is exactly the transient case retrying
    # ``response.content`` inside the loop exists for.
    retryable_types = (
        requests.ConnectionError,
        requests.Timeout,
        requests.exceptions.ChunkedEncodingError,
    )
    return isinstance(exc, retryable_types)


def _retry_after_seconds(response: object) -> Optional[float]:
    """Delta-seconds ``Retry-After`` capped at 60s; HTTP-date ignored."""
    headers = getattr(response, "headers", None)
    if headers is None:
        return None
    raw: Any = None
    try:
        raw = headers.get("Retry-After")
    except AttributeError:
        return None
    if raw is None:
        try:
            items = headers.items()
        except AttributeError:
            return None
        for key, value in items:
            if isinstance(key, str) and key.lower() == "retry-after":
                raw = value
                break
    if raw is None:
        return None
    try:
        seconds = int(str(raw).strip())
    except ValueError:
        return None  # HTTP-date form: ignored, fall back to backoff.
    if seconds < 0:
        return None
    return min(float(seconds), _RETRY_AFTER_CAP_SECONDS)


def _retry_delay(
    exc: BaseException,
    attempt: int,
    base_delay: float,
    max_delay: float,
    rng: random.Random,
) -> float:
    """Delay before the next attempt for a failed attempt (0-based)."""
    retry_after = _retry_after_seconds(getattr(exc, "response", None))
    if retry_after is not None:
        return retry_after
    capped = min(max_delay, base_delay * (2**attempt))
    return float(capped * rng.uniform(0.5, 1.5))



def _close_quietly(response: object) -> None:
    """Close a response-like object if it has a callable close()."""
    close = getattr(response, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass


def content_hash(response: requests.Response) -> str:
    """SHA-256 hash of response content."""
    return hashlib.sha256(response.content).hexdigest()


def fetch_with_cache(
    url: str,
    cache_dir: Path,
    source_id: str,
    ttl_days: int = 7,
    headers: Optional[dict[str, Any]] = None,
    params: Optional[dict[str, Any]] = None,
    timeout: int = 30,
    max_attempts: int = 3,
    base_delay: float = 1.0,
    max_delay: float = 60.0,
    sleep: Callable[[float], None] = time.sleep,
    rng: Optional[random.Random] = None,
) -> tuple[bytes, str, bool]:
    """Fetch a URL with disk-based caching and bounded retry.

    Retry (``max_attempts`` total tries) applies only to
    ``ConnectionError``/``Timeout`` and HTTP 429/5xx; 403 and other
    4xx are not retried. Backoff is exponential with jitter
    (``min(max_delay, base_delay * 2**attempt) * rng.uniform(0.5, 1.5)``),
    honouring delta-seconds ``Retry-After`` capped at 60s (HTTP-date
    falls back to backoff). ``response.content`` is read inside the
    attempt loop so mid-body failures retry, and cache files are
    written only after a fully successful attempt.

    Args:
        url: URL to fetch.
        cache_dir: Directory for cached responses.
        source_id: Source identifier (used in cache filename).
        ttl_days: Time-to-live in days. 0 = always re-fetch.
        headers: Optional HTTP headers.
        params: Optional query parameters.
        timeout: Request timeout in seconds.
        max_attempts: Total tries (initial + retries); default 3.
        base_delay: Base backoff delay in seconds.
        max_delay: Cap on the exponential component of backoff.
        sleep: Injectable sleep (tests pass a recorder).
        rng: Injectable jitter source (tests pass a seeded Random).

    Returns:
        Tuple of (content, content_hash, cache_hit).
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    # Sanitize source_id for filename
    safe_id = source_id.replace("/", "_").replace("\\", "_")
    cache_file = cache_dir / f"{safe_id}.cache"
    meta_file = cache_dir / f"{safe_id}.meta"

    # Check if cache is fresh
    if cache_file.exists() and meta_file.exists() and ttl_days > 0:
        age_seconds = time.time() - meta_file.stat().st_mtime
        if age_seconds < ttl_days * 86400:
            return cache_file.read_bytes(), _file_hash(cache_file), True

    # Fetch from network with bounded retry. Content is materialised
    # inside the loop so a mid-body ChunkedEncodingError is retried
    # like any other transient failure (see _is_retryable_error);
    # cache files are written only after success.
    attempts = max(1, int(max_attempts))
    jitter_rng = rng if rng is not None else random.Random()
    for attempt in range(attempts):
        response = None
        try:
            response = requests.get(
                url, params=params, headers=headers, timeout=timeout
            )
            response.raise_for_status()
            content = response.content
        except Exception as exc:
            # Close abandoned responses (incl. the error's own response)
            # so pooled connections are not held across retries.
            targets = {
                id(response): response,
                id(getattr(exc, "response", None)): getattr(exc, "response", None),
            }
            for target in targets.values():
                if target is not None:
                    _close_quietly(target)
            if attempt < attempts - 1 and _is_retryable_error(exc):
                sleep(_retry_delay(exc, attempt, base_delay, max_delay, jitter_rng))
                continue
            raise

        _close_quietly(response)  # content is in hand; release the connection
        # Write to cache only after a fully successful attempt.
        cache_file.write_bytes(content)
        meta_file.write_text(f"fetched={time.time()}\nurl={scrub_secrets(url)}\n")
        return content, hashlib.sha256(content).hexdigest(), False

    raise AssertionError("unreachable: retry loop always returns or raises")


def clear_cache(cache_dir: Path, source_id: Optional[str] = None) -> int:
    """Clear cached responses.

    Args:
        cache_dir: Directory containing cached responses.
        source_id: If provided, only clear this source's cache.
                   If None, clear all cached responses.

    Returns:
        Number of cache files removed.
    """
    if not cache_dir.exists():
        return 0

    count = 0
    for ext in ("*.cache", "*.meta"):
        for f in cache_dir.glob(ext):
            if source_id is None:
                f.unlink()
                count += 1
            elif source_id.replace("/", "_").replace("\\", "_") in f.stem:
                f.unlink()
                count += 1
    return count


def cache_status(cache_dir: Path, source_id: str, ttl_days: int = 7) -> dict[str, Any]:
    """Check cache status for a source.

    Returns:
        Dict with 'exists', 'age_hours', 'fresh', 'size_bytes'.
    """
    safe_id = source_id.replace("/", "_").replace("\\", "_")
    cache_file = cache_dir / f"{safe_id}.cache"
    meta_file = cache_dir / f"{safe_id}.meta"

    if not cache_file.exists() or not meta_file.exists():
        return {"exists": False, "age_hours": None, "fresh": False, "size_bytes": 0}

    age_seconds = time.time() - cache_file.stat().st_mtime
    return {
        "exists": True,
        "age_hours": round(age_seconds / 3600, 1),
        "fresh": age_seconds < ttl_days * 86400,
        "size_bytes": cache_file.stat().st_size,
    }


def _file_hash(path: Path) -> str:
    """SHA-256 hash of a file's contents."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            h.update(chunk)
    return h.hexdigest()
