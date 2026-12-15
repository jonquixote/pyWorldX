# Plan: USGS normalization (metadata row + GCP proxy → standard long form)

**Status: PLAN ONLY — awaiting approval. Priority: after IMF WEO normalization**
(`PLAN_NORMALIZE_IMF_WEO.md`), whose melt pattern this reuses.

## Problem (verified)

- `normalize_usgs` (`transforms/normalize.py`) pass-through except
  `year` extraction from `fetched_at` (useless for the actual data).
- Connector (`connectors/usgs.py`) writes two raw artifacts:
  1. a one-row metadata frame (`source_variable=mineral_commodity_summaries`,
     `url`, `file_size_mb`, `fetched_at`) — the PDF itself is never parsed;
  2. optionally `usgs_nonrenewable_proxy` parquet derived from GCP
     cumulative CO₂ (country renamed to `country_code`, `value` in Mt→t).
- `compute_resource_extraction_index` reads a `world_production.csv`
  that nothing in the repo produces.

## Goal

`normalize_usgs` emits the standard long form (`country_code`, `year`,
`value`, `unit`, `source_id`, `source_variable`) for whichever raw
artifact it is given:

- **Proxy input** (`usgs_nonrenewable_proxy`): keep
  `country_code/year/value/unit=resource_units`, coerce types, drop nulls.
- **Metadata input** (current 1-row frame): produce a single-row
  normalized frame or an explicit empty-with-schema frame (decision
  point below) instead of leaking `url`/`fetched_at` columns downstream.

## Steps

1. **Spike (half day, decision gate):** check whether USGS MCS publishes
   machine-readable tables (per-summary XLSX/CSV data releases, e.g.
   `pubs.usgs.gov/periodicals/mcs2026/mcs2026.xlsx` style endpoints or
   the MCS data-release DOIs). If a stable XLSX exists, phase 2 (below)
   parses real production/reserves per mineral; if not, phase 1
   (proxy normalization) is the deliverable and PDF scraping is
   explicitly rejected as fragile.
2. **Red tests:** proxy frame → long form with exact rows/values;
   metadata-only frame → chosen contract; `fetched_at` year fallback
   preserved only when no `year` column exists (existing test
   `test_extracts_year_from_fetched_at` must keep passing or be updated
   with rationale).
3. **Implement** `normalize_usgs` branching on input shape
   (proxy columns present vs metadata-only), mirroring
   `normalize_world_bank` conventions (coerce, dropna year/value).
4. **Phase 2 (if spike finds XLSX):** connector downloads workbook,
   parses per-mineral production/reserves tables into raw long form;
   `compute_resource_extraction_index` reads it instead of the
   never-produced `world_production.csv`. PDF download stays as
   provenance metadata only.
5. **Verify:** targeted normalizer + connector offline tests (fake
   `fetch_with_cache` PDF/XLSX bytes), full default suite, coverage on
   touched functions.

## Files touched (expected)

- `data_pipeline/transforms/normalize.py` — `normalize_usgs`
- `data_pipeline/connectors/usgs.py` — only in phase 2
- Tests: normalizer tests (`test_remaining_connectors.py` USGS class /
  `test_normalize.py`), connector offline test if phase 2

## Risks / open questions

- Is the GCP-CO₂ proxy still the intended NRUR proxy, or should USGS
  normalization target the extraction index instead? (Owner/domain call.)
- Metadata-only input contract: empty-with-schema vs 1-row summary —
  aligns with how the chain/alignment layer treats `usgs_mcs` today
  (verify in `alignment/map.py` during step 1).
- Phase 2 XLSX layouts vary per year; parser must fail loudly (clear
  error naming sheet/columns) rather than mis-parse.
