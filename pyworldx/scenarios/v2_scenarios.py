"""v2 Scenario Suite (Phase 1 Task 6).

6 scenarios (+ 1 Nature variant) that stress-test the v2 architecture.
Each scenario exercises specific feedback loops that don't exist in v1.

All scenarios are Scenario factories that return Scenario objects
with appropriate active parameter_overrides and policy_events.
Parameter overrides are resolved strictly by ``apply_parameter_overrides``;
mechanisms that are not implemented are recorded in ``pending_levers``
rather than emitted as silently ignored override keys. Stock destruction
and anchored supply-multiplier ramps are implemented (engine stock events,
2026-12).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from pyworldx.scenarios.scenario import PolicyEvent, PolicyShape, Scenario

# ── Scenario 1: Carrington Event ──────────────────────────────────────


def carrington_event(
    destruction_year: float = 2030.0,
    ic_destruction_fraction: float = 0.5,
) -> Scenario:
    """50% instantaneous IC destruction → financial liquidity trap.

    Tests: re-industrialization prohibited by debt overhang.

    The IC destruction is a stock policy event applied once at
    ``destruction_year``; the two energy-disruption STEP events remain
    parameter/shared-auxiliary events.
    """
    # Relative time: destruction_year - 1900 (engine uses t=0→1900)
    t_event = float(destruction_year - 1900)
    return Scenario(
        name="carrington_event",
        description=(
            f"Carrington-class solar storm destroys "
            f"{ic_destruction_fraction * 100:.0f}% of Industrial Capital "
            f"instantaneously at year {destruction_year}. "
            "Tests financial liquidity trap and whether "
            "re-industrialization is possible under debt overhang."
        ),
        start_year=1900,
        end_year=2200,
        policy_events=[
            # Direct IC stock destruction (one-shot multiplicative event)
            PolicyEvent(
                target="IC",
                shape=PolicyShape.STEP,
                t_start=t_event,
                magnitude=ic_destruction_fraction,
                target_kind="stock",
                description=(
                    f"Instantaneous destruction of "
                    f"{ic_destruction_fraction * 100:.0f}% of industrial "
                    f"capital at year {destruction_year}"
                ),
            ),
            # Simulate EMP-induced grid destruction: 5-year energy supply disruption
            PolicyEvent(
                target="supply_multiplier_fossil",
                shape=PolicyShape.STEP,
                t_start=t_event,
                t_end=t_event + 5.0,
                magnitude=-0.7,
                description=(
                    f"70% fossil energy disruption from year {destruction_year} "
                    "for 5 years (EMP grid collapse proxy)"
                ),
            ),
            PolicyEvent(
                target="supply_multiplier_technology",
                shape=PolicyShape.STEP,
                t_start=t_event,
                t_end=t_event + 5.0,
                magnitude=-0.8,
                description="80% technology energy disruption (electronics-dependent systems destroyed)",
            ),
        ],
        tags=["v2", "carrington", "stock_destruction", "stress_test"],
    )


# ── Scenario 2: Minsky Moment ────────────────────────────────────────


def minsky_moment() -> Scenario:
    """Total Debt > ΣV_c → Investment Rate → 0, broad-front collapse.

    Tests: financial contagion via collateral value collapse.
    """
    return Scenario(
        name="minsky_moment",
        description=(
            "Orchestrated Minsky Moment: debt accumulation exceeds collateral "
            "value, triggering Investment Rate → 0 and broad-front collapse."
        ),
        start_year=1900,
        end_year=2200,
        parameter_overrides={
            # Accelerate debt accumulation
            "finance.interest_rate": 0.06,
            "finance.leverage_fraction": 0.2,
        },
        tags=["v2", "minsky", "stress_test"],
    )


# ── Scenario 2b: Minsky Moment (Nature variant) ──────────────────────


def minsky_nature() -> Scenario:
    """ESP → 0, AES drains IC → BeROI negative → industrial starvation.

    Tests: ecosystem collapse forcing artificial ecosystem services.
    """
    return Scenario(
        name="minsky_nature",
        description=(
            "Nature-variant Minsky Moment: Ecosystem Services Proxy (ESP) "
            "drops to zero, forcing Industrial Capital to fund Artificial "
            "Ecosystem Services (AES). BeROI goes negative, starving the "
            "industrial sector."
        ),
        start_year=1900,
        end_year=2200,
        tags=["v2", "minsky_nature", "stress_test"],
    )


# ── Scenario 3: Absolute Decoupling (Null Hypothesis) ────────────────


def absolute_decoupling() -> Scenario:
    """Null-hypothesis stress test for absolute decoupling.

    Implemented levers (verified by tests):
      1. ``capital.resource_elasticity = 0`` removes resource dependence in
         the Cobb-Douglas branch only. It has no effect in the six-sector
         standard run unless a human-capital provider enables that branch
         (the linear World3-03 output equation does not read it).
      2. ``resources.fcaor_min = resources.fcaor_max = 0.05`` clamps the
         computed fraction of capital allocated to resource extraction.
      3. Anchored policy ramps drive ``supply_multiplier_fossil`` 1→0 and
         ``supply_multiplier_sustainable`` 1→3 over 200 years (an energy
         supply stress proxy, not a full "unlimited energy" toggle).

    Remaining pending levers (moved to ``pending_levers``, not active):
    TNDS=0 for R&D, 100% phosphorus recycling at zero energy cost, and a
    65% energy-ceiling toggle. This scenario is a null-hypothesis stress
    test, not a complete thermodynamic proof.
    """
    return Scenario(
        name="absolute_decoupling",
        description=(
            "Null-hypothesis stress test: resource elasticity 0 in the "
            "Cobb-Douglas branch only, FCAOR clamped to 0.05, and anchored "
            "fossil/sustainable supply-multiplier ramps. Pending: TNDS=0, "
            "phosphorus recycling, and energy-ceiling toggle. Not a "
            "complete thermodynamic proof."
        ),
        start_year=1900,
        end_year=2200,
        parameter_overrides={
            # Zero resource dependence in the Cobb-Douglas branch only.
            "capital.resource_elasticity": 0.0,
            # Clamp FCAOR to 0.05.
            "resources.fcaor_min": 0.05,
            "resources.fcaor_max": 0.05,
        },
        policy_events=[
            # Ramp fossil supply to zero by 2100 (t=200) as an energy
            # ceiling stress proxy.
            PolicyEvent(
                target="supply_multiplier_fossil",
                shape=PolicyShape.RAMP,
                t_start=0.0,
                t_end=200.0,
                rate=-1.0 / 200.0,
                description="Ramp fossil supply multiplier to 0 over 200 years (energy ceiling disabled proxy)",
            ),
            # Complementary sustainable energy ramp.
            PolicyEvent(
                target="supply_multiplier_sustainable",
                shape=PolicyShape.RAMP,
                t_start=0.0,
                t_end=200.0,
                rate=2.0 / 200.0,
                description="Ramp sustainable energy multiplier to 3× over 200 years (unlimited clean energy)",
            ),
        ],
        pending_levers=[
            "capital.tnds_rnd = 0 (free R&D; no implemented lever)",
            "phosphorus.phosphorus_recycling_rate = 1.0 at zero energy cost (no implemented lever)",
            "energy_ceiling_fraction = 0.65 disabled (no implemented toggle; anchored ramps are only a proxy)",
        ],
        tags=["v2", "decoupling", "null_hypothesis"],
    )


# ── Scenario 4: AI Growth vs. Stagnation ─────────────────────────────


def ai_entropy_trap(
    ai_fraction: float = 0.06,
    ai_co2_intensity: float = 0.15,
    ai_ewaste: float = 3.5e-4,
) -> Scenario:
    """Conceptual AI-as-entropy-trap scenario (levers currently pending).

    ``CapitalSector`` and ``PollutionSector`` do not implement AI output
    allocation, AI CO2 intensity, or AI e-waste intensity. The former
    parameter override keys were silently skipped; they are now recorded
    as ``pending_levers`` instead of masquerading as active overrides.
    Running this scenario currently matches the baseline trajectory.
    The arguments are retained for API compatibility and record the
    intended lever values.
    """
    return Scenario(
        name="ai_entropy_trap",
        description=(
            "Conceptual AI growth/entropy-trap scenario. No active "
            "parameter overrides: AI output allocation, AI CO2 intensity, "
            "and AI e-waste intensity are pending (currently identical to "
            "baseline)."
        ),
        start_year=1900,
        end_year=2200,
        pending_levers=[
            f"capital.frac_io_ai_2050={ai_fraction} (no implemented AI allocation)",
            f"pollution.ai_co2_intensity={ai_co2_intensity} (no implemented AI emissions)",
            f"pollution.ai_ewaste_intensity={ai_ewaste} (no implemented e-waste generation)",
        ],
        tags=["v2", "ai", "entropy_trap", "pending"],
    )


# ── Scenario 5: Giant Leap / Energiewende ─────────────────────────────


def energiewende(
    fossil_phaseout_start: float = 2020.0,
    fossil_phaseout_end: float = 2060.0,
    ndi_target: float = 0.36,
) -> Scenario:
    """90% fossil phase-out 2020-2060 with Implementation Delay + Material Drag.

    Tests: Non-Discretionary Investment rises from 24% to 36% as massive
    capital reallocation is required for energy transition infrastructure.

    The phaseout is an anchored RAMP on ``supply_multiplier_fossil``
    (1.0 → 0.1) and ``supply_multiplier_sustainable`` (1.0 → 3.0). The
    engine seeds the neutral multipliers, anchors the ramps to their
    baseline, and the CentralRegistrar (when enabled) layers the policy
    factor on top of its physical allocation.
    """
    return Scenario(
        name="energiewende",
        description=(
            f"Giant Leap / Energiewende: 90% fossil phase-out between "
            f"{fossil_phaseout_start} and {fossil_phaseout_end}. "
            "Tests Implementation Delay + Material Drag. "
            f"NDI rises to {ndi_target * 100:.0f}%."
        ),
        start_year=1900,
        end_year=2200,
        policy_events=[
            # Ramp fossil supply multiplier from 1.0 → 0.1 over the phaseout window
            PolicyEvent(
                target="supply_multiplier_fossil",
                shape=PolicyShape.RAMP,
                t_start=float(fossil_phaseout_start - 1900),
                t_end=float(fossil_phaseout_end - 1900),
                rate=-0.9 / (fossil_phaseout_end - fossil_phaseout_start),
                description=(
                    f"Fossil phaseout: 90% reduction in fossil supply "
                    f"between {fossil_phaseout_start} and {fossil_phaseout_end}"
                ),
            ),
            # Ramp sustainable supply multiplier to compensate
            PolicyEvent(
                target="supply_multiplier_sustainable",
                shape=PolicyShape.RAMP,
                t_start=float(fossil_phaseout_start - 1900),
                t_end=float(fossil_phaseout_end - 1900),
                rate=2.0 / (fossil_phaseout_end - fossil_phaseout_start),
                description=(
                    f"Renewable scale-up: 2× sustainable supply multiplier "
                    f"between {fossil_phaseout_start} and {fossil_phaseout_end}"
                ),
            ),
        ],
        tags=["v2", "energiewende", "transition"],
    )


# ── Scenario 6: Contagious Disintegration (Lifeboating) ──────────────


def lifeboating(
    fpc_threshold: float = 230.0,
    debt_gdp_threshold: float = 1.5,
) -> Scenario:
    """Lifeboating when regional FPC < 230 or Debt/GDP > 150%.

    Overrides the actual ``regional_trade`` sector attributes. Active
    regions sever their trade flows (migration continues) and
    ``supply_multiplier_regional_trade`` drops to 0.5. There is no
    separate ``C_scale`` output/attribute in the current sector.
    """
    return Scenario(
        name="lifeboating",
        description=(
            "Contagious Disintegration / Lifeboating: when regional FPC "
            f"drops below {fpc_threshold} or Debt/GDP exceeds "
            f"{debt_gdp_threshold * 100:.0f}%, lifeboating activates, "
            "severing trade linkages while migration continues."
        ),
        start_year=1900,
        end_year=2200,
        parameter_overrides={
            "regional_trade.lifeboating_fpc_threshold": fpc_threshold,
            "regional_trade.debt_gdp_lifeboating_threshold": debt_gdp_threshold,
        },
        tags=["v2", "lifeboating", "contagion"],
    )


# ── Registry ──────────────────────────────────────────────────────────

V2_SCENARIOS: dict[str, Callable[..., Scenario]] = {
    "carrington_event": carrington_event,
    "minsky_moment": minsky_moment,
    "minsky_nature": minsky_nature,
    "absolute_decoupling": absolute_decoupling,
    "ai_entropy_trap": ai_entropy_trap,
    "energiewende": energiewende,
    "lifeboating": lifeboating,
}


def build_v2_scenario(name: str, **kwargs: Any) -> Scenario:
    """Build a v2 scenario by name.

    Raises KeyError if the scenario name is not recognized.
    """
    if name not in V2_SCENARIOS:
        available = ", ".join(sorted(V2_SCENARIOS.keys()))
        raise KeyError(f"Unknown v2 scenario '{name}'. Available: {available}")
    return V2_SCENARIOS[name](**kwargs)


def list_v2_scenarios() -> list[str]:
    """Return names of all available v2 scenarios."""
    return sorted(V2_SCENARIOS.keys())
