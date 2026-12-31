"""Task E1: Phase 2 full-stack integration smoke tests.

These tests exercise the 16-sector ``make_phase2_sectors()`` stack. They are
integration smoke/contract checks, not a claim that the stack follows healthy
long-run World3-03 trajectories.

Known unresolved collapse (open for WS8/E6): in the current 16-sector sentinel
food and food per capita reach zero in 1916 and stay there, population falls
from 1.6e9 to about 7.1e4, ESP crosses below zero, and the balance auditor
reports failures. Keep the assertions below to finite/bounded/integration
invariants that hold despite that collapse; do not relax them into a healthy
trajectory claim.
"""

from __future__ import annotations

import numpy as np

from pyworldx.core.result import RunResult
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    CAPABILITY_PHOSPHORUS,
    detect_capabilities,
)
from tests._phase2_helpers import make_phase2_sectors


def test_all_phase2_sectors_integrate(phase2_result: RunResult) -> None:
    """200-year run with all Phase 2 sectors: no crash, no NaN, no Inf."""
    result = phase2_result
    assert len(result.time_index) == 201, (
        f"Expected 201 time points, got {len(result.time_index)}"
    )

    for name, traj in result.trajectories.items():
        arr = np.asarray(traj)
        assert not np.any(np.isnan(arr)), f"NaN in trajectory '{name}'"
        assert not np.any(np.isinf(arr)), f"Inf in trajectory '{name}'"


def test_phase2_key_trajectories_present(phase2_result: RunResult) -> None:
    """Core Phase 2 outputs must appear in result trajectories."""
    required = [
        "POP",
        "industrial_output",
        "food_per_capita",
        "temperature_anomaly",
        "radiative_forcing_ghg",  # emitted by climate.py
        "disease_death_rate",  # emitted by seir.py (D1)
        "tech_metals_availability",  # emitted by resources.py (C1)
        "soc_resilience_multiplier",  # emitted by phosphorus.py
    ]
    missing = [k for k in required if k not in phase2_result.trajectories]
    assert not missing, f"Missing trajectories: {missing}"


def test_phase2_stack_installs_all_provider_capabilities() -> None:
    """The full Phase 2 stack advertises each provider capability explicitly."""
    assert detect_capabilities(make_phase2_sectors()) == frozenset(
        {
            CAPABILITY_ENERGY_SUPPLY,
            CAPABILITY_HUMAN_CAPITAL,
            CAPABILITY_PHOSPHORUS,
        }
    )


def test_phase2_population_positive_throughout(phase2_result: RunResult) -> None:
    """POP must stay positive across the entire 200-year run."""
    pop = np.asarray(phase2_result.trajectories["POP"])
    assert np.all(pop > 0), f"POP went non-positive: min={pop.min():.2e}"


def test_phase2_nonnegative_physical_outputs(phase2_result: RunResult) -> None:
    """Basic physical outputs remain finite and non-negative (collapse noted)."""
    traj = phase2_result.trajectories
    for key in (
        "food",
        "food_per_capita",
        "PPOL",
        "PPDL1",
        "PPDL2",
        "PPDL3",
        "pollution_generation",
        "pollution_index",
    ):
        arr = np.asarray(traj[key], dtype=float)
        assert np.all(np.isfinite(arr)), f"non-finite values in {key}"
        assert np.all(arr >= 0.0), f"{key} went negative: min={arr.min():.3e}"

    industrial = np.asarray(traj["industrial_output"], dtype=float)
    assert np.all(industrial > 0.0), (
        f"industrial_output went non-positive: min={industrial.min():.3e}"
    )
    assert np.max(np.asarray(traj["food_per_capita"], dtype=float)) > 200.0
