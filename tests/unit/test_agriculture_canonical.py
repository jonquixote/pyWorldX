"""WS2: canonical World3-03 direct-mode agriculture equations and tables.

Tests pin the canonical LYMC/MLYMC tables, PAL/PALT development cost,
PFR smoothing, effective-yield marginal productivities, and the
capability-gated Cobb-Douglas extension scope.
"""

from __future__ import annotations

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.metadata import EquationSource
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.agriculture import (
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
from pyworldx.sectors.capital import CapitalSector
from pyworldx.sectors.pollution import PollutionSector
from pyworldx.sectors.population import PopulationSector
from pyworldx.sectors.resources import ResourcesSector
from pyworldx.sectors.table_functions import table_lookup
from pyworldx.sectors.welfare import WelfareSector
from tests._phase2_helpers import base_shared, make_ctx


def _compute(
    sector: AgricultureSector | None = None,
    stocks: dict[str, Quantity] | None = None,
    **input_overrides: float,
):
    sector = sector or AgricultureSector()
    ctx = make_ctx()
    stocks = stocks if stocks is not None else sector.init_stocks(ctx)
    return sector.compute(0.0, stocks, base_shared(**input_overrides), ctx)


# ── Canonical tables ─────────────────────────────────────────────────


def test_lymc_table_matches_canonical_26_points() -> None:
    assert _LYMC_X == (
        0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0, 320.0, 360.0,
        400.0, 440.0, 480.0, 520.0, 560.0, 600.0, 640.0, 680.0, 720.0,
        760.0, 800.0, 840.0, 880.0, 920.0, 960.0, 1000.0,
    )
    assert _LYMC_Y == (
        1.0, 3.0, 4.5, 5.0, 5.3, 5.6, 5.9, 6.1, 6.35, 6.6,
        6.9, 7.2, 7.4, 7.6, 7.8, 8.0, 8.2, 8.4, 8.6, 8.8,
        9.0, 9.2, 9.4, 9.6, 9.8, 10.0,
    )


def test_mlymc_table_matches_canonical_lookup() -> None:
    assert _MLYMC_X == (
        0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0,
        320.0, 360.0, 400.0, 440.0, 480.0, 520.0, 560.0, 600.0,
    )
    assert _MLYMC_Y == (
        0.075, 0.03, 0.015, 0.011, 0.009, 0.008, 0.007, 0.006,
        0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005,
    )


def test_lymc_corrected_interior_points() -> None:
    # Values from wrld3-03.mdl LYMCT#102.1 at 80-320 $/ha/yr.
    assert table_lookup(80.0, _LYMC_X, _LYMC_Y) == pytest.approx(4.5)
    assert table_lookup(120.0, _LYMC_X, _LYMC_Y) == pytest.approx(5.0)
    assert table_lookup(160.0, _LYMC_X, _LYMC_Y) == pytest.approx(5.3)
    assert table_lookup(200.0, _LYMC_X, _LYMC_Y) == pytest.approx(5.6)
    assert table_lookup(240.0, _LYMC_X, _LYMC_Y) == pytest.approx(5.9)
    assert table_lookup(280.0, _LYMC_X, _LYMC_Y) == pytest.approx(6.1)
    assert table_lookup(320.0, _LYMC_X, _LYMC_Y) == pytest.approx(6.35)


def test_mlymc_clamps_outside_table_range() -> None:
    assert table_lookup(600.0, _MLYMC_X, _MLYMC_Y) == pytest.approx(0.005)
    assert table_lookup(10_000.0, _MLYMC_X, _MLYMC_Y) == pytest.approx(0.005)

    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    # AIPH >> 600: MLYMC saturates at 0.005.
    stocks["CAI"] = Quantity(1.0e14, "agricultural_input_units")
    out = sector.compute(0.0, stocks, base_shared(), ctx)
    assert out["aiph"].magnitude > 600.0
    assert out["mlymc"].magnitude == pytest.approx(0.005)


# ── Stocks, MIT manifest, and canonical direct yield ─────────────────


def test_init_stocks_includes_canonical_pal_and_pfr() -> None:
    sector = AgricultureSector()
    stocks = sector.init_stocks(make_ctx())
    assert stocks["PAL"].magnitude == pytest.approx(2.3e9)
    assert stocks["PFR"].magnitude == pytest.approx(1.0)
    assert sector.total_potential_arable_land == pytest.approx(3.2e9)
    for key in ("PAL", "PFR"):
        assert key in sector.declares_writes()


def test_direct_yield_equals_lfert_lymc_lymap_with_neutral_extensions() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    io = 6.65e10
    out_omitted = sector.compute(
        0.0,
        stocks,
        base_shared(industrial_output=io, POP=1.65e9),
        ctx,
    )
    out_neutral = sector.compute(
        0.0,
        stocks,
        base_shared(
            industrial_output=io,
            POP=1.65e9,
            heat_shock_multiplier=1.0,
            esp_multiplier=1.0,
            soc_resilience_multiplier=1.0,
            agriculture_tech_mult=1.0,
        ),
        ctx,
    )
    assert out_omitted["land_yield"].magnitude == pytest.approx(
        out_neutral["land_yield"].magnitude
    )
    aiph = out_omitted["aiph"].magnitude
    lymc = table_lookup(aiph, _LYMC_X, _LYMC_Y)
    lymap = table_lookup(io / 7.9e11, _LYMAP1_X, _LYMAP1_Y)
    expected = 600.0 * lymc * lymap
    assert out_omitted["land_yield"].magnitude == pytest.approx(expected)


def test_extension_multiplier_enters_effective_yield_and_marginal_products() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    base = sector.compute(0.0, stocks, base_shared(), ctx)
    boosted = sector.compute(
        0.0, stocks, base_shared(agriculture_tech_mult=1.3), ctx
    )
    assert boosted["land_yield"].magnitude == pytest.approx(
        1.3 * base["land_yield"].magnitude
    )
    assert boosted["mpld"].magnitude == pytest.approx(
        1.3 * base["mpld"].magnitude
    )
    assert boosted["mpai"].magnitude == pytest.approx(
        1.3 * base["mpai"].magnitude
    )


# ── PAL / PALT and DCPH ──────────────────────────────────────────────


def test_pal_decreases_only_by_land_development() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    io = 1.0e11
    out = sector.compute(0.0, stocks, base_shared(industrial_output=io), ctx)

    dcph = table_lookup(
        stocks["PAL"].magnitude / sector.total_potential_arable_land,
        _DCPH_X,
        _DCPH_Y,
    )
    assert out["dcph"].magnitude == pytest.approx(dcph)
    tai = io * out["frac_io_to_agriculture"].magnitude
    land_dev = tai * out["fiald"].magnitude / dcph
    assert out["d_PAL"].magnitude == pytest.approx(-land_dev)
    assert out["d_PAL"].magnitude <= 0.0


def test_dcph_uses_pal_over_palt_not_al_proxy() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    stocks["AL"] = Quantity(0.9e9, "hectares")
    stocks["PAL"] = Quantity(1.6e9, "hectares")
    out = sector.compute(0.0, stocks, base_shared(), ctx)

    canonical = table_lookup(1.6e9 / 3.2e9, _DCPH_X, _DCPH_Y)
    naive_proxy = table_lookup(1.0 - 0.9e9 / 3.2e9, _DCPH_X, _DCPH_Y)
    assert out["dcph"].magnitude == pytest.approx(canonical)
    assert abs(out["dcph"].magnitude - naive_proxy) > 100.0

    # Erosion changing AL alone must not change DCPH.
    stocks_eroded = dict(stocks)
    stocks_eroded["AL"] = Quantity(0.5e9, "hectares")
    out_eroded = sector.compute(0.0, stocks_eroded, base_shared(), ctx)
    assert out_eroded["dcph"].magnitude == pytest.approx(canonical)


# ── PFR smoothing and FALM ───────────────────────────────────────────


def test_pfr_smoothing_and_falm_follow_stock_not_raw_fpc_input() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)

    low_input = base_shared(food_per_capita=50.0)
    high_input = base_shared(food_per_capita=900.0)
    out_low = sector.compute(0.0, stocks, low_input, ctx)
    out_high = sector.compute(0.0, stocks, high_input, ctx)

    # Raw shared-state FPC input must not bypass PFR smoothing.
    assert out_low["falm"].magnitude == pytest.approx(
        out_high["falm"].magnitude
    )
    assert out_low["falm"].magnitude == pytest.approx(
        table_lookup(1.0, _FALM_X, _FALM_Y)
    )
    assert out_low["land_yield"].magnitude == pytest.approx(
        out_high["land_yield"].magnitude
    )

    # d_PFR relaxes toward computed FPC/SFPC with 2-year perception delay.
    fpc = out_low["food_per_capita"].magnitude
    expected_d_pfr = (fpc / sector.sfpc - 1.0) / 2.0
    assert out_low["d_PFR"].magnitude == pytest.approx(expected_d_pfr)

    # A higher PFR stock raises FALM and lowers productive AIPH; its flow
    # relaxes toward the same target more slowly/negatively.
    stocks_high = dict(stocks)
    stocks_high["PFR"] = Quantity(2.0, "dimensionless")
    out_high_pfr = sector.compute(0.0, stocks_high, low_input, ctx)
    assert out_high_pfr["falm"].magnitude == pytest.approx(
        table_lookup(2.0, _FALM_X, _FALM_Y)
    )
    assert out_high_pfr["aiph"].magnitude < out_low["aiph"].magnitude
    assert out_high_pfr["d_PFR"].magnitude < out_low["d_PFR"].magnitude


