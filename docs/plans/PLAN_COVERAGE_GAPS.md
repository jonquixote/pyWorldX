# Plan: close pyworldx coverage gaps (measured, prioritized)

**Status: IMPLEMENTED 2026-12-19 (steps 1–7 complete). Steps 1–5 and 7
merged via PR #11; step 6 runner execution tests landed on
`agent/runner-coverage` after the scenarios v2 runner wiring merged in
PR #13. Measured 2026-12-19 on the offline default suite (Python 3.14):
pyworldx 96.83% lines / 89.61% branches / 94.25% functions over 4819
statements, combined 95.41%; floors remain lines/statements 95 /
branches 88 / functions 90 / combined 93.**

## Evidence (2026-12-15 measurement, offline default suite)

Sub-100% modules by lines (worst first, selected):

| Module | Lines | Branch misses | Notes |
|---|---:|---:|---|
| `core/state.py` | 0% (28 stmts) | — | **Dead code**: `SimState` has zero usages outside its module |
| `calibration/morris.py`, `profile_likelihood.py`, `sobol.py`, `workflow.py`; `observability/provenance.py`, `trace.py` | 0% (2 stmts each) | — | Re-export shims (import lines only) |
| `validation/sector_tests.py` | 50.85% (29 miss) | 13 | Sector validation harness functions |
| `data/transforms/normalization.py` | 48.48% (17 miss) | 9 | Worst data-transforms module; omitted from earlier drafts — included now |
| `data/transforms/interpolation.py` | 57.69% | measure in step | Worse than `units`; omitted earlier — included now |
| `scenarios/runner.py` | 61.43% (27 miss, lines 88–160) | 8 | The *entire* `_run_single_scenario`/`run_scenarios` execution path (serial + parallel), not just error paths |
| `observability/reports.py` | 67.07% (27 miss) | 18 | Branch-heavy; needs its own batch (below) |
| `data/transforms/units.py` | 69.57% | 4 | |
| `core/quantities.py` | 74.29% (27 miss) | 24 | Unit arithmetic error branches |
| `validation/regression_tests.py` | 74.23% (25 miss) | 12 | Regression harness |
| `forecasting/uncertainty.py` | 75.81% | 14 | |
| `core/integrators.py` | 79.17% (10 miss) | 6 | |
| `sectors/base.py` | 77.42% (7 miss) | 1 | |

Arithmetic check (reviewer-verified): the originally assigned modules
cap branches at 958/1128 = 84.9% **even at 100% closure** — the ≥88%
branch target was unreachable. Including reports/uncertainty/
normalization/units/interpolation raises the ceiling to ~89.4%
branches / ~96.5% lines. Targets below are restated accordingly.

## Approach (per module, TDD, small commits)

1. **`core/state.py` — one decision, owned by the scenarios plan:**
   `PLAN_SCENARIOS_V2_EXECUTION.md` step 1 decides adopt-vs-delete
   (default: delete; engine state is two in-place dicts, `SimState`
   wraps one — adoption needs a separate refactor plan). This plan
   does not re-decide it. Quantified effect of deletion alone:
   lines 4367/4733 = 92.27%, functions 350/395 = 88.6% (9 `SimState`
   methods leave the denominator).
2. **Re-export shims (morris/profile_likelihood/sobol/workflow +
   observability/provenance/trace):** one shim test module asserting
   each name is the identical object from the source module (`is`
   checks) — covers the import lines without testing behaviour twice.
3. **Branch-focused tests, highest-risk first:** `core/quantities.py`
   error branches (invalid units/conversions — security-adjacent input
   handling), `core/integrators.py` edge steps, `sectors/base.py`
   defaults. Table-driven tests for error paths; assert exception type
   *and* message where the code provides one.
4. **Validation harness** (`sector_tests`, `regression_tests`): these
   modules *are* test infrastructure — add tests for their reporting/
   failure paths using tiny fake sector results; if a function is only
   reachable via a full calibration run, mark it with a focused
   integration test rather than pragma-excluding it.
