# Plan: real IMF WEO normalization (normalize + parse transform)

**Status: IMPLEMENTED — see the implementation record below.**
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
  > **Errata (review round 3):** this premise was wrong about gate
  > order — `run_transform_chain` normalizes *before* its mapping gate
  > (which defaults `None`→`"year"`/`"value"`), so the normalizer melt
  > alone was sufficient for chain output; the transform delegation
  > matters for direct callers and idempotency. Implementation
  > discoveries beyond the original steps (gate order,
  > `_standardize_aligned`, `write_aligned` dedup, failure
  > containment, melt-edge policy, legacy transition) are recorded in
  > the appendices below.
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
| `year` (int) | melted year columns matching `^\d{4}$` (plus integral-float `2025.0` forms — reviewed amendment) |
| `value` (float, nulls dropped) | melted cell values, coerced numeric |
| `source_variable` | `SERIES_CODE` |
| `unit` | `UNIT` if present else `"unknown"` (existing convention) |
| `source_id` | existing `source_id` column, else `"imf_weo"` |
| `sheet_name` | preserved (provenance: Countries vs Groups vs Commodity) |

Metadata columns (`DATASET`, `INDICATOR*`, `METHODOLOGY*`, …) are dropped
from the normalized output (they remain in raw parquet). Identifier
columns are emitted iff present (or all-null-but-present) in raw; fetch
guarantees `SERIES_CODE`+`COUNTRY.ID`. Percent-suffixed and
accounting-parenthesis values coerce to NaN and are dropped. Mangled duplicate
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

## Implementation record — 2026-12-15

Implemented on `agent/normalize-imf-weo` using offline fixtures only.

### Raw-shape characterization

`_make_weo_xlsx()` was written to a temporary workbook and passed through
`fetch_imf_weo(local_file=…)`. This characterization is from the offline
synthetic builder only — it has no `UNIT`/`INDICATOR`/`METHODOLOGY` columns
and no divergent-sheet columns like the real ~81-column workbook (see the
follow-up divergent-workbook end-to-end test added in the review-fix
commits). The resulting raw parquet has shape `(4, 10)`
and these columns, in order: `DATASET`, `SERIES_CODE`, `COUNTRY.ID`, `COUNTRY`,
`2025`, `2026`, `LATEST_ACTUAL_ANNUAL_DATA`, `sheet_name`, `source_id`, and
`source_variable`. The two year columns are `float64`; all other columns are
`object`. Year headers remain strings. The Commodity Prices row is retained by
fetch with `COUNTRY.ID="G001"` and `SERIES_CODE="G001.PALLFNFW.A"`.

### Decisions

- Wide inputs melt only exact four-digit headers (`^\d{4}$`, plus integral-float
  `2025.0` forms). Values are numerically coerced,
  null/non-numeric observations are dropped, years are integers, and WEO
  metadata columns are excluded from normalized output.
- `COUNTRY.ID`, `COUNTRY`, `SERIES_CODE`, `UNIT`, `source_id`, and `sheet_name`
  supply their respective standard fields. Missing units/source IDs default to
  `unknown`/`imf_weo`; existing source IDs are preserved.
- Commodity Prices observations remain in normalized output with their `G001`
  group code and `sheet_name="Commodity Prices"` provenance.
- Units remain per-row because they vary by series. The aligned mapping uses
  `unit_col="unit"` and no fixed `unit` override.
- Already-long input and the legacy `Date`→`year` path are unchanged.
- `transform_imf_weo_parse` delegates directly to `normalize_imf_weo`, leaving
  one implementation with registry and chain entry points.
- `run_transform_chain` normalizes before its mapping gate and consumes the
  resulting long frame. The `imf_weo` mapping therefore now explicitly uses
  `country_col="country_code"`, `year_col="year"`, and `value_col="value"`.
  The chain-level test checks exact aligned observations and verifies the raw
  parquet checksum and contents are unchanged.
- Series→pyWorldX ontology mapping remains phase 2 and was not added.

### Commits and verification

- `5b6e0f8` — characterize fetched raw WEO shape.
- `20cca28` — red-first wide/long normalization specifications (four wide-case
  tests failed against the old pass-through; both compatibility tests passed).
- `7e91db7` — implement wide-to-long normalization. Full suite: **1305 passed,
  1 skipped, 20 deselected**.
- `afe7a08` — red-first chain delegation test.
- `2f83c38` — delegate chain parsing to the normalizer. Full suite: **1306
  passed, 1 skipped, 20 deselected**.
- `0eab3f0` — red-first aligned chain-output test.
- `b9e6c01` — update alignment mapping and per-row unit/country handling. Full
  suite: **1307 passed, 1 skipped, 20 deselected**.
- `feb9c09` — keep all touched Python modules clean under ruff `E/F/I`.
- `eb8b54a` — record implementation (docs).
- `d54e0a7` — review round-1 fixes (entity column, series carry-through, melt hardening, chain guard).
- `ef8feb7` — review round-1 docs corrections (docs).
- `054d7d6` — review round-2 fixes (discriminator-aware dedup, completed chain guards, melt edges).

Final verification after all code changes (pre-review snapshot):

- `.venv/bin/python -m pytest -q`: **1307 passed, 1 skipped, 20 deselected**.
- `.venv/bin/python -m pytest data_pipeline/tests/test_remaining_connectors.py
  -k IMFWEO -q`: **57 passed, 16 deselected**.
