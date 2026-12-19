# Plan: USGS normalization (fix proxy, then standard long form; ScienceBase phase 2)

**Status: PHASE 1 IMPLEMENTED on `agent/usgs-normalize` (see appendix);
PHASE 2 SPIKE COMPLETE 2026-12-18 (appendix below; all three
ScienceBase releases inventoried live), Phase 2 implementation NOT
STARTED — awaiting owner decisions on unit harmonization, per-commodity
row selection, output contract, and URL pinning. Revised after
independent plan review (2026-12-15). Priority: after IMF WEO
normalization, and after the retry helper in
`PLAN_EXTERNAL_FRAGILITY.md` (new fetch consumers should inherit it).
Supersedes the STATUS lines it corrects.**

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

---

## Appendix — Phase 2 ScienceBase spike (2026-12-18, live-verified)

No code changed. Catalog item JSON fetched from
`https://www.sciencebase.gov/catalog/item/<id>?format=json`; the world
release files were downloaded to `/tmp/opencode/usgs_sciencebase/`
(byte sizes matched `files[].size`) and SHA-256 computed. The plan's
earlier 2026 row estimate (~8,886) is confirmed; the 2024 schema is now
inventoried (it is **not** a single CSV and **not** an xlsx).

### Release inventory (verified live)

| Year | DOI | ScienceBase item | File | Size | SHA-256 |
|---|---|---|---|---|---|
| 2024 | `10.5066/P144BA54` | `65a6e45fd34e5af967a46749` | `world.zip` = 77 `mcs2024-<slug>_world.csv` + 77 `_meta.xml` + revision txt | 412,615 B | `c64a9ff717b2df14de936b5ee87422f19373a42856a1de60efb212afaa400da1` |
| 2025 | `10.5066/P13XCP3R` | `677eaf95d34e760b392c4970` | `World_Data_Release_MCS_2025.zip` → `MCS2025_World_Data.csv` (+ `.xml`) | 22,615 B | `c8d4f62366cfce698ce701948608efdbf321fe1e105e0acd41313f1c814292d8` |
| 2026 | `10.5066/P1WKQ63T` | `696a75d5d4be0228872d3bf8` | `MCS2026_Commodities_Data.csv` | 3,189,010 B | `582a0aa231aea53d8a97dc8d1cd3dfa5f885cf3760353e3d029d7f0ae4fbaaf5` |

Release metadata and sibling files:

- **2024**: title "…2024 Data Release (ver. 2.0, March 2024)";
  publication 2024-01-30, revision 2024-03-06 (world.zip updated
  2024-03-05). Other files: `salient.zip` (437,421 B),
  `mineral industry trends and salient statistics.zip` (21,344 B),
  revision txt (2,253 B).
- **2025**: title "…2025 Data Release (ver. 2.0, April 2025)";
  publication 2025-01-31, revision 2025-04-08; item `lastUpdated`
  2026-06-23. Other files: `Salient_Commodity_Data_Release_Grouped_MCS_2025.zip`
  (386,803 B), `Salient_Commodity_Data_Release_Grouped.zip` (400,233 B),
  `Mineral_Industry_Trends_And_Statistics_MCS_2025.zip` (23,017 B),
  revision txt (1,982 B).
- **2026**: title "Mineral Commodity Summaries 2026 Data Release";
  publication 2026-02-06 (single version, no revision txt). Also 13
  small figure/table CSVs + `MCS2026_Mineral_Industry_Trends_and_Salient_Statistics.zip`
  (18,582 B). No `world.zip`; the world data is inside the single
  tidy CSV.

Download URLs are backend path tokens
`https://www.sciencebase.gov/catalog/file/get/<item_id>?f=__disk__...`
(recorded per file in the spike scratch dir; e.g. 2024 world.zip
`.../65a6e45fd34e5af967a46749?f=__disk__9c%2F08%2Fa8%2F9c08a8bb0d04a87840f4f7f4ba489adf0d277f32`).
They are **not** content-addressed and revisions replace files in place
(2024 and 2025 both went to ver. 2.0), so Phase 2 should pin
`(item_id, filename)` and resolve `files[].url` from the item JSON at
fetch time rather than pinning raw `__disk__` URLs.

### 2024 schema (77 per-commodity CSVs in `world.zip`)

