# Plan: external fragility — retry/backoff in the shared cache fetch, secret scrubbing, WEO re-pin runbook

**Status: PLAN ONLY — awaiting approval. Revised after independent plan
review (2026-12-15). Sequence note: the retry change should land
before USGS phase 2 / Nebel extraction / Berkeley auto-download create
new fetch consumers, so they inherit it for free.**

## Problem (verified)

- `fetch_with_cache` (`data_pipeline/storage/cache.py:55`) makes one
  `requests.get`; 14 connector modules use it (World Bank, NOAA, GCP,
  EDGAR, USGS (lazy), Nebel, PRIMAP, Carbon Atlas, UNDP, Climate
  TRACE, GCB, NASA GISS, OECD, CEDS ×2 callsites). Direct-fetch
  connectors (IMF streaming, FRED, OWID family, …) likewise fail on
  the first transient error. Observed: IMF portal 403s under repeated
  fetches while single fetches succeed.
- FRED/EIA put keys in query params and log `str(e)` (URL included)
  into `FetchResult`/`fetch_log` — secrets can leak into logs
  (IMF's `_scrub_userinfo` covers userinfo only, not query strings).
- WEO URL re-pins every Apr/Oct release (next ~April 2027). Detection
  exists (configurable URL, clear 404, weekly tripwire); no written
  re-pin procedure.

## Item 1 — retry inside `fetch_with_cache` (extend in place, decided)

**Decision pinned by this plan: extend `fetch_with_cache` in place**
(back-compatible optional kwargs), not a new helper. Rationale: one
file changes, all 14 existing callers and their offline fakes
(patch-target convention `connectors.<mod>.fetch_with_cache`) keep
working unchanged; a new name would mean 15 callsite edits + fake churn.

Design:

- Signature additions with defaults preserving today's behaviour
  shape: `max_attempts: int = 3` (total tries: initial + 2 retries —
  matching `PipelineConfig.retry_attempts = 3`'s default value, though
  the config field is not wired through callers in this pass; helper
  default is the operative value, stated here to avoid two sources
  of truth drifting), `base_delay: float = 1.0`,
  `sleep: Callable[[float], None] = time.sleep`,
  `rng: random.Random | None = None` (jitter source; tests inject a
  seeded RNG + recording sleep for determinism).
- **Retry policy (explicit decision):** retry only on
  `ConnectionError`/`Timeout` and HTTP 429/5xx. **403 is NOT retried**
  (shared helper or IMF): portal 403s persist for minutes and
  retrying worsens rate limiting; the mitigations are the disk cache
  (IMF fetch is not cached — see Item 2 note), rerun, and the weekly
  tripwire cadence. Red tests must pin 403 → exactly 1 call. (A
  blanket 403 retry would also break FAOSTAT's expired-token→skipped
  semantics if ever adopted there; FAOSTAT does not use
  `fetch_with_cache` today — keep it that way.)
- `Retry-After`: delta-seconds form honoured (capped at 60s);
  HTTP-date form ignored → falls back to backoff (stated, not guessed).
- Status classification via `getattr(e.response, "status_code", None)`
  (fakes with `response=None` must classify as non-retryable-or-retryable
  by exception type only — pin in tests).
- **Content materialization inside the retry loop:** read
  `response.content` within the attempt (cache.py:59 today) so
  mid-body `ChunkedEncodingError` (a `ConnectionError` subclass) is
  also retried; cache files are written only after a fully successful
  attempt (existing invariant preserved — failed attempts write nothing).
- Jitter: `delay = min(cap, base * 2**attempt) * rng.uniform(0.5, 1.5)`
  (or equivalent documented formula); tests inject `random.Random(0)`
  and a recording sleep, asserting call counts and delay bounds, never
  wall-clock time.

Adoption: automatic for all `fetch_with_cache` users (no callsite
changes). Direct-fetch connectors beyond IMF: only where flakiness is
observed (avoid churn); FRED's double-request is already removed.

## Item 2 — IMF connect-phase retry (bounded, enumerated)

IMF adoption is *not* automatic (streaming direct fetch). Enumerated
loop, preserving existing safety properties:

1. Per attempt: `requests.get(url, timeout=120, stream=True)` +
   `raise_for_status()`; **close the response on every failed attempt**
   (existing close logic), scrubbed `_error_result` on final failure.
2. Retry only the Item-1 classes (429/5xx/timeout/connection) at the
   connect/status phase. **Never retry:** the `ValueError`
   URL-validation/scheme branches (before the loop), mid-stream
   failures after a 200 (content already partially consumed — today's
   error result stands), non-PK bodies, parse errors.
3. 403 → single attempt + clear logged error (Item 1 policy).

## Item 3 — shared secret scrubbing for logs

Add `scrub_secrets(text)` next to the retry helper (in
`storage/cache.py` or a small `data_pipeline/observability` helper —
implementer's choice, one home only): strips userinfo
(`scheme://user:pass@` → `scheme://`) **and** query credentials
(`[?&](api_key|subscription-key|key)=[^&\s]*` → `\1=REDACTED`).
Apply in FRED/EIA error paths (`str(e)` currently leaks `api_key=`
into `FetchResult`/fetch_log) and reuse from IMF's `_scrub_userinfo`
(refactor IMF to call the shared helper, behaviour unchanged for
userinfo). Comtrade's header-only key (manual-connectors plan) is the
pattern that avoids the problem upstream. Tests: fake exceptions with
realistic `requests` messages embedding URLs with keys/userinfo →
assert secrets absent from result + fetch_log.

## Item 4 — WEO re-pin runbook (documentation only, lands independently)

New `docs/runbooks/weo-repin.md`:

1. **Detect:** weekly tripwire failure naming `imf_weo` (someone must
   watch Actions notifications for the scheduled workflow — repo
   watchers get failure mail; optionally a follow-up issue-creation
   step, not in this plan), or the release calendar (mid-April /
   mid-October).
2. **Find the new URL:** IMF Data portal WEO dataset page →
   "WEO Entire Dataset in Excel" link. (Reported experience: the
   landing page 403s to plain `requests`; use a browser or
   `curl -A` fetch to read the link — unverified from automated probes.)
3. **Update:** `imf_weo_url` default in `data_pipeline/config.py`, or
   set `IMF_WEO_URL` in the deployment environment (preferred on
   servers). **Footgun warning:** empty/whitespace `IMF_WEO_URL`
   *disables* the download by design (presence-based precedence) —
   never set it empty in production env files.
4. **Verify:** `pytest -m network -k IMFWEO` — the live test asserts
   success, `source_version` derived from the filename vintage
   (`WEO_<Mon><Year>`, not `WEO_unknown`), exact sheet set
   `{Countries, Country Groups, Commodity Prices}` in read-back
   parquet, and sha256 matching the DB record. Update expectations
   only if sheet names/structure actually changed.
5. **Record:** append vintage/URL/date to the runbook changelog table.

## Files touched (expected)

- `data_pipeline/storage/cache.py` — retry in `fetch_with_cache`,
  `scrub_secrets` helper
- `data_pipeline/connectors/imf_weo.py` — connect-phase retry loop
- `data_pipeline/connectors/fred.py`, `eia.py` — scrubbed error logging
- Tests: cache retry tests (new `test_cache.py`), offline connector
  fakes gain `status_code` where the classifier needs it
- `docs/runbooks/weo-repin.md` — new

## Risks / open questions

- Retry storms vs rate-limiting portals: jitter + `Retry-After` +
  modest caps; 403 deliberately not retried (Item 1 decision).
- Inherited cache-key caveat (not fixed here): cache filename is
  `source_id` only, freshness ignores url/params (`cache.py:44-52`) —
  safe today only by per-source convention (e.g. CEDS shares one key
  for one URL). Recorded as a risk for any future multi-URL source.
- `PipelineConfig.retry_attempts` remains unwired unless a caller
  needs it; helper default (3 total tries) is the operative value —
  revisit if a connector needs a different budget.
