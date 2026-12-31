# pyWorldX standard run: why it went flat, remediation outcome, and validation caveats

**Status:** six-sector standard run remediated on branch
`fix/standard-run-remediation` (base `0857cb4`; review base `dbca452`);
the six-sector + human-capital extension remains open after reverting
`e5eafc9`.
**Date:** 2026-12-30
**Supersedes:** the original draft review `comparison.md` (not present in
the repository).
**Plan and decision log:** `docs/plans/PLAN_STANDARD_RUN_REMEDIATION.md`
(mirrored at `/srv/agent-work/STANDARD_RUN_REMEDIATION_PLAN.md`).

## Corrections to the earlier draft

- **L1 — consumption share (FIOAC).** The older code treated `IET` as a
  3-year averaging time instead of World3's year-4000 table switch. Its
  actual consumption share on April 13 ranged **0.3827–0.5169, peaking in
  1939**; the 0.83 table endpoint was never reached. The standard run now
  uses constant `FIOAC1 = 0.43`; the variable post-`IET=4000` branch is not
  implemented and is listed as an approximation.
- **L2 — food/capita versus the approximate reference.** For the old
  patch-01 draft, food/capita was above the approximate connector reference
  in all 131 years 1970–2100 (1970 415.9 vs 320; 2050 300.4 vs 265; 2100
  217.4 vs 180), not only until about 2050. After WS2 canonicalization and
  WS3 pollution fixes, and after correcting the `LYMC` table from the
  `wrld3-03.mdl` source table (see below), the final `world3_03` run is
  above reference in **54 of 131 years** (1970–2018 and 2096–2100; 1970
  412.9 vs 320; 2020 368.4 vs 375; 2050 178.8 vs 265; 2100 191.8 vs 180).
  The earlier "above until ~2050" claim is wrong for both the old draft and
  the final code and has been removed.
- **L3 — yearly CSV artifact.** The previously cited
  `standard-run-comparison.csv` was absent. It is now generated
  deterministically at `output/standard-run-comparison.csv` by
  `scripts/generate_standard_run_comparison.py` (see below).
- **L4 — patch naming.** The old second patch filename said food delay while
  its body changed the pollution delay; it also froze the wrong Nebel value
  (111.8 instead of corrigendum 116.38). No old patch files are carried on
  this branch. Pollution fixes are in commits `773621f` and `e6d45b4`.
- **L5 — environment-specific test counts.** The author's failures
  (6 failed / 10 skipped in `tests/`, data-pipeline import errors) were
  environment gaps (missing SALib, optuna, duckdb, typer), not patch
  properties. The reproduced patch-01 delta is +19 tests (base 1089 passed,
  1 skipped → patch 01 1108 passed, 1 skipped in this repo environment);
  final remediation results are recorded below with exact commands.
- **H3 — validation labels.** Structural approximate-reference comparison is
  now separate from empirical Nebel validation. Previous `3/7` and `4/7`
  figures were default-sector comparisons against the approximate decadal
  connector with an unweighted mean, not empirical Nebel proof; they are no
  longer presented as validation results.
- **M2 — `absolute_decoupling`.** Post-WS5 behavior is documented below;
  `capital.resource_elasticity = 0` is bypassed by the six-sector linear
  branch, and only implemented levers are claimed.

## Cause of the flat standard run

Commit `a851e12` (2026-04-16, Phase 2) replaced World3's linear output and
land-yield equations with Cobb-Douglas forms. In a six-sector standard run
nothing supplies human capital, energy, or phosphorus, so the frozen terms
reduced output growth to `capital^0.25` and yield growth to input^0.20;
depreciation overtook investment and industry stopped growing by 1960.

Commit `cda7fbf` (2026-04-14) had already slowed growth by moving
agriculture to World3's rising food expectation. It also exposed the
consumption-share error (L1) and omitted the land-development terms (the
0.07 social discount and the 2-year life of agricultural inputs), causing
too little land development.

## What the remediation changed

Commits on `fix/standard-run-remediation`:

- `b00e8e5` (WS1): output and yield modes follow installed provider
  capabilities from `RunContext`, never raw shared-state keys;
  `CentralRegistrar` takes explicit `has_supply_provider` and is neutral
  without a supply provider.