- **77 CSVs, 1,227 non-blank data rows, 590 trailing blank rows**
  (49 files have trailing empty rows; rows are all-empty comma strings).
  Filenames are `<slug>_world.csv` with one inconsistent prefix:
  `MCS2024-bismu_world.csv` (uppercase `MCS2024-`).
- **25 distinct header patterns**, all 8 columns after trimming except
  three ragged files (`abras` 6 real cols, `alumi` 9, `potas` 9); raw
  rows can carry up to 46 trailing empty columns. UTF-8 BOM.
- Base columns `Source,Country,Type`; production and reserves/capacity
  encode **year and unit in the header**:
  - production `Prod_<unit>[_est]_2022`, `Prod_<unit>_est_2023`
    (units seen: `t`, `kt`, `kg`, `mct`, `kct`, `mcm`, `mmt`);
  - reserves `Reserves_<unit>` or `Reserves_<ore>_<unit>` (e.g.
    `Reserves_ore_kt`, `Reserves_ore_K2O_equiv_kt`), notes
    `Reserves_notes`; notes header singular/plural `Prod_note` vs
    `Prod_notes`;
  - capacity `Cap_<unit>_{2022,2023}`, sometimes product-specific
    (`Cap_Sponge_t_2023`, `Cap_Pigment_t_2023`, `Cap_kg_2023`);
  - header quirks: one file (`mcs2024-abras_world.csv`) has
    **capacity only** (`Cap_t_est_2022/2023`, no production value
    column); `mcs2024-fluor_world.csv` has the `Type` header replaced
    by the literal value `Mine production, fluorspar`; one file has
    reserves in a different unit than production
    (`Prod_t_2022` + `Reserves_kt`).
- **World rows: 91 across 76 of 77 commodities; `mcs2024-pumic_world.csv`
  has no World row.** Labels: `World total (rounded)` ×79,
  `World total` ×2, footnote-digit-suffixed
  `World total (rounded)10/2/3/8`, `World total, natural` /
  `World total, synthetic` / `World total, natural and synthetic`
  (soda ash), and `World total (ilmenite, rounded)` /
  `World total (rutile, rounded)` /
  `World total (ilmenite and rutile, rounded)` (titanium minerals).
  Match case-insensitive prefix `world total`, and keep the suffix
  distinctions (do not sum row subtypes when a total row exists).
- Values are mostly plain integers but **143 contain commas**, and
  value columns mix markers: `NA` (451), `W` (32), `XX` (26),
  `Included in World total.`, `Less than ½ unit.`, `<`/`>` bounds
  (`>9,100,000`, `>130,000,000`), `e5,000`-style tokens. Country
  labels contain NBSP (`United\xa0States`). Note typos too (`puice and
  pumicite`, `Mine poduction` in 2025).
- **Revision history matters**: the 2024-03-06 revision fixed units in
  field names for 13 commodities (barite, bauxite, boron, chromium,
  clays, diatomite, germanium, PGM, potash reserves in K2O equivalent,
  silver, silicon, soda ash, titanium, zinc — `kt` vs `t`, `kg`;
  removed `_est` from finalized 2022 zinc columns). Any parser must
  work off the live header, never a hard-coded header list.

### 2025 schema (single wide CSV)

- `MCS2025_World_Data.csv`: 134,507 B, UTF-8 BOM, **13 columns**,
  **1,250 data rows**, 0 bad-width rows, 0 duplicate
  `(COMMODITY, COUNTRY, TYPE)`; 77 commodities, 156 distinct country
  labels (NBSP variants e.g. `United\xa0States and Canada`).
- Header: `SOURCE, COMMODITY, COUNTRY, TYPE, UNIT_MEAS, PROD_2023,
  PROD_EST_ 2024, PROD_NOTES, CAP_2023, CAP_EST_ 2024, CAP_NOTES,
  RESERVES_2024, RESERVE_NOTES` (note the space inside `PROD_EST_ 2024`
  and `CAP_EST_ 2024`). `SOURCE` always `MCS2025`.
- Units: `metric tons`, `thousand metric tons`, `million metric tons`,
  `kilograms`, `thousand metric dry tons`, `million carats`,
  `thousand carats`, `million cubic meters`, plus 1 blank-unit row.
