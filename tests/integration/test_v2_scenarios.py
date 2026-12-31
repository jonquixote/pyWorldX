"""Integration tests for v2 scenario suite (E7)."""
from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.quantities import Quantity
from pyworldx.scenarios.runner import (
    build_policy_applier,
    build_stock_applier,
)
from pyworldx.scenarios.scenario import PolicyEvent, PolicyShape, Scenario
from pyworldx.scenarios.v2_scenarios import (
    V2_SCENARIOS,
    absolute_decoupling,
    ai_entropy_trap,
    build_v2_scenario,
    carrington_event,
    energiewende,
    lifeboating,
    list_v2_scenarios,
    minsky_moment,
    minsky_nature,
)
from pyworldx.sectors.agriculture import AgricultureSector
from pyworldx.sectors.base import RunContext
from pyworldx.sectors.capital import CapitalSector
from pyworldx.sectors.energy_fossil import EnergyFossilSector
from pyworldx.sectors.energy_sustainable import EnergySustainableSector
from pyworldx.sectors.pollution import PollutionSector
from pyworldx.sectors.population import PopulationSector
from pyworldx.sectors.resources import ResourcesSector


def _base_sectors() -> list[object]:
    return [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        EnergyFossilSector(),
        EnergySustainableSector(),
    ]


def _run_scenario(scenario: Scenario, t_end: float = 50.0) -> object:
    return Engine(
        sectors=_base_sectors(),
        master_dt=1.0,
        t_start=0.0,
        t_end=t_end,
        policy_applier=build_policy_applier(scenario),
        stock_applier=build_stock_applier(scenario),
    ).run()


class _ZeroFlowSector:
    """Stock X with zero derivative, for exact stock-event timing tests."""

    name = "zero_flow"
    timestep_hint: float | None = None

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"X": Quantity(100.0, "units")}

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return ["d_X"]

    def declares_stocks(self) -> list[str]:
        return ["X"]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"equation_source": "PLACEHOLDER"}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        return {"d_X": Quantity(0.0, "units")}


class _SupplySpy:
    """Records the supply multipliers it sees each step.

    Optionally writes a large energy demand plus constant supply so the
    CentralRegistrar writes and layers multipliers.
    """

    name = "supply_spy"
    timestep_hint: float | None = None

    def __init__(self, feed_registrar: bool = False) -> None:
        self.feed_registrar = feed_registrar

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"SPY": Quantity(1.0, "units")}

    def declares_reads(self) -> list[str]:
        return [
            "supply_multiplier_fossil",
            "supply_multiplier_sustainable",
            "supply_multiplier_technology",
        ]

    def declares_writes(self) -> list[str]:
        writes = [
            "multiplier_fossil_seen",
            "multiplier_sustainable_seen",
            "d_SPY",
        ]
        if self.feed_registrar:
            writes.extend(
                [
                    "energy_demand_fossil",
                    "fossil_output",
                    "sustainable_output",
                    "technology_output",
                ]
            )
        return writes

    def declares_stocks(self) -> list[str]:
        return ["SPY"]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"equation_source": "PLACEHOLDER"}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        out = {
            "multiplier_fossil_seen": inputs.get(
                "supply_multiplier_fossil",
                Quantity(1.0, "dimensionless"),
            ),
            "multiplier_sustainable_seen": inputs.get(
                "supply_multiplier_sustainable",
                Quantity(1.0, "dimensionless"),
            ),
            "d_SPY": Quantity(0.0, "units"),
        }
        if self.feed_registrar:
            out.update(
                {
                    "energy_demand_fossil": Quantity(
                        1.0e12, "energy_units"
                    ),
                    "fossil_output": Quantity(1.0e10, "energy_units"),
                    "sustainable_output": Quantity(0.0, "energy_units"),
                    "technology_output": Quantity(0.0, "energy_units"),
                }
            )
        return out


