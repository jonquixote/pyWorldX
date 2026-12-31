"""WS1 integration: six-sector + registrar equality and partial providers.

The six-sector model (five World3 sectors + Welfare) has no energy,
human-capital, or phosphorus provider. Adding CentralRegistrar must not
change any trajectory. Partial-sector compositions activate only the
capabilities of the providers actually installed.
"""
from __future__ import annotations

import numpy as np

from pyworldx.core.central_registrar import CentralRegistrar
from pyworldx.core.engine import Engine
from pyworldx.sectors.agriculture import AgricultureSector
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    CAPABILITY_PHOSPHORUS,
    RunContext,
    detect_capabilities,
)
from pyworldx.sectors.capital import CapitalSector
from pyworldx.sectors.energy_fossil import EnergyFossilSector
from pyworldx.sectors.energy_sustainable import EnergySustainableSector
from pyworldx.sectors.energy_technology import EnergyTechnologySector
from pyworldx.sectors.human_capital import HumanCapitalSector
from pyworldx.sectors.phosphorus import PhosphorusSector
from pyworldx.sectors.pollution import PollutionSector
from pyworldx.sectors.population import PopulationSector
from pyworldx.sectors.resources import ResourcesSector
from pyworldx.sectors.welfare import WelfareSector


def _six_sectors() -> list[object]:
    return [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
    ]


def _run(sectors: list[object], *, registrar: bool = False, t_end: float = 200.0):
    return Engine(
        sectors=sectors,
        t_start=0.0,
        t_end=t_end,
        master_dt=1.0,
        central_registrar=(
            CentralRegistrar(enabled=True) if registrar else None
        ),
    ).run()


class TestSixSectorRegistrar:
    def test_registrar_is_exactly_neutral_without_supply_provider(self) -> None:
        baseline = _run(_six_sectors())
        with_registrar = _run(_six_sectors(), registrar=True)

        assert "POP" in baseline.trajectories
        for key in (
            "POP",
            "industrial_output",
            "food_per_capita",
            "NR",
            "PPOL",
            "pollution_index",
            "human_welfare_index",
        ):
            np.testing.assert_array_equal(
                with_registrar.trajectories[key],
                baseline.trajectories[key],
                err_msg=f"Registrar changed {key} without a supply provider",
            )

    def test_six_sector_headline_trajectory_is_healthy(self) -> None:
        result = _run(_six_sectors())
        pop = result.trajectories["POP"]
        io = result.trajectories["industrial_output"]
        fpc = result.trajectories["food_per_capita"]
        nr = result.trajectories["NR"]

        # 1901 food per capita must not collapse from the bootstrap state.
        assert fpc[1] > 100.0
        assert np.max(pop) > pop[0] * 1.5
        assert np.max(io) > io[0] * 5.0
        assert nr[-1] < nr[0] * 0.5
        assert np.all(np.isfinite(pop))


