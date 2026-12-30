"""WS3: canonical persistent-pollution physics and DELAY3 behavior."""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import RunContext
from pyworldx.sectors.pollution import (
    _AMTI,
    _FIPM,
    _FRPM,
    _IMEF,
    _IMTI,
    _INITIAL_PPGR,
    PollutionSector,
)


class _ConstantGenerationSector:
    """Minimal source sector holding total PPGR constant."""

    name = "constant_generation"
    version = "1.0"
    timestep_hint = None

    def __init__(self, generation: float) -> None:
        self.generation = generation

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {}

    def compute(
        self, t: float, stocks: dict[str, Quantity], inputs: dict[str, Quantity], ctx: RunContext
    ) -> dict[str, Quantity]:
        # Produce all generation through the canonical industrial term.
        return {
            "nrur": Quantity(
                self.generation / (_FRPM * _IMEF * _IMTI), "resource_units"
            ),
            "aiph": Quantity(0.0, "agricultural_inputs_per_hectare"),
            "AL": Quantity(0.0, "hectares"),
            "pollution_tech_mult": Quantity(1.0, "dimensionless"),
        }

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return ["nrur", "aiph", "AL", "pollution_tech_mult"]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {}


def _run_pollution(
    pptd: float,
    generation: float,
    years: float,
    *,
    initial_generation: float = 0.0,
    initial_ppol: float = 2.5e7,
) -> object:
    sector = PollutionSector()
    sector.pptd = pptd
    sector.initial_pollution_generation = initial_generation
    sector.initial_ppol = initial_ppol
    return Engine(
        sectors=[_ConstantGenerationSector(generation), sector],
        t_start=0.0,
        t_end=years,
        master_dt=1.0,
    ).run()


def _stocks(ppol: float = 0.0, dl1: float = 0.0, dl2: float = 0.0, dl3: float = 0.0):
    return {
        "PPOL": Quantity(ppol, "pollution_units"),
        "PPDL1": Quantity(dl1, "pollution_units"),
        "PPDL2": Quantity(dl2, "pollution_units"),
        "PPDL3": Quantity(dl3, "pollution_units"),
    }


def test_ppgao_is_canonical_aiph_al_product_and_ignores_food() -> None:
    sector = PollutionSector()
    ctx = RunContext()
    aiph = 25.0
    al = 2.0e8
    inputs = {
        "aiph": Quantity(aiph, "agricultural_inputs_per_hectare"),
        "AL": Quantity(al, "hectares"),
        "nrur": Quantity(0.0, "resource_units"),
        "pollution_tech_mult": Quantity(1.0, "dimensionless"),
    }
    out = sector.compute(0.0, _stocks(), inputs, ctx)
    assert out["pollution_generation"].magnitude == pytest.approx(
        aiph * al * _FIPM * _AMTI
    )

    with_food = dict(inputs)
    with_food["food"] = Quantity(1.0e20, "food_units")
    out_food = sector.compute(0.0, _stocks(), with_food, ctx)
    assert out_food["pollution_generation"].magnitude == pytest.approx(
        out["pollution_generation"].magnitude
    )

    assert "aiph" in sector.declares_reads()
    assert "AL" in sector.declares_reads()
    assert "food" not in sector.declares_reads()


def test_ppgiao_uses_nrur_chain_and_missing_inputs_give_zero_generation() -> None:
    sector = PollutionSector()
    ctx = RunContext()
    nrur = 1.0e8
    out = sector.compute(
        0.0,
        _stocks(),
        {
            "nrur": Quantity(nrur, "resource_units"),
            "aiph": Quantity(0.0, "agricultural_inputs_per_hectare"),
            "AL": Quantity(0.0, "hectares"),
        },
        ctx,
    )
    assert out["pollution_generation"].magnitude == pytest.approx(
        nrur * _FRPM * _IMEF * _IMTI
    )

    missing = sector.compute(0.0, _stocks(), {}, ctx)
    assert missing["pollution_generation"].magnitude == 0.0


def test_delay3_stage_equations_and_unity_gain_output() -> None:
    sector = PollutionSector()
    sector.pptd = 20.0
    ctx = RunContext()
    pptd = 20.0
    stage_tau = pptd / 3.0
    ppgr = 1.0e6
    stocks = _stocks(ppol=0.0, dl1=3.0e5, dl2=6.0e5, dl3=9.0e5)
    inputs = {
        "nrur": Quantity(ppgr / (_FRPM * _IMEF * _IMTI), "resource_units"),
        "aiph": Quantity(0.0, "agricultural_inputs_per_hectare"),
        "AL": Quantity(0.0, "hectares"),
    }
    out = sector.compute(0.0, stocks, inputs, ctx)
    assert out["d_PPDL1"].magnitude == pytest.approx((ppgr - 3.0e5) / stage_tau)
    assert out["d_PPDL2"].magnitude == pytest.approx((3.0e5 - 6.0e5) / stage_tau)
    assert out["d_PPDL3"].magnitude == pytest.approx((6.0e5 - 9.0e5) / stage_tau)
    # Output is the third stage itself (no /stage_tau gain factor).
    assert out["d_PPOL"].magnitude == pytest.approx(9.0e5)