# ── MPAI / MPLD / FIALD ──────────────────────────────────────────────


def test_mpld_and_mpai_match_canonical_formulas() -> None:
    out = _compute()
    ly = out["land_yield"].magnitude
    dcph = out["dcph"].magnitude
    lymc = out["lymc"].magnitude
    mlymc = out["mlymc"].magnitude

    expected_mpld = ly / (dcph * 0.07)
    expected_mpai = 2.0 * ly * mlymc / lymc
    assert out["mpld"].magnitude == pytest.approx(expected_mpld)
    assert out["mpai"].magnitude == pytest.approx(expected_mpai)
    assert out["fiald"].magnitude == pytest.approx(
        table_lookup(expected_mpld / expected_mpai, _FIALD_X, _FIALD_Y)
    )


def test_mpld_includes_lymap_pollution_yield_factor() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()
    stocks = sector.init_stocks(ctx)
    # IO/IO70 = 0.084 -> LYMAP=1.0; IO/IO70 = 20 -> LYMAP=0.7
    uncontaminated = sector.compute(
        0.0, stocks, base_shared(industrial_output=6.65e10), ctx
    )
    polluted = sector.compute(
        0.0, stocks, base_shared(industrial_output=20.0 * 7.9e11), ctx
    )
    assert table_lookup(20.0, _LYMAP1_X, _LYMAP1_Y) == pytest.approx(0.7)
    assert polluted["land_yield"].magnitude == pytest.approx(
        0.7 * uncontaminated["land_yield"].magnitude
    )
    assert polluted["mpld"].magnitude == pytest.approx(
        0.7 * uncontaminated["mpld"].magnitude
    )