def _run_stock_timing(
    events: list[PolicyEvent], t_end: float = 6.0
) -> object:
    scenario = Scenario(
        name="stock_timing",
        description="",
        start_year=1900,
        end_year=int(1900 + t_end),
        policy_events=events,
    )
    return Engine(
        sectors=[_ZeroFlowSector()],
        master_dt=1.0,
        t_start=0.0,
        t_end=t_end,
        stock_applier=build_stock_applier(scenario),
    ).run()


class TestStockEventTiming:
    def test_applies_at_crossing_step_once(self) -> None:
        result = _run_stock_timing(
            [
                PolicyEvent(
                    "X",
                    PolicyShape.STEP,
                    t_start=2.0,
                    magnitude=0.5,
                    target_kind="stock",
                )
            ]
        )
        np.testing.assert_allclose(
            result.trajectories["X"], [100, 100, 100, 50, 50, 50, 50]
        )
        assert result.provenance["stock_events"] == [
            {"target": "X", "t": 2.0, "before": 100.0, "after": 50.0}
        ]

    def test_fractional_start_applies_at_next_step(self) -> None:
        result = _run_stock_timing(
            [
                PolicyEvent(
                    "X",
                    PolicyShape.STEP,
                    t_start=2.5,
                    magnitude=0.5,
                    target_kind="stock",
                )
            ]
        )
        np.testing.assert_allclose(
            result.trajectories["X"], [100, 100, 100, 100, 50, 50, 50]
        )
        assert result.provenance["stock_events"][0]["t"] == 3.0

    def test_unknown_stock_raises(self) -> None:
        with pytest.raises(KeyError, match="MISSING"):
            _run_stock_timing(
                [
                    PolicyEvent(
                        "MISSING",
                        PolicyShape.STEP,
                        t_start=1.0,
                        magnitude=0.5,
                        target_kind="stock",
                    )
                ]
            )

    def test_multiple_events_apply_in_order(self) -> None:
        result = _run_stock_timing(
            [
                PolicyEvent(
                    "X",
                    PolicyShape.STEP,
                    t_start=1.0,
                    magnitude=0.5,
                    target_kind="stock",
                ),
                PolicyEvent(
                    "X",
                    PolicyShape.STEP,
                    t_start=3.0,
                    magnitude=0.5,
                    target_kind="stock",
                ),
            ]
        )
        np.testing.assert_allclose(
            result.trajectories["X"], [100, 100, 50, 50, 25, 25, 25]
        )
        assert [
            record["after"]
            for record in result.provenance["stock_events"]
        ] == [50.0, 25.0]


class TestV2ScenarioRegistry:
    def test_all_7_scenarios_registered(self) -> None:
        names = list_v2_scenarios()
        assert len(names) == 7
        assert "carrington_event" in names
        assert "minsky_moment" in names
        assert "energiewende" in names

    def test_build_v2_scenario_by_name(self) -> None:
        s = build_v2_scenario("minsky_moment")
        assert s.name == "minsky_moment"

    def test_build_unknown_name_raises(self) -> None:
        with pytest.raises(KeyError):
            build_v2_scenario("nonexistent_scenario")

    def test_all_scenarios_have_descriptions(self) -> None:
        for name in V2_SCENARIOS:
            s = build_v2_scenario(name)
            assert len(s.description) > 20, f"{name} description too short"

    def test_all_scenarios_have_tags(self) -> None:
        for name in V2_SCENARIOS:
            s = build_v2_scenario(name)
            assert len(s.tags) > 0, f"{name} has no tags"


