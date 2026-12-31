"""WS1: provider capability detection and capability-gated equations.

Mode selection must depend on installed provider sectors (via RunContext
capabilities), never on raw shared-state key presence or registrar output.
"""
from __future__ import annotations

import pytest

from pyworldx.core.central_registrar import EJ_SCALE, CentralRegistrar
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.agriculture import AgricultureSector
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    CAPABILITY_PHOSPHORUS,
    RunContext,
    ctx_has_capability,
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
from tests._phase2_helpers import base_shared, make_ctx


def _six_sectors() -> list[object]:
    return [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
    ]


# ── Capability API and detection ─────────────────────────────────────


class TestCapabilities:
    def test_run_context_stores_and_normalizes_capabilities(self) -> None:
        ctx = RunContext(capabilities={CAPABILITY_PHOSPHORUS})
        assert isinstance(ctx.capabilities, frozenset)
        assert ctx.has_capability(CAPABILITY_PHOSPHORUS)
        assert not ctx.has_capability(CAPABILITY_ENERGY_SUPPLY)

    def test_ctx_has_capability_tolerates_minimal_test_double(self) -> None:
        fake = type("FakeCtx", (), {"shared_state": {}, "dt": 1.0})()
        assert not ctx_has_capability(fake, CAPABILITY_ENERGY_SUPPLY)
        fake.capabilities = frozenset({CAPABILITY_ENERGY_SUPPLY})
        assert ctx_has_capability(fake, CAPABILITY_ENERGY_SUPPLY)

    def test_detect_capabilities_six_world3_sectors_none(self) -> None:
        assert detect_capabilities(_six_sectors()) == frozenset()

    def test_detect_capabilities_skips_objects_without_callable_writes(
        self,
    ) -> None:
        no_writes = type("NoWrites", (), {})()
        non_callable = type(
            "NonCallableWrites", (), {"declares_writes": ("POP",)}
        )()
        assert detect_capabilities([no_writes, non_callable]) == frozenset()

    def test_detect_capabilities_individual_providers(self) -> None:
        assert detect_capabilities([HumanCapitalSector()]) == frozenset(
            {CAPABILITY_HUMAN_CAPITAL}
        )
        assert detect_capabilities([PhosphorusSector()]) == frozenset(
            {CAPABILITY_PHOSPHORUS}
        )
        energy = [
            EnergyFossilSector(),
            EnergySustainableSector(),
            EnergyTechnologySector(),
        ]
        assert detect_capabilities(energy) == frozenset(
            {CAPABILITY_ENERGY_SUPPLY}
        )

    def test_detect_capabilities_combined(self) -> None:
        sectors = _six_sectors() + [
            HumanCapitalSector(),
            PhosphorusSector(),
            EnergyFossilSector(),
        ]
        assert detect_capabilities(sectors) == frozenset(
            {
                CAPABILITY_HUMAN_CAPITAL,
                CAPABILITY_PHOSPHORUS,
                CAPABILITY_ENERGY_SUPPLY,
            }
        )


# ── Capital mode selection ───────────────────────────────────────────


def _capital_compute(capabilities: frozenset[str], **input_overrides: float):
    sector = CapitalSector()
    ctx = make_ctx(capabilities=capabilities)
    stocks = sector.init_stocks(ctx)
    shared = base_shared(**input_overrides)
    return sector.compute(0.0, stocks, shared, ctx)


