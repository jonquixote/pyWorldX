# Plan: manual-only and keyed connectors (Comtrade, Climate Watch, Berkeley, NASA, EIA)

**Status: ITEMS 1–3 IMPLEMENTED. Item 1 (Comtrade key header) merged;
with-key range/cap spike remains open pending an owner-provisioned key.
Item 2 (Climate Watch) implemented 2026-12-19 on `agent/climate-watch`
(auto-download + in-memory melt to raw long form, raw-only; license
metadata inconsistency flagged for owner/legal; local-file override).
Item 3 (Berkeley Earth) merged. Item 5 (EIA facets) encoding verified
but implementation waits on the owner scope decision (name a facet use
case or downgrade to pin + comment fix only). Item 4 (NASA Earthdata)
remains blocked on owner real samples/extraction specs and the netCDF4
dependency decision.
Revised after independent plan review (2026-12-15).**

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

## 3. Berkeley Earth — IMPLEMENTED on `agent/berkeley-gcs` (2026-12-18)

Verified by reviewer probes (2026-12-15) and implementation probes
(2026-12-18): old endpoints (`berkeleyearth.org/auto/...`,
`lbl.gov/auto/...`) 404, but the data page links Google Cloud Storage;
both live 200 (HTTP/2, `text/plain; charset=utf-8`):

- `https://storage.googleapis.com/berkeley-earth-temperature/Global/Complete_TAVG_complete.txt`
  — 325,093 B, 3,300 data rows (1750-01..2024-12, every row 12 tokens),
  one all-NaN monthly row (1752-09), 19 annual-NaN rows. Land-only.
- `https://storage.googleapis.com/berkeley-earth-temperature/Global/Land_and_Ocean_complete.txt`
  — 416,532 B, 4,200 data rows = two 175-year sections (1850-01..2024-12
  each, every row 12 tokens, 0 monthly NaN), 22 annual-NaN rows:
  section 1 "Sea Ice Temperature Inferred from Air Temperatures",
  section 2 "…from Water Temperatures". Land+ocean.

Decisions recorded:

- **Product:** global land-and-ocean `Land_and_Ocean_complete.txt`
  (1850-present) is the default: it is Berkeley Earth's headline product
  and matches the global land+ocean `temperature.anomaly` coverage
  already supplied by `nasa_giss` (1880-present), with a 30-year longer
  record. `Complete_TAVG_complete.txt` (land-only, 1750-present) is not
  the default; parse handles it too (no section marker →
  `sea_ice_method` null).
- **Parser (real schema):** each data row has **12** whitespace-separated
  fields: `Year, Month` followed by five `(Anomaly, Unc.)` pairs —
  monthly, annual, five-year, ten-year, twenty-year. The old 5-column
  mapping misparsed real 12-token rows: pandas emitted all-NaN rows from
  the trailing columns, and `dropna` then discarded every row. New
  columns: `year`, `month`, `anomaly`,
  `uncertainty`, `annual_anomaly`, `annual_uncertainty`,
  `five_year_anomaly`, `five_year_uncertainty`, `ten_year_anomaly`,
  `ten_year_uncertainty`, `twenty_year_anomaly`,
  `twenty_year_uncertainty`, `sea_ice_method` (`air`/`water` from `%`
  section headers), plus `source_id="berkeley_earth"`,
  `source_variable="temperature_anomaly"`, `unit="degC_anomaly"`.
  Whitespace-token parsing (not pandas whitespace CSV) rejects wrong
  widths/invalid month/non-numeric tokens with line-numbered
  `ValueError`; early rows keep NaN moving averages rather than being
  dropped (monthly rows are complete in the land+ocean file). Metric
  unit is Celsius anomalies vs Jan 1951-Dec 1980 mean, 95% CI.
- **License:** data page states CC BY-NC 4.0 International (non-commercial
  only, attribution to Berkeley Earth); recorded in connector docstring,
  README and here.
- **Fetch:** auto-download via `fetch_with_cache` (retries/scrub/cache
  inherited) from `DATA_URL`; local-file-first preserved: explicit
  `local_file` must exist (missing/non-regular → `skipped` naming the
  path, no network fallthrough), otherwise
  `raw_dir/berkeley_earth_land_and_ocean_complete.txt` is used if
  present, otherwise GCS download. Auto-download failure returns
  `skipped` with instructions (URL, default path, portal, NASA GISS
  alternative; exception text scrubbed) and is recorded in `fetch_log`
  with status `skipped` + error message + duration; local-missing paths
  make no network attempt and record no fetch row. Real sha256 is
  computed for local and downloaded content and recorded in
  `source_versions`/`fetch_log`; parse failures log status `error`.
