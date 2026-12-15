# Plan: manual-only and keyed connectors (Climate Watch, Berkeley, NASA, Comtrade, EIA facets)

**Status: PLAN ONLY — awaiting approval. Five independent workstreams;
each can land separately. Items 1–3 are decision/documentation plays,
item 4 is small, item 5 is a spike.**

## 1. UN Comtrade — API key support (small, do first)

Problem: connector sends no key (`params={period, reporterCode}` only);
live endpoint returns 401 without one, and the live test tolerates
`error|skipped`, masking it. Real envelope handling was fixed in the
follow-up branch (`data` key).

Plan:
- Add `comtrade_api_key` to `PipelineConfig` (field + `COMTRADE_API_KEY`
  env fallback, following the FRED/EIA pattern in `config.py`).
- Send it the way the Comtrade v1 API expects (verify against current
  ComtradePlus docs during implementation: subscription key header vs
  `key` param — do not guess in code without checking).
- Offline tests: fake `requests.get` asserts header/param present when
  key configured, absent when not; 401 → logged error result.
- Live test: skip visibly when no key configured (FRED pattern), so
  scheduled runs show skip vs pass honestly.
- Document key provisioning (free registration) in `.env.example`.

## 2. Climate Watch — stays manual, make that explicit and robust

Problem: connector always returns `skipped` (GraphQL needs session
tokens). This is an upstream limitation, not a code bug.

Plan (documentation-grade, half day):
- Keep `skipped` semantics; improve the error message to name exactly
  what a human must download and where to put the file.
- Accept an optional local CSV (`local_file` param, Berkeley pattern):
  if present, parse sector emissions CSV → raw long form. This turns
  "manual download helper" into a working manual-*ingest* path without
  pretending the API works.
- Tests: missing file → skipped with instructions; synthetic CSV →
  success + read-back.

## 3. Berkeley Earth — auto-download when servers return

Problem: connector docstring says servers unreachable; code only parses
a local file (parser itself works and is tested offline).

Plan:
- Add a probe/download attempt: try the documented Berkeley Earth
  dataset URLs (`berkeleyearth.org/datasets/...` Global_complete.txt
  mirrors — verify current URLs in step 1) via `fetch_with_cache`;
  on any failure fall back to today's skipped-with-instructions result.
- Keep local-file path first (existing behaviour/tests unchanged).
- Tests: fake cache returning synthetic txt → success; fake raising →
  skipped (not error), matching today's contract.

## 4. NASA Earthdata — NetCDF parsing (optional-dependency spike)

Problem: `fetch_nasa_earthdata` stores a metadata row for a manually
downloaded `.nc` file; parsing needs `netCDF4`, which is not a
dependency. Test currently feeds dummy bytes and asserts the metadata row.

Plan:
- Spike: `netCDF4` is available as a wheel for py3.11/3.12 (CI) — cost
  is one optional pipeline extra. Decide: add `netCDF4` to the
  `pipeline` extra (pin change — flag for owner) vs parse via
  `scipy.io.netcdf_file` (v3 only, already a core dep via SALib? verify)
  vs xarray (heavy, reject).
- If adopted: extract variables → time/area-mean long form
  (year, month, value) into raw parquet; metadata-row behaviour kept
  when netCDF4 is unavailable (clear error naming the missing extra,
  not a fake success).
- Tests: synthetic NetCDF written by the same library used to read
  (or scipy-written v3 fixture if scipy route chosen).

## 5. EIA facets encoding (spike + fix)

Problem: `connectors/eia.py` comment: "EIA v2 API facets require special
encoding; skip for now" — facets param is built as
`params.setdefault(f"facets[{name}][]", []).append(v)` which `requests`
encodes as repeated `facets[field][]=` params; whether EIA's v2 API
accepts that exact form is unverified, and there is no test.

Plan:
- Spike against EIA v2 docs/examples (and one live call with the local
  key): determine correct facet encoding (`facets[field][]` repeated
  vs comma-joined vs `facet[]` style), then fix `fetch_eia` to match.
- Offline test capturing params from a counting fake (like FRED's),
  asserting encoding + pagination offset behaviour.
- Remove the stale comment; if the API rejects facets for some routes,
  surface its error JSON instead of silently returning unfiltered data.

## Verification (all items)

Per-item offline tests in `test_connectors_offline.py` style; full
default suite after each; live tests stay `@pytest.mark.network`.
No new dependencies except possibly `netCDF4` (item 4, owner-flagged).
