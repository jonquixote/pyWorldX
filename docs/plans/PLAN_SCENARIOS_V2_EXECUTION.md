# Plan: make v2 scenarios executable (Carrington stock destruction, Energiewende ramp)

**Status: PLAN ONLY — awaiting approval. Core-engine change — highest
review bar of the follow-up plans; do after the data-pipeline plans.**

## Problem (verified)

- `PolicyEvent.apply(baseline_value, t)` (`scenarios/scenario.py:54`)
  only transforms a parameter value by STEP/RAMP/PULSE/CUSTOM. There is
  no mechanism to modify a **stock** at an event time.
- `carrington_event` (v2_scenarios) documents this itself: "Direct IC
  stock destruction requires engine-level stock modification (not yet
  supported by PolicyEvent). For now, this scenario documents the intent."
- `energiewende`: `PolicyShape.RAMP` exists and the scenario already
  builds RAMP events, but its docstring says full execution "requires a
  time-varying energy mix parameter" — the targeted parameters must be
  audited against what sectors actually expose as tunable parameters.
- Adjacent finding: `pyworldx/core/state.py::SimState` (immutable stock
  snapshot container) has **zero usages** outside its own module and 0%
  coverage — the engine runs on `RunContext.shared_state` dicts. Any
  stock-modification design must first decide SimState's role (adopt
  as the mutation vehicle, or delete as dead code — see
  `PLAN_COVERAGE_GAPS.md`).

## Goal

1. Engine-supported one-time stock destruction: a `PolicyEvent` (or a
   sibling `StockEvent` on `Scenario`) that at `t_start` scales a named
   stock by `(1 - fraction)` exactly once, recorded in provenance.
2. Energiewende executes end-to-end: its RAMP events target real,
   registered parameters that actually drive the energy mix in the
   simulation.

## Steps

1. **Audit (no code):** (a) how the engine applies `PolicyEvent`s today
   (which loop, where parameter overrides land, provenance recording);
   (b) whether `SimState` should be adopted (engine state snapshots)
   or deleted; (c) every parameter the Energiewende/Carrington events
   target vs the parameter registry sectors expose — produce a
   target-by-target table (exists / missing / wrong name).
2. **Red tests:** Carrington scenario execution reduces the IC stock by
   the stated fraction at the event year and not before/after (check
   stock trajectory via existing result structures); Energiewende
   fossil-share parameter follows the ramp between start/end years.
3. **Implement stock events minimally:** extend `PolicyEvent` with
   `target_kind: "parameter" | "stock"` (default parameter — fully
   backward compatible) + `fraction` field for stock events; engine
   applies stock events once when crossing `t_start` (track applied
   event ids in run state), through the same provenance path as
   parameter events. If step 1 shows `SimState` is the natural vehicle,
   apply via `SimState.updated(...)` and wire its first real usage;
   otherwise delete `state.py` in the coverage-gap plan and apply via
   the existing shared-state dict.
4. **Energiewende:** add/wire the missing time-varying mix parameter
   in the owning sector(s) if audit shows it's absent (smallest change:
   a parameter the RAMP already targets, registered the same way as
   neighbouring parameters); remove the docstring caveats that the
   implementation now satisfies.
5. **Verify:** new scenario execution tests, full core suite
   (`pytest tests/`), coverage on touched core modules, and a manual
   200-year smoke run of both scenarios recording IC/fossil-share
   trajectories vs the pre-change baselines (regression tests in
   `test_regression_baselines.py` must still pass or be updated with
   justification).

## Files touched (expected)

- `pyworldx/scenarios/scenario.py` — event model
- `pyworldx/core/engine.py` (or wherever events are applied) — application
- `pyworldx/scenarios/v2_scenarios.py` — scenario definitions/docstrings
- Possibly one sector module for the Energiewende parameter
- Tests: `tests/unit/test_scenarios.py` / `test_v2_scenarios.py` additions

## Risks / open questions

- **Engine semantics are load-bearing:** stock mutation timing
  (start-of-step vs end-of-step) changes trajectories. Step 1 must pin
  current event-application timing and the new tests must assert it.
- Backward compatibility: any serialized scenario/config using
  `PolicyEvent` must still load (`target_kind` default fills in).
- Scope guard: no new scenario *types* beyond making these two execute;
  no changes to existing scenarios' numerical results (regression
  baselines are the guardrail).
