# Plan: external fragility — retry/backoff in the shared cache fetch, secret scrubbing, WEO re-pin runbook

**Status: IMPLEMENTED 2026-12-15 on branch `agent/fragility-retry`
(items 1–4; see Implementation record at end). Revised after independent
plan review (2026-12-15). Sequence note: the retry change should land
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

## Implementation record (2026-12-15, branch `agent/fragility-retry`)

Implemented items 1–4 on top of base `4a0e8fa`, in four commits
(`cd90911` cache retry, `70862c0` IMF connect retry, `d53975e`
scrubbing, `c5d84d3` runbook), plus this record. Not pushed/merged.

**Item 1 — `fetch_with_cache` retry (`data_pipeline/storage/cache.py`).**
Extended in place with back-compatible kwargs `max_attempts=3`
(total tries, clamped to ≥1), `base_delay=1.0`, `max_delay=60.0`,
`sleep=time.sleep`, `rng=None` (→ fresh `random.Random()`). Backoff
`min(max_delay, base_delay * 2**attempt) * rng.uniform(0.5, 1.5)`;
delta-seconds `Retry-After` is honoured exactly, capped at 60s,
with no jitter draw; HTTP-date/unparseable/negative values fall
back to backoff. Classification: `HTTPError` by
`getattr(e.response, "status_code", None)` (429/5xx only, so 403
and other 4xx get exactly 1 call; `response=None` ⇒ non-retryable),
otherwise `ConnectionError`/`Timeout` only. **Deviation found by
test:** in the installed `requests`, `ChunkedEncodingError` derives
from `RequestException`, not `ConnectionError` (plan's parenthesis
assumed otherwise), so it is listed explicitly as retryable —
required for the mid-body `response.content` retry (content is
read inside the loop, hashed from the in-hand bytes, and cache
files are written only after a fully successful attempt).

**Item 2 — IMF connect-phase retry (`connectors/imf_weo.py`).**
Bounded loop around only `requests.get(stream=True)` +
`raise_for_status()` per attempt, reusing the cache module's
classifier/delay helpers; the failed attempt's response is closed
(and reset) every time, final failure returns the scrubbed
`_error_result` with the original HTTP/generic message shapes
(incl. `HTTP unknown`). Injectable keyword-only
`max_attempts/base_delay/max_delay/sleep/rng` on `fetch_imf_weo`
(`sleep=None` resolves to `time.sleep` at call time). Never
retried: URL/scheme `ValueError` validation (before the loop),
connect-phase `ValueError` (separate non-retry branch), mid-stream
failures after a 200, non-PK bodies, parse errors; 403 = single
attempt. Note the pre-existing offline timeout test now exercises
the retry path (3 attempts before its error assertions).

**Item 3 — `scrub_secrets` (`storage/cache.py`, one home).**
Strips `scheme://user:pass@` userinfo (same regex as IMF's old
local one) and redacts query credentials `api_key` /
`subscription-key` / `key` → `=REDACTED`, case-insensitive on the
name (name preserved), value `[^&\s]*`. The delimiter is
`^`/whitespace/`?`/`&` — slightly broader than the plan's `[?&]`
so a bare `api_key=…` at text start/after a space is also redacted,
while lookalikes (`monkey=`, `keyboard=`) are untouched. Applied
in FRED and EIA error paths (one `scrubbed` value feeds both
`record_fetch` and the `FetchResult`), IMF `_scrub_userinfo` now
delegates to it (local `_USERINFO_RE` removed; userinfo behaviour
unchanged), and IMF `_public_url` also runs `scrub_secrets` over
the reconstructed URL so a query secret in the configured URL
cannot leak via `public_url` (normal URLs unaffected).
**Overlap warning:** `connectors/eia.py` changes were kept
minimal/localized (one import line, a ruff blank-line fix in the
import block, and the `except` block) because another branch may
touch `eia.py` — on conflict, keep that branch's logic and reapply
the `scrubbed = scrub_secrets(str(e))` substitution there.

**Item 4 — runbook (`docs/runbooks/weo-repin.md`).** Detect (weekly
`network-tests.yml` tripwire naming `imf_weo`; repo watchers get
failure mail — the workflow does not gate merges; mid-Apr/Oct
calendar), find ("WEO Entire Dataset in Excel" on the IMF Data
portal page; landing-page 403 to plain `requests` marked as
reported experience, unverified), update (`config.py` default or
`IMF_WEO_URL` env, preferred on servers; empty/whitespace env
*disables* by presence-based design — footgun flagged), verify
(`-m network -k IMFWEO`, confirmed by `--collect-only` to select
exactly the one live test; its actual assertions transcribed:
success, `WEO_<Mon><Year>` ≠ `WEO_unknown`, exact sheet set,
sha256 vs DB record), record (changelog table seeded with the
pre-existing `WEO_Oct2026` pin).

**Tests.** TDD per item (red first, then green). New:
`data_pipeline/tests/test_cache.py` (17 retry + 7 scrub tests),
7 IMF connect-retry tests in `test_remaining_connectors.py`,
FRED/EIA secret-leak tests in `test_connectors_offline.py`,
2 IMF scrub tests. Full default suite
(`PYTHONPATH=$PWD …/python -m pytest`): baseline at base
**1336 passed, 1 skipped, 20 deselected** → after item 1:
**1353 passed** → after item 2: **1360 passed** → after item 3:
**1371 passed** → after item 4 (docs only): **1371 passed,
1 skipped, 20 deselected** (final). Ruff `E/F/I` clean on all
touched files. `PipelineConfig.retry_attempts` remains unwired
(as planned); no callsite changes were needed for existing
`fetch_with_cache` users.

### Integration addendum (followups-integration, post-review fixes)

Merged with `agent/mypy-datapipeline` (eia.py union verified:
typing annotation + scrubbed logging coexist). Review fixes applied
on integration:

- Classification is now **status-as-veto + type allowlist**: a
  present status vetoes retry unless 429/5xx, and status alone never
  grants retry to non-retryable exception types (e.g. `ValueError`
  carrying a 503 response is not retried, matching IMF's separate
  ValueError branch). This supersedes the stage description above
  ("HTTPError by status, otherwise ConnectionError/Timeout only").
- `scrub_secrets` query regex uses a negative lookbehind
  (`(?<![A-Za-z0-9_-])`) with value terminators `[^&\s#;]*` and
  accepts `api[-_]?key`/`subscription[-_]?key` variants; userinfo
  regex is greedy to the last `@` before the path. Cache-meta URL
  is scrubbed too. Supersedes the stage delimiter description.
- `fetch_with_cache` closes abandoned/successful responses
  (deduped `{response, exc.response}`), matching IMF's per-attempt
  closes; IMF handlers likewise close a distinct `e.response`.
- Counts on the integrated branch (follow-up fixes included):
  `test_cache.py` collects 27 tests at that stage; full default
  suite re-verified at integration (see integration commit).
