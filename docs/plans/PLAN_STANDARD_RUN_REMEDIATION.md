# Standard-run remediation plan (review of `comparison.md`, patches 01 and 02)

**Status:** COMPLETE — owner approved implementation (“ya execute the plan”) on 2026-12-28; WS1–WS7 executed and WS8 decision-logged with open 16-sector collapse disclosed.
**Date:** 2026-12-28 (completed 2026-12-30)
**Working copy of this plan:** `/srv/agent-work/STANDARD_RUN_REMEDIATION_PLAN.md`
**In-repo copy:** `/srv/agent-work/pyWorldX/docs/plans/PLAN_STANDARD_RUN_REMEDIATION.md`
**Implementation branch:** `fix/standard-run-remediation` at `0857cb4` (decision D0)
**Repository:** `/srv/agent-work/pyWorldX`

**Resume protocol after context compaction**

1. Read this file first. Do not rely on remembered review details; use the evidence, traceability matrix, and decision log below.
2. Check repository state with:
   `git -C /srv/agent-work/pyWorldX -c safe.directory=/srv/agent-work/pyWorldX status --short`
   and `git ... log --oneline -5`.
3. Read the current workstream status table and decision log; continue at the first incomplete gate. Update this file at every gate and when an experiment is accepted/rejected.
4. Owner approval was granted on 2026-12-28 and implementation is in progress on `fix/standard-run-remediation` (branched from `0857cb4`, decision D0). Do not apply the original patches verbatim, push/merge, or change dependencies/`.env` values.

---

## 1. Objective and non-negotiable constraints

Implement every fix recommended by the independent review of the pyWorldX flat-standard-run diagnosis and its two draft patches. The review’s central diagnosis is accepted: the six-sector doldrums are real and were introduced by the Phase 2 Cobb-Douglas refactor in `a851e12`; the report’s headline numbers reproduce. Neither original patch is acceptable as-is.

**Constraints**

- Work only in `pyWorldX`; never touch `/srv/agent-work/GRIP-USGS-PIPELINE`.
- Use `git -C /srv/agent-work/pyWorldX -c safe.directory=/srv/agent-work/pyWorldX ...` for repository commands.
- Do not push or merge. Do not change `.env` values or dependency pins.
- At most **2 concurrent subagents**. (The two prior audit subagents are complete.)
- Do not apply `/tmp/opencode/p1_exact.patch` or the patch-02 text verbatim. Treat them as reviewed source material and re-implement the accepted direction with the fixes below.
- Prefer clean, small commits per workstream, with tests in the same commit. Do not combine unrelated work.
- Do not silently tune constants to preserve old trajectories or old report numbers. When canonical equations change trajectories, re-derive and document the new numbers.
- Keep all experiments reversible (branch, flag, or isolated commit) and record outcomes in the decision log.

**Before creating an implementation branch:** confirm with the owner whether to branch from the current checkout `0857cb4` (`agent/ssurgo-weighted-summary`, which includes unrelated data-pipeline commits relative to `main`) or from local `main` `dbca452`. Do not reset, checkout, or rewrite either history without approval.

---

## 2. Evidence snapshot (preserved for compaction)

### Repository state at planning time

- Working tree: `/srv/agent-work/pyWorldX`, clean; checked-out HEAD `0857cb4` (`fix(data-pipeline): aggregate SSURGO summary in SQL`, branch `agent/ssurgo-weighted-summary`).
- Local `main`: `dbca452`; reviewed sector/test code is identical at `0857cb4` and `dbca452` (the `0857cb4` delta is data-pipeline only).
- Relevant history: `863b673` (April 13 standard run), `cda7fbf` (2020 population slowdown), `6c86968` (global `PPTD=111.8`), `a851e12` (Phase 2 Cobb-Douglas refactor and weakened assertions). `a851e12` is the origin of the flat run.
- Original reviewed evidence (may be in `/tmp/opencode`; treat as ephemeral): `task_prompt_20289.txt`, exact `p1_exact.patch`, `p2_source.patch`, `p2_exact_partial.patch`; isolated copies `pwx_base`, `pwx_exact_p1`, `pwx_exact_p12`, `pwx_apr13`; canonical PyWorld3 checkout `pyworld3`.

### Reproduced trajectory evidence

| Run | POP 1970 / 2020 / peak / 2100 (bn) | IO 1970 / peak (tn) | NR left 2100 | PPOLX 2020 |
|---|---|---|---|---|
| Base `dbca452` | 1.957 / 2.051 / 2.123 @2100 / 2.123 | 0.07 / 0.075 @1960 | 93.7% | 0.1095 |
| Patch 01 | 3.925 / 8.589 / 9.305 @2036 / 4.640 | 0.721 / 2.962 @2021 | 13.27% | 0.3085 |
| Patch 01+02 | 3.84 / 7.30 / 7.87 @2037 / 3.85 | 0.69 / 2.27 @2025 | 18.2% | 6.08 |

- Six-sector + `CentralRegistrar(enabled=True)` under patch 01 collapses: FPC `0.063` in 1901, POP `58.0m` in 1970 and `3.96m` in 2020.
- `absolute_decoupling` under patch 01 is identical to baseline (max diff `0.0`): its `fcaor_min/max` overrides are silently skipped because `ResourcesSector` has no such attributes.
- April 13 `frac_io_to_consumption` range was `0.3827–0.5169` (peak 1939), not `0.83`.
- Patch 01 food per capita exceeds the approximate W3 reference in all 131 years 1970–2100 (1970 `415.9` vs `320`; 2050 `300.4` vs `265`; 2100 `217.4` vs `180`).
- Full 16-sector run still collapses (warming `3.796°C` 1902, `8.424°C` 1904; food zero 1904; population floor; 1200 balance-auditor FAIL results). This is pre-existing and must remain explicitly open unless an experiment resolves it.

### WS2 canonical agriculture record (commit `604afc3`)

- Direct-mode tables/equations canonicalized in `pyworldx/sectors/agriculture.py`; explicit direct-mode exceptions documented in module docstring/metadata: CAI/`AI` initialization and smoothed stock, simplified LFDR/LFRT, simplified urban land, standard-run PYEAR/LYF branch scope, CD extension using canonical MLYMC approximation, neutral absent CD factors.
- Six-sector standard run after WS2 (201 yearly points, 1900–2100): all finite/non-flat.
  - POP: 1.600bn initial, 3.899bn 1970, 8.272bn 2020, peak 9.010bn @2036, 4.812bn 2100.
  - IO: 66.50bn initial, 718.4bn 1970, 2.760tn 2020, peak 2.768tn @2022, 58.91bn 2100.
  - FPC: 250.3 initial, 412.6 1970, 464.0 2020 (peak 464.0 @2019), 211.4 2100.
  - NR: 1.000tn initial, 921.1bn 1970, 477.4bn 2020, 142.2bn 2100.
  - PPOL (pre-WS3): 25.0m initial, 9.94m 1970, 41.06m 2020, 122.97m 2100.
  - PAL: 2.300bn initial, 1.724bn 1970, 1.136bn 2000, 520.9m 2100, monotone non-increasing.
  - PFR: 1.000 initial, 1.802 1970, 2.028 peak @2019, 0.911 2100.
- Pre-existing six-sector balance-auditor output reports 1200 FAIL results both before and after WS2; not introduced by this workstream.

### WS3 pollution record (commits `773621f`, `e6d45b4`)

- `DELAY3` is now a unity-gain 3-stage cascade (`ppapr = PPDL3`, stage time constant `PPTD/3`); `PPTD` must be finite and positive, and stages initialize at baseline 1900 generation `8.8445e6` (`PPGAO0 3.192e6 + PPGIO0 5.6525e6`) so constant forcing has no artificial startup ramp.
- Agricultural generation is canonical `PPGAO = AIPH * AL * FIPM * AMTI` (food proxy removed; missing inputs default to zero). Industrial generation remains `NRUR * FRPM * IMEF * IMTI` with the base-run `NRUF=1` simplification documented.
- World3-03 default `PPTD=20`; registry default `20`, bounds `(5, 200)`; corrected `NEBEL_2024` override `116.38` (corrigendum DOI `10.1111/jiec.70042`) applied to a real `PollutionSector`. `pollution_toxins.py` independent delay default corrected `111.8 -> 116.38`; no toxin equations changed.
- Six-sector standard run after WS3 (201 yearly points, 1900–2100), all finite/positive:
  - POP: 1.600bn initial, 3.898bn 1970, 7.795bn 2020, peak 8.121bn @2030, 3.269bn 2100.
  - IO: 66.50bn initial, 718.6bn 1970, 2.498tn 2020, peak 2.498tn @2020, 75.29bn 2100.
  - FPC: 250.3 initial, 412.7 1970, 341.9 2020, peak 417.0 @1982, 187.4 2100.
  - NR: 1.000tn initial, 921.1bn 1970, 499.1bn 2020, 174.96bn 2100.
  - PPOL: 25.0m initial, 125.6m 1970, 895.1m 2020, peak 1.608bn @2043, 160.5m 2100.
  - PPOLX: 0.1838 initial, 0.8926 1970, 6.327 2020, peak 11.825 @2044, 1.242 2100.
- Six-sector `NEBEL_2024` run (PPT 116.38, `ahl70=1.6`, etc.): POP 1.600bn -> 3.936bn 1970 -> 8.488bn 2020, peak 9.507bn @2039, 4.251bn 2100; IO 62.34bn -> 721.3bn 1970, peak 3.052tn @2024, 76.45bn 2100; FPC peak 478.2 @2021, 151.96 2100; NR 1.1tn -> 150.4bn 2100; PPOL 25.0m -> 29.01m 1970 -> 117.25m 2020 -> 599.5m 2100; PPOLX 0.1838 -> 0.2096 1970 -> 0.8332 2020 -> 4.399 2100.
- Fresh post-WS3 16-sector sentinel (`make_phase2_sectors`, 201 points): still collapses; food and food/capita reach zero at 1916 and stay there; POP falls to 70,999 by 2100; PPOL falls to 10.6 and PPOLX to `7.8e-8`; `temperature_anomaly` max 1.044 @1913; 1200/1200 balance audits FAIL. Collapse remains explicitly open for WS8/E6.
- WS3 tests: `tests/unit/test_pollution_physics.py` (14 tests) plus updated phase05/preset/calibration tests and `tests/integration/test_pollution_integration.py` (4 tests). Full suite after WS3: 1154 passed, 1 skipped, 1 xfailed; ruff/mypy clean on changed files.

