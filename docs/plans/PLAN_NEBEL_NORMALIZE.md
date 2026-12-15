# Plan: Nebel — correct the source, then extract + normalize

**Status: PLAN ONLY — awaiting approval. REWORKED after independent
plan review (2026-12-15): the source identification step comes first;
no extraction or reconstruction scope is committed before it.**

## Problem (verified — the premise was wrong)

- The connector (`connectors/nebel_2023.py:3-4,36-39`) points at PLOS ONE
  DOI `10.1371/journal.pone.0275865`. Reviewer downloaded that exact
  s001.docx (200, 3,740,134 bytes) and inventoried it with stdlib
  zip/XML: 11 tables about oncology (TKIs/VEGFIs, myocarditis criteria,
  cancer case series) for *"Prevalence and characteristics of immune
  checkpoint inhibitor-related myocardial damage"* — **a different
  paper entirely**. The connector docstring's hedge ("may not contain
  the raw calibration data") understates it: it cannot be the Nebel
  calibration supplement at all.
- The repo's actual Nebel reference is the JIE paper "Recalibration of
  limits to growth", DOI `10.1111/jiec.13442`
  (`pyworldx/presets.py:11,101`, `sectors/pollution.py:51`,
  `run_world3.py:490`). Whether *that* article has a usable supplement,
  and in what format, is currently **unverifiable** (Wiley page empty
  to curl; no supplement filename surfaced in search). The
  "2023 vs 2024" naming (working paper vs journal version) is also
  unresolved in-repo.
- `normalize_nebel_2023` is pass-through; `nebel_2023_parse` chain
  transform is a placeholder; `nebcal_transform.py` has **two**
  `NotImplementedError` placeholders (`reconstruct_food_production`,
  `reconstruct_service_output`), with tests currently asserting both raise.

## Step 0 — bibliography/source identification (decision gate)

1. Confirm which Nebel paper the calibration targets: verify
   `nebcal_transform.py`'s "Section 13.1 NRMSD bounds" citation against
   the JIE paper; resolve 2023-vs-2024 naming.
2. Locate the correct paper's supplement / data-availability statement
   (publisher page, DOI landing, author repos). Record exactly what
   exists: format, tables, series coverage — or that no machine-readable
   supplement exists.
3. **Rename/migration decision:** fixing the connector source changes
   what `nebel_2023_supplement` raw means: source_id retention vs new
   id, CLI dispatch (`cli.py:660-662`), alignment key
   (`alignment/map.py:1071`), and any existing raw-store artifacts.
   Spike output must include this decision before any code changes.
   If no usable supplement exists, stop here and re-scope to
   reconstruction-only (step 3b) with owner approval.

## Step 1 — extraction in the connector (not the transform)

Architecture correction from review: the connector discards docx bytes
after writing its metadata row, and the chain gate
(`chain.py:286-296`) requires `year`+`value` *before* transforms run,
so extraction cannot live in `nebel_2023_parse`. Therefore:

- Extraction happens in the connector (bytes in hand; `fetch_with_cache`
  gives free re-extraction from cache): parse docx tables (stdlib
  `zipfile` + XML; handle `gridSpan` merged cells by rejection or
  explicit span-fill rule, `vMerge` by carrying the last value),
  emit extracted long-form raw parquet per series.
- `normalize_nebel_2023` / `nebel_2023_parse` then only standardize
  (coerce year/value, standard columns) — consistent dual entry points.
- Empty-contract decision (consistent across USGS/Nebel plans):
  no tables found → connector returns a logged `error` naming the
  miss; normalizer on metadata-only input returns empty-with-schema.
- `alignment/map.py` is in scope either way (new source_ids get no
  mapping via `get_mappings` prefix match).

## Step 2 — red tests (only after step 0 fixes the schema)

Synthetic minimal docx built in-test via `zipfile` (verified
constructible with stdlib) mirroring the *real* document's table
layout found in step 0 — red tests written before step 0 would encode
an invented schema, which is exactly the original plan's flaw.

## Step 3 — nebcal reconstructions (shape-gated)

- **FAOSTAT shape spike first** (moved from step 5): inspect a real
  `faostat_food_balance(_historical)` raw frame. Verified connector
  limits: area `5000` (World) only, elements 664 (kcal/capita/day) and
  511 (population), 2010–2023 (+ historical 1961–2013 file). There is
  no per-country food-supply-quantity data to groupby-sum, and summing
  the per-capita Grand Total element across items would be wrong.
  Re-scope accordingly (likely: World element-664 series renamed to
  `food_production`, with the Nebel food definition verified against
  the correct paper in step 0).
- **Service output:** explicit decision — implement the residual method
  (depends on the existing `reconstruct_industrial_output`,
  `nebcal_transform.py:21-66`) or record it out of scope with rationale
  and update the asserting tests deliberately.
- **Wiring decision:** `reconstruct_*` functions currently have no
  production callers (tests only). State whether this work is
  library-only or adds calibration wiring; don't imply end-to-end
  calibration flow if it's library-only.

## Files touched (expected, post-gate)

- `data_pipeline/connectors/nebel_2023.py` (source fix + extraction)
- `data_pipeline/transforms/nebel_extract.py` (new, or in connector)
- `data_pipeline/transforms/nebcal_transform.py`
- `data_pipeline/transforms/normalize.py`, `transforms/chain.py`
- `data_pipeline/alignment/map.py`, `data_pipeline/cli.py` (if id changes)
- Tests: synthetic-docx extraction tests, normalizer/chain tests,
  updated `test_nebcal.py` placeholder assertions

## Risks / open questions

- Correct supplement may not exist → deliverable becomes reconstruction
  + honest documentation of the gap; do not fabricate series.
- Publisher docx table irregularities (merged/single-cell rows) —
  extractor fails loudly per table.
- Source rename is a breaking change for any existing raw store /
  downstream references; migration decision in step 0 covers it.