- Values mostly unformatted integers; reserves have `>` tokens
  (`>2000000`, `>17,000,000`) and 1 comma value. `TYPE` distinguishes
  mine production / refinery / smelter / plant production / capacity
  variants; commodity labels have trailing spaces (`Copper `,
  `Iron Ore  `, `Potash  `) and typos (`Gemanium`,
  `Mine poduction`, `ilmentite`).
- **World rows: 93 across 76 of 77 commodities; `Talc and
  Pyrophyllite` has no World row.** 84 world rows have production values
  (both years), 40 have reserves; 9 rows have no production (capacity
  rows, boron, germanium, iron oxide pigments, kyanite, mica, potash
  reserves). Labels: `World total (rounded)` ×85, `World total` ×2,
  footnote-digit `World total (rounded) 10`, and
  natural/synthetic/ilmenite/rutile variants.
- 10 commodities have **multiple world production rows** (different
  products/methods): Abrasives (capacity + production? see `TYPE`),
  Bauxite (alumina refinery + bauxite mine), Cement (+ clinker
  capacity), Clays (bentonite/fuller's earth/kaolin), Copper (mine +
  refinery), Iron and Steel (pig iron + raw steel), Iron Ore (usable
  ore + iron content), PGMs (palladium + platinum), Silicon
  (ferrosilicon + silicon metal), Soda ash (natural + synthetic +
  total), Titanium Mineral Concentrates (ilmenite + rutile + total —
  note the last row says "ilmentite ... and rutile"? actually the third
  is a combined row with TYPE still reading ilmenite in this vintage).
  A single-series selection rule is required (see below).

### 2026 schema (single tidy CSV)

- `MCS2026_Commodities_Data.csv`: 3,189,010 B, **cp1252** (UTF-8 decode
  fails at byte 0x97), CRLF; **12 columns, 8,886 data rows**, all rows
  12 cols, 0 duplicate full rows.
- Header: `MCS chapter, Section, Commodity, Country, Statistics,
  Statistics_detail, Unit, Year, Value, Notes, Is critical mineral
  2025, Other notes`. 89 chapters, 127 commodities, 22 sections, 126
  country labels, 16 `Statistics` values, 941 `Statistics_detail`
  strings, 29 units.
- Content is **not world-only**: 4,863 rows are `Salient
  Statistics—United States`; also imports/exports/prices/consumption/
  net import reliance/import sources. `Year` values: 2025 ×3,048,
  2024 ×2,213, 2023 ×969, 2021 ×968, 2022 ×968, and `2021–24` ×720
  (import-source ranges). 3,447 comma-formatted values; nonnumeric
  tokens include `NA` (353), `—` (313), `W` (224), `E` (92), `s` (48),
  `>50`/`<50`/`<25`, `50–300`, `Large`/`Small`, free text.
- **World rows: `Country == "World total"` exactly, 266 rows.** By
  `Statistics`: Production ×190 (2024 ×93, 2025 ×97), Reserves ×58
  (2025 ×57, 2024 ×1), Capacity ×18 (2024 ×4, 2025 ×14). 85 distinct
  `(chapter, commodity)` pairs have world production; 50 commodities
  have world reserves. Multi-detail production rows per
  `(chapter, commodity, year)`: 150 have 1, 11 have 2, 6 have 3 (Clays
  bentonite/fuller's earth/kaolin; Copper mine/refinery; Iron and Steel
  pig iron/raw steel; PGMs palladium/platinum; Soda ash
  natural/synthetic/total; Titanium ilmenite/rutile/total-plus-ilmenite
  duplicates). Nonnumeric values occur in world production too
  (e.g. `NA`, `XX`); unusual unit ` thousands of carats` (leading space)
  appears twice.
- **Explicit `Year`, no `mcs_year` shift**: 2026 alone yields
  2021–2025 production (5 years) but only 2024/2025 reserves (2 years);
  current `compute_*` derives `production_year = mcs_year - 1`, which
  does not fit a tidy `Year` column directly.

### Cross-vintage decisions needed (owner sign-off before implementation)