- **Scope: raw-only** (same decision as Climate Watch): no normalizer or
  alignment entry this pass. Reasons: raw grain is monthly with two
  sea-ice sections and moving-average columns; aligning as-is would
  collide with `nasa_giss` on `temperature.anomaly` (dedup is per
  source+year) and the file's "Annual Anomaly" is a centered 12-month
  moving average, not a calendar-year mean — a full path needs an
  explicit annualization + multi-source priority policy.
- **Tests touched:** replaced the invented 5-column offline fixture in
  `data_pipeline/tests/test_connectors_offline.py` with real-shaped
  12-column text (sections, NaN annual early rows, both sea-ice methods)
  + auto-download, local-first, missing-file, failure-logging, malformed
  and parser validation tests; updated live network test
  `test_remaining_connectors_final.py` from skipped to live auto-download
  success; `test_connectors.py` callable smoke unchanged; README manual
  helper note updated. No dependencies changed.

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

---

## Appendix — Item 2 (Climate Watch) spike and local-file decision (2026-12-18, live-verified)

No code changed. Probes ran from this server with plain `curl`/stdlib
`urllib` (no auth, no special User-Agent, no cookies needed). Files
saved under `/tmp/opencode/cw_spike/`.

### What is actually available

- The old page URL `https://www.climatewatchdata.org/ghg-emissions`
  now returns **HTTP 404** (`/data/ghg-emissions` also 404; site root is
  200). The connector's "GraphQL API requiring session tokens" premise
  is obsolete for downloads.
- **An official unauthenticated REST download endpoint exists:**
  `GET https://www.climatewatchdata.org/api/v1/data/historical_emissions/download`
  → 200, `application/zip`,
  `Content-Disposition: attachment; filename="historical_emissions.zip"`,
  1,760,138 B, ETag `W/"f94a2e3807ee6922ac8ebe8e4f7fe5e7"`, SHA-256
  `f94a2e3807ee6922ac8ebe8e4f7fe5e78702fc87cd75c82291023791140dfed6`.
  Server-side runtime is ~22 s (`x-runtime: 21.667`) → use a generous
  `fetch_with_cache` timeout, not a short default.
- Query params: `start_year` / `end_year` filter the zip (`2000–2020`
  → 693,072 B); `source=PIK` / `sector=…&gas=…` did not change the
  response size — do not rely on those filters; download full and
  filter locally.
- JSON alternative `GET /api/v1/data/historical_emissions` is paginated
  at 50 rows/page (`Total: 23457`, `Link` last page 470) with the same
  rows as JSON objects; the zip is one request and simpler.
  `GET /api/v1/metadata` returns 47 source metadata objects.

### Real file schema (downloaded and inspected)

`historical_emissions.zip` has two UTF-8-BOM entries:

1. `historical_emissions.csv` — 18,960,804 B (compressed 1.76 MB).
   - Wide matrix: **181 columns** = `ISO, Country, Data source, Sector,
     Gas, Unit` + **175 year columns `2024`→`1850`** in descending
     contiguous order.
   - **23,457 data rows**, 0 blank/bad-width rows. Unique row key
     `(ISO, Data source, Sector, Gas)` (0 duplicates). 266 distinct
     Country strings, 267 distinct ISO codes: includes aggregates
     (`WORLD`, `ANNEXI`, `AOSIS`, `BASIC`, `NONANNEXI`, `UMBRELLA`),
     US state codes (`USA.AK` … `USA.WY`, dotted), and two codes named
     Georgia (`GEO`, `USA.GA`). `WORLD` has 89 rows (Climate Watch 57,
     PIK 26, GCP 6). No ISO/country mapping can assume all codes are
     countries.
   - `Data source`: `Climate Watch` 10,953; `PIK` 4,938; `UNFCCC_NAI`
     3,606; `US` 1,560; `UNFCCC_AI` 1,387; `GCP` 1,013.
   - 30 distinct `Sector` strings (e.g. `Energy`, `Agriculture`,
     `Total excluding LULUCF`, `Total including LULUCF`,
     `Land Use, Land-Use Change and Forestry`, `Bunker Fuels`,
     `Electricity/Heat`, `Transportation`, `Building`, `Coal`, `Oil`,
     `Gas`, etc.).
   - 8 distinct `Gas` strings: `CO2`, `N2O`, `CH4`, `All GHG`,
     `Aggregate GHGs`, `KYOTOGHG`, `F-Gas`, `Aggregate F-gases`.
   - `Unit` is always `MtCO₂e` (Unicode subscript `₂`, U+2082).
   - Values: 4,104,975 year cells total. **2,697,529 are literal `N/A`**
     (65.7%), 1,407,446 numeric strings, **12,130 negative**, no empty
     cells, no commas, no scientific notation, no unparseable non-`N/A`
     tokens. Melting gives ~4.1M rows before dropping `N/A`, ~1.41M
     numeric observations after.