class TestCapitalCapabilityModes:
    def test_no_human_capital_provider_ignores_raw_key(self) -> None:
        low = _capital_compute(frozenset(), human_capital_multiplier=0.0)
        high = _capital_compute(frozenset(), human_capital_multiplier=1.0)
        assert low["industrial_output"].magnitude > 0
        assert low["industrial_output"].magnitude == pytest.approx(
            high["industrial_output"].magnitude
        )

    def test_human_capital_provider_enables_cd_dependence(self) -> None:
        cap = frozenset({CAPABILITY_HUMAN_CAPITAL})
        low = _capital_compute(cap, human_capital_multiplier=0.3)
        high = _capital_compute(cap, human_capital_multiplier=1.0)
        assert high["industrial_output"].magnitude > low["industrial_output"].magnitude

    def test_energy_gate_neutral_without_provider_even_at_zero(self) -> None:
        neutral = _capital_compute(
            frozenset(), energy_supply_factor=1.0
        )
        zero = _capital_compute(frozenset(), energy_supply_factor=0.0)
        assert zero["d_IC"].magnitude == pytest.approx(
            neutral["d_IC"].magnitude
        )

    def test_energy_provider_enables_constraint(self) -> None:
        cap = frozenset({CAPABILITY_ENERGY_SUPPLY})
        full = _capital_compute(cap, energy_supply_factor=1.0)
        low = _capital_compute(cap, energy_supply_factor=0.5)
        zero = _capital_compute(cap, energy_supply_factor=0.0)
        assert low["d_IC"].magnitude < full["d_IC"].magnitude
        assert zero["d_IC"].magnitude < low["d_IC"].magnitude

    def test_energy_provider_does_not_enable_cd_without_human_capital(self) -> None:
        cap = frozenset({CAPABILITY_ENERGY_SUPPLY})
        high_h = _capital_compute(
            cap, human_capital_multiplier=1.0, energy_supply_factor=1.0
        )
        low_h = _capital_compute(
            cap, human_capital_multiplier=0.1, energy_supply_factor=1.0
        )
        assert high_h["industrial_output"].magnitude == pytest.approx(
            low_h["industrial_output"].magnitude
        )

    def test_linear_output_proportional_to_ic_and_inverse_icor(self) -> None:
        ctx = make_ctx()
        sector = CapitalSector()
        inputs = base_shared(
            fcaor=0.05,
            POP=1.65e9,
            P2=7e8,
            P3=3e8,
            AL=9e8,
            aiph=100.0,
            food_per_capita=300.0,
            frac_io_to_agriculture=0.1,
            service_output_per_capita=87.0,
            maintenance_ratio=1.0,
        )
        stocks = sector.init_stocks(ctx)
        base_io = sector.compute(0.0, stocks, inputs, ctx)[
            "industrial_output"
        ].magnitude

        stocks_2x = dict(stocks)
        stocks_2x["IC"] = Quantity(
            stocks["IC"].magnitude * 2.0, stocks["IC"].unit
        )
        io_2x = sector.compute(0.0, stocks_2x, inputs, ctx)[
            "industrial_output"
        ].magnitude
        assert io_2x == pytest.approx(base_io * 2.0)

        sector_double_icor = CapitalSector()
        sector_double_icor.icor = sector.icor * 2.0
        io_double_icor = sector_double_icor.compute(
            0.0, stocks, inputs, ctx
        )["industrial_output"].magnitude
        assert io_double_icor == pytest.approx(base_io * 0.5)

    def test_linear_output_scales_with_one_minus_fcaor(self) -> None:
        low = _capital_compute(frozenset(), fcaor=0.05)
        high = _capital_compute(frozenset(), fcaor=0.45)
        ratio = high["industrial_output"].magnitude / low[
            "industrial_output"
        ].magnitude
        assert ratio == pytest.approx((1.0 - 0.45) / (1.0 - 0.05))

    def test_fioac_constant_default_and_override(self) -> None:
        default = _capital_compute(frozenset())
        assert default["frac_io_to_consumption"].magnitude == pytest.approx(
            0.43
        )

        sector = CapitalSector()
        sector.fioac = 0.25
        ctx = make_ctx()
        stocks = sector.init_stocks(ctx)
        inputs = base_shared(
            fcaor=0.05,
            POP=1.65e9,
            P2=7e8,
            P3=3e8,
            AL=9e8,
            aiph=100.0,
            food_per_capita=300.0,
            frac_io_to_agriculture=0.1,
            service_output_per_capita=87.0,
            maintenance_ratio=1.0,
        )
        overridden = sector.compute(0.0, stocks, inputs, ctx)
        assert overridden["frac_io_to_consumption"].magnitude == pytest.approx(
            0.25
        )
        # Lower consumption share leaves more IO available for investment.
        assert overridden["d_IC"].magnitude > default["d_IC"].magnitude


# ── Agriculture mode selection ───────────────────────────────────────