### WS4 validation record (commit `c01c479`)

- APIs split in `pyworldx/validation/world3_reference.py`: `validate_structural_world3` produces structural-only reports (no bounds/pass-fail; approx decadal reference caveat) and `validate_empirical_nebel` implements empirical Nebel semantics: all 8 variables including `service_per_capita -> service_output_per_capita`, paper weights (pop 1.0; NR/IO/service/pollution 0.5; food/HWI/EF 0.7), weighted NRMSD, explicit `insufficient_data`/`overall_passed=False` for missing/non-overlapping/empty data. Legacy `validate_against_nebel2023` delegates to empirical validation.
- `NEBEL_2023_REPRODUCTION_TARGETS` and `NEBEL_2023_TOTAL_REPRODUCTION_TARGET` replace bound wording (legacy aliases retained); Table 1 values are labeled reproduction targets, not paper-defined universal upper bounds. Paper weights added as `NEBEL_2023_WEIGHTS`.
- Preset-aware helpers `build_world3_validation_sectors` / `run_world3_trajectories` apply `Scenario.from_preset` to real six-sector models. Tests verify W3-03 vs Nebel actual `pptd` 20 vs 116.38, other overrides, and distinct trajectories. `tests/integration/test_calibration_pipeline.py` synthetic analytic trajectories are explicitly labeled pipeline smoke tests, not Engine runs.
- Approximate `World3ReferenceConnector` docstrings relabeled structural-only; stale tracked `validation_report_nebel2023.md` deleted and no test recreates/mutates it (artifacts only caller/`tmp_path`).
- Coverage gaps disclosed: official SI provides only population/HWI; full 8-series empirical data is not vendored and unlicensed sources are not used. Integration tests verify actual-model mapping/reporting of missing required series as `insufficient_data`, with optional full-dataset test skipped for that documented reason; synthetic complete-data tests verify hand-calculated weighted NRMSD and pass/fail status.
- Post-WS4 structural metrics against approximate decadal reference (1900–2100 inclusive, 8 variables): W3-03 mean 3.2663 (pop 0.0931, IO 2.0038, food 7.7456, NR 0.6569, PPOLX 1.0352, LE 0.2782, HWI 0.2109, EF 14.1067); Nebel-2024 mean 3.2091 (pop 0.2027, IO 2.1666, food 5.0179, NR 0.6258, PPOLX 1.6921, LE 0.1792, HWI 0.1692, EF 15.6195). Structural only — not empirical Nebel pass/fail.
- Full suite after WS4: 1173 passed, 2 skipped, 1 xfailed; ruff/mypy clean on changed files; `git status` clean (no tracked validation report).

### WS5 scenario override record (commit `20ca2f1`)

- `apply_parameter_overrides` is strict by default: malformed keys, unknown sectors, and unknown attributes raise `OverrideApplicationError` before any sector mutation and expose structured `MissingOverride` details; explicit `strict=False` applies resolvable keys and returns an `OverrideReport` with `missing`/`missing_keys` for deliberate partial-sector callers. Old silent-skip tests updated; new tests cover success reports, atomic failure, malformed/no-dot keys, missing sectors/attributes, and partial mode.
- `ResourcesSector` now validates and stores `fcaor_min`/`fcaor_max` (finite, in `[0, 1]`, `min <= max`; defaults `0.0`/`1.0` preserve canonical table behavior) and clamps computed `fcaor`/`resource_use_factor`. Invalid direct constructor or setter bounds raise `ValueError`; tests cover defaults/unchanged table values, min/max/fixed clamps, invalid bounds, and cross-bound setter rejection.
- Audit of every active override key in `BUILTIN_SCENARIOS` and `V2_SCENARIOS` now resolves against actual sector attributes (tested over all sector instances, applied values asserted). `absolute_decoupling` overrides `capital.resource_elasticity=0` (Cobb-Douglas branch only; not read by the six-sector linear standard branch), `resources.fcaor_min/max=0.05`, and anchored fossil/sustainable supply ramps; docs describe only these verified levers plus `pending_levers` for TNDS=0, phosphorus recycling, and energy-ceiling toggle, as a null-hypothesis stress test rather than a thermodynamic proof.
- `agricultural_efficiency_push` removed the dead `agriculture.land_yield_base` override and records it as pending; `ai_entropy_trap` records its AI allocation/CO2/e-waste levers as pending with no active overrides (currently baseline-identical); `lifeboating` fixed namespace to `regional_trade.*` and implements optional `debt_gdp_lifeboating_threshold` with `debt_to_gdp` read (default disabled preserves pre-existing behavior).
- Six-sector 200-year integration test applying `absolute_decoupling` verifies `fcaor` stays clamped at `0.05` (baseline rises to `~0.750`) and trajectory differs materially (max `industrial_output` difference `>1e11`; observed baseline nonlinear resource feedback removed). Existing pollution preset integration continues to resolve all Nebel keys strictly.
- Full suite after WS5: 1200 passed, 2 skipped, 1 xfailed; targeted WS5 set 139 passed; ruff/mypy clean on changed files/package (`mypy pyworldx/` clean). No tracked report writes.

### WS6 independent tests record (commit `cd5d448`)

- Restored the post-`a851e12` weakened assertions in `tests/integration/test_world3.py`: population peak `> 1.5 * initial` and persistent pollution `max > 1.5 * initial` (with positivity retained). Both pass under the final five-sector physics/canonical code without lowering thresholds.
- `tests/integration/test_standard_run_growth.py` now uses the explicit `world3_03` six-sector preset (asserting `pptd == 20.0` and no installed provider capabilities), shares module-scoped standard/registrar runs, checks finite outputs, exact registrar neutrality across every recorded trajectory, partial-provider capability/coupling behavior for W3-03, early growth through 1950, broad overshoot/post-peak decline shape, nonrenewable resource drawdown (`nr[-1] < 0.25`, monotonic), and approximate decadal reference comparisons for eight variables. Reference NRMSD ceilings and reference-peak tolerance windows are deliberately broad shape/scale guards with the approximate-reference caveat; ecological footprint is shape-only because its reference magnitude is ~11–16× lower (documented; observed direct NRMSD ~14.1). Known structural gaps (food peak 1982 vs 2010 reference, ~0.175 resource fraction remaining vs ~0.03) are documented rather than tuned away.
- `tests/unit/test_world3_core_equations.py` uses explicit `RunContext.capabilities`, pins canonical WS2 agriculture tables/equations and direct capital equations, verifies stray raw provider keys cannot switch modes, and separates/labels capability-gated Cobb-Douglas extensions (including canonical `MLYMC` table retained as an approximation, not a numerical derivative).
- P2 integration/cross-coupling tests now share one session-scoped 16-sector run via `tests/integration/conftest.py` and assert real early coupling/bounds rather than tautologies: pollution generation identity from NRUR and AIPH*AL, pollution-index timing, GHG forcing identity and temperature lag/peak/decay plus energy demand/aerosol response, ecosystem deficit→TNDS/AES energy coupling, capability installation, and finite/nonnegative/bounded physical outputs and disease/labor multipliers. Module docstrings explicitly disclose the unresolved collapse (food/FPC zero from 1916, POP floor ~7.1e4–7.3e4, ESP dipping negative, 1200 balance failures). Note: 16-sector bootstrap/topological ordering varies with Python hash seed across processes (observed POP end ~70,999–73,295; FPC peak ~251.5–262.5; temperature peak ~1.044–1.101 @1913), so tests use robust bounds/identities, not exact sentinel values; six-sector outputs were stable across seeds.
- Snapshot policy implemented: deleted stale `tests/integration/fixtures/nebel_2023_snapshot.npz`; generated `tests/integration/fixtures/world3_03_standard_run_snapshot.npz` from the explicit six-sector `world3_03` preset (67 keys × 201 points) after stabilization. `tests/integration/test_regression_baselines.py` is now documented as a drift detector (not correctness/validation), includes the exact provenance/regeneration command in its docstring, checks snapshot shape and 1.5% relative-RMS drift on every pinned key, and the old xfail is removed. No test writes tracked files; snapshot replacement is the only committed fixture change.
- WS6 verification: `.venv/bin/python -m pytest tests/ -q` → **1224 passed, 2 skipped, 1 warning in 19.87s** (Python 3.14.4, pytest 9.2.0; warning is pre-existing `.pytest_cache` permission-denied). Changed/new files pass `ruff check`; `mypy pyworldx/ --ignore-missing-imports` → success, 95 source files. Repo-wide `ruff check pyworldx/ tests/ data_pipeline/` still reports pre-existing findings in unmodified files (419 errors at WS6; 416 after WS7 fixed 3 pre-existing `UP045` findings in a touched file; see WS7 verification record). `git status --short` clean after the WS6 commit.

### WS7 report/artifact/verification record (2026-12-30)