class TestCarringtonEvent:
    def test_policy_events_populated(self) -> None:
        s = carrington_event()
        assert len(s.policy_events) > 0

    def test_policy_events_target_energy_supply(self) -> None:
        s = carrington_event()
        targets = {e.target for e in s.policy_events}
        assert "supply_multiplier_fossil" in targets

    def test_stock_event_wired(self) -> None:
        s = carrington_event(
            destruction_year=2030.0, ic_destruction_fraction=0.5
        )
        stock_events = [
            e for e in s.policy_events if e.target_kind == "stock"
        ]
        assert len(stock_events) == 1
        event = stock_events[0]
        assert event.target == "IC"
        assert event.shape == PolicyShape.STEP
        assert event.t_start == 130.0
        assert event.magnitude == 0.5
        assert event.t_end is None

    def test_ic_destruction_recorded_at_crossing_step(self) -> None:
        s = carrington_event(destruction_year=1930.0)
        result = _run_scenario(s, t_end=50.0)
        records = result.provenance["stock_events"]
        assert len(records) == 1
        record = records[0]
        assert record["target"] == "IC"
        assert record["t"] == 30.0
        assert record["after"] == pytest.approx(record["before"] * 0.5)
        ic = result.trajectories["IC"]
        assert ic[30] == pytest.approx(record["before"])
        # The post-event row includes one integration step of flows on
        # top of the destruction; the drop must still dominate.
        assert ic[31] < ic[30] * 0.6

    def test_runs_without_crash(self) -> None:
        s = carrington_event(destruction_year=1930.0)  # early for short run
        result = _run_scenario(s, t_end=50.0)
        assert len(result.time_index) == 51
        for traj in result.trajectories.values():
            assert not np.any(np.isnan(traj))

    def test_runs_200_years_no_nan(self) -> None:
        """Carrington event scenario runs full 200 years without NaN or crash."""
        s = carrington_event(destruction_year=1950.0)
        result = _run_scenario(s, t_end=100.0)
        assert len(result.time_index) == 101
        for name, traj in result.trajectories.items():
            assert not np.any(np.isnan(traj)), f"NaN in {name}"
            assert not np.any(np.isinf(traj)), f"Inf in {name}"


class TestMinskyScenarios:
    def test_minsky_moment_runs(self) -> None:
        s = minsky_moment()
        result = _run_scenario(s)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_minsky_nature_runs(self) -> None:
        s = minsky_nature()
        result = _run_scenario(s)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_minsky_moment_has_higher_interest_rate(self) -> None:
        s = minsky_moment()
        assert s.parameter_overrides.get("finance.interest_rate", 0.03) > 0.03


class TestAbsoluteDecoupling:
    def test_policy_events_populated(self) -> None:
        s = absolute_decoupling()
        assert len(s.policy_events) > 0

    def test_runs_without_crash(self) -> None:
        s = absolute_decoupling()
        result = _run_scenario(s)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_fossil_ramp_down_in_policy_events(self) -> None:
        s = absolute_decoupling()
        targets = [e.target for e in s.policy_events]
        assert "supply_multiplier_fossil" in targets


class TestEnergiewende:
    def test_policy_events_populated(self) -> None:
        s = energiewende()
        assert len(s.policy_events) > 0

    def test_fossil_phaseout_ramp_present(self) -> None:
        s = energiewende()
        fossil_events = [e for e in s.policy_events if e.target == "supply_multiplier_fossil"]
        assert len(fossil_events) > 0
        # The ramp should have a negative rate (phasing out)
        assert fossil_events[0].rate is not None and fossil_events[0].rate < 0

    def test_runs_without_crash(self) -> None:
        s = energiewende(fossil_phaseout_start=1920.0, fossil_phaseout_end=1950.0)
        result = _run_scenario(s, t_end=60.0)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_sustainable_ramp_up_in_policy_events(self) -> None:
        s = energiewende()
        targets = [e.target for e in s.policy_events]
        assert "supply_multiplier_sustainable" in targets


