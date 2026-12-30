"""WS3 integration: six-sector pollution physics and preset behavior."""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.scenarios.scenario import Scenario, apply_parameter_overrides
from pyworldx.sectors.agriculture import AgricultureSector
from pyworldx.sectors.capital import CapitalSector
from pyworldx.sectors.pollution import _INITIAL_PPGR, PollutionSector
from pyworldx.sectors.population import PopulationSector
from pyworldx.sectors.resources import ResourcesSector
from pyworldx.sectors.welfare import WelfareSector


def _run_six(preset: str | None = None) -> object:
    sectors = [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
    ]
    if preset is not None:
        apply_parameter_overrides(Scenario.from_preset(preset), sectors)
    pollution = next(s for s in sectors if isinstance(s, PollutionSector))
    expected_pptd = 116.38 if preset == "nebel_2024" else 20.0
    assert pollution.pptd == pytest.approx(expected_pptd)
    return Engine(
        sectors=sectors,
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()


@pytest.fixture(scope="module")
def six_results() -> dict[str, object]:
    return {
        "world3": _run_six("world3_03"),
        "nebel": _run_six("nebel_2024"),
    }


def test_six_sector_standard_run_is_finite_and_nonflat(
    six_results: dict[str, object],
) -> None:
    result = six_results["world3"]
    assert len(result.time_index) == 201  # type: ignore[attr-defined]
    for name in (
        "POP",
        "industrial_output",
        "food_per_capita",
        "NR",
        "PPOL",
        "pollution_index",
        "PPDL3",
    ):
        arr = np.asarray(result.trajectories[name])  # type: ignore[attr-defined]
        assert arr.shape == (201,)
        assert np.all(np.isfinite(arr)), f"{name} has non-finite values"
        assert np.all(arr > 0), f"{name} has non-positive values"

    pop = np.asarray(result.trajectories["POP"])  # type: ignore[attr-defined]
    io = np.asarray(result.trajectories["industrial_output"])  # type: ignore[attr-defined]
    assert np.max(pop) > pop[0] * 2.0
    assert int(np.argmax(pop)) > 70  # peak after 1970
    assert np.max(io) > io[0] * 10.0
    assert int(np.argmax(io)) > 70


def test_standard_run_pollution_peaks_and_declines(
    six_results: dict[str, object],
) -> None:
    result = six_results["world3"]
    ppol = np.asarray(result.trajectories["PPOL"])  # type: ignore[attr-defined]
    ppolx = np.asarray(result.trajectories["pollution_index"])  # type: ignore[attr-defined]

    assert ppol[0] == pytest.approx(2.5e7, rel=0.01)
    peak_idx = int(np.argmax(ppol))
    assert 2030 <= 1900 + peak_idx <= 2065
    assert ppol[peak_idx] > 1.0e9
    assert ppol[-1] < 0.5 * ppol[peak_idx]
    assert ppolx[peak_idx] > 5.0
    assert ppolx[-1] < 0.5 * ppolx[peak_idx]


def test_delay_stages_start_at_baseline_generation(
    six_results: dict[str, object],
) -> None:
    result = six_results["world3"]
    for name in ("PPDL1", "PPDL2", "PPDL3"):
        arr = np.asarray(result.trajectories[name])  # type: ignore[attr-defined]
        assert arr[0] == pytest.approx(_INITIAL_PPGR, rel=1e-9)
        # No artificial zero-to-equilibrium ramp at startup.
        assert arr[1] == pytest.approx(_INITIAL_PPGR, rel=1e-2)


def test_nebel_preset_applies_pptd_and_changes_trajectory(
    six_results: dict[str, object],
) -> None:
    world3 = six_results["world3"]
    nebel = six_results["nebel"]
    w3_ppol = np.asarray(world3.trajectories["PPOL"])  # type: ignore[attr-defined]
    neb_ppol = np.asarray(nebel.trajectories["PPOL"])  # type: ignore[attr-defined]
    assert not np.allclose(w3_ppol, neb_ppol)
    assert np.max(np.abs(w3_ppol - neb_ppol)) > 1.0e8

    w3_ppolx = np.asarray(world3.trajectories["pollution_index"])  # type: ignore[attr-defined]
    neb_ppolx = np.asarray(nebel.trajectories["pollution_index"])  # type: ignore[attr-defined]
    # Longer PPTD plus Nebel's absorption parameter yields lower 2020 index
    # than the World3-03 default even though 2100 pollution is higher.
    assert neb_ppolx[120] < w3_ppolx[120]
    assert neb_ppol[-1] > w3_ppol[-1]