- Revised report written to `docs/STANDARD_RUN_COMPARISON.md` (original `comparison.md` was absent from repo). Corrections: **L1** FIOAC April 13 actual range `0.3827–0.5169`, peak 1939, 0.83 endpoint never reached; **L2** old patch-01 food/capita above approximate reference in all 131 years 1970–2100, final `world3_03` above in 44/131 years (1970–2010 and 2098–2100; 1970 412.7 vs 320, 2020 341.9 vs 375, 2050 176.6 vs 265, 2100 187.4 vs 180), "above until ~2050" removed; **L3** deterministic CSV generator `scripts/generate_standard_run_comparison.py` and committed `output/standard-run-comparison.csv` (201 rows, 27 columns, SHA-256 `5d1c7f29a3abc929570fe102988d98221fb010df7a6977728a9e19faa18179b4`, rerun byte-identical; test `tests/unit/test_standard_run_comparison_artifact.py` regenerates to tmp_path); **L4** old misnamed patch 02 not carried, pollution fixes referenced by commits `773621f`/`e6d45b4`; **L5** final environment/counts recorded in report (Python 3.14.4, optional deps installed, author env failures explained as environment-specific, +19 delta reproduced).
- Report updates all trajectory tables with historical columns labeled context only plus final `world3_03`, `nebel_2024`, and approximate reference; `absolute_decoupling` documented as verified post-WS5 behavior with `resource_elasticity=0` bypassed in six-sector linear branch, FCAOR clamp 0.05 vs baseline ~0.750 (max IO diff >1e11), and pending levers explicitly listed; validation section separates structural approximate-reference NRMSDs (world3_03 mean 3.2663; nebel_2024 3.2091; no pass/fail) from empirical Nebel validation (all 8 series, paper weights, weighted NRMSD, missing-data `insufficient_data`, missing `service_per_capita`/unlicensed data disclosed, no `3/7`/`4/7` empirical claim).
- Docstring/doc sweep: added corrigendum/provenance cross-links in `pyworldx/presets.py`, `pyworldx/sectors/pollution.py`, `pyworldx/validation/world3_reference.py`, `data_pipeline/connectors/world3_reference.py`; corrected capital FIOAC/resource-feedback approximation wording in `pyworldx/sectors/capital.py`; corrected stale paper-section citations in `pyworldx/calibration/metrics.py` and `data_pipeline/transforms/nebcal_transform.py` (three pre-existing `Optional` annotations in the latter modernized so the touched file passes ruff); updated historical `pptd=111.8` note in `docs/plans/PLAN_NEBEL_NORMALIZE.md` to record remediation. Legacy `output/w3_03_trajectories.csv`, `output/nebel_2024_trajectories.csv`, and PNGs predate remediation and were left untouched (disclosed in report).
- Remaining approximations and preset caveats disclosed in report: agriculture CAI/LFDR-LFRT/UIL/PYEAR/CD-MLYMC approximations; capital post-IET=4000 FIOACV not implemented; pollution PPGF/NRUR/deeper constants audit deferred (EXP-3); `nebel_2024` partial S1 extraction with corrected `PPTD=116.38`; snapshot is drift-only with provenance.
- Final verification after all edits (see report for exact environment): `.venv/bin/python -m pytest tests/ -q` → **1225 passed, 2 skipped, 1 warning in 19.68s** (skips: optional unlicensed empirical-dataset test and pre-existing Sobol zero-variance seed; warning `.pytest_cache` permission denied); `.venv/bin/python -m pytest data_pipeline/tests/ -q -m "not network"` → **558 passed, 20 deselected, 3 warnings in 16.42s**; `.venv/bin/ruff check pyworldx/ tests/ data_pipeline/` → **416 errors** all pre-existing in unmodified files (419 at WS6; 3 pre-existing `UP045` in `data_pipeline/transforms/nebcal_transform.py` fixed while updating its stale citation; changed/new files pass ruff); `.venv/bin/mypy pyworldx/ --ignore-missing-imports` → **Success, 95 source files**; `.venv/bin/mypy data_pipeline/ --ignore-missing-imports` → **Success, 106 source files**; `git status --short` clean after commits.
- **PR #20 CI follow-up (commits `5db4f08`, `c43cb54`, 2026-12-30):** Core Engine failed at locked `ruff 0.3.7` because `tests/unit/test_coverage_e8.py` had an E731 lambda assignment (fixed with a `def`); Coverage failed the branch floor at 98.87% due to uncovered WS1/WS4/WS5 branches/render paths (added 7 edge/render tests in provider capabilities, scenarios, validation). Core Engine 3.12 then failed Run tests because the Phase 2 GHG forcing test pinned the hash-seed-dependent t=0 bootstrap state; `5db4f08` removed the `rf[0]==0` pin, and `c43cb54` restricted the exact forcing/generation identity to `t>=1` (non-negative `t=0` only), reproducing the seed-4 and seed-17 failure modes locally. Re-verified in the CI-locked Poetry environment (Python 3.12.16, pytest 8.4.2, numpy 1.26.4, pandas 2.3.3, pydantic 2.12.5, mypy 1.20.0, ruff 0.3.7, coverage 7.18.1): CI-matched core without extras `pytest tests/ -q --tb=short --ignore=tests/validation` → **1216 passed, 10 skipped, 2 warnings in 20.46s**, passing `PYTHONHASHSEED=0..14` and targeted seeds 4/17; with extras → **1232 passed, 2 skipped, 4 warnings in 19.26s**; data pipeline → **558 passed, 20 deselected, 1 warning in 12.59s**; `.venv/bin/ruff check pyworldx/ tests/ data_pipeline/` → **All checks passed (0 errors)**; `mypy pyworldx/` → **95 files clean**; `mypy data_pipeline/` → **106 files clean**; `coverage run --branch -m pytest -q` → **1790 passed, 2 skipped, 20 deselected, 4 warnings** with `check_coverage.py` **PASS** (lines/statements 100.00%, branches 100.00%, functions 96.96%, combined 100.00% vs floors 99/99/96/99).
- **Post-review source/extension fixes (2026-12-30, commits `b06bbc4` + revert `6bfdf3c`):** `_LYMC_Y` aligned to `wrld3-03.mdl` `LYMCT#102.1` (EXP-7). The human-capital CD experiment `e5eafc9` (`α=1.0`, `_CD_TFP=0.62035593`, `α+β+γ=1.75`) was reverted by `6bfdf3c`: it fixed the flat six-sector+human-capital trajectory only by creating a boom-and-crash (industry peak 14.8tn @2004, pollution peak 101 @2031, LE minimum 6.2 @2033, resources <1% by 2009), and its `H`-decline and `R^0.20` explanations did not hold at `α=1.0`. Six-sector+human-capital remains OPEN at the Q81 `α=0.25` flat trajectory. Final six-sector numbers after `b06bbc4`: `world3_03` POP 2020 8.13bn, peak 8.41bn @2028, 2100 3.18bn; IO peak 2.67tn @2018; FPC 2020 368.4, 2050 178.8, 2100 191.8; structural mean NRMSD 3.3805; L2 count 54/131 years (1970–2018, 2096–2100); CSV SHA-256 `5b5be7ba704b1ad1f91f4dcfdba05e90e818dd050dc34488638af065c5f33029`. Final locked-env verification after revert: CI core 1216 passed/10 skipped (25.09s), with extras 1232 passed/2 skipped (24.42s), data pipeline 558 passed/20 deselected (18.70s), ruff clean, mypy 95+106 clean, coverage 1790 passed/2 skipped/20 deselected, thresholds PASS (100% lines/statements/branches/combined, functions 96.96%).
- **WS8/E6 (16-sector collapse, open):** current `make_phase2_sectors()` still collapses; food/food per capita reach zero from 1916, POP falls 1.6e9 → 70,998.9 by 2100, ESP crosses below zero at 1914 (`-0.0394`), `Balance auditor: 1200 FAIL results` warning. The prior "primary driver is `EcosystemServicesSector` ESP collapse" attribution is incomplete. In the full stack, land-use degradation `(PAL - AL)/PAL * 0.1 = 0.085/yr` plus pollution degradation ~0.00018/yr exceeds maximum logistic regeneration `r0/4 = 0.0125/yr`; ESP falls monotonically, `esp_multiplier` hits 0, food yield collapses, and TNDS_AES drains finance/industry. But removing only `EcosystemServicesSector` leaves POP near 1.6bn and food available, while industrial output still collapses. (`make_phase2_sectors()` installs `HumanCapitalSector`, so the 16-sector stack uses the CD branch and these figures depend on `_CD_ALPHA`; the claim-4 numbers were measured under the reverted `α=1.0` candidate `e5eafc9`, with current post-revert `α=0.25` values given in parentheses.) Under `α=1.0`: POP 1.545bn 1920, 1.575bn 2000, 1.608bn 2100; IO 6.65e10 → 1.233e9 (0.0012tn) by 1920. Under current `α=0.25`: POP 1.541bn 1920, 1.535bn 2000, 1.599bn 2100; IO → 2.377e9 (0.0024tn) by 1920. Confirmed additional early cause: `PopulationSector` writes `death_rate` as total deaths persons/year (~7.4e7 at 1900), but `SEIRModule` treats it as a fractional per-year rate; SEIR compartments collapse (I/R go negative under existing clamps), `labor_force_multiplier` falls 1 → 0.0106 by 1910 and 7.2e-5 by 1920 (holds under both states), and capital `CUF` hits its 0.1 floor (min 0.1 in 1908 under `α=0.25`). Removing both ecosystem services and SEIR avoids the early industry collapse: IO near 0.070tn through 1920 under `α=1.0`, near 0.055tn under current `α=0.25` (vs 0.0024tn with SEIR present); that run collapses later under warming/heat shock and food collapse (under `α=0.25`: POP 5.6e7 and IO 0.046tn by 2000). Temperature in the full stack peaks at 1.0435°C in 1913 under `PYTHONHASHSEED=0` (range ~1.04–1.10°C across hash-seed orderings), stays below the 2°C heat-shock threshold (`heat_shock_multiplier` = 1.0); phosphorus availability and SOC resilience stay 1.0; radiative forcing peaks 0.1964 W/m² at 1905. The old review's "3.8°C by 1902 / 8.4°C by 1904" does not reproduce. No 16-sector code changed; collapse remains explicitly disclosed in report and P2 test docstrings. Six-sector results are unaffected by these Phase 2 sectors.

### Reproduced validation and test evidence

- `tests/integration/test_nebel_validation.py` compares default sectors against approximate `World3ReferenceConnector` values, not empirical Nebel data; it never applies presets. Default/P1/P1+P2 reports: `0/7` total `1.1425` base; `3/7` `2.8183` P1; `4/7` `3.1908` P1+P2. It writes tracked `validation_report_nebel2023.md` as a test side effect and uses an unweighted mean.
- Patch 01 adds 19 tests: 3 pass / 16 fail on base; all 19 pass with patch 01. Patch 02’s delay tests are tautological or do not simulate.
- Correction documented in `docs/plans/PLAN_NEBEL_NORMALIZE.md` (corrigendum DOI `10.1111/jiec.70042`): Nebel `PPTD` is **116.38 years**, not the uncorrected `111.8`. The SI S3 workbook has model trajectories only; official empirical data in the SI covers only population and HWI, and other empirical series are not licensed/vendored in the repo.
- Environment test counts (Python 3.14 repo `.venv`; may differ from report author’s environment): base/P1/P1+P2 snapshots — base `tests/` 1089 passed, 1 skipped; P1 and P1+P2 `tests/` 1108 passed, 1 skipped; those snapshots' `data_pipeline/tests` 559 passed, 20 deselected. On the final remediation branch the counts are recorded below (558 data-pipeline tests passed, 20 deselected). The `+19` delta matches the report. Report’s `6 failed / 10 skipped` and data-pipeline failures were environment-specific (missing SALib/optuna/duckdb/typer), not patch properties.
- `standard-run-comparison.csv` is absent from the repo and recovered prompt materials; yearly values beyond the report table cannot yet be audited.