5. **Branch-heavy batch:** `observability/reports.py` (18 branch
   misses), `forecasting/uncertainty.py` (14), `data/transforms/normalization.py`
   (9), `data/transforms/units.py` (4), `data/transforms/interpolation.py`
   (branch misses measured at batch start). Without this batch the
   branch ceiling is 84.9% (see table note) and the targets below are
   unreachable — it is not optional padding.
6. **`scenarios/runner.py` — execution path, after scenarios plan:**
   missing lines 38, 42, 88–160 are the entire `_run_single_scenario`
   + `run_scenarios` (serial, parallel via picklable `sector_factory`,
   failure capture); `run_scenarios` has no production callers (tests
   use `build_*` helpers). Cover serial-first with a parallel smoke
   test (picklable factory), sequenced *after*
   `PLAN_SCENARIOS_V2_EXECUTION.md` lands its runner wiring, which that
   plan now owns.
7. **Ratchet up:** after each batch, re-measure (branch coverage over
   `pyworldx`, offline suite) and raise the floors in
   `.coverage-thresholds.json` (the checker script enforces them; there
   is no separate workflow fail-under to bump), recording numbers in
   the plan doc. Restated targets: lines ≥95%, branches ≥88%,
   functions ≥90% — reachable only with step 5 included (ceiling
   ~96.5%/~89.4%); verify each ratchet on a CI coverage dispatch
   (py3.12) before raising floors above local py3.14 measurements.

## Results (2026-12-18)

Implemented steps 1–5 and 7 on `agent/coverage-gaps` off `main` (`270c671`):

- **Step 1/2:** deleted dead `pyworldx/core/state.py` (28 statements,
  9 functions; deletion gate recorded in main's scenarios plan,
  finalized audit appendix on `agent/next-batch`) and added
  `tests/unit/test_calibration_shims.py` pinning identity/`__all__` for
  the six re-export shims.
- **Step 3:** `core/quantities.py` (dropped a dead ternary, modernized
  `__pow__` annotation), `core/integrators.py` (RK4 untouched stocks,
  Euler happy/absent/NaN paths), `sectors/base.py` (RunContext success
  path; protocol stubs converted to docstring-only bodies) — all
  100% lines+branches.
- **Step 4:** new `tests/unit/test_validation_harness.py` covers
  `validation/sector_tests.py` and `validation/regression_tests.py`
  (17 tests) — both 100% lines+branches.
- **Step 5:** extended `test_data_transforms.py`
  (`normalization`, `interpolation`, `units`), added `test_reports.py`,
  extended `test_forecasting_extras.py` (`uncertainty.py`) — all five
  modules 100% lines+branches.
- **Suite:** 1414 passed, 1 skipped, 20 deselected → **1488 passed,
  1 skipped, 20 deselected** (1487 + a review follow-up pinning the
  uncertainty normalization block with a two-type × two-member case).
- **Metrics (offline default suite, Python 3.14):** lines/statements
  91.72% (4367/4761) → **96.21% (4547/4726)**; branches 79.26%
  (894/1128) → **88.65% (1000/1128)**; functions 86.63% (350/404) →
  **93.16% (368/395)**; combined 89.34% → **94.76%**.
- **Step 7 ratchet:** `.coverage-thresholds.json` raised to
  lines/statements 95, branches 88, functions 90, combined 93 (restated
  targets; branch margin is deliberately thin). Local py3.14
  `scripts/check_coverage.py` passes; **py3.12 CI verification via
  `coverage.yml` remains pending owner push/dispatch** (no push
  credentials locally).
- **Step 6 deferred:** `scenarios/runner.py` is still 61.43% lines /
  55.56% branches (27 missing lines, 8 branch misses) because
  `PLAN_SCENARIOS_V2_EXECUTION` steps 2–3 own the runner wiring. It is
  now the largest remaining gap; next are `adapters/base.py` (83.33%),
  `forecasting/ensemble.py` (86.57%), `adapters/wiliam_adapter.py`
  (86.84%), `presets.py` (87.88%) and `core/engine.py` (88.29%).

