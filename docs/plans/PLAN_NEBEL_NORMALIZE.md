# Plan: Nebel — correct the source, then extract + normalize

**Status: STEP 0 SPIKE COMPLETE 2026-12-18 (see appendix). No extraction
or reconstruction code changed; the source is now identified and a
rename/migration decision is recorded. One owner decision remains
before step 1: whether the author-repo empirical CSV is an approved
second source, or whether only the publisher SI is ingested. Original
draft below was REWORKED after independent plan review (2026-12-15):
the source identification step comes first; no extraction or
reconstruction scope is committed before it.**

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

---

## Appendix — Step 0 spike record (2026-12-18): source identified

**Method:** publisher pages/PDF fetched via Springer Nature Link
(`link.springer.com/article/10.1111/jiec.13442`; Wiley is Cloudflare-
gated from this environment), SI workbook downloaded from Springer's
static content host, author repos inspected through the GitHub API and
raw URLs. No repository code changed.

### 1. Correct paper, naming, correction

- **Paper:** Nebel, A., Kling, A., Willamowski, R., & Schell, T. (2024),
  "Recalibration of limits to growth: An update of the World3 model",
  *Journal of Industrial Ecology* 28(1):87–99,
  DOI `10.1111/jiec.13442`, CC BY 4.0. Published online **2023-11-13**,
  issue date **February 2024**.
- **"Nebel 2023" vs "Nebel 2024" resolved:** online-first year vs issue
  year — the same paper. The paper's own SI cover sheet cites "(2023)";
  the journal citation is 2024. Both labels in this repo refer to this
  one work; `nebel_2023` (data pipeline) and `nebel_2024` (preset) are
  the same source.
- **Corrigendum:** DOI `10.1111/jiec.70042`, *JIE* 29(4):1443–1444,
  published 2025-05-09. It corrects the uncorrected article text/Table 2:
  - `alic1` (average lifetime of industrial capital 1) default was
    **14** (not 2), improved value 15.24, relative change **8.86%**
    (not 662.1%); it belongs between `imef` and `pl` in the sorted table.
  - `pptd` (persistent pollution transmission delay) has the **largest**
    relative change, 20 → **116.38 years** (the uncorrected text's
    "111.8 years" is wrong). Second is `uildt` (urban-industrial land
    development time), 10 → 0.53 years.
  - Abstract/§3.1 wording drops industrial-capital lifetime from "largest
    relative changes".

### 2. Repo-citation check (grounded now; follow-ups only, not changed)

- `nebcal_transform.py` and `metrics.py` cite "Section 13.1" / "Section
  9.4" of the paper. The article is 13 pages and has no Section 13 or
  Section 9 (sections are Introduction / Methods / Results / Discussion).
  "13.1" appears to be a misreading of Wiley's HTML anchor
  `#jiec13442-sec-0130` (the Section 4 link).
- `NEBEL_2023_BOUNDS` and `NEBEL_2023_TOTAL_NRMSD_BOUND` (0.2719) equal
  the **Recalibration23 column of Table 1** (rounded to 3 dp), i.e. the
  NRMSD values achieved by the recalibrated scenario, not paper-defined
  "upper bounds". The paper's weights (Methods §2.2) are Population 1;
  NR, IO, service, pollution 0.5; food, HWI, EF 0.7; window = last 50
  years (30 for services); two-direction smoothing for IO/food/
  pollution/resource/service; change-rate (Eq. 1) for IO, food,
  pollution, resources, service; direct (Eq. 2) for population, HWI, EF.
- `presets.py` `NEBEL_2024`: `capital.alic=15.24` agrees with corrected
  Table 2; the comment "Table S2" is wrong (Table S2 of the SI is the
  NRMSD iteration curve); the note's "additional parameters" (`icor`
  3.2, `alsc` 22, `sfpc` 235, `initial_land_fertility` 620, `ahl70` 1.6,
  `initial_nr` 1.1e12) are **not** in Table 2 (corrected Table 2 has
  e.g. `sfpc` 233.69, `nri` 1.30e12, `hsid` 38.24, `lpd` 33.84,
  `ppgf1` 1.53, `lfpf` 1.02, `alln` 1351.2, `palt` 4.22e9, `imti`
  11.06, `imef` 0.11, `pl` 0.104, `frpm` 0.0207, `faipm` 0.000944,
  `sd` 0.0605, `mtfn` 9.45, `amti` 0.77, `sad` 13.38, `fspd` 0.61,
  `uildt` 0.53). At the time of that review, `pollution.py`/presets still
  defaulted `pptd=111.8` (uncorrected text); corrected value is 116.38.
  **Remediated later** in commits `773621f`/`e6d45b4`: World3 default is 20
  and `nebel_2024` applies 116.38 (see `docs/STANDARD_RUN_COMPARISON.md` and
  `docs/plans/PLAN_STANDARD_RUN_REMEDIATION.md`).

### 3. What exists (inventoried)

**(a) Publisher Supporting Information S1 — the DOI-linked supplement**
- Wiley name: `jiec13442-sup-0001-SuppMat.xlsx` (79.6 KB); direct
  Springer static copy downloaded: `44498_2024_2801007_MOESM1_ESM.xlsx`
  (81,546 bytes, HTTP 200, 2026-12-18) at
  `https://static-content.springer.com/esm/art%3A10.1111%2Fjiec.13442/MediaObjects/44498_2024_2801007_MOESM1_ESM.xlsx`.
  Wiley's `downloadSupplement` URL returns Cloudflare 403 from this
  environment; the Springer mirror is open and stable.