### Known source locations

| Area | Files |
|---|---|
| Output/yield branch selection | `pyworldx/sectors/capital.py`, `pyworldx/sectors/agriculture.py` |
| Provider/supply plumbing | `pyworldx/core/engine.py`, `pyworldx/core/central_registrar.py`, `pyworldx/sectors/base.py` (`RunContext`) |
| Agriculture tables/marginal formulas | `pyworldx/sectors/agriculture.py`, `pyworldx/sectors/table_functions.py` |
| Pollution delay/generation | `pyworldx/sectors/pollution.py`; also audit `pollution_toxins.py` |
| Presets/calibration parameters | `pyworldx/presets.py`, `pyworldx/calibration/parameters.py` |
| Validation | `pyworldx/validation/world3_reference.py`, `pyworldx/calibration/metrics.py`, `data_pipeline/connectors/world3_reference.py`, `tests/integration/test_nebel_validation.py`, `tests/unit/test_validation.py` |
| Scenario overrides | `pyworldx/scenarios/scenario.py`, `pyworldx/scenarios/v2_scenarios.py`, `pyworldx/sectors/resources.py` |
| Tests/snapshots | `tests/integration/test_standard_run_growth.py`, `test_world3.py`, `test_regression_baselines.py`, `test_calibration_pipeline.py`, `test_v2_scenarios.py`, `tests/unit/test_world3_core_equations.py`, `test_phase05.py`, `test_presets.py`, `test_investment_chain.py`, `tests/integration/fixtures/world3_03_standard_run_snapshot.npz` |
| Report | revised `docs/STANDARD_RUN_COMPARISON.md`; deterministic generator `scripts/generate_standard_run_comparison.py`; generated `output/standard-run-comparison.csv`; reviewed `comparison.md` (not present in repo; recovered in `/tmp/opencode/task_prompt_20289.txt`); old tracked `validation_report_nebel2023.md` deleted |

---

## 3. Traceability matrix — every review finding has an owner

| ID | Review finding | Workstream | Gate |
|---|---|---|---|
| H1 | Patch 01 branches on key presence; `CentralRegistrar` makes six-sector collapse | WS1 | G1 |
| H2 | Patch 02 locks in wrong Nebel `PPTD=111.8`; corrigendum is `116.38` | WS3 | G3 |
| H3 | “Nebel validation” is default-sector approximate-W3 comparison, unweighted, writes tracked report | WS4 | G4 |
| H4 | `ppapr = dl3 / stage_delay` changes steady-state gain; agricultural pollution proxy reduces to `food*FIPM` | WS3 | G3 |
| M1 | “World3” `LYMC`, `MLYMC`, `MPAI`, `MPLD`, `FALM`, `DCPH` are noncanonical | WS2 | G2 |
| M2 | `absolute_decoupling` 0.05 FCAOR cap is silently skipped; overrides generally skip silently | WS5 | G5 |
| M3 | New tests are smoke-level; missing registrar/partial-sector/scenario coverage; tautological P2 tests; reseeded snapshot self-referential | WS6, WS1, WS3, WS4 | G1/G3/G4/G6 |
| L1 | Report wrongly claims old `FIOAC` pushed consumption to 0.83 | WS7 | G7 |
| L2 | Report wrongly says food/capita is above reference only until ~2050 | WS7 | G7 |
| L3 | `standard-run-comparison.csv` missing/unverifiable | WS7 | G7 |
| L4 | Patch 02 filename says “food delay”, body is pollution delay | WS3/WS7 | G3/G7 |
| L5 | Report’s environment-specific test counts presented as patch properties | WS7 | G7 |
| O1 | 16-sector collapse/temperature attribution unresolved | WS8 | O1 (open/optional) |

---

## 4. Workstream status board

| Gate | Workstream | Priority | Depends on | Status |
|---|---|---|---|---|
| G0 | Approval, branch base decision, baseline capture | — | owner approval | DONE — approved 2026-12-28; branch `fix/standard-run-remediation` from `0857cb4`; baseline captured (see §2) |
| G1 | WS1 — provider/capability selection + neutral registrar | High | G0 | DONE — commit `b00e8e5`; capability detection via `declares_writes`, registrar explicit provider flag, six-sector+registrar equality and partial-provider tests pass; stale pre-WS1 snapshot test temporarily xfailed pending WS6 |
| G2 | WS2 — canonicalize agriculture equations or scope honestly | High/Medium | G1 | DONE — commit `604afc3`; canonical LYMC 26 points + MLYMC table, PAL/PALT DCPH, PFR/FALM smoothing, effective-yield MPLD/MPAI/FIALD; CD extension capability-gated and documented; 15 new canonical tests + updated stale test; full suite 1134 passed, 1 skipped, 1 xfailed |
| G3 | WS3 — pollution physics + PPTD/Nebel correction | High | G1; numeric sign-off after G2 | DONE — commits `773621f` (delay/generation) and `e6d45b4` (PPTD/default/preset/tests); full suite 1154 passed, 1 skipped, 1 xfailed; 16-sector sentinel still open |
| G4 | WS4 — split and rebuild validation | High | G2, G3 (API design may start earlier) | DONE — commit `c01c479`; structural vs empirical APIs split, real presets applied, paper weights/weighted NRMSD/missing `insufficient_data`, stale tracked report deleted; full suite 1173 passed, 2 skipped, 1 xfailed |
| G5 | WS5 — scenario overrides and `absolute_decoupling` | Medium | G1 | DONE — commit `20ca2f1`; strict override resolution/report, FCAOR clamp implemented/tested, all scenario keys resolve, pending AI/agriculture/TNDS/phosphorus levers labeled; full suite 1200 passed, 2 skipped, 1 xfailed |
| G6 | WS6 — independent tests, restored assertions, baselines | Medium/High | G1–G5 | DONE — commit `cd5d448`; restored assertions pass, independent W3-03 shape/reference/equation tests added, P2 coupling strengthened with collapse disclosed, stale snapshot replaced by explicit six-sector drift snapshot with provenance; full suite 1224 passed, 2 skipped |
| G7 | WS7 — report/doc corrections, artifacts, final verification | Medium | G2–G6 | DONE — revised report `docs/STANDARD_RUN_COMPARISON.md`; L1–L5/H3/M2 corrected; deterministic CSV generator + artifact `output/standard-run-comparison.csv`; docstrings swept; PR #20 follow-ups `5db4f08` (locked-ruff E731, 100% branch coverage) and `c43cb54` (Phase 2 t=0 bootstrap test no longer hash-seed-pinned) landed; locked-env final: CI core 1216 passed/10 skipped (seeds 0–14 clean), core+extras 1232 passed, data pipeline 558 passed, repo-wide ruff clean (0), mypy 95+106 clean, coverage PASS (100% lines/branches) |
| O1 | WS8 — optional experiments and 16-sector diagnosis | Optional/open | G1 | DONE — experiments decision-logged; E6 attributes collapse to ESP land-use degradation collapse, not warming; collapse remains explicitly open and disclosed |

**Recommended execution order:** G0 → WS1 → WS2 → WS3 → WS4 → WS5 (WS5 may run in parallel with WS2/WS3 if a second worker is available, since files mostly do not overlap) → WS6 → WS7. WS8 experiments run only alongside without blocking gates unless adopted. At most two concurrent workers/subagents.

---

## 5. WS1 — Mode/provider-aware selection and neutral energy supply

**Goal:** Fix H1. Branch selection must depend on whether a provider sector exists for a capability, not whether a shared-state key exists or what value a registrar wrote.

**Baseline implementation**

1. Add explicit provider capabilities to the run context (or an equivalent engine-owned mechanism), derived in `Engine` from the actual sector instances:
   - `energy_supply` provider: actual energy supply sectors that provide the supply outputs (`fossil_output`, `sustainable_output`, `technology_output`); a registrar is **not** a supply provider.
   - `human_capital` provider: sector that writes `human_capital_multiplier`.
   - `phosphorus` provider: sector that writes `phosphorus_availability`.
   Prefer explicit sector capability declarations or `declares_writes()` inspection over probing `shared` values. Expose a clear API on `RunContext` (for example a capability set + helper) so unit tests can set capabilities directly without building an Engine.
2. `CapitalSector`: use World3-03 linear output `IC * (1 - FCAOR) * CUF / ICOR` unless a human-capital provider is active; use the Cobb-Douglas branch only when one is active. `resource_elasticity=0` only matters in the CD branch; document that.
   - Keep `icor` effective in the linear branch.
   - Keep constant `fioac` parameter default `0.43` (World3 until `IET=4000`), replace the old consumption table in the standard run, and support override via `capital.fioac`.
   - Verify no stale code/tests expect removed `IOPCD`/`d_IOPCD`/`FIOACV`; if compatibility requires keeping a field, leave it inert and documented rather than reintroducing wrong dynamics.
3. `AgricultureSector`: use direct `LYMC(AIPH)` unless either an energy-supply or phosphorus provider is active; then use the Cobb-Douglas form, with `1.0` neutral default for an individually absent factor. Never infer mode from `inputs.get(key)`.
4. `CentralRegistrar`: distinguish “no supply provider installed” from “provider installed but currently produces zero”.
   - When no supply provider is installed, write a neutral `energy_supply_factor = 1.0` (or leave neutral fallback), do not treat the run as supply-constrained/ceiling-breached, and preserve observability values. The six-sector + registrar run must behave like the six-sector run.
   - When a provider is installed, preserve existing ceiling/allocation/policy behavior, including genuine zero-supply shortage (`factor=0`).
   - Pass provider presence explicitly from `Engine`; keep direct unit-test calls sensible and update their expectations only where semantics deliberately change.
5. Update docstrings/comments/metadata (`capital`, `agriculture`, `central_registrar`, `engine`) to state provider/capability semantics, not “unless key is present”.

