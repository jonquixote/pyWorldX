# Plan: real IMF WEO normalization (normalize + parse transform)

**Status: PLAN ONLY — no code changed yet. Awaiting approval.**
First-fix pick from `docs/STATUS-2026-12-15.md`: the fetch layer for WEO
works end-to-end, but everything downstream is pass-through, so WEO raw
parquet cannot feed alignment/calibration like other sources can.

## Problem (verified in source)

- `normalize_imf_weo` (`data_pipeline/transforms/normalize.py:306`) copies
  the frame and only adds `year` from a `Date` column if present —
  metadata pass-through by its own docstring.
- `transform_imf_weo_parse` (`data_pipeline/transforms/chain.py:150`) is a
  placeholder returning `df` unchanged.
- Alignment mapping (`data_pipeline/alignment/map.py`, `imf_weo` entry)
  declares `entity="imf.weo_raw"`, `year_col=None`, `value_col=None`,
  `transforms=[imf_weo_parse]` — i.e. the pipeline itself expects the
  parse transform to produce year/value columns and currently can't.
- Raw shape today (post-PR#5 fetch): concatenation of the three data
  sheets (`Countries`, `Country Groups`, `Commodity Prices`) with
  `sheet_name` column, wide year columns `"1980"`…`"2031"` (string labels
  after fetch-side normalisation), identifier columns `DATASET`,
  `SERIES_CODE`, `COUNTRY.ID`, `COUNTRY`, `INDICATOR.ID`, `INDICATOR`,
  ~81 columns total, divergent columns unioned with nulls
  (`METHODOLOGY.ID` vs `METHODOLOGY`).

## Goal

`normalize_imf_weo` and the `imf_weo_parse` transform convert raw WEO
parquet into the standard long form used by mature normalizers
(compare `normalize_world_bank` / `normalize_owid`):

| Output column | Source |
|---|---|
| `country_code` | `COUNTRY.ID` |
| `country` (name, if present) | `COUNTRY` |
| `year` (int) | melted year columns matching `^\d{4}$` |
| `value` (float, nulls dropped) | melted cell values, coerced numeric |
| `source_variable` | `SERIES_CODE` |
| `unit` | `UNIT` if present else `"unknown"` (existing convention) |
| `source_id` | existing `source_id` column, else `"imf_weo"` |
| `sheet_name` | preserved (provenance: Countries vs Groups vs Commodity) |

Metadata columns (`DATASET`, `INDICATOR*`, `METHODOLOGY*`, …) are dropped
from the normalized output (they remain in raw parquet). Mangled duplicate
year headers (e.g. `2025.1`) do not match `^\d{4}$` and are excluded.
Backward compatibility: input that is already long-form (has `year` +
`value`) or has a `Date` column keeps today's behaviour (the existing
normalizer tests in `test_remaining_connectors.py` assert `Date`→`year`
and metadata pass-through — those cases must keep passing).

## Steps (TDD, small commits, full suite after each)

1. **Characterise (no code change).** Generate/inspect a real-shaped raw
   sample: reuse the synthetic workbook builder in
   `data_pipeline/tests/test_remaining_connectors.py::_make_weo_xlsx`
   (cover + 3 sheets) run through `fetch_imf_weo(local_file=…)` into a
   temp raw dir; record exact columns/dtypes. Confirm commodity-sheet
   semantics (`COUNTRY.ID = G001`, series like `G001.PALLFNFW.A`).
2. **Red tests first** in `data_pipeline/tests/test_normalize.py`
   (or the existing normalizer test locations):
   - wide→long melt: 2 series × 2 years × 2 countries → exact 8 rows,
     values/years numeric, null-valued cells dropped;
   - `Date` legacy path and already-long input unchanged (existing tests);
   - non-year columns (`2025.1`, `UNIT`, …) never become `year` values;
   - commodity-prices rows keep `sheet_name="Commodity Prices"`.
3. **Implement `normalize_imf_weo`** melt logic (id-vars = identifier
   columns present; value-vars = `^\d{4}$` columns), reusing the
   `_is_null`-style scalar handling already in the connector if needed.
   No new dependencies.
4. **Implement `transform_imf_weo_parse`** in `chain.py` to delegate to
   the same melt (single implementation, two entry points — registry
   normalizer for `normalize_source`, chain transform for the pipeline
   chain). Respect existing `test_chain.py` expectations for
   `imf_weo_parse` registration.
5. **Alignment mapping:** update the `imf_weo` `EntityMapping` to
   `year_col="year"`, `value_col="value"` (and `country_col` if the
   mapping schema supports it — verify field semantics in
   `alignment/map.py` before editing) *only if* step 4's output is what
   the aligner consumes; otherwise record why it stays `None`.
   Series→pyWorldX-variable mapping (e.g. `NGDP_RPCH` → GDP growth) is
   **out of scope** for this pass (phase 2, needs domain decisions).
6. **Verify:** targeted normalize/chain/alignment tests, then
   `pytest -q` full default suite, plus coverage on the touched
   functions (they are currently near-100% via pass-through tests;
   keep them there). Live WEO fetch is not required (offline synthetic
   raw is the contract); optionally one `-m network` IMF run at the end.

## Files touched (expected)

- `data_pipeline/transforms/normalize.py` — `normalize_imf_weo`
- `data_pipeline/transforms/chain.py` — `transform_imf_weo_parse`
- `data_pipeline/alignment/map.py` — `imf_weo` mapping (only if step 5 applies)
- Tests: `data_pipeline/tests/test_normalize.py` + existing normalizer
  tests in `test_remaining_connectors.py` / `test_chain.py`

## Risks and open questions

- **Series semantics:** normalized `source_variable = SERIES_CODE` keeps
  WEO's codes (`NGDPD`, `NGDP_RPCH`, …). Mapping those to pyWorldX
  ontology variables is a separate domain decision (phase 2).
- **Commodity Prices sheet:** `G001.*` price series don't fit
  country/year/value as cleanly (`COUNTRY.ID` is a group code) — plan
  keeps them with `sheet_name` provenance rather than dropping; confirm
  that's desired or exclude the sheet in normalization.
- **Units/scales:** WEO `UNIT` column varies per series (billions USD,
  percent, index…); normalized output preserves it per-row instead of
  the single `unit="various"` the alignment mapping claims today.
- **Performance:** melting 9,432 raw rows × ~52 year columns is trivial;
  no streaming concerns.
- **Backward compat:** anything downstream reading raw `imf_weo` parquet
  with wide year columns would break if it consumed normalized output
  instead — mitigated by keeping raw parquet untouched (normalizer only
  transforms on read/chain), verified by existing tests.

## Out of scope for this pass

- USGS/Nebel normalizers (similar pass-through, separate plans).
- Series→ontology variable mapping and calibration against WEO (phase 2).
- Any change to the fetch layer (just fixed and reviewed in PR #5/#6).
