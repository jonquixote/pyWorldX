# Plan: Nebel 2023 extraction + normalization

**Status: PLAN ONLY — awaiting approval. Depends on a source-data spike
(step 1) before implementation scope is fixed.**

## Problem (verified)

- `normalize_nebel_2023` returns `df.copy()` ("metadata-only").
- `transform_nebel_2023_parse` (chain) is a pass-through placeholder.
- Connector (`connectors/nebel_2023.py`) downloads only the PLOS ONE
  supplementary **docx** (s001, ~3.7 MB) and stores a 1-row metadata
  frame; its own docstring warns the docx "may not contain the raw
  calibration data series".
- `transforms/nebcal_transform.py::reconstruct_food_production`
  raises `NotImplementedError` ("requires FAO FBS data") — a second,
  independent placeholder on the Nebel calibration path.

## Goal

Replace pass-throughs with a real (if partial) extraction pipeline:
supplementary docx → extracted tables → normalized long form
(`country_code`, `year`, `value`, `source_variable`) for calibration
series the paper actually publishes; remaining series explicitly
reconstructed from cited sources or left as documented gaps — never
silent pass-through.

## Steps

1. **Spike (decision gate, ~1 day):** download s001.docx once, unzip,
   inventory its tables (stdlib `zipfile` + XML — a docx is a zip of
   `word/document.xml`; no new dependency needed for extraction).
   Determine which calibration series (GDP-deflated industrial output,
   food, services, pollution proxies) exist as tables vs figures/text.
   Also check the article HTML/tables on PLOS for machine-readable
   versions. Output of the spike: a series-by-series source map.
2. **Red tests** with a synthetic minimal docx (built in-test via
   `zipfile` with hand-written `word/document.xml` containing a table):
   table extraction → long form; missing/empty tables → explicit
   empty/error contract (not pass-through of metadata rows).
3. **Implement extractor** in the connector or a new
   `transforms/nebel_extract.py`: parse document.xml tables
   (`w:tbl`/`w:tr`/`w:tc`), map headers to series, emit raw long-form
   parquet (`nebel_2023_supplement` source_id retained for provenance,
   plus per-series raw frames or one union frame with `source_variable`).
4. **Implement `normalize_nebel_2023`** (coerce year/value, standard
   columns) and **`nebel_2023_parse`** transform delegating to it.
5. **Food production reconstruction** (`nebcal_transform.py`): implement
   from FAOSTAT FBS raw (`faostat_fbs` already accepted as a parameter)
   — groupby country/year sum of food supply quantities per the FAO
   methodology cited in the paper; `NotImplementedError` removed.
   If FBS shape in raw store doesn't support it, say so with a typed
   error naming the missing inputs instead of the placeholder.
6. **Verify:** offline tests (synthetic docx + synthetic FBS frame),
   full default suite; one manual live run downloading the real docx
   (network-marked or manual, not in default suite) recording which
   series were actually extracted, appended to this plan.

## Files touched (expected)

- `data_pipeline/connectors/nebel_2023.py` (extraction or new module)
- `data_pipeline/transforms/nebcal_transform.py`
- `data_pipeline/transforms/normalize.py` — `normalize_nebel_2023`
- `data_pipeline/transforms/chain.py` — `nebel_2023_parse`
- Tests: new `test_nebel_extract.py` (synthetic docx), normalizer tests

## Risks / open questions

- The docx may genuinely not contain the series (connector docstring
  suspects this) — then the honest deliverable is the extractor for
  what exists + a documented reconstruction path, not fabricated data.
- Docx table formats from PLOS are publisher-generated; header naming
  will be irregular — extractor must fail loudly per table, not guess.
- FAOSTAT FBS raw shape depends on the FAOSTAT connector's output;
  verify during step 5 (its offline tests now exist).