- Workbook sheets (verified with openpyxl):
  - `CoverSheet`: description ("data used to create Figure 2 … Figure 5").
  - `S2`: 251 rows, columns `Iteration`, `NRMSD min` (1: 0.3231005086
    → 251: 0.2645626358) — Figure 2 data.
  - `S3`: 201 rows (1900–2100) × 10 series: `Industrial Output`,
    `Food Production`, `Population`, `Persistent Pollution`, `Non
    Renewable Natural Ressources` (sic), each in `_sr` (standard run)
    and `_Recalibration23` — **model trajectories only**, no empirical
    columns.
  - `S4`: 201 rows × 5: `Population_Recalibration23`, `POP_empirical`
    (63 values, 1960–2022), `POP_BAU`, `POP_BAU2`.
  - `S5`: 201 rows × 5: `HWI_Recalibration23`, `HWI_empirical`
    (31 values, 1991–2021), `HWI_BAU`, `HWI_BAU2`.
- **Coverage gap:** the SI has NO empirical series for IO, food,
  pollution, resources, service, EF, or arable land. Schema is flat
  row/column (no merged-cell irregularity); xlsx parsing fits the
  existing pipeline `openpyxl` dependency.

**(b) Author GitHub repos**
- `TimSchell98/PyWorld3-03` (linked in paper §2.1; HEAD `1f1b2f4`,
  2026-03-12; CeCILL 2.1): model code plus `Validation PyWorld3-03.xlsx`
  (3 sheets: Szenario 1/2 vs Stella, Validation tech — standard-run
  validation, no empirical calibration series or calibration script).
- `TimSchell98/Limits-to-Growth-Masterprojekt-TH-Koeln-2022` (TH Köln
  Masterprojekt by Kling/Willamowski/Schell, supervised by Nebel;
  HEAD `2fb9e25`, 2025-01-09; **no LICENSE file**): the actual
  calibration work — `empirical_data.csv` (123 rows 1900–2022; 22 named
  columns: Population 1960–2021, Birth/Death rates, Food_supply_kcal
  1961–2019, Food_per_capita_ve + proportion, Pollution_CO2 ppm
  1900–2022, CO2_dt + proportion, Expected_years_of_schooling 1990–2021
  + proportion, IPP 1981–2020 + proportion, IPP_USA 1919–2021 +
  proportion, Fossil_fuel_consumption_TWh 1965–2021 + proportion,
  Human_Welfare 1991–2021, Ecological_Footprint 1961–2018,
  Arable_land_pc, Arable_land — plus 50 trailing empty CSV columns);
  `empirical_settings.xlsx` (per-series year windows, PyWorld3 variable
  mapping, proportion/smoothing flags, NRMSD weights); `analysis.py`/
  `analysis_functions.py`; `parameters_to_be_analysed.xlsx` (42
  candidate parameters); run outputs (`Analyse Ergebnisse/`,
  `Durchläufe/`, `NRMSD Tabelle.xlsx`). These are the empirical series
  described in paper §2.2 (World Bank population; UNIDO IIP weighted by
  MVA; FAO kcal at 3500 kcal/kg; NOAA GML CO2 ppm; OWID fossil fuels;
  UNDP HDR schooling; Global Footprint Network EF, etc.), but the repo
  is a student-project host, not the DOI data-availability location.

### 4. Decisions (recorded before any code change)

- **Rename/migration: retire `nebel_2023_supplement`; use new id
  `nebel_2024_supplement`.** Rationale: `fetch_with_cache` keys cache
  files solely by `source_id` (`cache.py:203`), so reusing the old id
  with the new URL would serve a cached copy of the wrong PLOS docx
  until TTL expiry; any existing raw parquet under the old id is
  metadata for the wrong paper. New id matches the issue-year citation
  and the existing `nebel_2024` preset. Consequential renames in step 1:
  connector module `connectors/nebel_2024.py` (source id `nebel_2024` in
  CLI dispatch `cli.py:672-674`), alignment key `nebel_2024_supplement`
  (+ entity `nebel_2024.raw`), transform `nebel_2024_parse`, normalizer
  `normalize_nebel_2024` (`nebel_` prefix unchanged), recorded version
  label `JIE_2024` / DOI URL, `nebcal_transform` output ids
  `nebel_2024_reconstructed`. No backwards alias; old cache/raw
  artifacts for `nebel_2023_supplement` must be deleted, not migrated.
- **Source scope (owner decision needed before step 1):** the DOI-linked
  SI is usable and properly licensed (article CC BY 4.0) for model
  trajectories + empirical population/HWI, but does not carry the other
  empirical calibration inputs. The full empirical series exist only in
  the author repo `empirical_data.csv`, which has no explicit license
  and is not the paper's data-availability location.
  - Recommended default: ingest **only** the publisher SI (official,
    stable, CC BY) and keep empirical reconstruction for the remaining
    series via the existing primary-source connectors (`reconstruct_*`
    functions and step 3), not by vendoring the student repo.
  - Optional (needs owner approval): add `empirical_data.csv` as a
    second source pinned to commit `2fb9e25`, with the license caveat
    recorded. Do not copy its data into the repo.
- **Format change:** extraction is now from an xlsx workbook (flat
  sheets S2–S5), not docx tables; the old step-1 merged-cell/gridSpan
  discussion no longer applies. Step 2 tests should build a synthetic
  workbook matching the verified S2–S5 layout. Empty/missing data
  contract stays as planned (metadata-only input → empty-with-schema;
  missing tables → logged error in connector).
