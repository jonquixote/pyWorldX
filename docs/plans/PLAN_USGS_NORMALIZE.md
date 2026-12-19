# Plan: USGS normalization (fix proxy, then standard long form; ScienceBase phase 2)

**Status: PHASE 1 IMPLEMENTED on `agent/usgs-normalize` (see appendix);
phase 2 (ScienceBase) not started. Revised after independent plan
review (2026-12-15). Priority: after IMF WEO normalization, and after
the retry helper in `PLAN_EXTERNAL_FRAGILITY.md` (new fetch consumers
should inherit it). Supersedes the STATUS lines it corrects.**

## Problem (verified, incl. reviewer probes)

- `normalize_usgs` (`transforms/normalize.py:332-341`) is pass-through
  except `fetched_at`→`year` — which is dead for real data because the
  metadata frame the connector writes already carries `year=int(year)`
  (`connectors/usgs.py:87`).
- **The proxy the old plan centered on probably never gets written:**
  the proxy branch renames GCP's `country` → `country_code`
  (`usgs.py:121-122`), but the GCP connector emits *both* `country`
  (name) and `country_code` (ISO) (`gcp.py:124-126`). The rename creates
  duplicate `country_code` columns; `write_raw`→parquet raises
  `ValueError: Duplicate column names`, swallowed by
  `except Exception: pass` (`usgs.py:125-126`). The proxy frame also
  stamps `source_id="usgs_mcs"` while writing to the
  `usgs_nonrenewable_proxy` file. Reproduced with a GCP-shaped frame.
- **Registry shadowing:** `normalize_source` is first-match prefix
  dispatch; `"usgs_"` is registered before
  `"usgs_nonrenewable_proxy"`, so proxy frames routed through
  `normalize_source` (what `transforms/chain.py` does) hit
  `normalize_usgs` and never get the dedicated proxy normalizer's
  coercion/dropna (probe-verified).
- Connector downloads the MCS PDF for metadata only (1-row frame;
  PDF never parsed). `compute_resource_extraction_index` and
  `compute_reserve_depletion_ratio` both read a hand-fixture-shaped
  `world_production.csv` (`is_world_total`, `mine_production_current_year`,
  `reserves`, `mcs_year`) that nothing produces; callers:
  `pyworldx/calibration/empirical.py:171-208`, alignment entries
  `usgs_resource_extraction_index` / `usgs_reserve_depletion_ratio`
  (`alignment/map.py:1462-1484`, no producer). `usgs_mcs` alignment
  expects `year`+`value` (`map.py:1009-1018`) and its world filter is on
  `World` (a *name*), while GCP's `country_code` is ISO — semantics to
  reconcile.

## Phase 1 — make existing artifacts normalize correctly

1. **Fix proxy generation in the connector** (`connectors/usgs.py` is
   phase-1 scope, not phase 2): drop the GCP name column (or the ISO
   column) before renaming so exactly one `country_code` survives;
   decide which semantics alignment wants (`World` name filter vs ISO)
   and stamp `source_id` consistently with the file written. Remove or
   narrow the blanket `except Exception: pass` around the proxy (log
   via `record_fetch`/typed error instead of swallowing).
2. **Resolve registry shadowing:** merge the proxy logic into
   `normalize_usgs` (branch on input shape) and delete the separate
   `usgs_nonrenewable_proxy` registration — or register longest-prefix
   first. State the choice in the PR; add a test through
   `normalize_source(..., "usgs_nonrenewable_proxy")` (not the function
   directly), which is the dispatch the chain actually uses.
3. **Decision gate (before red tests):** metadata-only input contract —
   empty-with-schema vs 1-row-with-null-value. Either way the chain
   gate (`chain.py` requires `year`+`value` after normalization) lands
   at no-output; state that and test at chain level
   (`run_transform_chain` on temp raw), not only normalizer level.
   Add `alignment/map.py` to files touched (this plan previously only
   said "verify during step 1").
4. **Implement** `normalize_usgs`: proxy input →
   `country_code/year/value/unit=resource_units` coerced, nulls dropped;
   metadata input → chosen contract. Standard long-form conventions
   (not "IMF melt pattern" — proxy and 2026 ScienceBase data are
   already long/tidy).