**Required tests**

- Six-sector run with `CentralRegistrar(enabled=True)` vs without: all common physical trajectories equal within tight deterministic tolerance; no 1901 FPC collapse; POP/IO grow and peak normally.
- Unit test with key present but value `0.0` and no provider capability: capital still uses linear output; agriculture still direct yield; energy gate neutral.
- Partial-sector combinations: six-sector + `HumanCapitalSector` (capital CD, agriculture direct absent energy/P); + `PhosphorusSector` (agriculture CD, capital linear absent human capital); + energy supply sectors (agriculture CD; capital still governed by human-capital capability); mixed provider/low-supply cases.
- Registrar: no provider + demand -> neutral factor / no breach; provider present + zero supply -> constrained; provider + adequate supply -> factor 1.0; existing policy allocation tests still pass.
- Capital: linear proportionality to IC, `icor` inverse, `(1-FCAOR)` sensitivity, constant/overridden FIOAC, CD only with provider.
- Agriculture: direct `LYMC` only without E/P provider; CD only with capability (test separately from raw input dict keys).

**Experiments/alternatives:** explicit `RunMode`/variant flag vs provider capabilities; engine-level neutral default vs registrar neutral write. Baseline is capability detection because it stays valid for partial-sector compositions. Evaluate backward compatibility and test simplicity; record decision D1.

**Acceptance gate G1:** above tests pass; six-sector headline trajectory remains healthy (subject to later canonical/physics updates); no mode switch depends on key presence; `git status` has no generated artifacts.

**Rollback:** revert WS1 commit(s); no data migrations.

---

## 6. WS2 — Canonicalize agriculture or scope honestly

**Goal:** Fix M1. Either make the direct World3-03 yield/land equations canonical, or explicitly stop calling retained approximations canonical. Baseline direction: canonicalize direct-branch equations and tests, keeping the CD branch scoped/labeled as an extension.

**Baseline implementation (in `pyworldx/sectors/agriculture.py`, with tests)**

1. Replace `_LYMC_Y` with canonical 26-point values from World3-03 (`wrld3-03.mdl`, `LYMCT#102.1`). **Corrected 2026-12-30 after opening the source file:** the reviewed baseline text inverted this comparison. The `.mdl` source gives `AIPH=80/120/160/200/240/280/320` -> `4.5/5.0/5.3/5.6/5.9/6.1/6.35` (not `3.8/4.4/4.9/5.4/5.7/6.0/6.3`, which are PyWorld3 `functions_table_world3.json` values); preserve `0 -> 1.0`, `40 -> 3.0`, `1000 -> 10.0`. `_MLYMC_Y` matches `MLYMCT#111.1`.
2. Add canonical `MLYMC` lookup table (`0..600`; values from source at 40-year breakpoints) instead of numerical derivative `(LYMC(aiph+1)-LYMC(aiph))`. For values above table range rely on documented `table_lookup` clamping; add boundary tests.
3. Add the canonical `PAL` stock and `PALT` constant:
   - initial `PAL = 2.3e9`, `PALT = 3.2e9` (keep `potential_arable_land` semantics clear; avoid conflating the two values).
   - `d_PAL = -land_dev`; `DCPH = table_lookup(PAL/PALT, _DCPH_X, _DCPH_Y)`.
   - Replace `1 - AL/3.2` argument; verify behavior differs from naive proxy once erosion/urban land change AL without changing PAL.
4. Add perceived-food-ratio smoothing:
   - canonical `FR = FPC / SFPC`; `PFR` state initialized to `1.0`; `d_PFR = (FR - PFR) / FSPD` (canonical `FSPD=2`).
   - `FALM = table_lookup(PFR, _FALM_X, _FALM_Y)` rather than raw previous `food_per_capita`; handle bootstrap explicitly.
5. Reorder/align yield and marginal-productivity equations:
   - Compute effective `LY` (canonical `LYF=1` in standard run: `LFERT * LYMC * LYMAP`; include extension multipliers only in the effective yield consistently) before marginal productivities.
   - `MPLD = LY / (DCPH * SD)` (include current `LYMAP`/yield; do not use bare `LFERT*LYMC`). Keep `SD=0.07`.
   - `MPAI = ALAI * LY * MLYMC / LYMC` with safe division/floor; `ALAI=2`.
   - Use these formulas consistently in direct mode; for CD mode explicitly document how `LYMC_CD` feeds `LY`/MPAI/MPLD and label any remaining approximation instead of claiming full World3.
6. Update stocks/declares/manifest expectations for `PAL` and `PFR`, metadata (`approximations`, `equation_source`, `validation_status`), and docstring claims. If `LYF` switch-time or other canonical pieces remain unimplemented, name them as approximations.
7. Recompute six-sector trajectory after corrections; record new values. Expect headline numbers to shift from patch 01; do not revert corrections to recover them.

**Required tests**

- Exact canonical `_LYMC_X/_LYMC_Y` and `_MLYMC` table tests (full table or all breakpoints vs source fixture); no test asserting numerical-derivative `MLYMC` as canonical (rewrite `tests/unit/test_investment_chain.py::test_mlymc_numerical_derivative`).
- Direct yield test `LY = LFERT * LYMC(AIPH) * LYMAP` (and extensions neutral).
- `PAL` decreases only by land development; `DCPH` uses `PAL/PALT`; construct case where AL erosion makes old/new arguments differ and assert canonical.
- `PFR` smoothing test (step change in FPC/SFPC; FALM reflects lagged PFR, not instantaneous FPC).
- `MPAI`/`MPLD` tests at known points; perturb `LYMAP` and show `MPLD` changes (proves current pollution/yield factor included); verify `FIALD` ratio and saturation bounds.
- CD-branch unit tests with capability set; document known noncanonical approximations if any remain.

**Experiments/alternatives:** if full canonicalization causes a major trajectory regression, split into two commits (table/lookup corrections first, then PAL/PFR/marginal-productivity) and diagnose. If any equation cannot be canonicalized safely, keep it but mark scope/approximations explicitly and remove “World3-03 canonical” claims/tests. Record decision D2.

**Acceptance gate G2:** canonical table/lookup tests pass; all World3 direct-mode equations listed above are canonical or explicitly documented exceptions; standard run remains non-flat; new trajectory metrics recorded.

**Rollback:** revert individual agriculture commits; old patch 01 copy in `/tmp` is evidence only, not a target.

---

## 7. WS3 — Pollution physics and PPTD/Nebel correction

**Goal:** Fix H2 and H4 before treating the 20-vs-116.38 delay choice as scientifically meaningful. Then restore World3 default `PPTD=20` and put corrected Nebel value `116.38` in the preset.

**Baseline implementation — split into two commits**

### 7a. Repair persistent pollution (`pyworldx/sectors/pollution.py`)

1. Correct `DELAY3`:
   - Stage equations remain a 3-stage cascade with each stage time constant `PPTD/3`.
   - Output must be the third stage itself: `ppapr = dl3`, **not** `dl3 / stage_delay`. At steady state `ppapr -> ppgr` for any `PPTD`; `PPTD` changes lag/smoothing only, not gain.
   - Validate/reject nonpositive `PPTD`; remove arbitrary `max(..., 0.1)` behavior where it hides invalid input (or document exact guard).
   - Audit initial stage values (`PPDL1/2/3`): a constant forcing from t=0 should not create an artificial 20-year startup ramp. Initialize to canonical steady-state/baseline generation, or add an explicit documented initial generation and test the startup behavior. Do not leave an unexamined transient.
2. Correct agricultural generation:
   - Read `AIPH` and `AL` from shared state: `ppgao = AIPH * AL * FIPM * AMTI` (canonical formula). Add `aiph` to `declares_reads`; remove the `food / AL` proxy and its `food*FIPM` reduction.
   - Missing inputs should default explicitly (e.g., zero generation if no agriculture) rather than inventing AIPH from food. Update metadata/approximations/unit notes.
   - Retain industrial generation formula based on resource use (`NRUR`/PCRUM chain); document any noncanonical simplification remaining.
3. Update unit/regression expectations and metadata; add tests below. Audit `pollution_toxins.py` and other hardcoded `111.8`/delay references separately: do not silently change unrelated toxin physics, but make defaults/comments consistent and record any intentional difference.

### 7b. Restore default/preset values and naming

1. `PollutionSector.pptd` default `_PPTD = 20.0` (World3-03 standard run); module docstring matches.
2. `ParameterRegistry` (`pyworldx/calibration/parameters.py`): `pollution.pptd` default `20.0`, bounds include both `20.0` and `116.38` (e.g. `(5.0, 200.0)`), rationale cites `wrld3-03.mdl` and Nebel corrigendum DOI `10.1111/jiec.70042`.
3. `NEBEL_2024` (`pyworldx/presets.py`): add `"pollution.pptd": 116.38` (not `111.8`), update source/notes to reference corrected Table 2 and corrigendum, remove stale “pptd is default” wording. Do not silently replace other Nebel parameter values outside this review’s scope; note their extraction caveat.
4. Audit all `111.8` references in code/tests/docs; update tests and preset assertions to `116.38` for Nebel, `20.0` for World3. Correct patch/artifact naming (`02-optional-20-year-food-delay.patch` header is wrong; if retaining patch files, rename to match pollution delay, or use git commits).
5. Recompute 6-sector, preset, and 16-sector-sentinel runs after the physics fix. Expect PPOLX to change drastically (counterfactual review: ~15–17 at 2020 with `ppapr=dl3`). Treat new numbers as the scientific result; investigate unexpected collapse rather than tuning away.

**Required tests**

- Delay DC gain: constant PPGR input eventually yields `ppapr == ppgr` and `PPOL` equilibrium independent of `PPTD` (for 20 and 116.38); no `/3` or `/PPTD` gain factor.
- Transient: with same forcing, larger `PPTD` delays/smooths rise and peak; test against an analytic first-order cascade/step response or monotone lag assertions, not `assert 111.8 > 20`.
- Startup/initial stage values: constant input with equilibrium initialization produces no artificial ramp (or documented transient matches test).
- `PPGAO` canonical formula: proportional to `AIPH*AL*FIPM*AMTI`; changing `food` without changing AIPH/AL leaves PPGAO unchanged; old proxy fails.
- `test_phase05.py`: replace `test_3rd_order_delay_correct` constant-math test and `test_pollution_slower_response` attribute-only test with real simulation tests; update default/bounds tests.
- `test_presets.py` / `test_calibration_pipeline.py`: World3 default 20; Nebel override 116.38; `Scenario.from_preset("nebel_2024")` applies it to a real `PollutionSector`; presets yield distinct trajectories.
- Integration: six-sector sanity (finite/positive/peaks/declines as appropriate), pollution values documented; 16-sector sentinel recorded for WS8; no stale tracked report writes.

