# Plan: close pyworldx coverage gaps (measured, prioritized)

**Status: PLAN ONLY — awaiting approval. Baseline measured 2026-12
(plan §13): pyworldx 91.72% lines / 79.26% branches / 86.63% functions
over 4761 statements; ratchet floors now 90/78/85 (combined 88) in CI.**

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
