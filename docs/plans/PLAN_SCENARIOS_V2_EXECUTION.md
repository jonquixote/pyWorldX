# Plan: make v2 scenarios executable (engine stock events, anchored ramps, registrar interaction)

**Status: STEPS 2–3 COMPLETE AND MERGED in PR #13
(`1192195`, 2026-12-19). Stock events, anchored ramps, and registrar
interaction implemented per step-1 audit decisions; strict-mypy CI fix
in `19a0141`. Full suite 1524 passed, 1 skipped, 20 deselected.**

Original draft REWORKED after independent plan review (2026-12-15)
with probe-verified evidence that the original assumptions were wrong.
Core-engine change — highest review bar; do after the data-pipeline
plans.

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
   loudly (matching the later WS5 strict behavior of
   `apply_parameter_overrides`, which raises on unresolved keys).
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

---

## Appendix — Step 1 audit record (2026-12-18, probe-verified)

No code changed. All probes ran against `main` @ `270c671` with the
project Python 3.14 venv; scenario runs used the Phase-1 sector list
(Population, Capital, Agriculture, Resources, Pollution, energy
fossil/sustainable/technology) with `master_dt=1.0` and `t_start=0.0`.
Time is relative to 1900 (`Carrington 2030 → t=130`, `Energiewende
2020–2060 → t=120–160`).

### Audit corrections to the draft plan

- Existing pure `PolicyEvent.apply` RAMP test is in
  `tests/unit/test_scenarios.py:30-36` (not `test_policy_exogenous.py`);
  `test_policy_exogenous.py` only has a `build_policy_applier` CUSTOM
  test. There is **no** existing engine-level RAMP value test; the v2
  integration tests only assert "no crash / no NaN". Any value tests
  added in step 2 are new pinning tests.
- **Not only RAMP compounds.** Probe (stub sector whose `aux_var` is
  written back unchanged, target seeded at 0.0): STEP `t_start=1,
  t_end=3, magnitude=10` gave `[0, 0, 10, 20, 30, 30, 30]` (accumulates
  while active, then sticks at 30 after expiry); PULSE identical; RAMP
  `t_start=0, t_end=3, rate=1` gave `[0, 0, 1, 3, 6, 9, 12]` (quadratic
  and keeps growing after `t_end`). The anchoring fix must cover
  STEP/PULSE/RAMP (all shapes that transform a baseline), not RAMP
  alone.
- `stocks_before` is snapshotted at `engine.py:212` **after** the
  policy slot, and stock events would be applied in that slot; the
  first trajectory row reflecting a stock event at step `t` is the
  post-step row at `t + master_dt` (verified with a STEP event at
  `t=2`: first changed row is index 3, time 3). Because RK4 integrates
  during that step, the row at `t_event + dt` includes one step of
  post-destruction flows, so an exact "half the previous value"
  assertion needs a zero-flow stub stock; the Carrington sector test
  must allow the integration increment.

### 1. Provenance design — manifest, not `result.scenario_metadata`

Probe/inspection: `RunManifest` (`observability/manifest.py`) has no
policy/stock field; `to_dict()` omits any event data; `build_manifest`
is called as `build_manifest(self.sectors)` (`engine.py:122`);
`scenario_name`/`scenario_hash` are never populated by the engine or
runner; `RunResult.scenario_metadata` has zero readers/writers in
`pyworldx/` and `tests/`; `ScenarioRunResult` records only name,
overrides, tags (`runner.py:20-26`).

**Decision:** the engine keeps the stock-event log and writes it to a
new `RunManifest.stock_events: list[dict[str, Any]] = []` field,
included in `to_dict()` as `"stock_events"`. Each applied event appends
exactly `{"target": str, "t": float, "before": float, "after": float}`,
where `t` is the engine policy-slot step time (equals `event.t_start`
for aligned events such as Carrington). `RunResult.provenance` is the
manifest dict, so the red test asserts
`result.provenance["stock_events"] == [{"target": ..., "t": ...,
"before": ..., "after": ...}]`. Rejected: runner post-attaching to
`result.scenario_metadata` (second provenance channel, manifest would
still claim full reproducibility). `scenario_name`/`scenario_hash`
population is noted as a separate identity gap; if filled later it
should flow into `build_manifest`, not into `scenario_metadata`.