def test_fiald_saturates_at_table_bounds() -> None:
    sector = AgricultureSector()
    ctx = make_ctx()

    # PAL -> 0 gives DCPH=100000; zero effective yield saturates FIALD=0.
    stocks_low = sector.init_stocks(ctx)
    stocks_low["PAL"] = Quantity(0.0, "hectares")
    stocks_low["LFERT"] = Quantity(0.0, "veg_equiv_kg_per_ha_yr")
    out_low = sector.compute(0.0, stocks_low, base_shared(), ctx)
    assert out_low["dcph"].magnitude == pytest.approx(100000.0)
    assert out_low["fiald"].magnitude == pytest.approx(0.0)

    # Very high AIPH gives large MPLD/MPAI -> FIALD=1.
    stocks_high = sector.init_stocks(ctx)
    stocks_high["CAI"] = Quantity(1.0e14, "agricultural_input_units")
    out_high = sector.compute(0.0, stocks_high, base_shared(), ctx)
    assert out_high["fiald"].magnitude == pytest.approx(1.0)


# ── Metadata and six-sector trajectory sanity ────────────────────────


def test_metadata_states_world3_reconstruction_and_approximations() -> None:
    meta = AgricultureSector().metadata()
    assert meta["equation_source"] == EquationSource.WORLD3_RECONSTRUCTED
    approximations = " ".join(meta["approximations"])
    assert "Cobb-Douglas" in approximations
    assert "CAI" in approximations


@pytest.fixture(scope="module")
def standard_run():
    result = Engine(
        sectors=[
            PopulationSector(),
            CapitalSector(),
            AgricultureSector(),
            ResourcesSector(),
            PollutionSector(),
            WelfareSector(),
        ],
        t_start=0.0,
        t_end=200.0,
        master_dt=1.0,
    ).run()
    return result


def test_six_sector_standard_run_remains_non_flat(standard_run) -> None:
    traj = standard_run.trajectories
    pop = traj["POP"]
    io = traj["industrial_output"]
    assert pop[1] > 1.6e9
    assert traj["food_per_capita"][1] > 100.0
    assert np.max(pop) > 5.0 * pop[0]
    assert np.max(io) > 10.0 * io[0]
    pop_peak_year = 1900 + int(np.argmax(pop))
    io_peak_year = 1900 + int(np.argmax(io))
    assert 2005 <= pop_peak_year <= 2055
    assert 2005 <= io_peak_year <= 2055
    assert pop[-1] < 0.75 * np.max(pop)
    assert io[-1] < 0.75 * np.max(io)

    pal = traj["PAL"]
    pfr = traj["PFR"]
    assert np.all(np.diff(pal) <= 1e-9)
    assert pal[-1] < 0.5 * pal[0]
    assert np.all(np.isfinite(pfr))
    assert pfr[-1] < np.max(pfr)