**Experiments/alternatives:** if fixing `DELAY3` and `PPGAO` still leaves PPOLX far from structural reference, timebox investigation of `PPOL70`, `AHL`, absorption, `PPGF`, and industrial generation against PyWorld3 before changing constants. Keep physics fixes separate from numeric calibration. Record decision D3.

**Acceptance gate G3:** both physics tests and preset tests pass; corrected `116.38` used everywhere for Nebel; no tautological pollution tests remain; updated trajectories and explanations recorded.

**Rollback:** separate commits let delay/generation fixes and PPTD/preset changes be reverted independently; do not revert to knowingly wrong `111.8`.

---

## 8. WS4 — Split structural validation from empirical Nebel validation

**Goal:** Fix H3. Make validation honest and preset-aware; do not present approximate World3 reference comparisons as Nebel empirical validation.

**Baseline implementation**

1. Introduce distinct concepts/APIs (names may be chosen during implementation, but semantics are mandatory):
   - **Structural World3-03 validation:** runs default sectors with `WORLD3_03` preset explicitly applied; compares against `World3ReferenceConnector` (documented approximate decadal structural target) or a better-provenanced canonical fixture. Label report `structural`, not empirical/Nebel. No Nebel pass/fail bounds; report metrics and known approximate-source caveat.
   - **Empirical Nebel validation:** consumes actual empirical series and applies paper semantics. Map all 8 variables including `service_per_capita` -> `service_output_per_capita` (do not omit it); use paper weights (population 1.0; NR, IO, service, pollution 0.5; food, HWI, EF 0.7) and documented windows/smoothing/change-rate rules. Use `weighted_nrmsd`; relabel `NEBEL_2023_BOUNDS`/total as reproduction targets, not universal upper bounds (or add accurate names and legacy aliases). Missing data must be explicit and produce `insufficient_data`/`overall_passed=False`, never `0/0 -> pass`.
2. Make preset application real:
   - Build an explicit helper for tests/consumers that instantiates sectors and applies `Scenario.from_preset`/`apply_parameter_overrides` (or registry-to-sector mapping) so W3 and Nebel runs actually use 20 vs 116.38 and other overrides.
   - Fix `tests/integration/test_nebel_validation.py` and related tests so they run both presets explicitly and don’t claim default sectors are Nebel. Update `test_calibration_pipeline.py` so synthetic `_engine_from_preset` trajectories are clearly pipeline/smoke tests, or replace relevant checks with actual engine runs.
3. Remove side effects:
   - Tests must write any generated report to `tmp_path` (or accept an output path), never to tracked `validation_report_nebel2023.md`. Either delete/retire the stale tracked report or regenerate it only through an explicit script with provenance (preset, model version, data source, coverage, weights, commit) and commit deliberately. Acceptance includes `git status` clean after test runs.
4. Empirical data coverage:
   - Use official publisher SI data where licensed (e.g., population, HWI); reconstruct other series through existing primary-source data pipeline only if available/approved. Do not vendor the unlicensed student repo’s `empirical_data.csv` without explicit owner approval. If full empirical data is unavailable, the empirical test must skip/xfail with a clear reason and report coverage gaps; structural validation must not silently substitute.
5. Update docstrings/README/plan references to remove “Nebel 2023 validation” from approximate-W3 comparison; update `tests/unit/test_validation.py` expectations for missing/empty behavior and weighted calculation.

**Required tests**

- Applying `World3_03` and `Nebel_2024` to actual sectors gives expected parameters (`pptd` 20 vs 116.38) and distinct trajectories; test mapping includes service variable.
- Structural report labeled structural, finite metrics, no Nebel bounds/overall-pass misuse; artifact written only to `tmp_path`.
- Empirical report: synthetic complete dataset produces hand-calculated weighted NRMSD/status; missing any required series yields `insufficient_data`/not passed and notes; empty dataset never passes; weights match paper; `service_per_capita` included.
- No test creates or mutates `validation_report_nebel2023.md`; tracked report absent or explicitly generated artifact.

**Experiments/alternatives:** replace/augment approximate `World3ReferenceConnector` with a better canonical PyWorld3/Vensim fixture if licensing/provenance permits; keep as structural only. Record decision D4 (especially empirical data source coverage).

**Acceptance gate G4:** structural vs empirical separation complete; preset-aware tests pass; no tracked artifact side effects; coverage gaps honestly reported.

---

## 9. WS5 — Scenario override correctness and `absolute_decoupling`

**Goal:** Fix M2. Scenario overrides must not silently no-op; the report’s claim about the 0.05 FCAOR cap must either become true or be removed.

**Baseline implementation**

1. Make override application fail loudly (or return/raise a structured missing-override report) for unknown sector/attribute keys instead of `hasattr` silent skip. Audit every factory in `pyworldx/scenarios/scenario.py` and `v2_scenarios.py`; either implement intended parameters or mark unsupported levers explicitly in scenario metadata/docs. Update old tests that codified silent skipping (`tests/unit/test_scenarios.py`, `test_coverage_e8.py`, etc.).
2. Implement the `absolute_decoupling` FCAOR clamp:
   - Add validated `fcaor_min`/`fcaor_max` attributes to `ResourcesSector` (defaults preserving normal behavior, e.g. 0/1 or no clamp) and clamp computed `fcaor` to `[min, max]`.
   - Ensure scenario override `resources.fcaor_min/max = 0.05` actually applies. Document that `resource_elasticity=0` only affects the CD branch and the scenario is a null-hypothesis stress test, not a complete thermodynamic proof (TNDS/phosphorus levers still pending).
3. Add tests that run actual `absolute_decoupling` applied to sectors and verify `fcaor` stays clamped and trajectory differs from baseline; scenario test all override keys resolve; invalid bounds raise; default behavior unchanged.
4. Correct the comparison report’s `absolute_decoupling` statement in WS7 to describe only verified behavior.

**Experiments/alternatives:** implement missing scenario parameters vs mark them explicitly pending using a warning/error; choose strictness that does not break legitimate partial-sector tests. Record decision D5.

**Acceptance gate G5:** no silent unknown override in supported scenarios; `absolute_decoupling` clamp verified; scenario tests pass.

---

## 10. WS6 — Independent tests, restored assertions, and baseline snapshots

**Goal:** Fix M3 and close coverage gaps so future regressions are caught independently of self-generated fixtures.

**Baseline implementation**

1. Restore assertions weakened in `a851e12` (`tests/integration/test_world3.py`):
   - population peak `> 1.5 * initial` (was lowered to 1.2);
   - persistent pollution rises (`max > 1.5 * initial`, not merely positive).
   Verify they pass under final canonical/physics code; if they fail, diagnose physics, do not lower thresholds first.
2. Strengthen `tests/integration/test_standard_run_growth.py`:
   - explicit W3 preset/capability setup; compare multiple variables (POP, IO, food/capita, NR, pollution, welfare as available) across more years using documented independent reference/tolerances (approximate decadal reference caveat noted).
   - assert meaningful shape: early growth, overshoot, peak windows derived from reference, post-peak decline and resource drawdown; not just wide single-year tolerances.
   - add six-sector + registrar and partial-sector coupling coverage from WS1.
3. Replace/rewrite `tests/unit/test_world3_core_equations.py`:
   - use explicit capabilities; assert canonical tables/formulas from WS2; remove tests that encode numerical-derivative `MLYMC` or noncanonical claims; separate CD-extension behavior and label approximations.
4. Baseline snapshot policy:
   - Rename `tests/integration/fixtures/nebel_2023_snapshot.npz` to a name that says what it is (e.g. `world3_03_standard_run_snapshot.npz`) and rename test/docstring to “drift detector, not correctness/validation.”
   - Apply W3 preset explicitly; generate/update snapshot only after final code stabilizes, with provenance/command in docstring; keep drift tolerance. Add independent tests above rather than relying on snapshot.
5. Tests for validation/pollution/capability/scenario as specified in WS1/3/4/5; ensure all tests write only temp paths.
6. Run full suites and record counts/commands. Keep test runtime reasonable (module-scoped standard-run fixture; avoid redundant full runs).

**Acceptance gate G6:** strengthened/restored tests pass; canonical/pollution/preset behavior independently covered; snapshot clearly drift-only; no test leaves tracked changes; full core suite passes.

---

## 11. WS7 — Report, documentation, artifacts, and final verification

**Goal:** Fix L1–L5 and make the final record truthful and reproducible after all code/physics changes.

**Report corrections (wherever `comparison.md` is maintained; it is not in repo — deliver revised copy or add to repo only after approval)**

- **L1 FIOAC:** replace “old table pushed consumption up to 0.83 whenever the economy grew” with actual April 13 range `0.3827–0.5169`, peak 1939; the 0.83 endpoint was never reached.
- **L2 food/reference:** state patch 01 food/capita exceeds the approximate connector reference in **all 131 years 1970–2100** (examples 1970 415.9 vs 320, 2050 300.4 vs 265, 2100 217.4 vs 180), not only until ~2050; after WS2/WS3 recompute before finalizing.
- **M2 absolute decoupling:** report the verified post-WS5 behavior; retain that `resource_elasticity=0` is bypassed by the six-sector linear branch, and describe only implemented levers.
- **H3 validation:** rewrite validation section to separate structural approximate-reference comparison from empirical Nebel validation; disclose weights, coverage, missing `service_per_capita`/empirical series, and do not present P1/P1+P2 `3/7`/`4/7` as Nebel empirical proof.
- **L5 environment tests:** report final test commands, Python version, dependency availability, and exact counts; note author-environment failures were environment-specific; cite the reproduced +19 delta.
- **L3 CSV:** either add a deterministic generator for `standard-run-comparison.csv` (reproducible command, final values, checksum) or remove the unavailable-file claim; do not hand-author.
- **L4 patch naming:** if patch files remain, rename header/filename to pollution-delay purpose; preferably reference commits/PR rather than old misnamed patch.
- Update all trajectory/validation tables after canonicalization, pollution fix, and scenario fix; include old-vs-new context only where useful and clearly labeled.
- Explicitly disclose remaining canonical approximations, preset extraction caveats, and the unresolved 16-sector collapse.