@pytest.mark.parametrize("pptd", [0.0, -5.0, float("nan"), float("inf")])
def test_invalid_pptd_is_rejected(pptd: float) -> None:
    sector = PollutionSector()
    sector.pptd = pptd
    with pytest.raises(ValueError, match="PPTD"):
        sector.compute(
            0.0,
            _stocks(),
            {
                "nrur": Quantity(1.0, "resource_units"),
                "aiph": Quantity(0.0, "agricultural_inputs_per_hectare"),
                "AL": Quantity(0.0, "hectares"),
            },
            RunContext(),
        )


def test_initial_stages_use_steady_state_baseline_generation() -> None:
    sector = PollutionSector()
    stocks = sector.init_stocks(RunContext())
    assert sector.initial_pollution_generation == pytest.approx(_INITIAL_PPGR)
    for key in ("PPDL1", "PPDL2", "PPDL3"):
        assert stocks[key].magnitude == pytest.approx(sector.initial_pollution_generation)

    overridden = PollutionSector()
    overridden.initial_pollution_generation = 12345.0
    over_stocks = overridden.init_stocks(RunContext())
    assert over_stocks["PPDL3"].magnitude == pytest.approx(12345.0)


def test_constant_baseline_forcing_has_no_startup_ramp() -> None:
    result = _run_pollution(
        pptd=20.0,
        generation=_INITIAL_PPGR,
        years=100.0,
        initial_generation=_INITIAL_PPGR,
    )
    for key in ("PPDL1", "PPDL2", "PPDL3"):
        arr = np.asarray(result.trajectories[key])
        assert np.allclose(arr, _INITIAL_PPGR, rtol=1e-12, atol=1e-6)


@pytest.mark.parametrize("pptd", [20.0, 116.38])
def test_delay3_dc_gain_and_ppol_equilibrium_independent_of_pptd(pptd: float) -> None:
    generation = 1.0e6
    result = _run_pollution(
        pptd=pptd,
        generation=generation,
        years=800.0,
        initial_generation=0.0,
        initial_ppol=0.0,
    )
    assert float(result.trajectories["PPDL3"][-1]) == pytest.approx(generation, rel=1e-4)
    assert float(result.trajectories["PPOL"][-1]) == pytest.approx(
        generation * 1.5 * 1.4, rel=2e-3
    )


def test_ppol_equilibrium_is_same_for_both_pptd_values() -> None:
    generation = 1.0e6
    ppols = {}
    for pptd in (20.0, 116.38):
        result = _run_pollution(
            pptd=pptd,
            generation=generation,
            years=800.0,
            initial_generation=0.0,
            initial_ppol=0.0,
        )
        ppols[pptd] = float(result.trajectories["PPOL"][-1])
    assert ppols[116.38] == pytest.approx(ppols[20.0], rel=1e-3)


def test_step_response_matches_analytic_three_stage_cascade() -> None:
    generation = 1.0e6
    pptd = 20.0
    result = _run_pollution(
        pptd=pptd,
        generation=generation,
        years=60.0,
        initial_generation=0.0,
        initial_ppol=0.0,
    )
    dl3 = np.asarray(result.trajectories["PPDL3"])
    times = np.asarray(result.time_index)
    tau = pptd / 3.0
    s = times / tau
    analytic = generation * (1.0 - np.exp(-s) * (1.0 + s + 0.5 * s**2))
    for idx in (5, 10, 20, 40):
        assert dl3[idx] == pytest.approx(analytic[idx], rel=5e-3)


def test_larger_pptd_smooths_and_delays_step_rise() -> None:
    generation = 1.0e6
    fast = _run_pollution(
        pptd=20.0, generation=generation, years=120.0, initial_generation=0.0
    )
    slow = _run_pollution(
        pptd=116.38, generation=generation, years=120.0, initial_generation=0.0
    )
    fast_dl3 = np.asarray(fast.trajectories["PPDL3"])
    slow_dl3 = np.asarray(slow.trajectories["PPDL3"])
    assert np.all(np.diff(fast_dl3) >= -1e-6)
    assert np.all(np.diff(slow_dl3) >= -1e-6)
    for idx in (5, 10, 20, 50, 100):
        assert fast_dl3[idx] > slow_dl3[idx]
    assert fast_dl3[-1] > 0.99 * generation
    assert slow_dl3[-1] < 0.99 * generation