1. **Unit harmonization.** Units are per-file header (2024), per-row
   (2025/2026) and include mass (`t`, `kg`, `kt`, `Mt`, dry tons) plus
   `million/thousand carats` and `million cubic meters`. The existing
   `compute_*` sum raw numbers across commodities. Proposed: preserve
   original `unit`/`value_raw` in the tidy raw layer, convert mass units
   to a canonical metric-ton basis for the summed index, and **exclude**
   non-mass rows from the summed mass index (documented); alternative is
   to keep the crude raw-sum convention and state the caveat. Owner
   call; affects unit strings and whether non-mass commodities appear in
   targets.
2. **Per-commodity primary-series selection.** Multiple world rows per
   commodity/year are products (mine vs refinery; pig iron vs raw
   steel; ilmenite vs rutile vs total; natural vs synthetic vs total).
   Summing double counts totals and mixes stages. Proposed rule:
   never sum; rank/filter deterministically (prefer `mine production`
   primary rows, exclude `total`/combined rows when component rows
   exist, exclude capacity and non-production rows), and explicitly
   list the chosen series per commodity where ambiguous. Owner/domain
   call; tests must pin the rule.
3. **Output contract.** Current `world_production.csv` contract (fixture
   in `tests/unit/test_usgs_layer3.py`) is wide:
   `commodity, mcs_year, source, table_type, country_raw,
   country_clean, is_world_total, mine_production_current_year,
   reserves`, with `compute_*` using `production_year = mcs_year - 1`.
   Proposed: emit a canonical tidy table with explicit `year`,
   `commodity`, `production`, `reserves` (or long-form `statistic`),
   `unit_measure`, `table_type`, `is_world_total`, `mcs_year`; update
   both `compute_*` functions and the invented fixture tests. Minimal
   alternative: keep the wide `world_production.csv` schema and map
   each vintage into it (`mcs_year = production year + 1`). Recommend
   the explicit-year tidy contract since 2026 cannot be represented
   cleanly with the `mcs_year - 1` shortcut and the fixture is
   hand-made anyway.
4. **Fetch/resolution strategy.** Pin `(item_id, filename)` per year and
   resolve `files[].url` from the ScienceBase item JSON at fetch time
   (revision-aware), using `fetch_with_cache` for the downloaded file
   (inherits retry policy). Raw output: preserve per-vintage tidy rows
   (source/provenance columns including item id, DOI, file name,
   checksum, fetched_at). Also decide whether the Phase-1 PDF metadata
   row remains alongside value data. Do not pin `__disk__` URLs.
5. **Vintage stacking.** 2026 alone covers 2021–2025 production but only
   2024/2025 reserves; stacking 2025 (production years 2023/2024,
   reserves 2024) and 2024 (2022/2023 + reserves) extends history but
   mixes revisions — use latest vintage per year (2026 > 2025 > 2024)
   for overlaps. Client-side 5-year horizon is likely sufficient for a
   `len >= 3` index/depletion test; decide minimum coverage required.
6. **Country scope.** The `world_production.csv`/compute path uses world
   rows only; ScienceBase countries are names, not ISO. Proposed Phase 2
   emits world aggregates only (`country_code="WLD"` for any standard
   long-form alignment) and does not attempt country-level USGS
   alignment until a name→ISO mapping is specified separately.
7. **Parsing robustness tests.** Commit small trimmed fixtures for each
   schema (2024 per-commodity wide with ragged trailing commas/blank
   rows/unit-in-header/revision variant; 2025 wide with embedded space
   header and NBSP; 2026 tidy cp1252 with comma values and markers) and
   mock HTTP; keep network live test skipped by default. Update
   `tests/unit/test_usgs_layer3.py` only if the output contract changes
   (decision 3).

### Files touched (expected, revised)

- Phase 2: `data_pipeline/connectors/usgs.py` (release table, item-JSON
  URL resolution, download, 3 schema adapters, raw write; split into a
  helper module if it grows), possibly
  `data_pipeline/transforms/normalize.py` (if value-bearing USGS
  standard long-form passes through `normalize_usgs`),
  `data_pipeline/alignment/map.py` only if `usgs_mcs` becomes
  value-bearing (unit/`unit` expectations), `compute_*` and
  `tests/unit/test_usgs_layer3.py` if contract decision 3 changes,
  new `data_pipeline/tests/test_usgs_sciencebase.py` +
  fixtures.

**Next step:** owner decisions 1–4 above; then implement adapters and
tests. Not started.