## Step 6 completion (2026-12-19)

Completed on `agent/runner-coverage` after PR #13 (scenarios v2 steps
2–3 runner wiring) and PR #14 (Climate Watch) merged:

- **New tests:** `tests/unit/test_scenario_runner.py` (5 tests) covers
  `run_scenarios` serial and parallel (`ProcessPoolExecutor`) execution,
  per-scenario failure capture in both modes, `n_completed`/`n_failed`,
  default and explicit `engine_kwargs`, end-to-end `_run_single_scenario`
  wiring (parameter policy via `PolicyApplier`, stock-event provenance,
  exogenous interpolation, `parameter_overrides` passed to the sector
  factory), and the `PolicyApplier` missing-target baseline branch.
- **`scenarios/runner.py`:** 100% lines and branches (119/119
  statements, 40/40 branches; up from 61.43% lines / 55.56% branches at
  plan start and 76.73% lines / 77.50% branches after PR #13).
- **Suite:** **1536 passed, 1 skipped, 20 deselected**.
- **Metrics (offline default suite, Python 3.14):** lines/statements
  **96.83% (4666/4819)**; branches **89.61% (1052/1174)**; functions
  **94.25%**; combined **95.41%**. `scripts/check_coverage.py` passes.
- **Ratchet status:** `.coverage-thresholds.json` unchanged at
  95/88/90/93. Branch margin is now wider, but raising floors above
  these levels still awaits the py3.12 CI coverage verification noted
  in step 7.

## Batch 2 (2026-12-19)

Focused coverage hardening on the lowest remaining pyworldx modules
after step 6, on `agent/coverage-batch2`:

- **Targets closed to 100% lines + branches:**
  - `adapters/base.py` — `VariableMapping.get_weights` validation and
    protocol conformance; converted protocol stubs to docstrings.
  - `adapters/wiliam_adapter.py` — identity unit conversion and
    `substep_ratio` validation.
  - `presets.py` — out-of-bounds and unknown-parameter warning paths.
  - `data/transforms/gap_fill.py` — forward/backward fill, drop, and
    unknown-method paths.
  - `data/connectors/csv_connector.py` — parquet reads and first-two-
    column CSV fallback.
  - `observability/manifest.py` — git commit failure/timeout and empty/
    invalid `started_at` handling.
  - `forecasting/ensemble.py` — lognormal and truncated-normal fallback,
    unknown distribution, Sobol groups/import/missing-output branches,
    threshold ops and bounds, default engine kwargs, initial-condition
    sampling.
  - `data/bridge.py` — aligned column/filter/unit fallbacks, import
    error, missing/short result series, NaN NRMSD exclusion, zero
    reference normalization, validation engine errors.
  - `calibration/empirical.py` — reference/USGS engine errors, USGS
    import fallback, reference result wiring, validation skip/NaN
    branches, USGS outcome branches.
  - `core/engine.py` — FULL trace emission and equation-source fallback,
    strict/non-strict bootstrap errors in sub-stepped passes, and
    sub-stepped-only loop skips.
- **New test file:** `tests/unit/test_engine_coverage.py` (6 tests).
- **Suite:** **1582 passed, 1 skipped, 20 deselected**.
- **Metrics (offline default suite, Python 3.14):** lines/statements
  **99.09% (4776/4820)**; branches **96.48% (1125/1166)**; functions
  **94.25%**; combined **98.58%**. `scripts/check_coverage.py` passes.
- **Remaining gaps:** 44 lines / 41 branches across 18 modules, lowest
  by lines: `data/connectors/base.py` (90.91%),
  `validation/world3_reference.py` (92.65%),
  `core/balance.py` (93.48%), `adapters/world3_adapter.py` (93.62%),
  `sectors/wiliam/economy.py` (93.75%),
  `observability/tracing.py` (94.12%), `scenarios/scenario.py`
  (95.33%), `sectors/seir.py` (95.45%). All target modules listed
  above are 100% lines + branches.
- **Ratchet status:** `.coverage-thresholds.json` unchanged at
  95/88/90/93; raising floors still awaits py3.12 CI verification.

## Batch 3 (2026-12-22)

Final coverage hardening on the remaining pyworldx modules after batch 2,
on `agent/coverage-batch3` off `main` (`411ec04`):

- **Code cleanups:** converted the two remaining protocol stubs in
  `data/connectors/base.py` to docstring-only bodies (matching
  `adapters/base.py` and `sectors/base.py`); removed the unreachable
  zero-floor clamp in `sectors/human_capital.py` (education rate is
  non-negative, so `dH < 0` at `H <= 0` cannot occur); simplified the
  `CUSTOM` policy fallback condition in `scenarios/scenario.py` to drop
  a structurally unreachable branch.
- **Tests:** covered core graph cycle/ordering edge cases, balance
  invalid groups and missing stocks, loop output deduplication,
  stochastic stream reuse, registrar full-supply allocation, tracing
  raw/scalar upstream and SUMMARY/ref lookups, calibration Nelder-Mead
  shrink, Morris boundary fallback and Sobol zero-variance bootstrap,
  sensitivity identifiability helpers, metrics no-overlap error,
  parameter scenario mutability, World3 reference default config and
  empty overlap, SEIR empty-compartment derivative clamps, registry
  `d_` skip/foreign-owner warning/`all_variables`, WILIAM and adaptive
  declarations/hints, World3 adapter conversion/validation, scenario
  validation and policy fallbacks, phosphorus PRR/SOC clamps, ecosystem
  ESP ceiling clamp, and `Quantity.__repr__`.
- **Suite:** **1617 passed, 1 skipped, 20 deselected** (up from 1582
  passed after batch 2).
- **Metrics (offline default suite, Python 3.14.4 and Python 3.12.16
  locked stack with coverage 7.18.0):** lines/statements **100.00%
  (4815/4815)**; branches **100.00% (1162/1162)**; functions
  **96.75% (387/400)**; combined **100.00%**. `scripts/check_coverage.py`
  passes. Zero missing executable lines or branches remain.
- **Remaining function denominator:** 13 uncovered functions are 12
  docstring-only protocol stubs (`BaseAdapter` 4, `DataConnector` 2,
  `BaseSector` 6) plus `Quantity.__repr__` (line excluded by
  `.coveragerc` `def __repr__`); they have no executable statements.
- **Ratchet:** `.coverage-thresholds.json` raised from lines/statements
  95 / branches 88 / functions 90 / combined 93 to **lines/statements
  99 / branches 99 / functions 96 / combined 99**, with a conservative
  ~1% margin below the verified py3.12 locked-stack measurements.
  CI `coverage.yml` re-checks the floors on push/PR.

## Files touched (expected)

- Tests: `tests/unit/test_quantities.py` (extended),
  `test_integrators.py` (extended), `test_calibration_shims.py` (new),
  `test_validation_harness.py` (new), `test_sectors_base.py` (new),
  `test_data_transforms.py` (extended), `test_reports.py` (new),
  `test_forecasting_extras.py` (extended), `test_scenario_runner.py`
  (new, step 6)
- Deleted: `pyworldx/core/state.py` (step 1 decision)
- `.coverage-thresholds.json` (raised floors); no workflow edit needed
  (checker reads the thresholds file)
- `docs/plans/PLAN_FIX_TESTS.md` §13 addendum

## Risks / open questions

- Testing dead/legacy paths can cement bad behaviour — step 1/2 of each
  module is "is this code alive and correct?", deletion preferred over
  coverage-padding where the answer is no.
- Some validation-harness paths may only execute on calibration runs
  that are slow/flaky; keep tests on synthetic minimal fixtures.
- Floors must stay ≤ measured-minus-margin in the CI environment
  (py3.12/Pinned stack may measure slightly differently); verify via
  the coverage workflow dispatch before ratcheting above local numbers.
