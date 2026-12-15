# Plan: make v2 scenarios executable (engine stock events, anchored ramps, registrar interaction)

**Status: PLAN ONLY — awaiting approval. REWORKED after independent
plan review (2026-12-15) with probe-verified evidence that the original
assumptions were wrong. Core-engine change — highest review bar; do
after the data-pipeline plans. Step 1 is a no-code audit whose outputs
decide the design; steps 2+ are sketched against that audit.**

## Problem (verified, probe-reproduced)

- `PolicyEvent.apply(baseline_value, t)` (`scenarios/scenario.py:50-81`)
  transforms a *parameter* value (STEP/RAMP/PULSE/CUSTOM). There is no
  stock-modification mechanism, and the engine's parameter applier
  signature `Callable[[dict[str,float],float],dict[str,float]]` is
  explicitly blocked from touching stocks
  (`engine.py:191-196`; invariant pinned by
  `TestPolicyNotAppliedToStocks`, `tests/unit/test_policy_exogenous.py:138`).
- **Carrington is a complete no-op today:** its
  `ic_destruction_fraction` is used only in the description text; the
  stock it intends to hit is named `"IC"` (`sectors/capital.py:161`).
- **Energiewende (and `absolute_decoupling`, same targets) are also
  no-ops**, for three compounding reasons (probe-verified):
  1. targets like `supply_multiplier_fossil` are never seeded into
     shared state (engine seeds only from `declares_writes`,
     `engine.py:146-149`); energy sectors only *read* the multiplier
     (`energy_fossil.py:94-104`);
  2. with `CentralRegistrar` enabled, `resolve()` rewrites multipliers
     to 1.0/allocation at step 1b (`engine.py:231-233`) — *after* the
     policy slot (0a) and *before* compute (3) — nullifying policies;
  3. RAMP `apply()` adds `rate*elapsed` to the *current* shared value
     each step with no reset/anchoring, so it compounds (probe: seeded
     0.0, rate −0.1 → `[0, 0, −0.1, −0.3, −0.6, −1.0]`, then −0.9/step
     forever after `t_end`).
- **There is no provenance path for policy events today:**
  `build_manifest(self.sectors)` (`engine.py:122`) is all the manifest
  gets; `RunManifest` has no policy/stock field and
  `scenario_name`/`scenario_hash` are never populated;
  `RunResult.scenario_metadata` has zero usages; `ScenarioRunResult`
  records only `parameter_overrides` (`runner.py:25,100-105`).
- `pyworldx/core/state.py::SimState` is dead code (zero usages outside
  its module, 0% coverage) whose docstring falsely claims the engine
  creates one per step. Engine state is two in-place-mutated dicts
  (`all_stocks`, `shared`); `SimState.updated()` wraps one dict.
- No serialization/persistence of `PolicyEvent`/`Scenario` exists
  (grep: no `asdict`/`from_dict`/JSON; only in-memory use + runner
  `ProcessPool` pickling) — backward-compat risk is pickle-by-value
  within a version, not stored files.

## Step 1 — audit + design decisions (no code; decision gate)

Produce a short audit note (appendix to this plan) answering, with
probe evidence:

1. **Provenance design:** engine stock-event log → new `RunManifest`
   field (preferred: manifest is the recorded artifact) vs runner
   post-attaching to `result.scenario_metadata`. Red test must assert
   `{target, t, before, after}` recorded.