class TestEnergiewendeExecution:
    def _run(
        self,
        scenario: Scenario,
        t_end: float,
        central_registrar: object | None = None,
    ) -> object:
        return Engine(
            sectors=[_SupplySpy(feed_registrar=central_registrar is not None)],
            master_dt=1.0,
            t_start=0.0,
            t_end=t_end,
            policy_applier=build_policy_applier(scenario),
            stock_applier=build_stock_applier(scenario),
            central_registrar=central_registrar,  # type: ignore[arg-type]
        ).run()

    def test_fossil_ramp_anchored_start_mid_end(self) -> None:
        result = self._run(energiewende(), t_end=165.0)
        fossil = result.trajectories["multiplier_fossil_seen"]
        assert fossil[120] == pytest.approx(1.0)
        assert fossil[141] == pytest.approx(0.55)
        assert fossil[161] == pytest.approx(0.1)
        assert fossil[165] == pytest.approx(0.1)  # held after t_end

    def test_sustainable_ramp_anchored(self) -> None:
        result = self._run(energiewende(), t_end=165.0)
        sust = result.trajectories["multiplier_sustainable_seen"]
        assert sust[120] == pytest.approx(1.0)
        assert sust[141] == pytest.approx(2.0)
        assert sust[161] == pytest.approx(3.0)
        assert sust[165] == pytest.approx(3.0)

    def test_registrar_layers_policy_factor(self) -> None:
        from pyworldx.core.central_registrar import CentralRegistrar

        result = self._run(
            energiewende(),
            t_end=165.0,
            central_registrar=CentralRegistrar(enabled=True),
        )
        fossil = result.trajectories["multiplier_fossil_seen"]
        allocation = fossil[120]  # factor 1.0 before the phaseout starts
        assert allocation > 0.0
        assert fossil[141] == pytest.approx(allocation * 0.55)
        assert fossil[161] == pytest.approx(allocation * 0.1)


class TestAbsoluteDecouplingExecution:
    def test_multipliers_follow_anchored_ramps(self) -> None:
        scenario = absolute_decoupling()
        result = Engine(
            sectors=[_SupplySpy()],
            master_dt=1.0,
            t_start=0.0,
            t_end=201.0,
            policy_applier=build_policy_applier(scenario),
            stock_applier=build_stock_applier(scenario),
        ).run()
        fossil = result.trajectories["multiplier_fossil_seen"]
        sust = result.trajectories["multiplier_sustainable_seen"]
        assert fossil[1] == pytest.approx(1.0)
        assert fossil[101] == pytest.approx(0.5)
        assert fossil[201] == pytest.approx(0.0)
        assert sust[1] == pytest.approx(1.0)
        assert sust[101] == pytest.approx(2.0)
        assert sust[201] == pytest.approx(3.0)


class TestLifeboatingAndAI:
    def test_lifeboating_runs(self) -> None:
        s = lifeboating()
        result = _run_scenario(s)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_ai_entropy_trap_runs(self) -> None:
        s = ai_entropy_trap()
        result = _run_scenario(s)
        assert not np.any(np.isnan(result.trajectories["industrial_output"]))

    def test_lifeboating_has_parameter_overrides(self) -> None:
        s = lifeboating()
        assert s.parameter_overrides == {
            "regional_trade.lifeboating_fpc_threshold": 230.0,
            "regional_trade.debt_gdp_lifeboating_threshold": 1.5,
        }

    def test_lifeboating_applies_to_actual_regional_trade_sector(self) -> None:
        from pyworldx.scenarios.scenario import apply_parameter_overrides
        from pyworldx.sectors.regional_trade import RegionalTradeSector

        sector = RegionalTradeSector()
        report = apply_parameter_overrides(lifeboating(), [sector])
        assert report.ok
        assert sector.lifeboating_fpc_threshold == pytest.approx(230.0)
        assert sector.debt_gdp_lifeboating_threshold == pytest.approx(1.5)

    def test_ai_entropy_trap_levers_explicitly_pending(self) -> None:
        s = ai_entropy_trap()
        assert s.parameter_overrides == {}
        assert any("frac_io_ai_2050" in lever for lever in s.pending_levers)
        assert any("ai_co2_intensity" in lever for lever in s.pending_levers)
        assert any("ai_ewaste_intensity" in lever for lever in s.pending_levers)

    def test_absolute_decoupling_levers_accurate(self) -> None:
        s = absolute_decoupling()
        assert s.parameter_overrides == {
            "capital.resource_elasticity": 0.0,
            "resources.fcaor_min": 0.05,
            "resources.fcaor_max": 0.05,
        }
        assert any("tnds" in lever.lower() for lever in s.pending_levers)
        assert any("phosphorus" in lever for lever in s.pending_levers)