5. **Tests:** GCP-shaped fixture (both `country` and `country_code`)
   through connector proxy + `normalize_source`; metadata-only frame;
   chain-level no-output assertion. Note patch-target: USGS lazy-imports
   `fetch_with_cache` inside the function (`usgs.py:49`), so offline
   fakes must patch `data_pipeline.storage.cache.fetch_with_cache`,
   not the connector attribute.

## Phase 2 — ScienceBase data releases (spike-gated)

Verified by reviewer probes (2026-12-15): there is **no**
`mcs2026.xlsx` (404). Machine-readable releases exist via ScienceBase,
one DOI per vintage, each with a *different schema*:

- **2025** (DOI `10.5066/P13XCP3R`): `World_Data_Release_MCS_2025.zip`
  → `MCS2025_World_Data.csv`, wide (`SOURCE,COMMODITY,COUNTRY,TYPE,
  UNIT_MEAS,PROD_2023,PROD_EST_ 2024,...` — note the space), world rows
  named `World total (rounded)` (+ variants).
- **2026** (DOI `10.5066/P1WKQ63T`): single tidy
  `MCS2026_Commodities_Data.csv` (~8,886 rows, 2021–2025 only,
  comma-formatted string values, non-UTF-8 bytes needing
  latin-1/cp1252, world rows `World total`).
- **2024 schema unverified** — spike must inventory it too.

Phase-2 steps after the spike: connector downloads the per-vintage
ScienceBase release (DOI→file resolution at fetch time or pinned per
year in `URLS`); per-vintage parsers melt wide (2025) / tidy (2026)
into one raw long form; define the mapping into the
`world_production.csv` contract both compute functions expect
(world-row detection across `World total` variants, production
`TYPE`/`Statistics_detail` filtering, unit harmonization — or an
explicit documented decision that the index remains a crude cross-unit
sum; country *names* in ScienceBase vs ISO elsewhere). Historical
index requires stacking vintages (~5 years each, different schemas).

## Files touched (expected)

- Phase 1: `data_pipeline/connectors/usgs.py`,
  `data_pipeline/transforms/normalize.py`, `data_pipeline/alignment/map.py`,
  normalizer + connector offline tests (patch target per above)
- Phase 2: `connectors/usgs.py` (ScienceBase download/parse),
  `compute_*` contract alignment, `tests/unit/test_usgs_layer3.py` fixture

## Risks / open questions

- Proxy semantics (§1 decision) and metadata contract (§3 gate) are
  owner/domain calls that precede red tests — do not bake them into
  tests silently.
- Multi-vintage ScienceBase churn is the phase-2 cost driver; the
  spike estimate is a schema inventory + contract decision, not a
  half-day download check.
- Longest-prefix registry dispatch fragility is repo-wide; fixing the
  dispatcher itself is out of scope here (noted as risk).

## Appendix — Phase 1 implementation record (2026-12-15)

Implemented on `agent/usgs-normalize` (base `d8e66b7`), Phase 2 untouched.

**Decisions**

- **Country semantics: ISO.** The GCP connector emits both `country`
  (name) and `country_code` (ISO) (`gcp.py:124-126`). The USGS proxy
  now drops the name column when `country_code` exists (renaming
  `country` created a duplicate `country_code` and the parquet write
  failed, swallowed by `except Exception: pass`); the name->code
  rename remains only as a fallback when no ISO column is present.
  Alignment evidence: `usgs_nonrenewable_proxy` previously used name
  semantics (`world_value`/`world_country_code="World"`) and left
  `country_col` unset, so `aggregate_world` (which reads
  `mapping.country_col`) was a no-op and no country code reached the
  aligned output. Changed to `world_value`/`world_country_code="WLD"`
  plus `country_col="country_code"`; `world_area_name="World"` is kept
  as the summed-fallback label per the `aggregate_world` contract
  (same pattern as the OECD entry). The `usgs_mcs` mapping has
  `country_filter=None` and needed no change.