class TestPartialProviderCompositions:
    def test_six_plus_human_capital_only_enables_human_capital(self) -> None:
        sectors = _six_sectors() + [HumanCapitalSector()]
        caps = detect_capabilities(sectors)
        assert caps == frozenset({CAPABILITY_HUMAN_CAPITAL})

        ctx = RunContext(capabilities=caps)
        cap = CapitalSector()
        cap_stocks = cap.init_stocks(ctx)
        cap_inputs = {
            "fcaor": 0.05,
            "human_capital_multiplier": 0.3,
            "POP": 1.65e9,
            "P2": 7e8,
            "P3": 3e8,
            "AL": 9e8,
            "aiph": 100.0,
            "food_per_capita": 300.0,
            "frac_io_to_agriculture": 0.1,
            "industrial_output_per_capita": 40.0,
            "service_output_per_capita": 87.0,
            "maintenance_ratio": 1.0,
        }
        from pyworldx.core.quantities import Quantity

        cap_q = {k: Quantity(v, "dimensionless") for k, v in cap_inputs.items()}
        cap_out = cap.compute(0.0, cap_stocks, cap_q, ctx)
        # CD branch: H=0.3 differs from H=1.0.
        cap_q_high = dict(cap_q)
        cap_q_high["human_capital_multiplier"] = Quantity(1.0, "dimensionless")
        cap_out_high = cap.compute(0.0, cap_stocks, cap_q_high, ctx)
        assert (
            cap_out_high["industrial_output"].magnitude
            > cap_out["industrial_output"].magnitude
        )

        # Agriculture remains direct: raw energy/P keys are ignored.
        agr = AgricultureSector()
        agr_stocks = agr.init_stocks(ctx)
        q_neutral = dict(cap_q)
        q_neutral.update(
            {
                "energy_supply_factor": Quantity(1.0, "dimensionless"),
                "phosphorus_availability": Quantity(1.0, "dimensionless"),
            }
        )
        q_stressed = {**q_neutral}
        q_stressed["energy_supply_factor"] = Quantity(0.0, "dimensionless")
        q_stressed["phosphorus_availability"] = Quantity(0.1, "dimensionless")
        y1 = agr.compute(0.0, agr_stocks, q_neutral, ctx)["land_yield"]
        y2 = agr.compute(0.0, agr_stocks, q_stressed, ctx)["land_yield"]
        assert y1.magnitude == y2.magnitude

        result = _run(sectors, t_end=60.0)
        assert len(result.time_index) == 61

    def test_six_plus_human_capital_full_run_grows_and_peaks(self) -> None:
        """200-year human-capital run must grow and peak before 2100.

        Regression for the flat CD trajectory: with α+β+γ = 1 and
        α = 0.25, capital accumulation stalled and H decay pulled output
        down. The extension must still support a full standard-run horizon.
        """
        result = _run(_six_sectors() + [HumanCapitalSector()], t_end=200.0)
        pop = np.asarray(result.trajectories["POP"])
        io = np.asarray(result.trajectories["industrial_output"])

        assert np.max(pop) > 4.0e9
        assert np.max(io) >= 10.0 * io[0]
        peak_idx = int(np.argmax(pop))
        assert 0 < peak_idx < len(pop) - 1
        assert pop[-1] < pop[peak_idx]

    def test_six_plus_phosphorus_only_enables_phosphorus(self) -> None:
        sectors = _six_sectors() + [PhosphorusSector()]
        caps = detect_capabilities(sectors)
        assert caps == frozenset({CAPABILITY_PHOSPHORUS})

        # Capital stays linear (raw H key does not switch mode).
        ctx = RunContext(capabilities=caps)
        cap = CapitalSector()
        stocks = cap.init_stocks(ctx)
        from pyworldx.core.quantities import Quantity

        shared = {
            "fcaor": Quantity(0.05, "dimensionless"),
            "POP": Quantity(1.65e9, "dimensionless"),
            "P2": Quantity(7e8, "dimensionless"),
            "P3": Quantity(3e8, "dimensionless"),
            "AL": Quantity(9e8, "dimensionless"),
            "aiph": Quantity(100.0, "dimensionless"),
            "food_per_capita": Quantity(300.0, "dimensionless"),
            "frac_io_to_agriculture": Quantity(0.1, "dimensionless"),
            "industrial_output_per_capita": Quantity(40.0, "dimensionless"),
            "service_output_per_capita": Quantity(87.0, "dimensionless"),
            "maintenance_ratio": Quantity(1.0, "dimensionless"),
            "human_capital_multiplier": Quantity(0.1, "dimensionless"),
        }
        shared_high = {**shared, "human_capital_multiplier": Quantity(1.0, "dimensionless")}
        io_low = cap.compute(0.0, stocks, shared, ctx)["industrial_output"]
        io_high = cap.compute(0.0, stocks, shared_high, ctx)["industrial_output"]
        assert io_low.magnitude == io_high.magnitude

        result = _run(sectors, t_end=60.0)
        assert len(result.time_index) == 61
        assert np.all(np.isfinite(result.trajectories["food_per_capita"]))

    def test_six_plus_energy_supply_only_enables_energy_supply(self) -> None:
        sectors = _six_sectors() + [
            EnergyFossilSector(),
            EnergySustainableSector(),
            EnergyTechnologySector(),
        ]
        caps = detect_capabilities(sectors)
        assert caps == frozenset({CAPABILITY_ENERGY_SUPPLY})

        # Capital remains linear absent human-capital provider.
        ctx = RunContext(capabilities=caps)
        cap = CapitalSector()
        stocks = cap.init_stocks(ctx)
        from pyworldx.core.quantities import Quantity

        shared = {
            "fcaor": Quantity(0.05, "dimensionless"),
            "POP": Quantity(1.65e9, "dimensionless"),
            "P2": Quantity(7e8, "dimensionless"),
            "P3": Quantity(3e8, "dimensionless"),
            "AL": Quantity(9e8, "dimensionless"),
            "aiph": Quantity(100.0, "dimensionless"),
            "food_per_capita": Quantity(300.0, "dimensionless"),
            "frac_io_to_agriculture": Quantity(0.1, "dimensionless"),
            "industrial_output_per_capita": Quantity(40.0, "dimensionless"),
            "service_output_per_capita": Quantity(87.0, "dimensionless"),
            "maintenance_ratio": Quantity(1.0, "dimensionless"),
            "human_capital_multiplier": Quantity(0.1, "dimensionless"),
            "energy_supply_factor": Quantity(1.0, "dimensionless"),
        }
        shared_high = {
            **shared,
            "human_capital_multiplier": Quantity(1.0, "dimensionless"),
        }
        io_low = cap.compute(0.0, stocks, shared, ctx)["industrial_output"]
        io_high = cap.compute(0.0, stocks, shared_high, ctx)["industrial_output"]
        assert io_low.magnitude == io_high.magnitude

        result = _run(sectors, t_end=60.0)
        assert len(result.time_index) == 61

    def test_six_plus_energy_and_human_capital_both_active(self) -> None:
        sectors = _six_sectors() + [
            HumanCapitalSector(),
            EnergyFossilSector(),
            EnergySustainableSector(),
            EnergyTechnologySector(),
        ]
        caps = detect_capabilities(sectors)
        assert caps == frozenset(
            {CAPABILITY_HUMAN_CAPITAL, CAPABILITY_ENERGY_SUPPLY}
        )
        result = _run(sectors, t_end=60.0)
        assert len(result.time_index) == 61
        assert np.all(np.isfinite(result.trajectories["industrial_output"]))