2. **Engine hook:** new stock applier receiving `all_stocks` alongside
   the parameter applier in `build_policy_applier` /
   `_run_single_scenario` (`runner.py:45-55,91-99` — `runner.py` is a
   touched file). Narrow supersession of the no-stocks invariant:
   parameter applier stays blocked from stocks; stock applier acts
   only on `target_kind="stock"` events; unknown stock name fails
   loudly (unlike `apply_parameter_overrides`' silent skip).
3. **Once-only semantics:** `PolicyEvent` has no `id` and is unhashable
   (non-frozen dataclass) — track by **index** in the engine hook,
   owned per `run()` (not runner closure state: existing tests pass
   appliers directly to `Engine`, bypassing the runner). Crossing
   rule: `prev_t < t_start <= t`; first reflected trajectory index is
   the post-step recording at `t_event + master_dt`
   (`engine.py:352-356`) — red tests assert exact indices.
4. **Anchoring:** RAMP must anchor to the baseline captured at
   `t_start`, not compound on the current value. Decide mechanism
   (stateful applier capturing baseline on first eligible step).
   Existing RAMP tests in `test_policy_exogenous.py` reviewed for
   intentional semantic change.
5. **Registrar interaction decision tree** per Energiewende target:
   present in shared state? who writes/resets it? options: seed
   defaults into shared state / move policy application after
   registrar resolution / registrar respects a policy cap / fix
   anchoring only. Pick per-target with rationale; the three
   namespaces (calibration registry, constructor attrs mutated via
   silent-skip setattr, shared auxiliaries) must not be conflated.
6. **SimState decision:** default **delete** (dead code; adopting it
   for one mutation creates dual sources of truth short of a full
   engine refactor, which would be a separate plan). Also decide
   balance-audit visibility: the audit snapshot is taken after the
   policy slot (`engine.py:212`), so stock destruction would be
   invisible to the auditor unless the event log (item 1) is
   consulted/recorded there.
7. **Event model:** reuse `magnitude` as the destruction fraction for
   stock events (validate `[0,1]`) vs a new `fraction` field; if new
   fields are added (`target_kind: Literal["parameter","stock"]`),
   append them after `description` (positional constructions exist,
   e.g. `tests/unit/test_config.py:68`).

## Step 2 — red tests

- Carrington: IC stock trajectory drops by the fraction exactly at the
  crossing step (exact indices), unchanged before/after; provenance
  record present; unknown stock name → loud error.
- Energiewende: fossil multiplier follows anchored ramp (values at
  start/mid/end), including with `CentralRegistrar` enabled.
- `absolute_decoupling`: explicitly assert its (intended) new behaviour
  — it reuses `supply_multiplier_*` targets and will start executing
  once seeding/anchoring is fixed; this is expected change, not regression.
- Existing no-policy regression baselines
  (`tests/integration/test_regression_baselines.py`, Phase-1 sectors,
  no applier) unchanged — noted as a weak guardrail for this change.

## Step 3 — implement (per audit decisions)

Engine stock hook + runner wiring + manifest/provenance field +
anchoring fix in the applier; scenario definitions updated
(Carrington wires `ic_destruction_fraction` → stock event on `"IC"`;
stale docstring caveats removed only where behavior now matches).
Dynamic baseline for comparisons: same run with `policy_applier=None`
(no stored v2 baselines exist).

## Files touched (expected)

- `pyworldx/scenarios/scenario.py` — event model
- `pyworldx/core/engine.py` — stock hook, once-only tracking, anchoring
- `pyworldx/scenarios/runner.py` — applier wiring
- `pyworldx/observability/manifest.py` — provenance field
- Conditionally: `pyworldx/core/central_registrar.py`, energy sector
  seeding (per audit step 1.5); `pyworldx/core/state.py` deletion
  (per audit step 6, coordinated with `PLAN_COVERAGE_GAPS.md`)
- `docs/STATUS-2026-12-15.md` — Energiewende wording correction (done
  in the plan-fix commit)
- Tests: `tests/integration/test_v2_scenarios.py`,
  `tests/unit/test_policy_exogenous.py` (note: there is no
  `tests/unit/test_v2_scenarios.py`)

## Risks / open questions

- Making no-op scenarios execute *is* a numerical change by design;
  the scope guard is "no-policy fixtures unchanged," not "all existing
  scenario outputs unchanged."
- RAMP anchoring change may alter existing RAMP scenario trajectories
  (`absolute_decoupling`, others) — every affected test must be
  reviewed as intentional-change vs regression, not blanket-updated.
- Stock-event timing (pre/post-step) interacts with recording indices
  and the balance audit — pinned by the step-2 tests, not by intuition.
