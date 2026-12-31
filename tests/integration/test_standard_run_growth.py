"""Independent shape and scale checks for the World3-03 six-sector Standard Run.

These tests use the explicit ``world3_03`` preset (six sectors: five World3
sectors plus Welfare) and compare broad structure against the approximate
decadal ``World3ReferenceConnector`` trajectory. That connector is a
structural approximation, not empirical validation data, and is not Nebel et
al. (2024) empirical data. The thresholds below are deliberately broad shape
and scale guards, not calibration matches.

Known structural gaps retained and made visible here:

- Food per capita peaks earlier than the approximate reference (1982 vs 2010).
- Nonrenewable resource fraction remaining at 2100 is higher than the
  approximate reference (about 0.175 vs 0.03), while still showing substantial
  drawdown.
- Ecological footprint magnitude is roughly an order of magnitude above the
  approximate reference scale; only its direction, peak window, and
  rise-then-fall shape are checked, never magnitude agreement.

Exhaustive capability/provider matrix tests live in
``test_provider_composition.py``. This module ties the explicit W3-03 setup to
capability detection, registrar neutrality, and one partial-provider coupling.
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from data_pipeline.connectors.world3_reference import World3ReferenceConnector
from pyworldx.calibration.metrics import nrmsd_direct
from pyworldx.core.central_registrar import CentralRegistrar
from pyworldx.core.engine import Engine
from pyworldx.core.result import RunResult
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    CAPABILITY_PHOSPHORUS,
    detect_capabilities,
)
from pyworldx.sectors.energy_fossil import EnergyFossilSector
from pyworldx.sectors.energy_sustainable import EnergySustainableSector
from pyworldx.sectors.energy_technology import EnergyTechnologySector
from pyworldx.sectors.human_capital import HumanCapitalSector
from pyworldx.sectors.phosphorus import PhosphorusSector
from pyworldx.validation.world3_reference import (
    build_world3_validation_sectors,
)

_YEARS = np.arange(1900, 2101)

# Engine trajectory key -> (approximate reference name, broad direct-NRMSD
# ceiling for 1900-2100 annual comparison, reference-peak tolerance in years).
# ``None`` means shape-only: the ecological footprint reference scale differs
# substantially from the model. Peak tolerances are deliberately wide shape
# guards around the reference peak, not calibration bounds; they accommodate
# known structural timing gaps (for example food per capita peaks ~1982 in the
# model vs 2010 in the approximate reference).
_REFERENCE_CHECKS: dict[str, tuple[str, float | None, int]] = {
    "POP": ("population", 0.20, 25),
    "industrial_output": ("industrial_output", 0.80, 30),
    "food_per_capita": ("food_per_capita", 0.50, 40),
    "nr_fraction_remaining": ("nr_fraction_remaining", 0.60, 15),
    "pollution_index": ("pollution_index", 0.90, 35),
    "life_expectancy": ("life_expectancy", 0.50, 30),
    "human_welfare_index": ("human_welfare_index", 0.40, 25),
    "ecological_footprint": ("ecological_footprint", None, 35),
}

_OVERSHOOT_KEYS = (
    "POP",
    "industrial_output",
    "food_per_capita",
    "pollution_index",
    "life_expectancy",
    "human_welfare_index",
    "ecological_footprint",
)


def _w3_sectors() -> list[object]:
    """Build the explicit W3-03 six-sector model and check its preset."""
    sectors = build_world3_validation_sectors("world3_03")
    pollution = next(sector for sector in sectors if sector.name == "pollution")  # type: ignore[attr-defined]
    assert pollution.pptd == pytest.approx(20.0)  # type: ignore[attr-defined]
    return sectors


@pytest.fixture(scope="module")
def standard_run() -> RunResult:
    return Engine(
        sectors=_w3_sectors(),
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()


@pytest.fixture(scope="module")
def registrar_run() -> RunResult:
    return Engine(
        sectors=_w3_sectors(),
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
        central_registrar=CentralRegistrar(enabled=True),
    ).run()


def test_explicit_w3_03_preset_and_six_sector_capabilities() -> None:
    sectors = _w3_sectors()
    assert {sector.name for sector in sectors} == {  # type: ignore[attr-defined]
        "population",
        "capital",
        "agriculture",
        "resources",
        "pollution",
        "welfare",
    }
    # No energy, human-capital, or phosphorus provider is installed.
    assert detect_capabilities(sectors) == frozenset()


def test_standard_run_is_finite_on_all_recorded_outputs(
    standard_run: RunResult,
) -> None:
    assert len(standard_run.time_index) == 201
    for name, values in standard_run.trajectories.items():
        arr = np.asarray(values)
        assert np.all(np.isfinite(arr)), f"non-finite value in {name}"


def test_registrar_is_exactly_neutral_for_explicit_w3_03_setup(
    standard_run: RunResult,
    registrar_run: RunResult,
) -> None:
    assert set(registrar_run.trajectories) == set(standard_run.trajectories)
    for key in standard_run.trajectories:
        np.testing.assert_array_equal(
            np.asarray(registrar_run.trajectories[key]),
            np.asarray(standard_run.trajectories[key]),
            err_msg=f"Registrar changed W3-03 trajectory {key}",
        )


_PROVIDER_FAMILIES: list[tuple[str, frozenset[str], list[object]]] = [
    (
        "human_capital",
        frozenset({CAPABILITY_HUMAN_CAPITAL}),
        [HumanCapitalSector()],
    ),
    (
        "phosphorus",
        frozenset({CAPABILITY_PHOSPHORUS}),
        [PhosphorusSector()],
    ),
    (
        "energy_supply",
        frozenset({CAPABILITY_ENERGY_SUPPLY}),
        [
            EnergyFossilSector(),
            EnergySustainableSector(),
            EnergyTechnologySector(),
        ],
    ),
]


@pytest.mark.parametrize(
    ("label", "expected", "providers"),
    _PROVIDER_FAMILIES,
    ids=[family[0] for family in _PROVIDER_FAMILIES],
)
def test_partial_provider_composition_enables_only_installed_capability(
    label: str,
    expected: frozenset[str],
    providers: list[object],
) -> None:
    sectors = _w3_sectors() + providers
    assert label in {"human_capital", "phosphorus", "energy_supply"}
    assert detect_capabilities(sectors) == expected


def test_partial_human_capital_provider_changes_w3_03_output(
    standard_run: RunResult,
) -> None:
    sectors = _w3_sectors() + [HumanCapitalSector()]
    assert detect_capabilities(sectors) == frozenset({CAPABILITY_HUMAN_CAPITAL})
    result = Engine(
        sectors=sectors,
        master_dt=1.0,
        t_start=0.0,
        t_end=40.0,
    ).run()

    baseline_io = np.asarray(standard_run.trajectories["industrial_output"])[:41]
    coupled_io = np.asarray(result.trajectories["industrial_output"])
    assert np.all(np.isfinite(coupled_io))
    assert np.max(np.abs(coupled_io - baseline_io)) > 0.1 * np.max(
        np.abs(baseline_io)
    )
    assert coupled_io[-1] < baseline_io[-1]


def test_early_growth_through_1950(standard_run: RunResult) -> None:
    traj = standard_run.trajectories

    def at(key: str, year: int) -> float:
        return float(np.asarray(traj[key])[year - 1900])

    assert at("POP", 1950) > at("POP", 1900) * 1.5
    assert at("industrial_output", 1950) > at("industrial_output", 1900) * 3.0
    assert at("food_per_capita", 1950) > at("food_per_capita", 1900) * 1.25
    assert at("life_expectancy", 1950) > at("life_expectancy", 1900) + 8.0
    assert at("human_welfare_index", 1950) > at(
        "human_welfare_index", 1900
    ) * 1.5
    assert at("ecological_footprint", 1950) > at("ecological_footprint", 1900)


def test_overshoot_and_post_peak_decline_shape(standard_run: RunResult) -> None:
    traj = standard_run.trajectories
    for key in _OVERSHOOT_KEYS:
        arr = np.asarray(traj[key], dtype=float)
        peak_idx = int(np.argmax(arr))
        assert 0 < peak_idx < len(arr) - 1, f"{key} has no interior peak"
        assert arr[peak_idx] > arr[0], f"{key} never overshoots its start"
        assert arr[-1] < 0.6 * arr[peak_idx], (
            f"{key} does not decline meaningfully after its peak"
        )


def test_nonrenewable_resource_fraction_drawdown(
    standard_run: RunResult,
) -> None:
    nr = np.asarray(standard_run.trajectories["nr_fraction_remaining"])
    assert nr[0] == pytest.approx(1.0)
    assert np.all(np.diff(nr) <= 1e-9), "nr_fraction_remaining must not increase"
    assert nr[120] < 0.6, "less than 40% drawn down by 2020"
    assert nr[-1] < 0.25, "resource drawdown by 2100 is too small"
    assert nr[-1] > 0.0


def test_structural_approximate_reference_scale_and_peak_windows(
    standard_run: RunResult,
) -> None:
    connector = World3ReferenceConnector()
    traj = standard_run.trajectories
    for engine_key, (ref_name, ceiling, peak_tol) in _REFERENCE_CHECKS.items():
        reference = connector.fetch(ref_name)
        interpolated = connector.fetch_interpolated(ref_name, 1900, 2100)
        assert reference is not None and interpolated is not None
        model = pd.Series(
            np.asarray(traj[engine_key], dtype=float),
            index=_YEARS,
            name=ref_name,
        )
        score = nrmsd_direct(interpolated, model)
        assert np.isfinite(score)
        if ceiling is not None:
            assert score < ceiling, (
                f"{engine_key} direct structural NRMSD {score:.3f} "
                f"exceeds broad guard {ceiling:.2f}"
            )
        else:
            # Ecological footprint magnitude is not comparable (~11-16x
            # scale gap); ensure the comparison itself is finite only.
            assert score > 0.0

        model_peak_year = int(_YEARS[int(np.argmax(model.to_numpy()))])
        ref_peak_year = int(reference.index[int(np.argmax(reference.to_numpy()))])
        assert abs(model_peak_year - ref_peak_year) <= peak_tol, (
            f"{engine_key} peak year {model_peak_year} is outside the "
            f"broad +/-{peak_tol}y window around approximate reference peak "
            f"{ref_peak_year}"
        )
