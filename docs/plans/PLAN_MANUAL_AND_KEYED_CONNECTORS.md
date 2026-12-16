# Plan: manual-only and keyed connectors (Comtrade, Climate Watch, Berkeley, NASA, EIA)

**Status: PLAN ONLY — awaiting approval. Revised after independent plan
review (2026-12-15) with live-endpoint verification. Items 1 and 5 are
ready to implement; items 2–4 are spike-gated decisions, not commitments.**

## 1. UN Comtrade — API key via header (ready, small)

Verified: no key is sent today (`connectors/un_comtrade.py:47-53`);
live `/data/v1/get/...` returns 401 `Access denied due to missing
subscription key` without one; envelope handling (`data` key) already
fixed.

- **Mechanism (resolved, don't re-derive):** header
  `Ocp-Apim-Subscription-Key: <key>` per official ComtradePlus docs.
  Never the query param: connector logs `str(e)` on error
  (`un_comtrade.py:58-67`) and `requests` exception text embeds the
  full URL — a key in the query would land in `fetch_log`.
- Add `comtrade_api_key` to `PipelineConfig` (`COMTRADE_API_KEY` env
  fallback, FRED/EIA pattern in `config.py:43-48`); send header only
  when configured.
- **No-key contract (two layers, keep them distinct):** connector
  returns `error` *without a network call* when no key (FRED pattern,
  `fred.py:60-64`); the live test `pytest.skip`s before calling when
  no key is present (FRED live-test pattern) so scheduled runs show
  skip-vs-pass honestly.
- **With-key spike gate before implementing the query:** current call
  shape (`/C/A/ALL`, `period=1990:2024`, `reporterCode=all`, no
  partner/flow filters) is unexamined against keyed-API record limits
  and range syntax. With an owner-provisioned key: confirm range
  syntax, per-call cap, and chunking needs (by year/reporter) — or
  explicitly accept/reject the no-key public preview endpoint
  (`/public/v1/preview/...`, ≤500 rows, 1 period/1 commodity, probed
  200) as a degraded path. This spike is a gate, not a formality.
- Tests: offline fake asserts header present/absent (update the fake
  signature for the new `headers=` kwarg); 401 → logged error.
- Docs: `.env.example` **and** `data_pipeline/README.md` key list;
  fix the stale "Auth: None for bulk" docstring (`un_comtrade.py:4`).

## 2. Climate Watch — spike-gated local ingest decision

Verified: always `skipped` (`connectors/climate_watch.py:33-40`); its
docstring contradicts itself ("Auth: None. Direct CSV download" vs
"GraphQL … session tokens"). No alignment entry and no normalizer
exist for `climate_watch`, so `run_transform_chain` returns `[]` —
raw-only output is a dead end unless scope includes them.

- **Spike gate:** a human downloads the real file once (explorer
  "Download current data (CSV)"; secondary sources describe a zip
  containing `CW_HistoricalEmissions_ClimateWatch.csv` — unverified)
  and the plan records its actual header/rows/grain *before* any red
  tests. A synthetic-only test would encode a fantasy schema.
- **Scope decision (state it in the spike PR):** (a) raw-only manual
  ingest — add `local_file` with Berkeley-style default path in
  `raw_dir`, parse to raw long form, document that alignment is out
  of scope; or (b) full path — normalizer + alignment entry (entity
  by sector/gas). CLI reachability must be wired either way
  (`cli.py:718-720` currently passes no file).
- Missing-file message must name the exact default filename/path a
  human should populate. Existing offline test asserts `"manually"`
  in the message — keep or update deliberately.

## 3. Berkeley Earth — REWRITTEN: servers moved to GCS; parser fix needed

Verified by reviewer probes (2026-12-15): old endpoints
(`berkeleyearth.org/auto/...`, `lbl.gov/auto/...`) 404, but the data
page now links Google Cloud Storage, both 200 today:

- `https://storage.googleapis.com/berkeley-earth-temperature/Global/Complete_TAVG_complete.txt`
- `https://storage.googleapis.com/berkeley-earth-temperature/Global/Land_and_Ocean_complete.txt`

- **Spike decides product:** land-only `Complete_TAVG` (1750–, baseline
  Jan 1951–Dec 1980) vs land+ocean (1850–) against the connector's
  intended coverage. License (CC BY-NC 4.0 on the data page) recorded
  in Risks.
- **Parser fix is required, not optional:** the real file has 11
  columns (`Year, Month, Anomaly, Unc., Annual Anomaly, Unc.,
  Five-year…`) under `%` header lines; the current 5-column mapping
  (`berkeley_earth.py:81-86`) emits the *annual* anomaly as `anomaly`
  and drops early monthly rows as NaN. The existing offline fixture is
  an invented 5-column shape — replace with a real-shaped 11-column
  fixture (incl. NaN annual columns in early rows before agents run).
- Auto-download via `fetch_with_cache` with local-file-first preserved;
  failure → today's skipped-with-instructions (decide fetch-logging
  for the auto-download failure path; today's skipped path records none).
- Live network test asserting `skipped` with no local file must be
  updated for auto-download (files-touched). Alignment/normalizer
  scope decision same as Climate Watch (raw-only vs full entries).

## 4. NASA Earthdata — SPIKE that returns a decision (defer commitment)

Verified: metadata-row only (`nasa_earthdata.py:100-112`); named
datasets (MERRA-2, CERES EBAF) are netCDF4/HDF5 — **`scipy.io.netcdf_file`
cannot read them** (classic formats v1/v2 only; a scipy-written v3
fixture would pass tests while real files fail). `netCDF4` wheels exist
for cp311/cp312 (and cp311-abi3), but installing on py3.14 and the
lockfile/CI-matrix verification are untested; `h5py` is an unexamined
alternative the spike must explicitly accept or reject with reasons.
Real samples need Earthdata Login — there is no token field in
`PipelineConfig` today — so per-dataset variable/dimension/fill-value
specs cannot be spiked from this server without owner-provided samples.

Spike deliverable (decision, not implementation):
(a) dependency cost (netCDF4 + cftime in the pipeline extra, lockfile
regen in a Poetry env — see `PLAN_DEVENV_AND_MYPY.md`), (b) real sample
file per dataset (owner-supplied), (c) per-dataset extraction spec
(variables, dims, time/area averaging), (d) the outcome contract table:
library-missing vs bad-file vs unknown-variables → metadata-row vs
error (today lib-missing silently produces a metadata-row "success" —
that fake-success behaviour ends either way), (e) alignment/normalizer
scope decision. Both existing test files
(`test_nasa_earthdata.py`, `test_remaining_connectors.py` duplicate)
listed as touched.

## 5. EIA facets — verification done; downgrade to pin + comment fix

Reviewer verified against EIA's official docs and live probes (local
key present): repeated `facets[field][]=value` params are the
documented encoding; an invalid facet returns 400 naming valid facets
(only `msn` for the probed route), and the connector's construction
(`eia.py:82-85`) encodes correctly via `requests` doseq. So:

