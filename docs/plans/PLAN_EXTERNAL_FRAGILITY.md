# Plan: external fragility — retry/backoff for fetches + WEO re-pin runbook

**Status: PLAN ONLY — awaiting approval. Two independent items; the
retry helper is code, the re-pin runbook is documentation.**

## Problem (verified)

- No connector retries: `fetch_with_cache`
  (`data_pipeline/storage/cache.py`) makes one `requests.get` (line 55)
  and propagates `RequestException`; direct-request connectors
  (IMF, FRED, OWID family, …) likewise fail on the first transient
  403/429/5xx/timeout. Observed in practice: the IMF portal returns 403
  under repeated fetches, flaking bulk live runs while single fetches
  succeed.
- WEO URL rot recurs every Apr/Oct release (portal GUID changes): the
  current Oct-2026 URL is a config default today and will 404 at the
  next re-pin (~April 2027). Detection exists (configurable URL +
  weekly tripwire + clear 404 error), but there is no written re-pin
  procedure.

## Item 1 — shared retry/backoff helper

1. **Design first (no code):** add `fetch_with_retries` (or extend
   `fetch_with_cache`) in `storage/cache.py`:
   - retry on `ConnectionError`/`Timeout` and HTTP 429/5xx (raise_for_status
     surfaced as exceptions — classify by `e.response.status_code` when present);
   - exponential backoff with jitter (base ~1s, cap ~30s, max ~4 attempts),
     honour `Retry-After` when present (cap it);
   - never retry 4xx other than 429, never retry programming errors;
   - parametrisable in tests (sleep function injected / monkeypatched so
     unit tests don't actually sleep);
   - logging/result contract unchanged: final failure still raises into
     each connector's existing `except RequestException` path, which
     records the fetch error (ensure-init makes that safe).
2. **Red tests:** fake `requests.get` failing twice then succeeding →
   success + call count; 404 → no retry (call count 1); `Retry-After`
   respected via fake sleep recorder; exhaustion raises after N calls.
3. **Adopt incrementally:** `fetch_with_cache` users first (World Bank,
   NOAA, GCP, EDGAR, USGS, Nebel — one helper change covers all), then
   the IMF direct fetch (streaming path: retry only the initial
   connect/status phase, not mid-stream — mid-stream failures keep
   today's error result), then other direct-request connectors only if
   trivial (`requests.get` call-site swap). Each adoption is its own
   commit with existing offline tests still green (fakes may need a
   `status_code` attribute where the helper inspects it).
4. **Verify:** offline retry tests, full default suite, one
   `-m network` run (noting IMF 403 flakiness may still appear under
   bulk fetching — retry reduces but cannot eliminate portal-side
   rate limiting; do not chase 100% live pass rate as a criterion).

## Item 2 — WEO re-pin runbook (documentation only)

Add `docs/runbooks/weo-repin.md` (or a section in the data-pipeline
README if one exists — check during implementation):

1. Detect: weekly tripwire failure mentioning `imf_weo` HTTP 404, or
   release calendar (WEO publishes mid-April / mid-October).
2. Find the new entire-dataset URL: IMF Data portal WEO dataset page →
   "WEO Entire Dataset in Excel" link (note: the landing page 403s to
   `requests`; use a browser/`curl -A` fetch to read the link).
3. Update `imf_weo_url` default in `data_pipeline/config.py` **or**
   set `IMF_WEO_URL` in the deployment environment (preferred for
   servers); update the vintage expectation in the live test only if
   sheet names changed.
4. Verify: `pytest data_pipeline/tests/test_remaining_connectors.py -k IMFWEO -m network`
   (live download + read-back asserts), then one full `-m network` run.
5. Record the new vintage/URL/date in the runbook's changelog table.

## Files touched (expected)

- `data_pipeline/storage/cache.py` — retry helper + adoption
- `data_pipeline/connectors/imf_weo.py` — connect-phase retry only
- `data_pipeline/tests/test_cache.py` (or offline connector tests) — retry tests
- `docs/runbooks/weo-repin.md` — new

## Risks / open questions

- Retry storms against an already rate-limiting portal can worsen 403s:
  jitter + `Retry-After` respect + modest caps are part of the design,
  and the scheduled tripwire (weekly, single run) is gentler than
  bulk local live runs.
- `fetch_with_cache` caches successes only today; ensure failed
  attempts never write partial cache files (existing code writes only
  after `raise_for_status` — keep that invariant under retry).
- Adding retry to every direct `requests.get` site is churn; adoption
  beyond cache-users + IMF only where a connector shows flakiness.
