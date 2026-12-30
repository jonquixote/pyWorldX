"""Task C1: resources.py must compute and emit tech_metals_availability.

Reads tech_metals_demand from shared_state (published by energy_technology.py),
then computes availability = f(nr_fraction_remaining, demand_pressure).
"""
from __future__ import annotations

import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.sectors.resources import ResourcesSector
from tests._phase2_helpers import base_shared, make_ctx


def _compute(nr: float = 1e12, tech_metals_demand: float = 0.0) -> dict:
    sector = ResourcesSector()
    ctx = make_ctx()
    stocks = {"NR": Quantity(nr, "resource_units")}
    shared = base_shared()
    shared["tech_metals_demand"] = Quantity(tech_metals_demand, "dimensionless")
    return sector.compute(t=0.0, stocks=stocks, inputs=shared, ctx=ctx)


def test_tech_metals_availability_in_output() -> None:
    result = _compute()
    assert "tech_metals_availability" in result, (
        f"tech_metals_availability missing; keys={list(result)}"
    )
    assert isinstance(result["tech_metals_availability"], Quantity)


def test_tech_metals_availability_full_when_no_demand() -> None:
    """With zero demand and full NR, availability should be 1.0."""
    result = _compute(nr=1e12, tech_metals_demand=0.0)
    assert result["tech_metals_availability"].magnitude == 1.0


def test_tech_metals_availability_in_declares_reads() -> None:
    """resources.py must declare that it reads tech_metals_demand."""
    sector = ResourcesSector()
    assert "tech_metals_demand" in sector.declares_reads()


def test_tech_metals_availability_in_declares_writes() -> None:
    sector = ResourcesSector()
    assert "tech_metals_availability" in sector.declares_writes()


def test_high_demand_reduces_availability() -> None:
    """High tech_metals_demand must reduce tech_metals_availability."""
    r_low = _compute(tech_metals_demand=0.0)
    r_high = _compute(tech_metals_demand=5e8)
    assert r_high["tech_metals_availability"].magnitude < r_low["tech_metals_availability"].magnitude, (
        f"High demand avail={r_high['tech_metals_availability'].magnitude:.4f} should be less than "
        f"low demand avail={r_low['tech_metals_availability'].magnitude:.4f}"
    )


def test_availability_bounded_0_to_1() -> None:
    """tech_metals_availability must always be in [0, 1]."""
    for demand in [0.0, 1e8, 1e9, 1e12]:
        result = _compute(tech_metals_demand=demand)
        avail = result["tech_metals_availability"].magnitude
        assert 0.0 <= avail <= 1.0, f"avail={avail} out of [0,1] at demand={demand}"


def test_fcaor_clamp_defaults_preserve_world3_values() -> None:
    sector = ResourcesSector()
    assert sector.fcaor_min == 0.0
    assert sector.fcaor_max == 1.0
    ctx = make_ctx()
    stocks = {"NR": Quantity(0.1e12, "resource_units")}
    out = sector.compute(0.0, stocks, base_shared(), ctx)
    assert out["fcaor"].magnitude == pytest.approx(0.9)
    assert out["resource_use_factor"].magnitude == pytest.approx(
        out["fcaor"].magnitude
    )


def test_fcaor_clamp_limits_high_value() -> None:
    sector = ResourcesSector(fcaor_min=0.0, fcaor_max=0.2)
    ctx = make_ctx()
    stocks = {"NR": Quantity(0.1e12, "resource_units")}
    out = sector.compute(0.0, stocks, base_shared(), ctx)
    assert out["fcaor"].magnitude == pytest.approx(0.2)
    assert out["resource_use_factor"].magnitude == pytest.approx(0.2)


def test_fcaor_fixed_clamp_for_decoupling() -> None:
    sector = ResourcesSector(fcaor_min=0.05, fcaor_max=0.05)
    ctx = make_ctx()
    for nr in (1.0e12, 0.5e12, 0.1e12):
        out = sector.compute(
            0.0,
            {"NR": Quantity(nr, "resource_units")},
            base_shared(),
            ctx,
        )
        assert out["fcaor"].magnitude == pytest.approx(0.05)


def test_fcaor_min_clamps_low_value() -> None:
    sector = ResourcesSector(fcaor_min=0.5, fcaor_max=1.0)
    ctx = make_ctx()
    stocks = {"NR": Quantity(1.0e12, "resource_units")}
    out = sector.compute(0.0, stocks, base_shared(), ctx)
    assert out["fcaor"].magnitude == pytest.approx(0.5)


@pytest.mark.parametrize(
    "kwargs",
    [
        {"fcaor_min": -0.1},
        {"fcaor_min": 1.1},
        {"fcaor_max": -0.1},
        {"fcaor_max": 1.1},
        {"fcaor_min": float("nan")},
        {"fcaor_max": float("inf")},
        {"fcaor_min": 0.8, "fcaor_max": 0.2},
        {"fcaor_min": "bad"},
    ],
)
def test_invalid_fcaor_bounds_raise(kwargs: dict) -> None:
    with pytest.raises(ValueError):
        ResourcesSector(**kwargs)


def test_fcaor_bounds_setters_validate_crossing() -> None:
    sector = ResourcesSector(fcaor_min=0.2, fcaor_max=0.4)
    with pytest.raises(ValueError, match="fcaor_min"):
        sector.fcaor_min = 0.5
    with pytest.raises(ValueError, match="fcaor_max"):
        sector.fcaor_max = 0.1
    assert sector.fcaor_min == pytest.approx(0.2)
    assert sector.fcaor_max == pytest.approx(0.4)
