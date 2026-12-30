"""Scenario wiring: strict parameter overrides, resolution, and execution."""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.scenarios.runner import (
    build_policy_applier,
    build_stock_applier,
)
from pyworldx.scenarios.scenario import (
    BUILTIN_SCENARIOS,
    OverrideApplicationError,
    Scenario,
    apply_parameter_overrides,
)
from pyworldx.scenarios.v2_scenarios import (
    V2_SCENARIOS,
    absolute_decoupling,
    ai_entropy_trap,
    minsky_moment,
)
from pyworldx.sectors.agriculture import AgricultureSector
from pyworldx.sectors.capital import CapitalSector
from pyworldx.sectors.climate import ClimateSector
from pyworldx.sectors.energy_fossil import EnergyFossilSector
from pyworldx.sectors.energy_sustainable import EnergySustainableSector
from pyworldx.sectors.energy_technology import EnergyTechnologySector
from pyworldx.sectors.finance import FinanceSector
from pyworldx.sectors.human_capital import HumanCapitalSector
from pyworldx.sectors.phosphorus import PhosphorusSector
from pyworldx.sectors.pollution import PollutionSector
from pyworldx.sectors.population import PopulationSector
from pyworldx.sectors.regional_trade import RegionalTradeSector
from pyworldx.sectors.resources import ResourcesSector
from pyworldx.sectors.welfare import WelfareSector
from pyworldx.sectors.wiliam.economy import WiliamEconomySector


def _all_sectors() -> list[object]:
    return [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
        FinanceSector(),
        RegionalTradeSector(),
        WiliamEconomySector(),
        ClimateSector(),
        EnergyFossilSector(),
        EnergySustainableSector(),
        EnergyTechnologySector(),
        PhosphorusSector(),
        HumanCapitalSector(),
    ]


def _six_sectors() -> list[object]:
    return [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
    ]


def test_parameter_overrides_mutate_sector() -> None:
    """absolute_decoupling applies resource_elasticity and FCAOR bounds."""
    scen = absolute_decoupling()
    cap = CapitalSector()
    res = ResourcesSector()
    original = cap.resource_elasticity
    report = apply_parameter_overrides(scen, [cap, res])
    assert report.ok
    assert cap.resource_elasticity == 0.0
    assert original != 0.0  # sanity: default is non-zero
    assert res.fcaor_min == pytest.approx(0.05)
    assert res.fcaor_max == pytest.approx(0.05)


def test_parameter_overrides_reject_unknown_sector() -> None:
    """Overrides for unknown sectors fail loudly."""
    scen = Scenario(
        name="test",
        description="",
        start_year=1900,
        end_year=2100,
        parameter_overrides={"nonexistent.attr": 1.0},
    )
    with pytest.raises(OverrideApplicationError, match="unknown sector"):
        apply_parameter_overrides(scen, [CapitalSector()])


def test_partial_sector_application_requires_non_strict_mode() -> None:
    scen = absolute_decoupling()
    cap = CapitalSector()
    with pytest.raises(OverrideApplicationError):
        apply_parameter_overrides(scen, [cap])
    assert cap.resource_elasticity != 0.0  # strict failure is atomic

    report = apply_parameter_overrides(scen, [cap], strict=False)
    assert cap.resource_elasticity == 0.0
    assert not report.ok
    assert report.missing_keys == [
        "resources.fcaor_min",
        "resources.fcaor_max",
    ]


def test_every_builtin_and_v2_override_key_resolves() -> None:
    """All active override keys target real sector attributes."""
    for label, registry in (
        ("builtin", BUILTIN_SCENARIOS),
        ("v2", V2_SCENARIOS),
    ):
        for name, factory in registry.items():
            scenario = factory()
            sectors = _all_sectors()
            report = apply_parameter_overrides(scenario, sectors)
            assert report.ok, f"{label}:{name}: {report.missing_keys}"
            by_name = {s.name: s for s in sectors}  # type: ignore[attr-defined]
            for key, value in scenario.parameter_overrides.items():
                sector_name, attr = key.split(".", 1)
                assigned = getattr(by_name[sector_name], attr)
                assert assigned == pytest.approx(value), (
                    f"{label}:{name}: {key} not applied"
                )


def test_pending_scenarios_do_not_carry_fake_overrides() -> None:
    ag = BUILTIN_SCENARIOS["agricultural_efficiency_push"]()
    ai = ai_entropy_trap()
    for scenario in (ag, ai):
        assert scenario.parameter_overrides == {}
        assert len(scenario.pending_levers) > 0


def test_absolute_decoupling_clamps_fcaor_and_changes_trajectory() -> None:
    baseline = Engine(
        sectors=_six_sectors(),
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()

    scenario = absolute_decoupling()
    sectors = _six_sectors()
    apply_parameter_overrides(scenario, sectors)
    resources = next(s for s in sectors if s.name == "resources")
    assert resources.fcaor_min == pytest.approx(0.05)
    assert resources.fcaor_max == pytest.approx(0.05)

    scenario_result = Engine(
        sectors=sectors,
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
        policy_applier=build_policy_applier(scenario),
        stock_applier=build_stock_applier(scenario),
    ).run()

    base_fcaor = np.asarray(baseline.trajectories["fcaor"])
    scen_fcaor = np.asarray(scenario_result.trajectories["fcaor"])
    assert float(np.max(base_fcaor)) > 0.5
    assert float(np.max(scen_fcaor)) <= 0.05 + 1e-12
    assert float(scen_fcaor[-1]) == pytest.approx(0.05)

    base_io = np.asarray(baseline.trajectories["industrial_output"])
    scen_io = np.asarray(scenario_result.trajectories["industrial_output"])
    assert not np.allclose(base_io, scen_io)
    assert float(np.max(np.abs(base_io - scen_io))) > 1.0e11


def test_scenario_apply_policies_wires_to_engine() -> None:
    """Engine accepts policy_applier=scenario.apply_policies without error."""
    scen = minsky_moment()
    engine = Engine(
        sectors=[PopulationSector()],
        policy_applier=scen.apply_policies,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    engine.run()  # must not raise
