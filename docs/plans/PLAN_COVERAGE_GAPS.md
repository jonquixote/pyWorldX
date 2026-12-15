# Plan: close pyworldx coverage gaps (measured, prioritized)

**Status: PLAN ONLY — awaiting approval. Baseline measured 2026-12
(plan §13): pyworldx 91.72% lines / 79.26% branches / 86.63% functions
over 4761 statements; ratchet floors now 90/78/85 (combined 88) in CI.**

## Evidence (2026-12-15 measurement, offline default suite)

Sub-100% modules by lines (worst first, selected):

| Module | Lines | Notes |
|---|---:|---|
| `core/state.py` | 0% (28 stmts) | **Dead code**: `SimState` has zero usages outside its module |
| `calibration/morris.py`, `profile_likelihood.py`, `sobol.py`, `workflow.py` | 0% (2 stmts each) | Re-export shims (import lines only) |
| `validation/sector_tests.py` | 50.85% (29 miss) | Sector validation harness functions |
| `data/transforms/normalization.py` | 48.48% (17 miss) | |
| `scenarios/runner.py` | 61.43% (27 miss, lines 88–160) | Scenario execution paths |
| `observability/reports.py` | 67.07% (27 miss) | |
| `data/transforms/units.py` | 69.57% | |
| `core/quantities.py` | 74.29% (27 miss) | Unit arithmetic error branches |
| `validation/regression_tests.py` | 74.23% (25 miss) | Regression harness |
| `forecasting/uncertainty.py` | 75.81% | |
| `core/integrators.py` | 79.17% (10 miss) | |
| `sectors/base.py` | 77.42% (7 miss) | Sector base class paths |

## Approach (per module, TDD, small commits)

1. **`core/state.py` — decide first:** if `PLAN_SCENARIOS_V2_EXECUTION.md`
   adopts `SimState`, test it via that work; otherwise delete the module
   (dead code) in the same commit that proves zero usages
   (`grep -rn SimState pyworldx tests`). Deleting raises the denominator
   honestly rather than padding tests for dead code.
2. **Re-export shims (morris/profile_likelihood/sobol/workflow):** one
   `test_calibration_shims.py` asserting each name is the identical object
   from the source module (`is` checks) — covers the import lines without
   testing behaviour twice.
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
5. **`scenarios/runner.py`:** cover error/edge paths (unknown scenario,
   bad parameter overrides) alongside the v2-execution work; sequence
   after that plan to avoid testing soon-to-change paths.
6. **Ratchet up:** after each batch, re-measure (branch coverage over
   `pyworldx`, offline suite) and raise `.coverage-thresholds.json`
   floors + workflow `fail-under` to the new measured-minus-margin
   values, recording numbers in the plan doc. Target: lines ≥95%,
   branches ≥88% within this plan; 100% only where genuinely reachable.

## Files touched (expected)

- Tests: `tests/unit/test_quantities.py` (exists — extend),
  `test_integrators.py`, new `test_calibration_shims.py`,
  `test_validation_harness.py`, scenario runner tests
- Possibly: delete `pyworldx/core/state.py` (step 1 decision)
- `.coverage-thresholds.json`, `.github/workflows/coverage.yml` (floor bumps)
- `docs/plans/PLAN_FIX_TESTS.md` §13 addendum per batch

## Risks / open questions

- Testing dead/legacy paths can cement bad behaviour — step 1/2 of each
  module is "is this code alive and correct?", deletion preferred over
  coverage-padding where the answer is no.
- Some validation-harness paths may only execute on calibration runs
  that are slow/flaky; keep tests on synthetic minimal fixtures.
- Floors must stay ≤ measured-minus-margin in the CI environment
  (py3.12/Pinned stack may measure slightly differently); verify via
  the coverage workflow dispatch before ratcheting above local numbers.
