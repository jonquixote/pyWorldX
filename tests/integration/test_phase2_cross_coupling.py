"""Task E3: Phase 2 cross-sector coupling integration tests.

These tests verify that the 16-sector stack really couples sectors (pollution
generation -> radiative forcing -> temperature, ecosystem degradation -> AES
costs, resource/agriculture inputs -> pollution, provider-gated outputs), not
just that trajectories stay finite.

Known unresolved collapse (open for WS8/E6): in the current 16-sector sentinel
food per capita hits zero in 1916, population falls from 1.6e9 to about 7.1e4,
ESP dips below zero, and pollution generation collapses after ~1905. The
climate and ecosystem dynamics asserted here therefore occur on an early
overshoot-and-collapse trajectory; they are honest coupling/bounds checks, not
evidence that the 16-sector model is healthy or calibrated.
"""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.result import RunResult
from pyworldx.sectors import ecosystem_services as ecosystem_config


def _traj(result: RunResult, key: str) -> np.ndarray:
    return np.asarray(result.trajectories[key], dtype=float)


def test_ghg_forcing_couples_to_pollution_and_temperature(phase2_result: RunResult) -> None:
    """Pollution generation drives GHG forcing; temperature follows with lag.

    Aerosol forcing is tiny in this stack (order 3e-3 W/m2), so the sign and
    timing of early warming are controlled by the GHG proxy. The run then cools
    after pollution generation collapses; that overshoot/decay is the current
    sentinel behavior, not a healthy baseline.
    """
    traj = phase2_result.trajectories
    years = np.asarray(phase2_result.time_index, dtype=float) + 1900.0
    rf = _traj(phase2_result, "radiative_forcing_ghg")
    temp = _traj(phase2_result, "temperature_anomaly")
    pollution_gen = _traj(phase2_result, "pollution_generation")
    heat_shock = _traj(phase2_result, "heat_shock_multiplier")
    climate_energy = _traj(phase2_result, "energy_demand_climate")
    aerosol = _traj(phase2_result, "aerosol_index")
    industrial = _traj(phase2_result, "industrial_output")

    assert "pollution_generation" in traj
    # From t>=1 forcing follows the sector's CO2 proxy exactly. At t=0 the
    # bootstrap ordering can record pollution_generation and climate forcing
    # independently (hash-seed dependent), so neither rf[0] nor the t=0
    # forcing/generation identity is pinned; only non-negativity is required.
    expected_rf = 5.35 * np.log(
        (280.0 + pollution_gen[1:] * 1e-6) / 280.0
    )
    np.testing.assert_allclose(rf[1:], expected_rf, rtol=1e-12, atol=1e-15)
    assert rf[0] >= 0.0

    rf_peak_idx = int(np.argmax(rf))
    temp_peak_idx = int(np.argmax(temp))
    assert 1 <= rf_peak_idx < 25
    assert rf[rf_peak_idx] > 0.1
    assert temp[0] == pytest.approx(0.0, abs=1e-15)
    assert np.all(temp >= 0.0)
    assert temp_peak_idx > rf_peak_idx, "temperature must lag GHG forcing"
    assert 1905 <= years[temp_peak_idx] <= 1920
    assert temp[temp_peak_idx] > 0.5
    # Forcing collapse drives late cooling in the sentinel run.
    assert temp[-1] < 0.1 * temp[temp_peak_idx]

    # Below the 2 C heat-shock threshold the multiplier stays neutral.
    assert np.max(temp) < 2.0
    np.testing.assert_allclose(heat_shock, 1.0, atol=1e-12)

    # Energy demand responds to temperature, aerosol stock responds to IO.
    np.testing.assert_allclose(climate_energy, np.abs(temp) * 1.0e10, rtol=1e-12)
    np.testing.assert_allclose(
        aerosol,
        1.0e-12 * industrial * 0.05,
        rtol=1e-12,
        atol=1e-15,
    )
    np.testing.assert_allclose(
        _traj(phase2_result, "radiative_forcing_aero"),
        aerosol,
        rtol=1e-12,
        atol=1e-15,
    )


