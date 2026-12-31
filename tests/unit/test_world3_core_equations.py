"""Canonical World3-03 core equations with explicit provider capabilities.

These tests pin the direct-mode World3-03 capital and agriculture equations
and canonical lookup tables implemented in WS2. The Cobb-Douglas branches are
extensions gated on explicit ``RunContext.capabilities`` (never raw shared
keys); their approximation status is asserted separately. ``MLYMC`` is the
canonical lookup table, not a numerical derivative of any expression.
"""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.sectors.agriculture import (
    _AIPH_BASELINE,
    _CD_AG_MATERIAL_EXP,
    _CD_AG_PHOSPHORUS_EXP,
    _DCPH_X,
    _DCPH_Y,
    _FALM_X,
    _FALM_Y,
    _FIALD_X,
    _FIALD_Y,
    _LYMAP1_X,
    _LYMAP1_Y,
    _LYMC_X,
    _LYMC_Y,
    _MLYMC_X,
    _MLYMC_Y,
    AgricultureSector,
)
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    CAPABILITY_PHOSPHORUS,
    RunContext,
)
from pyworldx.sectors.capital import (
    _CD_ALPHA,
    _CD_BETA,
    _CD_GAMMA,
    _CD_TFP,
    _CUF_X,
    _CUF_Y,
    _IC0,
    CapitalSector,
)
from pyworldx.sectors.table_functions import table_lookup


def _ctx(*capabilities: str) -> RunContext:
    return RunContext(
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
        shared_state={},
        capabilities=frozenset(capabilities),
    )


def _capital_inputs(**overrides: float) -> dict[str, Quantity]:
    values: dict[str, float] = {
        "fcaor": 0.05,
        "POP": 1.65e9,
        "P2": 7.0e8,
        "P3": 1.9e8,
        "AL": 0.9e9,
        "aiph": 3.546666666666667,
        "industrial_output_per_capita": 40.0,
        "service_output_per_capita": 87.0,
        "frac_io_to_agriculture": 0.1,
        "maintenance_ratio": 1.0,
        "labor_force_multiplier": 1.0,
        "financial_resilience": 1.0,
        "resource_share_bot90": 0.5,
    }
    values.update(overrides)
    return {
        key: Quantity(value, "dimensionless") for key, value in values.items()
    }


def _agriculture_inputs(**overrides: float) -> dict[str, Quantity]:
    values: dict[str, float] = {
        "industrial_output": 6.65e10,
        "POP": 1.65e9,
        "pollution_index": 0.0,
    }
    values.update(overrides)
    return {
        key: Quantity(value, "dimensionless") for key, value in values.items()
    }


# ── Canonical WS2 tables ─────────────────────────────────────────────


def test_canonical_agriculture_tables_match_world3_lookup_values() -> None:
    assert _LYMC_X == (
        0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0, 320.0,
        360.0, 400.0, 440.0, 480.0, 520.0, 560.0, 600.0, 640.0, 680.0,
        720.0, 760.0, 800.0, 840.0, 880.0, 920.0, 960.0, 1000.0,
    )
    assert _LYMC_Y == (
        1.0, 3.0, 4.5, 5.0, 5.3, 5.6, 5.9, 6.1, 6.35, 6.6, 6.9, 7.2,
        7.4, 7.6, 7.8, 8.0, 8.2, 8.4, 8.6, 8.8, 9.0, 9.2, 9.4, 9.6,
        9.8, 10.0,
    )
    assert _MLYMC_X == (
        0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0,
        320.0, 360.0, 400.0, 440.0, 480.0, 520.0, 560.0, 600.0,
    )
    assert _MLYMC_Y == (
        0.075, 0.03, 0.015, 0.011, 0.009, 0.008, 0.007, 0.006,
        0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005,
    )
    assert table_lookup(80.0, _LYMC_X, _LYMC_Y) == pytest.approx(4.5)
    assert table_lookup(100.0, _MLYMC_X, _MLYMC_Y) == pytest.approx(0.013)
    assert _DCPH_X[0] == 0.0 and _DCPH_Y[0] == pytest.approx(100000.0)
    assert _FALM_X[0] == 0.0 and _FALM_Y[-1] == pytest.approx(0.10)
    assert _FIALD_X[-1] == 2.0 and _FIALD_Y[-1] == pytest.approx(1.0)


# ── Capital: default World3-03 direct branch ─────────────────────────