2. `sources.csv` — 11,508 B, 42 rows, columns `Source, Property, Value`
   for three families: `historical_emissions_climate_watch`,
   `historical_emissions_pik`, `historical_emissions_unfccc`.
   - Climate Watch: WRI; citation "Climate Watch Historical GHG
     Emissions. 2026. Washington, DC: World Resources Institute…";
     annual update, "Last updated January 2026"; `Date of Content`
     says 1990–2023 while the CSV has year columns through 2024 via
     PIK/sources. **License metadata is internally inconsistent:**
     `Summary of License` says "Creative Commons
     Attribution-NonCommercial 4.0 International" while `Link to License
     or Terms of Service` points to `creativecommons.org/licenses/by/4.0/`.
     Record both and flag for owner/legal; PIK/UNFCCC have separate
     metadata/citations.

### Decisions (recommended for implementation)

- **Auto-download is the primary path; the "human downloads once" gate
  is no longer required.** `fetch_climate_watch(config, local_file=None)`
  downloads the zip via `fetch_with_cache` (inherits retries/scrub),
  unzips in memory, and parses `historical_emissions.csv` with
  UTF-8 BOM. Keep an optional `local_file` override (zip or extracted
  CSV) for reproducibility/offline runs; when explicitly supplied and
  missing, return `skipped`/`error` naming the exact path. If a manual
  fallback default is wanted, use
  `config.raw_dir / "climate_watch_historical_emissions.zip"` and name
  that exact path in the message; otherwise no default path is needed.
  The existing offline test asserting `"manually"` is deliberately
  superseded (mocked-HTTP + local-override tests replace it). CLI
  dispatch (`cli.py:730-732`) already calls the connector with just
  `config`, so auto-download is reachable with no CLI change; a
  `--local-file` flag can be added later if manual override is desired.
- **Raw output (long form):** melt the wide years to tidy rows with
  `country_code` (source ISO code as string, preserving aggregates and
  `USA.XX` codes — do not coerce to 3-letter ISO), `country`,
  `data_source`, `sector`, `gas`, `unit`, `year` (int), `value`
  (float), plus `source_id="climate_watch"` and `fetched_at`; drop
  `N/A` cells (record in docstring that absence means missing; ~1.41M
  rows remains large — parquet handles it, but confirm size/time in the
  implementation). Write raw via `write_raw`, record
  `record_source_version` (checksum, `fmt="zip/csv"`, URL) and
  `record_fetch`.
- **Scope decision: raw-only.** No normalizer or alignment entry in
  this pass; `run_transform_chain("climate_watch", ...)` therefore
  still returns `[]` and that dead-end is documented. A full path
  requires an owner mapping decision across 6 `data_source` families,
  30 overlapping sectors and 8 gases (e.g. which series feeds
  `emissions.co2_fossil`/`emissions.ch4`; existing `primap_hist` and
  `edgar_co2` entries use their own source-specific rules). A normalizer
  could later select/filter `(data_source, sector, gas)` and map
  country codes/aggregates; do not guess it now.
- **Tests when implemented:** mocked `fetch_with_cache` returning a
  small real-shaped zip (UTF-8 BOM, descending year columns, `N/A`,
  negative values, `MtCO₂e`, `WORLD`/`USA.GA` rows, `sources.csv`),
  local-zip/CSV override, missing-local-file message, download failure
  path, raw row count/coercion; live network test marked `@pytest.mark.network`.
  Existing manual-helper tests to touch: `test_connectors_offline.py:675-679`,
  `test_remaining_connectors_final.py:24,72-87`, `test_connectors.py:180-183`.
  No project dependencies added (stdlib `zipfile`/`io` suffice).

### Implementation record (2026-12-19, branch `agent/climate-watch`)

Implemented in commit `6dc2ab6`; full offline suite **1531 passed, 1
skipped, 20 deselected**; strict mypy clean for `data_pipeline/` (105
source files); `data_pipeline/connectors/climate_watch.py` at 100% line
and branch coverage (8/8 branches). Live network test
`test_remaining_connectors_final.py::TestManualConnectors::test_climate_watch_auto_download`
passed (22.7 s fresh download + parse, records >= 1,000,000).

- `fetch_climate_watch(config, local_file=None)` downloads
  `historical_emissions.zip` via `fetch_with_cache` with a 180 s
  timeout (endpoint ~22 s server-side), unzips `historical_emissions.csv`
  in memory, and melts descending year columns into raw long form.
- Raw output columns: `country_code`, `country`, `data_source`,
  `sector`, `gas`, `unit`, `year` (int), `value` (float), `source_id`,
  `fetched_at`. Literal `N/A` cells are dropped (absence = missing);
  negative values, `WORLD`, `USA.GA`, and both Georgia rows are
  preserved; country codes stay strings.
- Local overrides accept a ZIP or an extracted CSV (UTF-8 BOM handled).
  An explicit missing/directory path returns `skipped` naming the exact
  path without falling through to network. Download/read/parse failures
  return `error`, log to `fetch_log`, and scrub secrets; parse errors
  include malformed ZIPs and missing `historical_emissions.csv`.
- Provenance: `record_source_version` writes version
  `historical_emissions`, checksum, record count, source URL
  (download URL or local path), and format `zip/csv` for ZIPs or `csv`
  for an extracted local CSV.
- Scope stays raw-only: no normalizer/alignment entry, so
  `run_transform_chain("climate_watch", ...)` returns `[]`.
- **Owner/legal flag:** `sources.csv` license metadata is inconsistent
  — `Summary of License` states Creative Commons
  Attribution-NonCommercial 4.0 International (CC BY-NC 4.0) while
  `Link to License or Terms of Service` points to CC BY 4.0. Both are
  recorded in the connector docstring and this plan; legal reuse terms
  need owner confirmation.

---

## Appendix — Item 4 (NASA Earthdata) spike decision (2026-12-18)

No code changed; no dependency pins changed. **Decision: do not
implement parsing until owner provides real samples + extraction specs;
when implemented, use `netCDF4` only and remove the metadata-row fake
success.** Evidence below.

### (a) Dependency cost — `netCDF4` accepted (isolated verification)

- PyPI `netCDF4` **1.7.6** (latest): `requires_python >= 3.11`;
  dependencies `cftime`, `certifi`, `packaging`, `numpy>=1.23.2`
  (`mpi4py` only for optional parallel extra). Wheels include
  `cp311-abi3-manylinux_2_28_{x86_64,aarch64}` and `cp314` wheels
  (macOS/Linux/Windows), so the same wheel family covers CI Python
  3.11/3.12 and local 3.14. Transitive `cftime` 1.6.7 also has
  cp311-abi3 manylinux wheels and `numpy>=1.23.2`.
- Verified in two isolated environments (no project files changed):
  - project Python **3.14.4**, `pip install --target /tmp/opencode/netcdf_probe netCDF4`:
    imported `netCDF4 1.7.6`, `cftime 1.6.7`, HDF5 2.2.0, netCDF
    4.10.1; wrote/read a NETCDF4 file with a masked fill value.
  - lockfile-compatible stack: throwaway `/tmp/opencode/nasa_py312`
    venv on Python **3.12.16** with `numpy==1.26.4` +
    `netCDF4==1.7.6`: wrote/read both `NETCDF4` and
    `NETCDF3_CLASSIC` files, including `time.units` and fill values.
- Project cost: add `netCDF4` (and transitive `cftime`) to the
  `pipeline` extra in `pyproject.toml` and regenerate `poetry.lock` in a
  Poetry-capable environment (local `.venv` cannot run Poetry because
  the lockfile pins numpy 1.26.4, which does not build on 3.14; see
  `PLAN_DEVENV_AND_MYPY.md`). Package footprint without numpy is
  ~16 MB (`netCDF4` 9.6 MB + `cftime` 6.5 MB). No runtime change to
  default (non-pipeline) installs.
- **Rejected:** `h5py` 3.16.0 (has cp314 wheels, numpy>=1.21.2) reads
  HDF5-based files only — cannot read classic netCDF3, and lacks
  netCDF/CF semantics (masked fill values, scale/offset, time units
  decoded via cftime), so it would require reimplementing CF decoding;
  doubles dependency surface if kept alongside netCDF4. `xarray`
  2026.12.0 requires Python >=3.12 and numpy >=2.2 (conflicts with
  lockfile numpy 1.26.4) and is unnecessary for per-dataset variable
  extraction. **Use `netCDF4` only** when the feature is green-lit.

### (b) Real sample files — blocked on owner

- MERRA-2 (GES DISC) and CERES EBAF require NASA Earthdata Login; this
  environment has no Earthdata credentials/token and `PipelineConfig`
  has no NASA token field (only FRED/EIA/Comtrade/FAOSTAT keys plus IMF
  URL). No sample file was downloaded; variable names, dimensions,
  fill values, time units and spatial grids are **unverified** and must
  not be invented in code/tests.
- Needed from owner: at least one representative real file per dataset
  placed in `raw_dir` (current default names
  `nasa_earthdata_merra2.nc`, `nasa_earthdata_ceres_ebaf.nc`) or an
  Earthdata token design (`NASA_EARTHDATA_TOKEN` + token-auth endpoint
  spike) plus sample URLs/filenames. `giss_temp` is CSV and already
  covered by `nasa_giss`; recommend dropping it from `DATASETS` or
  delegating rather than adding a NASA Earthdata path for it (owner
  confirm).

### (c) Per-dataset extraction spec — blocked on (b) + owner choices

Current `DATASETS` entries carry only name/url/format/coverage/note, no
variable/dimension specs. Before parsing code/tests, owner must specify
per dataset: target variable(s), collection/version, spatial averaging
(global area-weighted vs land-only vs band), temporal aggregation
(monthly → annual), years, and target ontology entity/unit. Without
this, extraction would be invented. Skeleton contract (to fill after
samples): read with `netCDF4.Dataset`, apply mask/scale/fill, decode
time with `cftime.num2date` using `time.units`, area-weight spatial
mean, aggregate to year, emit long-form rows (`source_id`, `year`,
optional `month`, `value`, `unit`, `source_variable`, `country_code`
for global `WLD`/none, `fetched_at`) matching existing raw
conventions.

### (d) Outcome contract (decided; supersedes metadata-row success)

| Condition | status | writes / message |
|---|---|---|
| Unknown `dataset` key | `error` | no write; names valid dataset keys (current behaviour) |
| No local file and no configured auto-download/token | `skipped` | no write; message names exact default path `raw_dir / f"nasa_earthdata_{dataset}.nc"`, dataset URL, format, coverage, login instructions |
| Explicit `local_file` missing | `skipped` (or `error` if owner prefers explicit failure; message names exact path) | no write |
| `netCDF4` library missing/unimportable | `error` | no write, **no metadata-row success**; message names the `pipeline` extra / `netCDF4` install requirement (today silently writes metadata row) |
| Corrupt/unreadable file, bad format | `error` | no write; message includes path + reader error; never a 1-row success |
| Valid file missing required variables/dims | `error` | no write; message lists required and available variables/dimensions |
| Valid file parsed | `success` | value-bearing long-form raw parquet; `records_fetched` = data rows; `record_source_version` checksum = file sha256; no metadata-row surrogate |

The fake-success metadata-row path ends in all cases when implemented.

### (e) Scope decision + touched files

- **Raw-only** for the first implementation (no alignment entry or
  normalizer; `run_transform_chain("nasa_earthdata_*")` remains empty by
  design until ontology mappings for chosen variables are owner-agreed).
- Files touched when green-lit: `data_pipeline/connectors/nasa_earthdata.py`,
  `pyproject.toml` + `poetry.lock` (pipeline extra, Poetry env),
  `data_pipeline/tests/test_nasa_earthdata.py` and the duplicated
  coverage in `data_pipeline/tests/test_remaining_connectors.py`
  (`TestNasaEarthdataConnector`, ~lines 1880-1891, currently feeds
  dummy bytes expecting success — must become a real-shaped `.nc`
  fixture or `netCDF4`-generated/netCDF4-readable fixture + corrupt-file
  test). Also smoke test in `test_connectors.py:190-193`; no alignment
  map/normalizer changes in raw-only scope.
- Immediate next action if owner wants this feature: supply samples +
  extraction spec (and token path if auto-download is desired). Until
  then item 4 stays unimplemented.