def _agriculture_compute(
    capabilities: frozenset[str], **input_overrides: float
):
    sector = AgricultureSector()
    ctx = make_ctx(capabilities=capabilities)
    stocks = sector.init_stocks(ctx)
    shared = base_shared(**input_overrides)
    return sector.compute(0.0, stocks, shared, ctx)


class TestAgricultureCapabilityModes:
    def test_no_provider_ignores_raw_energy_and_phosphorus_keys(self) -> None:
        base = _agriculture_compute(frozenset())
        stressed = _agriculture_compute(
            frozenset(),
            energy_supply_factor=0.0,
            phosphorus_availability=0.1,
        )
        assert base["land_yield"].magnitude == pytest.approx(
            stressed["land_yield"].magnitude
        )
        assert base["aiph"].magnitude == pytest.approx(
            stressed["aiph"].magnitude
        )

    def test_energy_provider_uses_esf_and_ignores_phosphorus(self) -> None:
        cap = frozenset({CAPABILITY_ENERGY_SUPPLY})
        full_clean = _agriculture_compute(
            cap, energy_supply_factor=1.0, phosphorus_availability=1.0
        )
        full_low_p = _agriculture_compute(
            cap, energy_supply_factor=1.0, phosphorus_availability=0.1
        )
        low_esf = _agriculture_compute(
            cap, energy_supply_factor=0.25, phosphorus_availability=1.0
        )
        # Phosphorus key must not matter without the phosphorus provider.
        assert full_low_p["land_yield"].magnitude == pytest.approx(
            full_clean["land_yield"].magnitude
        )
        assert low_esf["land_yield"].magnitude < full_clean["land_yield"].magnitude

    def test_phosphorus_provider_uses_p_and_ignores_energy(self) -> None:
        cap = frozenset({CAPABILITY_PHOSPHORUS})
        full_clean = _agriculture_compute(
            cap, energy_supply_factor=1.0, phosphorus_availability=1.0
        )
        full_low_esf = _agriculture_compute(
            cap, energy_supply_factor=0.1, phosphorus_availability=1.0
        )
        low_p = _agriculture_compute(
            cap, energy_supply_factor=1.0, phosphorus_availability=0.25
        )
        # Energy key must not matter without the energy provider.
        assert full_low_esf["land_yield"].magnitude == pytest.approx(
            full_clean["land_yield"].magnitude
        )
        assert low_p["land_yield"].magnitude < full_clean["land_yield"].magnitude

    def test_phosphorus_provider_absent_key_defaults_to_neutral(self) -> None:
        cap = frozenset({CAPABILITY_PHOSPHORUS})
        sector = AgricultureSector()
        ctx = make_ctx(capabilities=cap)
        stocks = sector.init_stocks(ctx)
        shared = base_shared()
        shared.pop("phosphorus_availability", None)
        implicit = sector.compute(0.0, stocks, shared, ctx)
        explicit = _agriculture_compute(
            cap, phosphorus_availability=1.0, energy_supply_factor=1.0
        )
        assert implicit["land_yield"].magnitude == pytest.approx(
            explicit["land_yield"].magnitude
        )

    def test_both_providers_apply_both_factors(self) -> None:
        cap = frozenset(
            {CAPABILITY_ENERGY_SUPPLY, CAPABILITY_PHOSPHORUS}
        )
        full = _agriculture_compute(
            cap, energy_supply_factor=1.0, phosphorus_availability=1.0
        )
        low = _agriculture_compute(
            cap, energy_supply_factor=0.5, phosphorus_availability=0.5
        )
        assert low["land_yield"].magnitude < full["land_yield"].magnitude


# ── CentralRegistrar neutral / constrained semantics ────────────────


def _demand_shared(demand_ej: float = 1000.0) -> dict[str, Quantity]:
    return {
        "energy_demand_capital": Quantity(
            demand_ej / EJ_SCALE, "energy_units"
        ),
    }