**Repo docs/code docstrings**

- Update stale `111.8`, “pptd default”, Nebel DOI/Table references, “World3 canonical” claims for approximations, validation labels, and scenario capability docs across `presets.py`, `pollution.py`, `agriculture.py`, `capital.py`, `validation/world3_reference.py`, `data_pipeline/connectors/world3_reference.py`; cross-link `docs/plans/PLAN_NEBEL_NORMALIZE.md` corrigendum.
- Add this plan to `docs/plans/PLAN_STANDARD_RUN_REMEDIATION.md` only after approval, and keep it updated with final decisions/results.
- Grep for stale references (`111.8`, `nebel_2023`, `02-optional`, `canonical`, `absolute_decoupling`) and fix only relevant ones.

**Final verification commands (run after all approved edits; do not change deps/tools)**

```bash
cd /srv/agent-work/pyWorldX
.venv/bin/python -m pytest tests/ -q
.venv/bin/python -m pytest data_pipeline/tests/ -q -m "not network"
.venv/bin/ruff check pyworldx/ tests/ data_pipeline/
.venv/bin/mypy pyworldx/ --ignore-missing-imports
.venv/bin/mypy data_pipeline/ --ignore-missing-imports
git -C /srv/agent-work/pyWorldX -c safe.directory=/srv/agent-work/pyWorldX status --short
```

If a tool is unavailable or pre-existing failures differ from CI, record exact output/environment; do not treat environment gaps as patch defects. CI targets Python 3.11/3.12; local `.venv` is 3.14.4. Confirm no tracked generated report/snapshot churn unless deliberately committed.

**Acceptance gate G7:** all report/doc corrections completed with final numbers; final full test/lint/type commands recorded; clean worktree; no forbidden files touched; plan/decision log updated.

---

## 12. WS8 — Optional experiments and unresolved 16-sector collapse

Run extra ideas only in addition to the baseline gates, with a timebox and reversible commits/flags. Log every experiment in the decision log; rejected experiments remain documented and do not block the baseline unless the owner approves adoption.

| ID | Experiment | Question / comparison | Adoption criterion |
|---|---|---|---|
| E1 | Provider mechanism | `RunContext` capability API vs explicit mode flag vs engine neutral seeding | Passes partial-sector matrix, no key-presence mode switching, least invasive |
| E2 | Canonicalization staging | Full canonical agriculture vs split table/lookup then PAL/PFR/marginal updates | No false canonical claims; trajectory stable/explainable; tests independent |
| E3 | Deeper pollution canonicalization | If PPOLX still far from structural reference, audit PPOL70/AHL/absorption/PPGF/industrial generation against PyWorld3 | Physics fixes remain; new constants only with source justification, no tuning to old numbers |
| E4 | Empirical validation data | Official SI only vs primary-source reconstruction vs owner-approved licensed data | Provenance/license documented; coverage/missingness explicit; no unlicensed vendoring |
| E5 | Full FIOAC switch | Constant `fioac=0.43` for standard horizon vs canonical `IET=4000` condition | Standard run unchanged; long-horizon behavior correct and tested |
| E6 | 16-sector collapse diagnosis | Trace warming/temperature inputs and zero-food collapse in `make_phase2_sectors` | Timeboxed diagnosis; if fix is small and passes full gates, separate commit; otherwise documented open issue, no false claim |
| E7 | Remaining decoupling levers | TNDS=0 / phosphorus recycling controls for `absolute_decoupling` | Only if implemented and tested; scenario docs updated; otherwise remaining pending |

**O1 acceptance:** do not claim the 16-sector collapse is fixed; record reproduction/attribution findings. Ensure six-sector fixes do not hide or worsen it without notice.

---

## 13. Decision log (update during execution)

| ID | Decision | Status / rationale | Commit/evidence |
|---|---|---|---|
| D0 | Base branch: `0857cb4` vs `dbca452` | APPROVED — branch `fix/standard-run-remediation` from current `0857cb4`; preserve existing data-pipeline delta, no reset/checkout/rewrite | `fix/standard-run-remediation` |
| D1 | Provider/capability mechanism for WS1 | APPROVED — explicit `RunContext.capabilities` derived by Engine from `declares_writes()`; registrar takes explicit `has_supply_provider`; no mode switches on raw keys; minimal test doubles tolerate fallback | `b00e8e5` |
| D2 | Agriculture canonicalization scope | APPROVED — canonicalized direct branch (tables, PAL/PALT, PFR/FALM, effective-yield MPLD/MPAI/FIALD); CD extension capability-gated and labeled; remaining approximations listed in module docstring/metadata | `604afc3` |
| D3 | Pollution fix and DELAY3 initialization | APPROVED/IMPLEMENTED — `ppapr=PPDL3` unity gain (independent of PPTD), positive finite PPTD validation, stages initialized to baseline 1900 generation `8.8445e6`, canonical PPGAO `AIPH*AL*FIPM*AMTI`, World3 default 20 / Nebel 116.38; toxin module default corrected to 116.38 only | `773621f`, `e6d45b4` |
| D4 | Structural vs empirical validation data/API | APPROVED/IMPLEMENTED — split APIs; structural approx-reference only, no pass/fail bounds; empirical uses all 8 vars, paper weights, weighted NRMSD, explicit missing `insufficient_data`; official SI coverage gap disclosed (pop/HWI only), no unlicensed vendoring; stale tracked report removed | `c01c479` |
| D5 | Override strictness + FCAOR clamp | APPROVED/IMPLEMENTED — strict default raises `OverrideApplicationError` atomically with structured missing details; explicit `strict=False` returns `OverrideReport`; validated `ResourcesSector.fcaor_min/max` clamp with defaults 0/1; unsupported scenario levers moved to explicit `pending_levers` | `20ca2f1` |
| D6 | Snapshot handling | APPROVED/IMPLEMENTED — deleted stale `nebel_2023_snapshot.npz`; generated `world3_03_standard_run_snapshot.npz` from explicit six-sector W3-03 preset; test/docstring marked drift-only with provenance/regeneration command; 1.5% relative-RMS tolerance; xfail removed | `cd5d448` |
| D7 | Nebel `PPTD` | **Mandatory baseline:** 116.38 (corrigendum); World3 default 20 | `docs/plans/PLAN_NEBEL_NORMALIZE.md` |
| D8 | 16-sector collapse | OPEN/DISCLOSED — E6 attribution corrected: ecosystem ESP collapse is one early driver, but removing it alone still collapses industry through the `SEIRModule` `death_rate` unit mismatch and `CUF=0.1` floor; no safe untuned fix adopted; documented in report and P2 test docstrings | WS7/E6 + post-review claim-4 record |
| D9 | Final numbers/report corrections | COMPLETED — revised `docs/STANDARD_RUN_COMPARISON.md` with L1–L5/H3/M2 corrections, final trajectory/validation tables, deterministic CSV (initial WS7 SHA-256 `5d1c7f29a3abc929570fe102988d98221fb010df7a6977728a9e19faa18179b4`, superseded after `b06bbc4` by `5b5be7ba704b1ad1f91f4dcfdba05e90e818dd050dc34488638af065c5f33029`), final verification counts | WS7 record + post-review record |
| D10 | Post-review source/extension fixes | PARTIAL — `_LYMC_Y` aligned to `wrld3-03.mdl` `LYMCT#102.1` (commit `b06bbc4`) remains COMPLETED. Human-capital CD `α=1.00` / `_CD_TFP=0.62035593` / `α+β+γ=1.75` (EXP-8) is REVERTED by `6bfdf3c`; six-sector+human-capital remains OPEN at the Q81 `α=0.25` flat trajectory | `b06bbc4` + `6bfdf3c` |

### Experiment/result log template

```
### EXP-<n>: <name>  (dates, owner)
- Hypothesis:
- Branch/flag/commit:
- Commands/metrics (before -> after):
- Tests/regressions:
- Decision: ADOPT / REJECT / DEFER — reason:
```

### EXP-2: Canonicalize World3-03 direct agriculture (2026-12-29)

- Hypothesis: fixing LYMC/MLYMC/PAL/PFR/MPLD/MPAI removes noncanonical agriculture dynamics while keeping the six-sector run finite and non-flat.
- Branch/flag/commit: `fix/standard-run-remediation` / `604afc3`.
- Commands/metrics: full `pytest tests` 1134 passed, 1 skipped, 1 xfailed; six-sector trajectory values recorded in §2 WS2 record (POP peaks 9.010bn @2036, IO peaks 2.768tn @2022, PAL declines to 520.9m @2100).
- Tests/regressions: 15 canonical tests added in `tests/unit/test_agriculture_canonical.py`; 2 stale tests updated in `tests/unit/test_investment_chain.py`; pre-existing 1200 balance-auditor FAILs unchanged.
- Decision: ADOPT — direct-mode canonicalization retained; CD extension uses canonical MLYMC approximation and remaining LFDR/LFRT, urban land, CAI init, and branch-scope exceptions are labeled.

### EXP-7: Verify LYMC/MLYMC against `wrld3-03.mdl` source (2026-12-30)