- `604afc3` (WS2): direct six-sector agriculture canonicalized (`LYMC`
  26-point table, `MLYMC` lookup table, `PAL`/`PALT` development cost,
  `PFR`/`FALM`, effective-yield `MPLD`/`MPAI`/`FIALD`); Cobb-Douglas yield
  is a capability-gated extension and remaining approximations are labeled.
- Follow-up agriculture table correction: `wrld3-03.mdl` `LYMCT#102.1`
  gives `(80,4.5),(120,5),(160,5.3),(200,5.6),(240,5.9),(280,6.1),(320,6.35)`;
  the WS2 commit had used PyWorld3's `functions_table_world3.json`
  values (`3.8/4.4/4.9/5.4/5.7/6.0/6.3`). `_LYMC_Y` now follows the
  `wrld3-03.mdl` table; `_MLYMC_Y` was verified against `MLYMCT#111.1` and
  is unchanged (`0.075, 0.03, 0.015, 0.011, 0.009, 0.008, 0.007, 0.006`,
  then `0.005` through 600). Tests, the drift snapshot, and the comparison
  CSV were regenerated.
- `6bfdf3c`: reverted `e5eafc9`, the human-capital Cobb-Douglas
  `α=1.0` experiment. The candidate fixed the flat six-sector +
  `HumanCapitalSector` trajectory only by creating a boom-and-crash
  (industry peak `14.8tn` in 2004, pollution peak `101` in 2031). The
  six-sector World3-03 direct run and `output/standard-run-comparison.csv`
  are unchanged; the human-capital case is recorded as OPEN below.
- `773621f`, `e6d45b4` (WS3): pollution `DELAY3` is unity-gain
  (`ppapr = PPDL3`, stages initialized to baseline 1900 generation
  `8.8445e6`), agricultural generation is `AIPH * AL * FIPM * AMTI`,
  `PPTD` is validated positive/finite, World3 default is 20 years, and the
  corrected Nebel preset uses 116.38 years (corrigendum DOI
  `10.1111/jiec.70042`; provenance in
  `docs/plans/PLAN_NEBEL_NORMALIZE.md`).
- `c01c479` (WS4): structural validation (approximate decadal reference, no
  pass/fail bounds) separated from empirical Nebel validation (all eight
  required series, paper weights, weighted NRMSD, explicit
  `insufficient_data` when missing); stale tracked
  `validation_report_nebel2023.md` deleted.
- `20ca2f1` (WS5): strict scenario override resolution with structured
  errors and explicit `strict=False`; validated `ResourcesSector` FCAOR
  clamp; unsupported scenario levers recorded in `pending_levers`.
- `cd5d448` (WS6): restored weakened assertions, added independent
  standard-run/canonical-equation/cross-coupling tests, replaced the stale
  snapshot with the explicit six-sector `world3_03` drift snapshot and
  provenance/regeneration command.