def test_capital_direct_mode_matches_world3_equation() -> None:
    sector = CapitalSector()
    ctx = _ctx()
    stocks = sector.init_stocks(ctx)
    out = sector.compute(0.0, stocks, _capital_inputs(), ctx)

    cuf = table_lookup(1.0, _CUF_X, _CUF_Y)
    expected_io = _IC0 * (1.0 - 0.05) * cuf / sector.icor
    assert out["industrial_output"].magnitude == pytest.approx(expected_io)
    assert out["service_output"].magnitude == pytest.approx(
        stocks["SC"].magnitude * cuf / sector.scor
    )
    assert out["frac_io_to_consumption"].magnitude == pytest.approx(0.43)
    assert (
        out["frac_io_to_industry"].magnitude
        + out["frac_io_to_services"].magnitude
        + out["frac_io_to_consumption"].magnitude
        + _capital_inputs()["frac_io_to_agriculture"].magnitude
    ) == pytest.approx(1.0)


def test_capital_raw_human_capital_key_cannot_switch_modes() -> None:
    sector = CapitalSector()
    ctx = _ctx()
    stocks = sector.init_stocks(ctx)
    direct = sector.compute(0.0, stocks, _capital_inputs(), ctx)
    stray_key = sector.compute(
        0.0,
        stocks,
        _capital_inputs(human_capital_multiplier=0.1),
        ctx,
    )
    assert stray_key["industrial_output"].magnitude == pytest.approx(
        direct["industrial_output"].magnitude
    )


def test_capital_resource_elasticity_only_affects_cd_branch() -> None:
    sector = CapitalSector()
    stocks = sector.init_stocks(_ctx())
    inputs = _capital_inputs()
    direct_high = sector.compute(0.0, stocks, inputs, _ctx())
    sector.resource_elasticity = 0.0
    direct_zero = sector.compute(0.0, stocks, inputs, _ctx())
    assert direct_zero["industrial_output"].magnitude == pytest.approx(
        direct_high["industrial_output"].magnitude
    )

    sector.resource_elasticity = 0.2
    cd_inputs = _capital_inputs(human_capital_multiplier=0.3)
    cd_high = sector.compute(
        0.0, stocks, cd_inputs, _ctx(CAPABILITY_HUMAN_CAPITAL)
    )
    sector.resource_elasticity = 0.0
    cd_zero = sector.compute(
        0.0, stocks, cd_inputs, _ctx(CAPABILITY_HUMAN_CAPITAL)
    )
    assert cd_zero["industrial_output"].magnitude > (
        cd_high["industrial_output"].magnitude
    )


# ── Capital: capability-gated Cobb-Douglas extension ─────────────────


def test_capital_cobb_douglas_extension_formula_labeled_approximation() -> None:
    sector = CapitalSector()
    ctx = _ctx(CAPABILITY_HUMAN_CAPITAL)
    stocks = sector.init_stocks(ctx)
    fcaor = 0.05
    h_value = 0.3
    out = sector.compute(
        0.0,
        stocks,
        _capital_inputs(human_capital_multiplier=h_value),
        ctx,
    )
    cuf = table_lookup(1.0, _CUF_X, _CUF_Y)
    expected = (
        _CD_TFP
        * _IC0 ** _CD_ALPHA
        * (1.0 - fcaor) ** _CD_BETA
        * h_value ** _CD_GAMMA
        * cuf
    )
    assert out["industrial_output"].magnitude == pytest.approx(expected)

    metadata = sector.metadata()
    approximations = " ".join(metadata["approximations"])  # type: ignore[arg-type]
    assert "Cobb-Douglas" in approximations
    assert "extension" in approximations


# ── Agriculture: canonical direct branch ─────────────────────────────