def test_pollution_generation_responds_to_resource_and_agriculture_inputs(
    phase2_result: RunResult,
) -> None:
    """PPGR is coupled to NRUR and to agricultural inputs (AIPH * AL)."""
    pollution_gen = _traj(phase2_result, "pollution_generation")
    nrur = _traj(phase2_result, "nrur")
    aiph = _traj(phase2_result, "aiph")
    al = _traj(phase2_result, "AL")

    # From t>=1 the recorded generation is the canonical (PPGIO + PPGAO) sum
    # with PPGF=1 and neutral pollution_tech_mult.
    expected = np.maximum(nrur[1:], 0.0) * 0.02 * 0.1 * 10.0 + aiph[1:] * al[1:] * 0.001
    np.testing.assert_allclose(pollution_gen[1:], expected, rtol=1e-12, atol=1e-9)
    # Bootstrap ordering can leave the t=0 recorded generation at zero; from
    # t>=1 the coupling identity above is exact and generation is positive.
    assert pollution_gen[0] >= 0.0
    assert np.max(pollution_gen) > 1.0e7

    # Recorded pollution index is computed from the previous step's PPOL stock
    # when the engine records updated stocks alongside pre-update auxiliaries.
    ppol = _traj(phase2_result, "PPOL")
    pollution_index = _traj(phase2_result, "pollution_index")
    np.testing.assert_allclose(
        pollution_index[1:], ppol[:-1] / 1.36e8, rtol=1e-12, atol=1e-15
    )
    assert np.all(ppol > 0.0)
    for stage in ("PPDL1", "PPDL2", "PPDL3"):
        assert np.all(_traj(phase2_result, stage) > 0.0)


def test_ecosystem_degradation_drives_service_deficit_and_aes_cost(
    phase2_result: RunResult,
) -> None:
    """ESP decline couples to service deficit, TNDS_AES and energy demand."""
    esp = _traj(phase2_result, "ESP")
    esp_multiplier = _traj(phase2_result, "esp_multiplier")
    deficit = _traj(phase2_result, "service_deficit")
    tnds = _traj(phase2_result, "tnds_aes")
    aes_energy = _traj(phase2_result, "energy_demand_aes")

    # ESP is allowed to dip negative in the current collapse sentinel; the
    # exported multiplier is floored at zero. Auxiliaries are recorded one step
    # behind the updated stock (same engine recording convention as above).
    np.testing.assert_allclose(
        esp_multiplier[1:], np.maximum(esp[:-1], 0.0), rtol=1e-12, atol=1e-15
    )
    np.testing.assert_allclose(
        deficit[1:], np.maximum(1.0 - esp[:-1], 0.0), rtol=1e-12, atol=1e-12
    )
    assert np.all(deficit >= 0.0)
    assert np.max(deficit) > 0.5
    assert np.all(tnds >= 0.0)
    expected_tnds = ecosystem_config._C_AES * deficit ** ecosystem_config._AES_EXPONENT
    np.testing.assert_allclose(tnds, expected_tnds, rtol=1e-12, atol=1e-9)
    np.testing.assert_allclose(aes_energy, tnds, rtol=1e-12, atol=1e-9)
    assert np.max(tnds) > 0.0


def test_tech_metals_availability_bounded(phase2_result: RunResult) -> None:
    """tech_metals_availability stays in [0, 1] and actually varies."""
    avail = _traj(phase2_result, "tech_metals_availability")
    assert np.all(np.isfinite(avail))
    assert np.all(avail >= 0.0), f"tech_metals_availability < 0: min={avail.min():.4f}"
    assert np.all(avail <= 1.0), f"tech_metals_availability > 1: max={avail.max():.4f}"
    assert np.ptp(avail) > 0.01


def test_soc_resilience_bounded(phase2_result: RunResult) -> None:
    """soc_resilience_multiplier and phosphorus availability stay in [0, 1]."""
    soc = _traj(phase2_result, "soc_resilience_multiplier")
    phosphorus = _traj(phase2_result, "phosphorus_availability")
    for name, arr in (
        ("soc_resilience_multiplier", soc),
        ("phosphorus_availability", phosphorus),
    ):
        assert np.all(np.isfinite(arr))
        assert np.all(arr >= 0.0), f"{name} < 0: min={arr.min():.4f}"
        assert np.all(arr <= 1.0), f"{name} > 1: max={arr.max():.4f}"


def test_industrial_and_energy_outputs_positive(phase2_result: RunResult) -> None:
    """Industrial and provider energy outputs remain positive in the sentinel."""
    for key in (
        "industrial_output",
        "fossil_output",
        "sustainable_output",
        "technology_output",
    ):
        arr = _traj(phase2_result, key)
        assert np.all(np.isfinite(arr))
        assert np.all(arr > 0.0), f"{key} went non-positive: min={arr.min():.2e}"


def test_disease_and_labor_force_multipliers_bounded(phase2_result: RunResult) -> None:
    """SEIR outputs remain non-negative and the labor multiplier stays in [0, 1]."""
    infected = _traj(phase2_result, "infected_count")
    deaths = _traj(phase2_result, "disease_death_rate")
    labor_mult = _traj(phase2_result, "labor_force_multiplier")
    assert np.all(infected >= 0.0)
    assert np.all(deaths >= 0.0)
    assert np.all(np.isfinite(labor_mult))
    assert np.all(labor_mult >= 0.0)
    assert np.all(labor_mult <= 1.0)
    assert labor_mult[0] == pytest.approx(1.0)