- `5db4f08` (PR #20 CI follow-up): fixed the locked-ruff lint failure,
  added edge-case tests to restore branch coverage to 100%, and started
  stabilizing the Phase 2 GHG forcing test across hash-seed-dependent
  bootstrap orderings.
- `c43cb54` (PR #20 Core Engine 3.12 follow-up): excludes the hash-seed
  dependent `t=0` bootstrap artifact from the Phase 2 GHG forcing identity,
  asserting the exact identity from `t>=1` and non-negativity at `t=0`.

## Standard-run comparison (final code)

Historical columns are labeled context only and were reproduced from the
pre-remediation snapshots used in the review; they are not targets. Final
`world3_03` and `nebel_2024` columns run the explicit six-sector presets
with `PPTD` 20 and 116.38 years respectively. The reference column is the
repo's approximate decadal `World3ReferenceConnector` (not empirical data;
not produced by running Vensim).

| Metric | April 13 (historical) | main `dbca452` (historical) | old 01 draft (111.8y, historical) | old 01+02 draft (20y, historical) | Final `world3_03` | `nebel_2024` preset | W3-03 approximate reference |
|---|---:|---:|---:|---:|---:|---:|---:|
| Population 1970 (bn) | 3.81 | 1.96 | 3.93 | 3.84 | 3.90 | 3.94 | 3.70 |
| Population 2020 (bn) | 7.95 | 2.05 | 8.59 | 7.30 | 8.13 | 8.72 | 7.48 |
| Population peak (bn) | 8.28 @2028 | 2.12 @2100 | 9.31 @2036 | 7.87 @2037 | 8.41 @2028 | 9.69 @2039 | 7.82 @2030 |
| Population 2100 (bn) | 2.86 | 2.12 | 4.64 | 3.85 | 3.18 | 4.04 | 4.10 |
| Industrial output 1970 (tn) | 0.61 | 0.07 | 0.72 | 0.69 | 0.72 | 0.72 | 0.55 |
| Industrial output peak (tn) | 3.21 @2023 | 0.07 @1960 | 2.96 @2021 | 2.27 @2025 | 2.67 @2018 | 3.21 @2022 | 2.20 @2030 |
| Resources left 2100 | 12% | 94% | 13% | 18% | 16.4% | 13.0% | 3% |
| Pollution index 2020 | 6.4 | 0.1 | 0.3 | 6.1 | 6.43 | 0.83 | 13.5 |
| Food/capita 1970 | 394.7 | 223.2 | 415.9 | 382.9 | 412.9 | 416.6 | 320 |
| Food/capita 2020 | 281.0 | 218.3 | 520.4 | 311.3 | 368.4 | 513.0 | 375 |
| Food/capita 2050 | 182.2 | 217.5 | 300.4 | 227.2 | 178.8 | 299.7 | 265 |
| Food/capita 2100 | 181.6 | 216.9 | 217.4 | 176.8 | 191.8 | 149.7 | 180 |

### Yearly comparison artifact (L3)

`output/standard-run-comparison.csv` (201 annual rows, 1900–2100; 27
columns: year, `world3_03` and `nebel_2024` engine trajectories, and
interpolated approximate reference) is generated deterministically by:

```bash
PYTHONHASHSEED=0 .venv/bin/python scripts/generate_standard_run_comparison.py \
    --output output/standard-run-comparison.csv
```

SHA-256 of the committed file generated in this environment:
`5b5be7ba704b1ad1f91f4dcfdba05e90e818dd050dc34488638af065c5f33029`.
Running the command twice produced byte-identical files. The unit test
`tests/unit/test_standard_run_comparison_artifact.py` regenerates to
`tmp_path` and checks schema/values against the committed CSV.

Legacy `output/w3_03_trajectories.csv`, `output/nebel_2024_trajectories.csv`
and the `output/*.png` files were committed earlier (`fc56e06`), predate
this remediation, and were not regenerated by this work.

## `absolute_decoupling` (M2, post-WS5 verified behavior)

- Implemented: `capital.resource_elasticity = 0` (Cobb-Douglas branch
  only; no effect in the six-sector linear standard run), validated
  `resources.fcaor_min = resources.fcaor_max = 0.05` clamp, and anchored
  policy ramps for `supply_multiplier_fossil` (1→0) and
  `supply_multiplier_sustainable` (1→3) over 200 years as an energy-supply
  stress proxy.
- Verified on the six-sector run: `fcaor` stays clamped at 0.05 while the
  baseline rises to about 0.750; trajectories differ materially (maximum
  industrial-output difference > 1e11), with the baseline nonlinear resource
  feedback removed.
- Pending/not implemented: `TNDS=0` for R&D, 100% phosphorus recycling, and
  an energy-ceiling toggle. They are recorded in `pending_levers` and are
  not claimed as active. This is a null-hypothesis stress test, not a
  thermodynamic proof.

## Human-capital provider extension trajectory case (OPEN)

Adding only `HumanCapitalSector` to the six-sector stack enables the
capability-gated Cobb-Douglas capital branch. This case remains **OPEN**;
it is not fixed by this PR.

Current code after reverting `e5eafc9` keeps the Q81 constant-returns
exponents (`α=0.25`, `β=0.20`, `γ=0.55`, sum 1.0) and `A=1.924445e8`. The
200-year run is flat and then shrinks:

- Current six-sector + human capital: population 2020 **1.97bn**, peak
  **1.97bn @2005**, 2100 **1.94bn**; industrial output 1900/1970/2020
  **0.067/0.039/0.028 tn** (never above the 1900 level). `IC` falls from
  `2.1e11` to `9.269e10` by 2100.
- Confirmed cause at `α=0.25`: `H` decays from `0.30` to `0.123` (1970),
  `0.085` (2020), and `0.069` (2100), while `fcaor` stays at `0.05` and
  `CUF` stays near `1.0`. Output per unit capital falls as `K^-0.75` and
  `H^0.55` declines, so 14-year depreciation overtakes investment. Holding
  `H` fixed at `0.30` also leaves the run flat (`peak 2.64bn @2100`,
  industry never above ~`0.076tn`).

The reverted `α=1.0` experiment (`e5eafc9`) did make the run grow, but it
replaced the flat trajectory with a boom-and-crash:

- Reverted `α=1.0` candidate: population 2020 **7.69bn**, peak **8.31bn
  @2014**, 2100 **2.17bn**; industrial output 1900/1970/2020
  **0.066/0.925/0.943 tn**, with peak **14.8tn @2004** (`223x` the 1900
  level). Pollution peaked at **101 in 2031**, life expectancy reached a
  minimum **6.2 in 2033**, and `nr_fraction_remaining` fell below **1% by
  2009**.
- Confirmed cause 1: `H` starts at `0.30`, dips to `0.2235` in 1921, then
  reaches its cap of `1.0` by 1982. At the cap, `H^0.55` makes each unit
  of capital yield `1.94x` its 1900 output; with `K^1.0`, that compounds.
  The reverted commit's claim that `H` declines from `0.30` was true at
  `α=0.25`, not at `α=1.0`.
- Confirmed cause 2: `R=(1-fcaor)^0.20` hides scarcity. At the candidate's
  `fcaor=0.73335` in **2004** (not 1990; `fcaor` is `0.05` in 1990),
  World3's linear branch would cut output by `73.3%`, while `R^0.20` cuts
  it by only `23.2%`. The candidate reaches `fcaor=0.9903` in 2009 and
  `fcaor=1` by 2020.
- One-factor checks with `A` recalibrated to preserve `IO(1900)=6.65e10`:
  as committed (`β=0.20, γ=0.55`) peaks at **14.8tn in 2004**; `β=1.0`
  peaks at **10.35tn in 1998** (about the review's 10.4tn); `γ=0` peaks at
  **2.99tn in 2024**; and `β=1.0, γ=0` peaks at **2.67tn in 2018**, matching
  the six-sector run.
- Decision: revert `e5eafc9` and list this case OPEN. No replacement human-
  capital fix is included here; a future fix needs a sourced equation and
  a 200-year test that checks both a growth floor and a peak/decline, not
  only a lower bound on output.

## Validation results (H3)

### Structural approximate-reference comparison

`validate_structural_world3` compares six-sector runs with the approximate
decadal connector and emits no pass/fail status. Final per-variable NRMSDs:

| Variable | Method | `world3_03` | `nebel_2024` |
|---|---|---:|---:|
| population | direct | 0.1103 | 0.2069 |
| industrial_output | change_rate | 2.2749 | 2.3975 |
| food_per_capita | change_rate | 8.0514 | 5.0878 |
| nr_fraction_remaining | change_rate | 0.6619 | 0.6405 |
| pollution_index | change_rate | 1.0497 | 1.6836 |
| life_expectancy | direct | 0.2674 | 0.1828 |
| human_welfare_index | direct | 0.2176 | 0.1801 |
| ecological_footprint | direct | 14.4108 | 15.6455 |
| mean (unweighted, structural only) | — | 3.3805 | 3.2531 |

The ecological footprint reference scale is roughly 11–16× below the model
scale (EF is ~5.4 at 1900), and other structural gaps (earlier food peak,
higher remaining resources) remain visible rather than tuned away. These
are approximate decadal structural comparisons, **not** empirical Nebel
validation and not pass/fail results.

### Empirical Nebel et al. (2024) validation

- The empirical API requires all eight variables (population, industrial
  output, food/capita, pollution, nonrenewable resources,
  `service_per_capita`, human welfare/HDI, and ecological footprint) with
  paper weights (population 1.0; industrial output, pollution,
  nonrenewable resources, service 0.5; food, HWI, EF 0.7) and weighted
  NRMSD. Default window is 1970–2020 inclusive; the paper's protocol
  smooths five series in both directions and uses change-rate NRMSD for
  industrial output, food, pollution, resources, and service.
- `NEBEL_2023_REPRODUCTION_TARGETS` are Recalibration23 values reported in
  Table 1 (reproduction targets, not universal pass/fail bounds). Missing
  series produce explicit `insufficient_data` and `overall_passed=False`;
  an empty dataset never passes.
- The repository does not vendor unlicensed empirical series. The official
  publisher SI provides empirical population and HWI only (plus model
  trajectories); the full eight-variable empirical dataset (including
  empirical `service_per_capita`) is not present, so no empirical
  validation pass/fail claim is made here. The optional full-external-data
  integration test is skipped for this reason; synthetic complete/missing
  weighting semantics are covered by unit tests.

## Remaining approximations, preset caveats, and open 16-sector collapse

- **Agriculture direct-mode approximations** (`pyworldx/sectors/agriculture.py`):
  `CAI` stores smoothed agricultural inputs (canonical `AI`) with a 1900
  equilibrium estimate; land fertility degradation/regeneration uses
  simplified terms rather than full `LFDR`/`LFRT`; urban-industrial land uses
  a capped per-capita flow rather than the canonical `UIL`/`UILPC` chain;
  `PYEAR` table switching, non-unit `LYF`, and non-standard
  `FIOAA2`/`IFPC2`/`LYMAP2`/`LLMY2`/`ALAI2` branches are not implemented;
  CD mode uses the canonical `MLYMC` lookup table as an approximation to a
  derivative.
- **Capital/pollution approximations:** post-`IET=4000` variable FIOAC is not
  implemented (constant 0.43); the capability-gated Cobb-Douglas extension
  remains the Q81 `α=0.25, β=0.20, γ=0.55` form and its
  six-sector + human-capital trajectory is OPEN above; pollution uses
  `PPGF=1.0`, `NRUR` as the industrial generation proxy, and a technology
  divisor extension. A deeper
  `PPOL70`/`AHL`/`PPGF` audit was deferred rather than tuned to old outputs
  (`EXP-3` in the plan).
- **Nebel preset extraction caveat:** `nebel_2024` applies the paper/
  corrigendum corrected value `pollution.pptd=116.38` plus a documented
  subset of best-estimate overrides; full Table 2/SI extraction of every
  recalibrated parameter remains pending (`docs/plans/PLAN_NEBEL_NORMALIZE.md`).
- **16-sector stack remains collapsed and open (WS8/E6, not fixed).**
  `tests/_phase2_helpers.make_phase2_sectors()` still shows food/food per
  capita reaching zero in 1916, population falling from 1.6e9 to ~7.1e4 by
  2100, ESP crossing below zero in 1914 (`-0.0394`), and a
  `Balance auditor: 1200 FAIL results` warning. The earlier attribution
  "primarily `EcosystemServicesSector` ESP collapse" is incomplete. In the
  full stack, initial land-use degradation
  `(PAL - AL)/PAL * 0.1 = (1 - 0.9/6.0)*0.1 = 0.085/yr` plus pollution
  degradation (~0.00018/yr) does exceed maximum logistic regeneration
  `r0/4 = 0.0125/yr`, driving ESP to zero; the food multiplier then goes to
  zero, and escalating TNDS_AES drains finance/industry. But that is not the
  only early collapse path. Note that `make_phase2_sectors()` installs
  `HumanCapitalSector`, so the 16-sector stack runs the capability-gated
  Cobb-Douglas capital branch and its numbers depend on `_CD_ALPHA`. The
  claim-4 figures were measured under the reverted `α=1.0` candidate
  (`e5eafc9`); the current post-revert `α=0.25` code shows the same
  collapse with slightly different magnitudes (both given). With only
  `EcosystemServicesSector` removed, population holds near 1.6bn and food
  stays available, yet industrial output still collapses. Under `α=1.0`
  (reverted): POP 1.545bn in 1920, 1.575bn in 2000, 1.608bn in 2100; IO
  falls from `6.65e10` in 1900 to `1.233e9` (`0.0012tn`) by 1920. Under the
  current `α=0.25`: POP 1.541bn in 1920, 1.535bn in 2000, 1.599bn in 2100;
  IO falls to `2.377e9` (`0.0024tn`) by 1920. The confirmed additional
  cause is a `SEIRModule` unit mismatch: `PopulationSector` writes
  `death_rate` as total deaths in persons/year (~`7.4e7` at 1900), while
  `SEIRModule` treats it as a fractional per-year mortality rate. That
  collapses the SEIR compartments (`I`/`R` go negative under the existing
  substep clamps), and `labor_force_multiplier` falls from `1` to `0.0106`
  by 1910 and `7.2e-5` by 1920 (these hold under both code states). Capital
  then sees a huge effective labor shortage, `LUFD` rises, and `CUF` hits
  its `0.1` floor (min `0.1` reached in 1908 under `α=0.25`), which drives
  the no-ecosystem industry collapse even while `fcaor` stays `0.05` and
  finance remains solvent. Removing both `EcosystemServicesSector` and
  `SEIRModule` avoids the early industry collapse: under `α=1.0` IO stays
  near `0.070tn` through 1920; under the current `α=0.25` IO stays near
  `0.055tn` through 1920 (vs `0.0024tn` with SEIR present), still confirming
  SEIR as the early-collapse driver. That both-removed run collapses later
  under warming/heat shock and food collapse (under `α=0.25`: POP falls to
  `5.6e7` by 2000 and IO to `0.046tn` by 2000). Temperature in the full stack peaks
  at ~1.04°C in 1913 (1.04–1.10°C across hash-seed bootstrap orderings),
  below the 2°C heat-shock threshold, and `heat_shock_multiplier` stays 1.0;
  phosphorus availability and SOC resilience remain 1.0. The earlier draft's
  "3.8°C by 1902 and 8.4°C by 1904" does not reproduce on this branch.
  No 16-sector code was changed here; the collapse and both diagnosed
  causes remain open. Six-sector results do not include these Phase 2
  sectors. Phase 2 tests therefore assert coupling identities and
  finite/bounded invariants only, with the collapse disclosed in their
  docstrings.
- **Snapshot policy:** `tests/integration/fixtures/world3_03_standard_run_snapshot.npz`
  is a drift detector for the explicit six-sector `world3_03` preset (not
  correctness or validation), with provenance/regeneration command in
  `tests/integration/test_regression_baselines.py`; 1.5% relative-RMS drift
  tolerance over 67 keys × 201 points. No test writes tracked files.

## Final verification (L5)

Re-run on 2026-12-30 after the PR #20 CI follow-ups (`5db4f08`,
`c43cb54`), the `LYMC` source-table correction (`b06bbc4`), and the revert
of the human-capital CD experiment (`6bfdf3c`) in the CI-locked Poetry
environment: Python 3.12.16, pytest 8.4.2, numpy 1.26.4, pandas 2.3.3,
pydantic 2.12.5, mypy 1.20.0, ruff 0.3.7, coverage 7.18.1, optuna 4.8.0,
SALib 1.5.1, scipy 1.17.1, plus pipeline extras (typer 0.24.1, pyarrow,
openpyxl, duckdb, requests, python-dotenv). Earlier WS7 numbers were
recorded on Python 3.14.4 with newer local tools; these locked-environment
results supersede them:

| Command | Result |
|---|---|
| `pytest tests/ -q --tb=short --ignore=tests/validation` (CI core, no extras) | **1216 passed, 10 skipped, 2 warnings** (25.09s) |
| `.venv/bin/python -m pytest tests/ -q --ignore=tests/validation` (with pipeline extras) | **1232 passed, 2 skipped, 4 warnings** (24.42s; warnings are pre-existing SALib/multiprocessing/pytest-cache warnings) |
| `.venv/bin/python -m pytest data_pipeline/tests/ -q -m "not network"` | **558 passed, 20 deselected, 1 warning** (18.70s; warning is pre-existing `.pytest_cache` permission denied) |
| `.venv/bin/ruff check pyworldx/ tests/` and `ruff check data_pipeline/` | **All checks passed** (0 errors with CI-locked ruff 0.3.7) |
| `.venv/bin/mypy pyworldx/ --ignore-missing-imports` | **Success: no issues found in 95 source files** |
| `.venv/bin/mypy data_pipeline/ --ignore-missing-imports` | **Success: no issues found in 106 source files** |
| `COVERAGE_FILE=.coverage.ci .venv/bin/coverage run --branch -m pytest -q` | **1790 passed, 2 skipped, 20 deselected, 4 warnings** (67.98s) |
| `coverage json ... && python scripts/check_coverage.py ...` | **PASS** — lines/statements 100.00%, branches 100.00%, functions 96.96%, combined 100.00% (floors 99/99/96/99) |

The two skipped core tests are the optional unlicensed empirical-dataset
integration test and the pre-existing Sobol zero-variance seed skip; there
are no failures. The author's environment-specific failures were not
reproduced here because the optional dependencies above are installed; CI
targets Python 3.11/3.12, so this local 3.12.16 result is recorded in the
locked environment rather than substituted for both CI matrix versions.