class TestRegistrarProviderSemantics:
    def test_no_provider_with_demand_is_neutral_and_not_breached(self) -> None:
        registrar = CentralRegistrar(enabled=True)
        shared = _demand_shared()
        result = registrar.resolve(shared, has_supply_provider=False)
        assert shared["energy_supply_factor"].magnitude == 1.0
        assert result.multipliers == {"capital": 1.0}
        assert not result.ceiling_breached
        assert result.total_supply == 0.0

    def test_no_provider_ignores_stray_supply_keys(self) -> None:
        registrar = CentralRegistrar(enabled=True)
        shared = _demand_shared()
        shared["fossil_output"] = Quantity(0.0, "energy_units")
        result = registrar.resolve(shared, has_supply_provider=False)
        assert shared["energy_supply_factor"].magnitude == 1.0
        assert not result.ceiling_breached

    def test_no_demands_neutral_factor_only_without_supply_provider(
        self,
    ) -> None:
        registrar = CentralRegistrar(enabled=True)
        no_provider_shared: dict[str, Quantity] = {}
        no_provider = registrar.resolve(
            no_provider_shared, has_supply_provider=False
        )
        assert no_provider_shared["energy_supply_factor"].magnitude == 1.0
        assert no_provider_shared["total_energy_demand_ej"].magnitude == 0.0
        assert no_provider.total_demand == 0.0
        assert no_provider.total_supply == 0.0

        provider_shared: dict[str, Quantity] = {}
        provider = registrar.resolve(
            provider_shared, has_supply_provider=True
        )
        assert "energy_supply_factor" not in provider_shared
        assert provider_shared["total_energy_demand_ej"].magnitude == 0.0
        assert provider.total_demand == 0.0

    def test_provider_zero_supply_is_genuinely_constrained(self) -> None:
        registrar = CentralRegistrar(enabled=True)
        shared = _demand_shared()
        shared["fossil_output"] = Quantity(0.0, "energy_units")
        result = registrar.resolve(shared, has_supply_provider=True)
        assert shared["energy_supply_factor"].magnitude == 0.0
        assert result.ceiling_breached

    def test_provider_adequate_supply_is_unconstrained(self) -> None:
        registrar = CentralRegistrar(energy_ceiling=1.0)
        shared = _demand_shared(demand_ej=1000.0)
        shared["fossil_output"] = Quantity(
            5000.0 / EJ_SCALE, "energy_units"
        )
        result = registrar.resolve(shared, has_supply_provider=True)
        assert shared["energy_supply_factor"].magnitude == 1.0
        assert not result.ceiling_breached
        assert result.multipliers == {"capital": 1.0}

    def test_mixed_low_supply_feeds_capital_and_agriculture(self) -> None:
        registrar = CentralRegistrar(energy_ceiling=1.0)
        shared = _demand_shared(demand_ej=1000.0)
        shared["fossil_output"] = Quantity(
            250.0 / EJ_SCALE, "energy_units"
        )
        registrar.resolve(shared, has_supply_provider=True)
        esf = shared["energy_supply_factor"].magnitude
        assert 0.0 < esf < 1.0

        caps = frozenset(
            {CAPABILITY_ENERGY_SUPPLY, CAPABILITY_HUMAN_CAPITAL}
        )
        cap_ctx = make_ctx(capabilities=caps)
        cap_sector = CapitalSector()
        cap_stocks = cap_sector.init_stocks(cap_ctx)
        cap_inputs = {**base_shared(), **shared}
        constrained_cap = cap_sector.compute(
            0.0, cap_stocks, cap_inputs, cap_ctx
        )
        unconstrained = dict(cap_inputs)
        unconstrained["energy_supply_factor"] = Quantity(
            1.0, "dimensionless"
        )
        full_cap = cap_sector.compute(
            0.0, cap_stocks, unconstrained, cap_ctx
        )
        assert constrained_cap["d_IC"].magnitude < full_cap["d_IC"].magnitude

        ag_ctx = make_ctx(capabilities=caps)
        ag_sector = AgricultureSector()
        ag_stocks = ag_sector.init_stocks(ag_ctx)
        constrained_ag = ag_sector.compute(
            0.0, ag_stocks, cap_inputs, ag_ctx
        )
        full_ag_inputs = dict(cap_inputs)
        full_ag_inputs["energy_supply_factor"] = Quantity(
            1.0, "dimensionless"
        )
        full_ag = ag_sector.compute(
            0.0, ag_stocks, full_ag_inputs, ag_ctx
        )
        assert (
            constrained_ag["land_yield"].magnitude
            < full_ag["land_yield"].magnitude
        )