### 2. Engine hook — separate stock applier; parameter applier invariant stays

Probes/reading: parameter `policy_applier` output is filtered by
`engine.py:194-196` (`if k in shared and k not in all_stocks`), so
setting `values["IC"]=1.0` does not change `IC`
(`[2.1e11, 2.18e11, 2.25e11]`); unknown keys are silently dropped (not
in `shared`). `TestPolicyNotAppliedToStocks` pins this.

**Decision:** add a separate `stock_applier` Engine constructor arg
alongside `policy_applier`; `build_policy_applier` keeps its current
signature/behavior for parameter/shared events and a new
`build_stock_applier` (runner wiring in `_run_single_scenario`) builds
the stock hook. The stock hook receives `all_stocks` and `shared` (or
returns new Quantity values that the engine writes to both — stocks are
mirrored in `shared` at `engine.py:151-153`, so both views must be
updated), acts **only** on events with `target_kind="stock"`, and fails
loudly with `KeyError` naming the missing stock when a target is not in
`all_stocks` (no silent skip). The parameter applier remains blocked
from stocks (existing invariant test unchanged). Applied event indices
are engine-owned per `run()`.

### 3. Once-only semantics — by index, engine-owned, crossing rule

Probe: `PolicyEvent` is a non-frozen dataclass (hash raises
`TypeError: unhashable type: 'PolicyEvent'`) and has no `id` field.
**Decision:** identify events by their index in `scenario.policy_events`
(including across parameter/stock interleaving). Engine `run()`
initializes `applied_stock_event_indices: set[int] = set()`; the stock
applier returns applied `event_index` plus mutation records and the
engine adds the indices to the set (a per-run set, so running the same
Engine twice reruns events and direct Engine tests need no runner
closure state). Eligibility uses `prev_t < event.t_start <= t` with
`prev_t = t - master_dt` at the top of each master step (for the first
step `prev_t = t_start_engine - master_dt`); with the applied-index set
as an idempotence guard. An event at `t_start=2.0`, `dt=1` applies in
slot `t=2.0` before integration and first appears in the recorded row
at index 3 (`t=3.0 = t_event + master_dt`). Fractional `t_start=2.5`
first satisfies crossing at slot `t=3.0` and first appears at row
`t=4.0`. Events with `t_start >= t_end` never cross within the run and
are never applied (same effective boundary as today's parameter slot).

### 4. Anchoring — stateful applier captures baselines before mutation

Probe (stub target seeded 0.0): RAMP `t_start=1, t_end=5, rate=-0.1`
gave `[0, 0, -0.1, -0.3, -0.6, -1.0]` through `t=5`, and with
`t_end=3` kept subtracting `-0.2` every step after expiry
(`[0, 0, -0.1, -0.3, -0.5, -0.7]`). STEP/PULSE probe in corrections
above. Cause: applier input is the already-mutated shared value.

**Decision:** evaluate each event against its captured baseline rather
than the incoming current value: `baseline + shape_offset(t)` (STEP
`mag` while active/0 after `t_end`; RAMP `rate * min(elapsed,
t_end - t_start)`; PULSE same as STEP; CUSTOM receives the captured
baseline). Capture baseline per event **on the first policy-slot call
of a run (`t = t_start` engine time), before the first registrar
resolution**, not on the event's first eligible step — important for
`Energiewende` (`t_start=120`) with `CentralRegistrar` active: the
registrar has overwritten `supply_multiplier_*` many times before
`t=120`, so first-eligible capture would record ~0.59 instead of the
seeded 1.0 (probe below shows registrar writes `[0.0, 0.0002, 0.0178,
0.1805, 0.5928]`). Baselines are per-run state in the applier produced
by `build_policy_applier` (fresh applier per `_run_single_scenario`
run). `Scenario.apply_policies`/`PolicyEvent.apply(baseline, t)` remain
the pure transformation used by existing unit tests; the v2
integration helper should switch from passing `scenario.apply_policies`
directly to `build_policy_applier(scenario)` (plus stock applier) so
direct-engine tests exercise the anchored applier. After `t_end`, STEP/
PULSE reset to baseline; RAMP holds its final offset; nothing stays
mutated after expiry.

### 5. Registrar interaction — per-target decision tree

Scenario targets (probe `build_v2_scenario`):

| target | events (defaults) | seeded in shared? | who writes/resets? | decision |
|---|---|---|---|---|
| `supply_multiplier_fossil` | Energiewende RAMP `t=120→160, rate=-0.0225` (1.0→0.1); absolute_decoupling RAMP `0→200, -0.005` (1.0→0.0); Carrington STEP `t=130→135, -0.7` (1.0→0.3 for 5y) | no — not in any `declares_writes` (`EnergyFossilSector.declares_writes()` = `fossil_capital, fossil_output, fossil_eroi, energy_demand_fossil, fossil_sector_investment`); only `shared` key appears at 1b when `CentralRegistrar` is enabled, because demand key `energy_demand_fossil` maps to suffix `fossil` | without registrar: nobody; with registrar: `CentralRegistrar.resolve()` writes allocation/1.0 every step at 1b (observed values `0.0, 0.0002, 0.0178, 0.1805, 0.5928` under ceiling breach) | seed default `Quantity(1.0)`; anchor RAMP/STEP; **registrar respects active policy as a multiplicative factor** (allocation × policy factor); fix anchoring |
| `supply_multiplier_sustainable` | Energiewende RAMP `t=120→160, rate=0.05` (1.0→3.0); absolute_decoupling RAMP `0→200, 0.01` (1.0→3.0) | same: absent; appears via `energy_demand_sustainable` → suffix `sustainable` when registrar enabled | only registrar writes at 1b (observed same allocation values) | seed 1.0; anchor; registrar multiplies allocation by policy factor (factor may exceed 1.0 — a cap at 1.0 would defeat the 3× scale-up intent); no policy-after-registrar |
| `supply_multiplier_technology` | Carrington STEP `t=130→135, -0.8` (1.0→0.2 for 5y) | same: absent; appears via `energy_demand_technology` → suffix `technology` when registrar enabled | only registrar writes at 1b | seed 1.0; anchor STEP; registrar multiplies allocation by policy factor |

Evidence that these targets are complete no-ops today: with
`CentralRegistrar` disabled, unique observed multipliers were `[]` for
all three targets (`inputs.get(..., 1.0)` always default) and
Energiewende/absolute_decoupling/Carrington trajectories were
bit-identical to a no-policy run. With `CentralRegistrar(enabled=True)`,
policy-applied runs were still bit-identical to no-policy runs on every
trajectory (`differing trajectories: 0` for Energiewende and
absolute_decoupling; Carrington `IC` identical too) because the 1b
resolve overwrites the 0a policy value before step-3 compute.

**Rejected options:** (a) *fix anchoring only* — leaves keys absent
without registrar and overwritten with registrar, so scenarios remain
no-ops; (b) *move policy application after registrar resolution* —
would discard the ceiling allocation (can't multiply), would put
sub-stepped sectors' policy visibility out of order (0a currently
precedes 1a), and would still need a separate baseline for factors >1;
(c) *seed defaults alone* — fixes only the no-registrar path. Keeping
the registrar's resolve as the physical supply allocation and layering
an anchored policy factor multiplicatively preserves ceiling behavior
and both reduction (`fossil`, `technology`) and scale-up (`sustainable`)
intents. Registrar reads only demand keys it discovers
(`energy_demand_*`); matching seeding must use the shared-key namespace
`supply_multiplier_<suffix>`, not `sector.name` (`energy_fossil` ≠
`fossil`). `CentralRegistrar(enabled=False)` returns before writing,
so with seeded defaults the policy path works unchanged there.

**Namespace boundaries (do not conflate):** calibration/preset values
(in `presets.py` and `Scenario.parameter_overrides` delivered via the
`sector_factory` callable), constructor attrs mutated in place by
`apply_parameter_overrides` (strict by default: unknown sector/attribute
raises `OverrideApplicationError`; optional `strict=False` returns a
structured `OverrideReport`), and shared auxiliaries written
by sectors/registrar/policy events are three separate namespaces.
`supply_multiplier_*` belong to the third: no sector constructor has
such an attribute; never route them through `apply_parameter_overrides`.
Related probe (not an Energiewende target, recorded for ordering):
`pollution_control_push` targets `pollution_index`, which *is* a
declared write recomputed by `PollutionSector` in step 3; at 0a the STEP
changes shared transiently, sub-stepped sectors see it for that step
(`P1`/`POP` diverge at row 51), then the pollution sector overwrites
the boundary value (recorded `pollution_index` matches to ~1e-12 until
propagation). Leaving that pre-existing behavior untouched is outside
this plan's stock/multiplier scope.

### 6. SimState — delete; balance audit stays integration-only + manifest log

Probe: `SimState` has zero imports/references outside
`pyworldx/core/state.py` (grep over `pyworldx/`, `tests/`,
`data_pipeline/`) and 0% coverage; engine state is `all_stocks` +
`shared` dicts mutated in place, so adopting `SimState` would create a
third representation. **Decision:** delete `pyworldx/core/state.py`
(and its stale docstring claim) in step 3; no adopting wrapper.
Balance audit: keep `stocks_before` snapshot **after** the policy/
stock-exogenous slots (current `engine.py:212`), so the auditor
measures only integration-step conservation and never reports a
policy stock destruction as an unexplained residual; provenance is the
`RunManifest.stock_events` log from item 1, not a fabricated flow in
`BalanceAuditor`. Note `CapitalSector.metadata()["conservation_groups"]
== []` (audited groups today are population/resource/GHG etc.), so IC
destruction is outside current balance groups anyway; this decision
keeps future stock events on audited stocks safe. If external-flow
auditing is ever wanted it should be a separate design, not inferred
from integration residuals.

### 7. Event model — `target_kind` appended, reuse `magnitude` as fraction

Probe: `PolicyEvent` fields are `target, shape, t_start, t_end,
magnitude, rate, custom_fn, description`; existing constructions pass
only two positional args (`PolicyEvent("x", PolicyShape.STEP,
t_start=..., magnitude=...)`, e.g. `tests/unit/test_config.py:68`,
`test_policy_exogenous.py:160`, `test_scenarios.py:16`). **Decision:**
append `target_kind: Literal["parameter", "stock"] = "parameter"` after
`description` (positional compatibility preserved; default keeps all
existing events parameter-path). Reuse `magnitude` as the destruction
fraction for stock events (no new `fraction` field); validate for
`target_kind="stock"` that `shape` is `STEP` or `PULSE`, `t_end is
None`, and `0.0 <= magnitude <= 1.0`, raising `ValueError` otherwise
(no stock RAMP/CUSTOM semantics until needed). Semantics at crossing:
`after = before * (1.0 - magnitude)` applied once; `PolicyEvent.apply`
is the parameter-path transform and must not be used for stock events
(parameter applier filters by `target_kind == "parameter"`). Carrington
will add a stock event `target="IC"`, `target_kind="stock"`,
`shape=STEP`, `t_start=float(destruction_year - 1900)`,
`magnitude=ic_destruction_fraction`, `t_end=None`, keeping its two
energy-disruption STEP events as parameter-kind shared-auxiliary
events. Stock mutation writes the same `Quantity(after, unit)` into
both `all_stocks[target]` and `shared[target]` and logs
`{target, t, before, after}`.

### Files touched addendum

- `pyworldx/core/state.py` — delete (item 6)
- `pyworldx/scenarios/scenario.py` — `target_kind`, stock validation,
  anchored `build_policy_applier`/new `build_stock_applier` (runner.py
  currently owns `build_policy_applier`; it moves or is re-exported)
- `pyworldx/observability/manifest.py` — `stock_events` field +
  `to_dict()`
- Tests: `tests/integration/test_v2_scenarios.py` (use
  `build_policy_applier`/stock applier; exact timing with zero-flow
  stub; IC discontinuity/integration increment), `tests/unit/
  test_policy_exogenous.py` (new anchored STEP/PULSE/RAMP engine value
  tests, registrar interaction) — note the plan's earlier reference to
  RAMP tests there was a typo; pure RAMP test lives in
  `tests/unit/test_scenarios.py` and stays valid.

---

## Appendix — Step 2–3 implementation record (2026-12-19)

Commit `244ab25` on `agent/scenarios-v2-steps23`. All step-1 audit
decisions implemented as recorded. Full suite: 1524 passed, 1 skipped,
20 deselected (baseline 1488 + 36 new). Pre-existing mypy errors in
`engine.py` unchanged (3 errors, none in new code).

### What was implemented

**Event model (`scenario.py`):**
- `target_kind: Literal["parameter", "stock"] = "parameter"` appended
  after `description` (positional compatibility preserved).
- `__post_init__` validates stock events: STEP/PULSE only, `t_end=None`,
  `0.0 <= magnitude <= 1.0`.
- `PolicyEvent.apply()` raises `ValueError` if called on a stock event.
- `Scenario.apply_policies()` skips stock events (parameter-path only).

**Anchored parameter applier (`runner.py`):**
- `build_policy_applier` captures per-event baselines on the first
  policy-slot call (engine `t_start`), before registrar resolution.
- STEP/PULSE/RAMP evaluated as `baseline + shape_offset(t)` — no
  compounding on the current shared value.
- Multiple events on the same target sum their offsets.
- Returned callable exposes `policy_targets: frozenset[str]` attribute.

**Stock applier (`runner.py`):**
- `build_stock_applier` identifies events by index in
  `scenario.policy_events`.
- Crossing rule: `prev_t < event.t_start <= t`; once-per-event by index.
- Mutates `all_stocks` in place; returns `{target, t, before, after}`
  records and the updated applied-index set.
- Unknown stock name raises `KeyError` (loud failure, not silent skip).

**Engine (`engine.py`):**
- `StockApplier` type alias and `stock_applier` constructor parameter.
- Seeds neutral `Quantity(1.0, "dimensionless")` for policy targets
  starting with `supply_multiplier_`.
- Stock hook at slot 0a' (after parameter policy, before exogenous).
- `manifest.stock_events.extend(records)` for provenance.
- Passes `policy_targets` to `CentralRegistrar.resolve()`.

**CentralRegistrar (`central_registrar.py`):**
- `resolve()` accepts `policy_targets: Collection[str] = ()`.
- For keys in `policy_targets`, the shared value (set by the policy slot)
  is treated as a multiplicative factor layered on the physical
  allocation. Factor may exceed 1.0 (sustainable scale-up intent).
- `_policy_factor()` static helper; keys not in `policy_targets` return
  1.0 (backward compatible).

**Manifest (`manifest.py`):**
- `stock_events: list[dict[str, Any]] = field(default_factory=list)`
  field; included in `to_dict()` as `"stock_events"`.

**Scenarios (`v2_scenarios.py`):**
- Carrington: stock event `target="IC"`, `target_kind="stock"`,
  `shape=STEP`, `t_start=float(destruction_year - 1900)`,
  `magnitude=ic_destruction_fraction`, `t_end=None`. Two energy-disruption
  STEP events remain parameter-kind.
- Energiewende/AbsoluteDecoupling: docstrings updated to reflect
  implemented behavior (anchored ramps, registrar layering).

**Runner (`runner.py`):**
- `_run_single_scenario` wires both `build_policy_applier` and
  `build_stock_applier`.

**Tests:**
- `tests/integration/test_v2_scenarios.py`: stock timing (exact indices,
  fractional starts, unknown stocks, multiple events), Carrington IC
  destruction + provenance, Energiewende anchored ramps + registrar
  layering, AbsoluteDecoupling anchored multipliers.
- `tests/unit/test_policy_exogenous.py`: anchored STEP/PULSE/RAMP
  no-compounding, baseline capture, multiple events sum offsets,
  PolicyEvent stock validation, CentralRegistrar policy factor
  multiplication + backward compatibility.

### Step-1 audit decisions honored

All seven audit decisions (provenance, engine hook, once-only semantics,
anchoring, registrar interaction, SimState deletion, event model) were
implemented exactly as recorded. The `SimState` deletion was already
done in the coverage-gaps branch (`729da6e`); the stale docstring in
`core/__init__.py` was fixed in the coverage review follow-up (`38ef4aa`).

### Deferred

- Step 6 (`scenarios/runner.py` coverage tests) remains deferred to a
  future coverage batch; the runner wiring is now exercised by the new
  integration tests.