- Remove/replace the stale "special encoding; skip for now" comments
  (`eia.py:81`, `:156`).
- **Scope decision:** name the intended facet use-case (which route,
  which `msn` codes) or explicitly downgrade to encoding-pin only.
  Nothing in-repo currently calls `fetch_eia` with facets.
- Tests: counting fake asserting encoded params; pagination fake
  returning exactly 5,000 rows then a short page to exercise
  `offset += 5000` (`eia.py:103-106`); max-offset behaviour marked
  unverifiable from docs alone.
- Error surfacing: capture `e.response.text` in the except path (today
  `raise_for_status` at `eia.py:93` loses the body) and scrub
  `api_key=` from logged URLs — shared scrub helper in
  `PLAN_EXTERNAL_FRAGILITY.md` item 3 (same pattern as FRED).

## Verification (all items)

Per-item offline tests in `test_connectors_offline.py` style; full
default suite after each landing; live tests stay
`@pytest.mark.network`. No new dependencies except possibly
`netCDF4` (item 4 spike decision, owner-flagged).

## Appendix — Item 1 (UN Comtrade) implementation record (2026-12-15)

Implemented on branch `agent/comtrade-key` (base `origin/main`
d8e66b7), in small commits (config+connector+offline tests, then
live-test skip, then docs). Decisions, as pinned in the task:

- **Auth mechanism:** the key is sent only as the
  `Ocp-Apim-Subscription-Key` header, and only when a key is
  configured. It is never a query param (secrets in URLs land in
  exception logs). Stale "Auth: None for bulk" docstring fixed.
- **Config:** `comtrade_api_key` added to `PipelineConfig` following
  the FRED/EIA pattern exactly — `Optional[str] = None` beside
  `fred_api_key`/`eia_api_key`, `COMTRADE_API_KEY` env fallback in
  `__init__` when no truthy value is supplied (FRED/EIA falsiness
  pattern: explicit `""`/`None` do not disable an env key). Explicit
  truthy config beats env. The connector re-checks env at call time
  when the config value is falsy, so a key appearing in the
  environment after construction is still picked up.
- **No-key contract (two layers, kept distinct):** the connector
  returns `FetchResult(status="error", error_message naming
  COMTRADE_API_KEY)` *without any network call* when no key is
  configured (FRED pattern); the live test
  `test_un_comtrade_skipped` `pytest.skip`s visibly before calling
  when no key is present (checked the same config/env way), instead
  of calling. The other two manual-connector live tests are
  untouched.
- **Secret hygiene (defense in depth):** request-exception text is
  scrubbed via `cache.scrub_secrets` before landing in the result or
  `fetch_log`, even though header auth should never embed the key in
  a URL (pinned by a 401-style fake whose message embeds a
  credential).
- **Docs:** `COMTRADE_API_KEY` added to `data_pipeline/.env.example`
  and to the key list in `data_pipeline/README.md`.
- **Verification:** new offline tests were written red-first (4 red:
  missing header, network called without key, missing config field,
  unscrubbed secret), then green. Ruff E/F/I clean on touched files,
  lines ≤100. Full default suite (`-m "not network"` via addopts):
  1390 passed, 1 skipped, 20 deselected after the config+connector
  commit and again after the live-test-skip commit (the latter shows
  as 1 skipped under `-m network`: no key in the environment, no
  live call made). No new dependencies.

### Unverified follow-up — with-key spike gate (NOT done)

No owner-provisioned Comtrade key was available in the implementing
environment and **no live Comtrade network calls were made**, so the
plan's with-key spike gate remains open. Explicitly unverified:

- Range syntax of the unchanged `period=f"{start}:{end}"` param
  (currently `1990:2024`) against the keyed API.
- Per-call record cap for the keyed endpoint, and whether chunking
  (by year and/or reporter) is needed.
- `reporterCode=all` with no partner/flow filters against those
  caps. **The query shape was deliberately not changed in this
  pass.**
- The no-key public preview endpoint (`/public/v1/preview/...`,
  ≤500 rows, 1 period / 1 commodity, probed 200 in the plan review)
  was **not adopted** as a degraded path, pending the key/spike
  decision above.

Items 2–5 are unaffected by this implementation.