- Hypothesis: the WS2 `LYMC` interior table values may have come from PyWorld3's `functions_table_world3.json` rather than the `wrld3-03.mdl` source linked from `data_pipeline/connectors/world3_reference.py`.
- Source checked: `wrld3-03.mdl` (Vensim WRLD3-03 sample, 2005) `land yield multiplier from capital table` (`LYMCT#102.1`, `LYMC#102`) gives `(0,1),(40,3),(80,4.5),(120,5),(160,5.3),(200,5.6),(240,5.9),(280,6.1),(320,6.35),(360,6.6),(400,6.9),(440,7.2),(480,7.4),(520,7.6),(560,7.8),(600,8),(640,8.2),(680,8.4),(720,8.6),(760,8.8),(800,9),(840,9.2),(880,9.4),(920,9.6),(960,9.8),(1000,10)`. `marginal land yield multiplier from capital table` (`MLYMCT#111.1`, `MLYMC#111`) gives `(0,0.075),(40,0.03),(80,0.015),(120,0.011),(160,0.009),(200,0.008),(240,0.007),(280,0.006),(320..600,0.005)`, matching `_MLYMC_Y` unchanged.
- Change: `_LYMC_Y` interior values 80–320 updated from `3.8/4.4/4.9/5.4/5.7/6.0/6.3` to the `.mdl` values; two unit test pins updated; drift snapshot and comparison CSV regenerated.
- Metrics after correction: six-sector `world3_03` POP 2020 8.13bn, peak 8.41bn @2028, 2100 3.18bn; IO 1970 0.719tn, 2020 2.660tn, peak 2.67tn @2018; FPC 2020 368.4, 2050 178.8, 2100 191.8; structural mean NRMSD 3.3805.
- Decision: ADOPT — source table takes precedence; no constants tuned to recover pre-correction trajectories; CD branch and remaining approximations unchanged.

### EXP-8: Six-sector+human-capital CD `α=1.0` experiment (REVERTED) (2026-12-30)

- Hypothesis: the flat six-sector+HC run is caused by the CD production exponents (`α=0.25, β=0.20, γ=0.55`, sum 1.0) interacting with endogenous H decay and capital depreciation, not by resource/CUF limits.
- Original attempted change (`e5eafc9`): `_CD_ALPHA=1.00`, `_CD_TFP=0.62035593` preserving `IO(1900)=6.65e10`; keep `_CD_BETA=0.20`, `_CD_GAMMA=0.55`; `α+β+γ=1.75` increasing-returns trade-off; add 200-year regression test.
- Metrics: six+HC POP 2020 7.69bn, peak 8.31bn @2014, 2100 2.17bn; IO 1900/1970/2020 0.066/0.925/0.943tn, peak 14.8tn @2004.
- Post-review findings: the candidate booms then crashes. Industry peaks at 14.8tn in 2004 (223x 1900) while pollution peaks at 101 in 2031, life expectancy falls to 6.2 in 2033, and `nr_fraction_remaining` drops below 1% by 2009. `H` does not decline from 0.30 in this branch; it dips to 0.2235 in 1921 and reaches its cap of 1.0 by 1982, so `H^0.55` yields 1.94x per unit capital before compounding `K^1.0`. `R^0.20` also hides scarcity: at `fcaor=0.73335` in 2004 (not 1990), linear World3 would cut output 73.3%, but `R^0.20` cuts only 23.2%. One-factor checks preserving `IO(1900)`: committed `β=0.20, γ=0.55` → 14.8tn @2004; `β=1.0` → 10.35tn @1998; `γ=0` → 2.99tn @2024; `β=1.0, γ=0` → 2.67tn @2018 (matches six sectors).
- Decision: REVERTED by `6bfdf3c`. Do not mark the six-sector+human-capital case fixed; record it OPEN with both the flat `α=0.25` result and the boom-and-crash `α=1.0` result. Any future fix needs a sourced equation and a full-horizon test that checks growth and peak/decline, not only an output floor.

### Experiment decisions for E1/E4/E5/E7 (2026-12-29/30)

- **E1 provider mechanism:** ADOPTED explicit `RunContext.capabilities` + registrar `has_supply_provider`; partial-provider matrix and exact six-sector neutrality pass (`b00e8e5`, decision D1); no key-presence mode switch.
- **E4 empirical validation data:** DEFER full empirical dataset; use official SI only (population/HWI coverage) and caller-supplied series; no unlicensed vendoring (`c01c479`, decision D4). Synthetic complete/missing weighting semantics tested.
- **E5 full FIOAC switch:** constant `fioac=0.43` covers the 1900–2100 standard horizon unchanged; variable post-`IET=4000` FIOACV branch remains unimplemented and is labeled an approximation in `capital.py`/report; no long-horizon switch test claimed.
- **E7 remaining decoupling levers:** DEFER/PENDING — TNDS=0, phosphorus recycling, energy-ceiling toggle recorded in `absolute_decoupling.pending_levers` and documented; only implemented levers (resource_elasticity CD-only, validated FCAOR clamp 0.05, anchored supply ramps) claimed (`20ca2f1`, decision D5).

### EXP-6: 16-sector collapse diagnosis (E6, 2026-12-30)

- Hypothesis: the 16-sector collapse reported as early warming/zero food may be driven by climate inputs or another small sector defect.
- Branch/flag/commit: `fix/standard-run-remediation` (no code change; diagnostic only).
- Commands/metrics: `PYTHONHASHSEED=0 .venv/bin/python` running `Engine(sectors=make_phase2_sectors(), master_dt=1.0, t_start=0.0, t_end=200.0).run()`. Sentinel: food/food per capita zero from 1916 (post-bootstrap), POP 1.6e9 → 70,998.9 at 2100, ESP crosses below 0 at 1914 (`-0.0394`), temperature peaks 1.0435°C at 1913 (range ~1.04–1.10°C across hash seeds), `heat_shock_multiplier` stays 1.0, phosphorus availability/SOC resilience stay 1.0, `Balance auditor: 1200 FAIL results` warning. Initial ESP degradation = 0.085 land-use + 0.00018 pollution = 0.08518/yr vs max logistic regeneration 0.0125/yr; `esp_multiplier` collapses to 0, TNDS_AES escalates to ~6.65e11, dragging finance/industry/food down. Original report's 3.8°C/8.4°C early warming does not reproduce.
- Tests/regressions: P2 integration/cross-coupling suites assert finite/bounded/coupling identities and disclose collapse in docstrings; six-sector outputs stable across seeds and unaffected by the Phase 2 ecosystem sector.
- Post-review claim-4 correction (2026-12-30): removing only `EcosystemServicesSector` leaves POP near 1.6bn, but industrial output still collapses. (`make_phase2_sectors()` installs `HumanCapitalSector`, so the 16-sector stack uses the CD branch; claim-4 figures were measured under the reverted `α=1.0` candidate `e5eafc9`, current post-revert `α=0.25` values in parentheses.) Under `α=1.0`: POP 1.545bn 1920, 1.575bn 2000, 1.608bn 2100; IO 6.65e10 → 1.233e9 (0.0012tn) by 1920. Under current `α=0.25`: POP 1.541bn 1920, 1.535bn 2000, 1.599bn 2100; IO → 2.377e9 (0.0024tn) by 1920. Confirmed additional early cause: `PopulationSector.death_rate` is total deaths persons/year (~7.4e7 at 1900), while `SEIRModule` treats it as a fractional per-year rate; SEIR `I`/`R` collapse, `labor_force_multiplier` falls 1 → 0.0106 by 1910 and 7.2e-5 by 1920 (holds under both states), and capital `CUF` hits its 0.1 floor (min 0.1 in 1908 under `α=0.25`). Removing ecosystem services and SEIR together avoids the early industry collapse (IO near 0.070tn through 1920 under `α=1.0`, near 0.055tn under current `α=0.25` vs 0.0024tn with SEIR present); later collapse is associated with warming/heat shock and food collapse.
- Decision: OPEN — do not claim fixed; no 16-sector code changed; both diagnosed early causes documented in `docs/STANDARD_RUN_COMPARISON.md` and plan/decision D8.

### EXP-3: Deeper pollution canonicalization check (2026-12-29)

- Hypothesis: after fixing unity-gain `DELAY3` and canonical `PPGAO`, residual PPOLX gap from structural reference may come from `PPOL70`/`AHL`/absorption/`PPGF`/industrial generation constants.
- Branch/flag/commit: `fix/standard-run-remediation` / `773621f`, `e6d45b4`.
- Commands/metrics: full `pytest tests` 1154 passed, 1 skipped, 1 xfailed. Six-sector World3 PPOLX 2020 6.33 (peak 11.82 @2044) vs decadal structural reference 13.5 in 2020 (approximate connector, 1970 normalized 1.0); Nebel preset PPOLX 2020 0.83 and 2100 4.40 because `PPTD=116.38`.
- Tests/regressions: unit/integration physics tests validate unity DC gain, cascade transient, startup, PPGAO, invalid PPTD, preset application and six-sector sanity; no constants tuned. 16-sector sentinel still collapses (see §2 WS3 record).
- Decision: DEFER deeper constants audit — physics fields are now structurally correct and output remains finite/non-flat; changing `PPOL70`/`AHL`/`PPGF` without canonical provenance would risk tuning to old numbers. Recorded gap remains visible in structural validation (WS4) and report (WS7).

---

## 14. Definition of done (final checklist)

- [x] Owner approved implementation and base branch (D0); plan copied to repo (`docs/plans/PLAN_STANDARD_RUN_REMEDIATION.md`).
- [x] WS1/G1: capability/provider selection + neutral registrar; six-sector+registrar and partial-sector tests pass (`b00e8e5`).
- [x] WS2/G2: canonical `LYMC`, `MLYMC`, `MPAI`, `MPLD`, `FALM`, `DCPH` implemented/tested; remaining approximations explicitly scoped and labeled (`604afc3`).
- [x] WS3/G3: `DELAY3` unity gain, canonical agricultural generation, default `PPTD=20`, Nebel `PPTD=116.38`, sim-based tests pass; stale names fixed (`773621f`, `e6d45b4`).
- [x] WS4/G4: structural vs empirical validation separated, preset-aware, weighted/missing-status correct, no tracked report writes; data gaps disclosed (`c01c479`).
- [x] WS5/G5: overrides no longer silently skip; `absolute_decoupling` cap verified; scenario tests pass (`20ca2f1`).
- [x] WS6/G6: restored assertions, stronger independent trajectory/equation tests, drift-only snapshot regenerated with provenance (`cd5d448`).
- [x] WS7/G7: report/doc corrections L1–L5 complete; final tables/CSV reproducible (`docs/STANDARD_RUN_COMPARISON.md`, `scripts/generate_standard_run_comparison.py`, `output/standard-run-comparison.csv`); tests/lint/mypy recorded; clean worktree after commits.
- [x] WS8/O1: experiments decision-logged (E1/E2/E3/E4/E5/E6/E7); 16-sector collapse/attribution explicitly documented as open (ESP degradation collapse, not warming).
- [x] No push/merge; no `.env`/dependency changes; `GRIP-USGS-PIPELINE` untouched; original patches not applied as-is.