- **Metadata contract: empty-with-schema** (matching the Nebel-plan
  decision). `normalize_usgs` branches on shape: no `value` column
  (the connector's 1-row url/file_size/year/fetched_at frame) ->
  empty frame with columns `[country_code, year, value, unit,
  source_id, source_variable]`; the chain gate lands at `[]`.
  Value-bearing (proxy) input -> that standard long form, year/value
  coerced, nulls in year/value dropped, ISO `country_code` preferred
  over `country`, missing unit/provenance defaulted to
  `resource_units` / `usgs_nonrenewable_proxy` /
  `nonrenewable_resource_proxy` (present values preserved).
- **Registry shadowing resolved by merge:** proxy handling lives in
  `normalize_usgs` (shape branch); the separate
  `usgs_nonrenewable_proxy` registration and function are deleted.
  Repo grep found no other callers/tests referencing them; the
  registry-list test only asserts `"usgs_"`.
- **`fetched_at` -> `year` fallback preserved:** it runs before the
  shape branch, so value rows without `year` derive it from
  `fetched_at`, and the fetched_at-only fixture still shows a `year`
  column (in the empty output schema) — `test_extracts_year_from_fetched_at`
  passes unchanged. The old `test_passes_through_metadata` expectation
  (1 metadata row passed through) is superseded by
  `test_metadata_only_returns_empty_with_schema`: a metadata row is
  not an observation.
- **Proxy failures logged, not swallowed:** the blanket
  `except Exception: pass` became `record_fetch(...,
  "usgs_nonrenewable_proxy", "error", ...)` (safe on fresh DBs via
  `_connect` ensure-init) while the main MCS fetch stays successful.
  The proxy frame `source_id` stamp now matches the written file
  (`usgs_nonrenewable_proxy`, was `usgs_mcs`).

**Tests / counts** (default suite, deselected=20 throughout)

- Baseline at `d8e66b7`: 1387 passed, 1 skipped.
- Red first (14 new tests in `test_normalize.py` dispatching through
  `normalize_source` for both source ids, plus the superseded legacy
  test): 12 failed / 2 passed (the `fetched_at` value-row and
  metadata-chain guards), legacy test 1 failed / 1 passed.
- After connector fix: 1390 passed, 11 failed. After normalizer
  merge: 1399 passed, 2 failed. After alignment fix: **1401 passed,
  1 skipped** (= 1387 baseline + 14 new). Ruff `E/F/I` clean on all
  touched files; offline fakes patch
  `data_pipeline.storage.cache.fetch_with_cache` (lazy-import target).

**Files:** `data_pipeline/connectors/usgs.py`,
`data_pipeline/transforms/normalize.py`, `data_pipeline/alignment/map.py`,
`data_pipeline/tests/test_normalize.py`,
`data_pipeline/tests/test_remaining_connectors.py` (one superseded test),
this plan.

**Unresolved (out of Phase 1 scope):** ScienceBase Phase 2;
`usgs_mcs` still yields no aligned output by design (metadata only);
`compute_*`↔`world_production.csv` contract unchanged (no producer
until Phase 2); repo-wide longest-prefix dispatcher fragility.

**Round-4 corrections:** summed-fallback rows are labeled `WLD`
(the `world_name` kwarg; verified live GCB has no World row);
`world_area_name` on this mapping is also `"WLD"` so direct
`transform_aggregate_world` calls without kwargs agree. Proxy
failure logging is best-effort (warning, never masks the main
fetch). Normalizer drops null-`country_code` rows and fills
partially-null ISO codes from country names; invalid
`fetched_at` rows drop via coercion.

**Post-implementation review corrections:** real GCB flat file has
**no World aggregate row** (verified live 2026-12-15 via the GCP
connector: 23,863 country rows, no World row), so the alignment
fallback sums countries — its label is now pinned to `"WLD"` via
the `world_name` TransformSpec kwarg (was `"World"`), with a
no-WLD chain test. Proxy failure logging is best-effort (a logging
failure no longer masks/escapes proxy errors), null-`country_code`
proxy rows are dropped by the normalizer, and invalid `fetched_at`
value rows are dropped via coercion (tested).