def test_agriculture_direct_mode_matches_canonical_equations() -> None:
    sector = AgricultureSector()
    ctx = _ctx()
    stocks = sector.init_stocks(ctx)
    out = sector.compute(0.0, stocks, _agriculture_inputs(), ctx)

    al = stocks["AL"].magnitude
    lfert = stocks["LFERT"].magnitude
    cai = stocks["CAI"].magnitude
    pfr = stocks["PFR"].magnitude
    falm = table_lookup(pfr, _FALM_X, _FALM_Y)
    aiph = cai * (1.0 - falm) / al
    assert out["falm"].magnitude == pytest.approx(falm)
    assert out["aiph"].magnitude == pytest.approx(aiph)

    lymc = table_lookup(aiph, _LYMC_X, _LYMC_Y)
    mlymc = table_lookup(aiph, _MLYMC_X, _MLYMC_Y)
    lymap = table_lookup(6.65e10 / 7.9e11, _LYMAP1_X, _LYMAP1_Y)
    land_yield = lfert * lymc * lymap
    assert out["lymc"].magnitude == pytest.approx(lymc)
    assert out["mlymc"].magnitude == pytest.approx(mlymc)
    assert out["land_yield"].magnitude == pytest.approx(land_yield)
    assert out["food"].magnitude == pytest.approx(
        al * land_yield * 0.7 * (1.0 - 0.1)
    )

    dcph = table_lookup(
        stocks["PAL"].magnitude / sector.total_potential_arable_land,
        _DCPH_X,
        _DCPH_Y,
    )
    mpld = land_yield / (dcph * 0.07)
    mpai = 2.0 * land_yield * mlymc / lymc
    assert out["dcph"].magnitude == pytest.approx(dcph)
    assert out["mpld"].magnitude == pytest.approx(mpld)
    assert out["mpai"].magnitude == pytest.approx(mpai)
    assert out["fiald"].magnitude == pytest.approx(
        table_lookup(mpld / mpai, _FIALD_X, _FIALD_Y)
    )

    d_pfr = (out["food_per_capita"].magnitude / sector.sfpc - pfr) / 2.0
    assert out["d_PFR"].magnitude == pytest.approx(d_pfr)


def test_agriculture_direct_mode_ignores_raw_provider_keys() -> None:
    sector = AgricultureSector()
    ctx = _ctx()
    stocks = sector.init_stocks(ctx)
    neutral = sector.compute(
        0.0,
        stocks,
        _agriculture_inputs(
            energy_supply_factor=1.0,
            phosphorus_availability=1.0,
        ),
        ctx,
    )
    stressed = sector.compute(
        0.0,
        stocks,
        _agriculture_inputs(
            energy_supply_factor=0.1,
            phosphorus_availability=0.1,
        ),
        ctx,
    )
    assert stressed["land_yield"].magnitude == pytest.approx(
        neutral["land_yield"].magnitude
    )
    assert stressed["lymc"].magnitude == pytest.approx(
        neutral["lymc"].magnitude
    )


# ── Agriculture: capability-gated Cobb-Douglas extension ─────────────


def test_agriculture_cd_extension_requires_provider_capability() -> None:
    sector = AgricultureSector()
    stocks = sector.init_stocks(_ctx())
    neutral_inputs = _agriculture_inputs(
        energy_supply_factor=1.0,
        phosphorus_availability=1.0,
    )
    stressed_inputs = _agriculture_inputs(
        energy_supply_factor=0.5,
        phosphorus_availability=0.25,
    )

    direct_neutral = sector.compute(0.0, stocks, neutral_inputs, _ctx())
    direct_stressed = sector.compute(0.0, stocks, stressed_inputs, _ctx())
    assert direct_stressed["lymc"].magnitude == pytest.approx(
        direct_neutral["lymc"].magnitude
    )

    ctx = _ctx(CAPABILITY_ENERGY_SUPPLY, CAPABILITY_PHOSPHORUS)
    cd = sector.compute(0.0, stocks, stressed_inputs, ctx)
    aiph = cd["aiph"].magnitude
    lymc_base = table_lookup(aiph, _LYMC_X, _LYMC_Y)
    lymc_baseline = table_lookup(_AIPH_BASELINE, _LYMC_X, _LYMC_Y)
    m_norm = lymc_base / lymc_baseline
    expected_lymc = (
        lymc_baseline
        * 0.5 ** 0.60
        * m_norm ** _CD_AG_MATERIAL_EXP
        * 0.25 ** _CD_AG_PHOSPHORUS_EXP
    )
    assert cd["lymc"].magnitude == pytest.approx(expected_lymc)
    assert cd["lymc"].magnitude < direct_neutral["lymc"].magnitude

    # The CD extension keeps the canonical MLYMC lookup table (an explicit
    # approximation to the Cobb-Douglas derivative), never a finite difference.
    assert cd["mlymc"].magnitude == pytest.approx(
        table_lookup(aiph, _MLYMC_X, _MLYMC_Y)
    )
    assert np.isfinite(cd["land_yield"].magnitude)

    metadata = sector.metadata()
    approximations = " ".join(metadata["approximations"])  # type: ignore[arg-type]
    assert "Cobb-Douglas" in approximations
    assert "approximation" in approximations
