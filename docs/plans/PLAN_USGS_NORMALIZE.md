# Plan: USGS normalization (fix proxy, then standard long form; ScienceBase phase 2)

**Status: PLAN ONLY — awaiting approval. Revised after independent plan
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