- Normalize/chain/chain-integration/ontology targeted run: **47 passed**.
- Ruff `E/F/I` over every touched Python file: **all checks passed**.

No live-network run was needed.

### Post-implementation review corrections (two reviewers)

- `_standardize_aligned` constructed its frame empty, so the scalar
  `entity` assignment produced an all-NaN column (pre-existing on
  `main` for all sources; the aligned-chain test initially caught it
  and commit `b9e6c01` had replaced that assertion with a filename
  check). Fixed by constructing with `index=df.index`; the entity
  assertion is restored. Aligned output now also carries
  `source_variable`/`sheet_name` when present, so multi-series rows
  for one country/year remain distinguishable (aligned `imf.weo_raw`
  is otherwise a lossy concatenation keyed by entity/country/year/unit;
  normalized output remains authoritative for series identity).
- Melt hardening: temp value name (pre-existing `value` column no
  longer collides), duplicate-label detection, integral-float year
  headers (`2025.0`) accepted, comma/currency strings coerced,
  non-finite values dropped, empty unit/source defaults,
  `country_code` fallback id-var, all-null `SERIES_CODE` falls back
  to `source_variable`, already-long-over-wide precedence documented.
- `run_transform_chain` now guards its pre-normalization call
  (logs a transform error and returns `[]` for that source instead
  of aborting the run).
- Added a divergent-workbook fetch→normalize→chain end-to-end test
  (METHODOLOGY.ID vs METHODOLOGY, UNIT-missing sheet, int/str year
  headers) and independent chain field assertions.
- Remaining known limitations: series→ontology mapping (phase 2, by
  design) and the pre-existing `_standardize_aligned` behaviour for
  non-WEO sources beyond the entity fix (unchanged otherwise).

### Second review round corrections

- `write_aligned` dedup was `(source_id, year)` only, so re-running
  the chain into an existing aligned dir collapsed distinct series
  (and countries) to one row per year. Dedup keys now include
  discriminator columns when present (`entity`, `country_code`,
  `source_variable`, `sheet_name`, `unit`); rerun-idempotency is
  tested. The "keyed by entity/country/year/unit" phrasing above
  was likewise imprecise — merge key was `source_id+year`.
- Chain guard completed: standardize/write failures are contained
  per entity, `run_all_transforms` isolates per-source failures,
  and error-path `record_transform` calls are best-effort (never
  mask the original error).
- Melt edges: semantic duplicate years (`"2025"` + `2025.0`) raise,
  exact-label duplicates raise before any early return, temp value
  name is collision-free, categorical unit/source_id handled,
  partially-null `SERIES_CODE` fills per-row from
  `source_variable`, all-null `SERIES_CODE`/`COUNTRY.ID` fallbacks
  keep output schema stable, `2025.00` headers melt, bytes/bool
  cells handled (bools dropped).
- Verification at tip: full default suite **1326 passed, 1 skipped,
  20 deselected**; normalize+chain+integration+remaining-connectors
  targeted run **119 passed**; ruff `E/F/I` clean on touched files.
  (Replaces the pre-review counts above.)
- Branch hygiene note for the PR: this branch intentionally carries
  the docs commits (`d89c51c` STATUS + this plan, `358bdd8` seven
  follow-up plans, `45540ac` plan fixes) under the WEO code commits;
  call this out in the PR description or split before opening.

### Third review round corrections

- `write_aligned` dedup keys are now built from the **intersection**
  of existing/incoming columns (excluding `entity` — the filename is
  the partition — and `unit` — an attribute, not identity), so
  legacy-schema aligned files update in place on rerun instead of
  doubling; legacy rerun regression-tested.
- Chain containment completed: standardize/write failures are
  contained per entity, `run_all_transforms` isolates per-source
  failures, and error-path `record_transform` calls are best-effort
  with warnings (never mask the original error).
- Melt edges round 3: semantic duplicate years raise even without
  series/sheet keys, duplicate-label check hoisted above all early
  returns, collision-free temp value name, categorical
  `SERIES_CODE`/`COUNTRY.ID` fills via `astype(object)`, per-row
  `COUNTRY.ID` fill from `country_code`, bool/categorical year
  columns cleaned like object columns. Verified: full default
  suite **1331 passed, 1 skipped, 20 deselected**; five-file
  targeted run (normalize/chain/integration/remaining/export)
  **137 passed**; ruff `E/F/I` clean on touched files.

### Fourth review round corrections (supersedes parts of the above)

- **Dedup (supersedes round-3 intersection claim):** keys are built
  from discriminator columns present in the *incoming* frame, plus a
  schema-transition step — when incoming carries discriminators the
  legacy file lacks, legacy rows matching incoming
  `(source_id, year)` are dropped before merging, so multi-series
  transitions neither collapse nor double. Legacy multi-series
  rerun regression-tested.
- **Containment (supersedes round-3 "completed"):** `read_raw` and
  `init_db` failures are now also guarded for direct
  `run_transform_chain` callers (logged, `[]` returned); the
  best-effort warning format string was malformed (missing `%s`) —
  fixed and caplog-tested.
- **Semantic duplicates (supersedes round-3 claim):** rejection is
  now header-level (normalised year labels), independent of
  identifier keys and null patterns; the post-melt check remains
  as backstop.
- Verified at tip: full default suite **1336 passed, 1 skipped,
  20 deselected**; five-file targeted run **142 passed**; ruff
  `E/F/I` clean on touched files. Goal-table caveats added for
  presence-based identifier schema and percent/parenthesis values
  (coerce to NaN and drop).
