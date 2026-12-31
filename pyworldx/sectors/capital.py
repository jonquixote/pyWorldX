"""World3-03 Capital sector with optional Cobb-Douglas production function.

Calibrated to wrld3-03.mdl (Vensim, September 29 2005).
Phase 2 upgrade: Cobb-Douglas production (Q81, Q64) is an extension used
only when a human-capital provider sector is installed.

Stocks: IC (industrial capital), SC (service capital), LUFD (delayed labor utilization fraction)
Flows:  IC investment/depreciation, SC investment/depreciation, LUFD delay smoothing

  IO   = IC · (1 - FCAOR) · CUF / ICOR        (World3-03, default)
  IO   = A · K^α · R^β · H^γ · CUF            (Cobb-Douglas extension, Q81;
                                               only when a human-capital
                                               provider is installed)
  SO   = SC * CUF / SCOR
  FIOAI = 1 - FIOAA - FIOAS - FIOAC   (residual)

  where:
    K = IC (industrial capital stock)
    R = (1 - FCAOR)  — resource availability proxy
    H = human_capital_multiplier (0-1 index from HumanCapitalSector)
    α = 1.00  (physical capital elasticity)
    β = 0.20  (resource/energy elasticity)
    γ = 0.55  (human capital / skilled labor elasticity)
    α+β+γ = 1.75 (increasing returns; see trade-off note below)
    A = TFP constant, calibrated so IO(1900) = 6.65×10¹⁰
    resource_elasticity (β) applies only to the Cobb-Douglas branch;
    the World3-03 linear branch multiplies by (1 - FCAOR) directly.

  Exponent-sum trade-off (extension only, not World3-03):
    The Q81 prescription α=0.25, β=0.20, γ=0.55 sums to 1.0 (constant
    returns to scale), but with endogenous human capital H declining from
    its 0.30 baseline and capital accumulating over a 200-year horizon,
    K^0.25 growth cannot offset 14-year depreciation and output collapses
    (IC shrinks, population stalls below 2bn). That α=0.25 elasticity was
    the cause. With α=1.00 and A recalibrated to preserve IO(1900), output
    scales linearly with capital and the H/R multipliers modulate growth;
    the cost is α+β+γ=1.75, i.e. increasing returns to scale rather than
    the constant-returns Cobb-Douglas assumption. This design applies only
    to the capability-gated extension and can be dropped independently of
    the six-sector World3-03 run.

Labor subsector (Phase D):
  labor_force = (P2 + P3) * LFPF
  jobs = JPICU*IC + JPSCU*SC + JPHA*AL
  LUF = jobs / labor_force
  CUF = CUF_Table(LUFD)

Key W3-03 corrections and approximations:
  - ALIC1 = 14 years  ->  depreciation = 1/14
  - Default IO = IC * (1 - FCAOR) * CUF / ICOR; only the capability-gated
    Cobb-Douglas extension applies R^beta with R = (1 - FCAOR)
  - FIOAS table corrected to W3-03 values
  - FIOAI is a residual, not a separate table
  - FIOAC (consumption fraction) is the constant FIOAC1 = 0.43; the
    variable post-IET=4000 branch is not implemented (standard-run approximation)
"""

from __future__ import annotations

from pyworldx.core.metadata import EquationSource, ValidationStatus, WORLD7Alignment
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_HUMAN_CAPITAL,
    RunContext,
    ctx_has_capability,
)
from pyworldx.sectors.table_functions import table_lookup

# ── Nonlinear depreciation multiplier ─────────────────────────────────

def depreciation_multiplier(maintenance_ratio: float) -> float:
    """φ(MaintenanceRatio) — nonlinear depreciation acceleration.

    DESIGN NOTE: The notebooks (q11, q54) specify the behavioral shape
    (flat at 1.0 when ratio >= 1.0, spikes to 2.0-4.0x below 1.0) but do
    NOT specify a precise formula. This quadratic function satisfies the
    boundary conditions: φ(1.0)=1.0, φ(0.0)=4.0, monotonic.

    φ = 1 + 3 × (1 - ratio)²
    """
    if maintenance_ratio >= 1.0:
        return 1.0
    if maintenance_ratio <= 0.0:
        return 4.0
    # Quadratic: φ = 1 + 3 × (1 - ratio)²
    return min(1.0 + 3.0 * (1.0 - maintenance_ratio) ** 2, 4.0)


# ── W3-03 canonical tables ────────────────────────────────────────────

# Fraction of IO to services: FIOAS1(SOPC/ISOPC)
# MDL: FIOAS1  X = SOPC/ISOPC ratio
_FIOAS_X = (0.0, 0.5, 1.0, 1.5, 2.0)
_FIOAS_Y = (0.3, 0.2, 0.1, 0.05, 0.0)

# Jobs per industrial capital unit: JPICU(IOPC)
_JPICU_X = (50.0, 200.0, 350.0, 500.0, 650.0, 800.0)
_JPICU_Y = (0.00037, 0.00018, 0.00012, 9e-05, 7e-05, 6e-05)

# Jobs per service capital unit: JPSCU(SOPC)
_JPSCU_X = (50.0, 200.0, 350.0, 500.0, 650.0, 800.0)
_JPSCU_Y = (0.0011, 0.0006, 0.00035, 0.0002, 0.00015, 0.00015)

# Jobs per hectare: JPH(AIPH)
_JPH_X = (2.0, 6.0, 10.0, 14.0, 18.0, 22.0, 26.0, 30.0)
_JPH_Y = (2.0, 0.5, 0.4, 0.3, 0.27, 0.24, 0.2, 0.2)

# Capacity utilization fraction: CUF(LUFD)
_CUF_X = (1.0, 3.0, 5.0, 7.0, 9.0, 11.0)
_CUF_Y = (1.0, 0.9, 0.7, 0.3, 0.1, 0.1)


# ── W3-03 constants ───────────────────────────────────────────────────

_IC0 = 2.1e11       # initial industrial capital (1900)
_SC0 = 1.44e11      # initial service capital (1900)
_ICOR1 = 3.0        # industrial capital-output ratio (years)
_SCOR1 = 1.0        # service capital-output ratio (years)
_FIOAC1 = 0.43      # fraction of IO allocated to consumption (IET=4000)
_ALIC1 = 14.0       # average life of industrial capital (years)
_ALSC1 = 20.0       # average life of service capital (years)

# ── Cobb-Douglas production function parameters (Q81, Q64) ────────────
#
# Q = A · K^α · R^β · H^γ · CUF
#   α = 1.00  (physical capital elasticity; see exponent-sum trade-off)
#   β = 0.20  (resource/energy elasticity)
#   γ = 0.55  (human capital elasticity)
#
# α+β+γ = 1.75 (increasing returns) instead of Q81's constant-returns 1.0.
# With α=0.25, H decay (0.30 -> ~0.07 by 2100) and 14-year capital
# depreciation kept IC shrinking (1900 IC=2.1e11 -> 9.3e10 by 2100) and
# six-sector+human-capital output flat below 10x the 1900 baseline.
# Setting α=1.0 preserves linear capital accumulation while retaining the
# Q81 H^0.55 and R^0.20 elasticities; the trade-off is super-unit scale
# elasticity in this extension only (six-sector direct output is unchanged).
#
# TFP calibration (A) preserving IO(1900)=6.65e10:
#   At 1900: K=2.1e11, R=(1-0.05)=0.95, H=0.3, CUF=1.0
#   A = 6.65e10 / (K^1.0 · R^0.20 · H^0.55 · 1.0)
#   A = 6.65e10 / (2.1e11 · 0.98979 · 0.51572 · 1.0)
#   A ≈ 0.62035593
_CD_ALPHA = 1.00     # physical capital elasticity (trade-off: α+β+γ=1.75)
_CD_BETA = 0.20      # resource/energy elasticity
_CD_GAMMA = 0.55     # human capital elasticity
_CD_TFP = 0.62035593  # total factor productivity, calibrated to IO(1900)=6.65e10
_ENERGY_INTENSITY_CAPITAL = 1.5  # energy_units demanded per industrial_output_unit

# Indicated service output per capita: ISOPC(IOPC)
# MDL: ISOPCT  X = IOPC, from 0 to 1600 step 200
_ISOPC_X = (0.0, 200.0, 400.0, 600.0, 800.0, 1000.0, 1200.0, 1400.0, 1600.0)
_ISOPC_Y = (40.0, 300.0, 640.0, 1000.0, 1220.0, 1450.0, 1650.0, 1800.0, 2000.0)
_LFPF = 0.75        # labor force participation fraction
_LUFDT = 2.0        # labor utilization fraction delay time (years)


class CapitalSector:
    """World3-03 Capital sector with optional Cobb-Douglas production (Q81).

    Default World3-03 production: IO = IC · (1-FCAOR) · CUF / ICOR.
    When a human-capital provider sector is installed, the Cobb-Douglas
    extension is used: IO = A · K^α · R^β · H^γ · CUF, with
    K = IC, R = (1-FCAOR), H = human_capital_multiplier,
    α=1.00, β=0.20, γ=0.55 (α+β+γ=1.75, increasing returns trade-off).
    Mode depends on the run context capability, never on shared-state key
    presence.

    Stocks: IC (industrial capital), SC (service capital), LUFD
    Reads:  fcaor, POP, food_per_capita, service_output_per_capita,
            P2, P3, AL, aiph, human_capital_multiplier
    Writes: IC, SC, industrial_output, industrial_output_per_capita,
            service_output, service_output_per_capita,
            frac_io_to_industry, frac_io_to_services, frac_io_to_agriculture,
            frac_io_to_consumption, labor_force, capacity_utilization_fraction
    """

    name = "capital"
    version = "3.03-cd"
    timestep_hint: float | None = None

    # Parameters (W3-03)
    initial_ic: float = _IC0
    initial_sc: float = _SC0
    icor: float = _ICOR1
    scor: float = _SCOR1
    alic: float = _ALIC1
    alsc: float = _ALSC1
    fioac: float = _FIOAC1  # consumption share; overridable via capital.fioac
    resource_elasticity: float = _CD_BETA  # CD branch only; mutable for scenarios

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {
            "IC": Quantity(self.initial_ic, "capital_units"),
            "SC": Quantity(self.initial_sc, "capital_units"),
            "LUFD": Quantity(1.0, "dimensionless"),
        }

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        ic = stocks["IC"].magnitude
        sc = stocks["SC"].magnitude
        lufd = stocks["LUFD"].magnitude

        # Read core inputs
        pop = inputs.get("POP", Quantity(1.65e9, "persons")).magnitude
        fcaor = inputs.get("fcaor", Quantity(0.05, "dimensionless")).magnitude
        fioaa = inputs.get(
            "frac_io_to_agriculture", Quantity(0.1, "dimensionless")
        ).magnitude
        maintenance_ratio = inputs.get(
            "maintenance_ratio", Quantity(1.0, "dimensionless")
        ).magnitude
        
        # Labor inputs
        p2 = inputs.get("P2", Quantity(7.0e8, "persons")).magnitude
        p3 = inputs.get("P3", Quantity(1.9e8, "persons")).magnitude
        al = inputs.get("AL", Quantity(0.9e9, "hectares")).magnitude
        aiph = inputs.get("aiph", Quantity(2.0, "agricultural_inputs_per_hectare")).magnitude

        # To evaluate tables properly during algebraic loop resolution (where IO isn't stable),
        # we try to use the last stable IOPC/SOPC from inputs or just use a fallback guess.
        iopc_raw = inputs.get("industrial_output_per_capita", Quantity(40.0, "industrial_output_units")).magnitude
        sopc_raw = inputs.get("service_output_per_capita", Quantity(87.0, "service_output_units")).magnitude

        # ── Labor Subsector ───────────────────────────────────────────
        labor_force = (p2 + p3) * _LFPF

        # SEIR labor force multiplier (reduces labor when disease is present)
        seir_labor_mult = inputs.get(
            "labor_force_multiplier", Quantity(1.0, "dimensionless")
        ).magnitude
        effective_labor = labor_force * seir_labor_mult

        pjis = ic * table_lookup(iopc_raw, _JPICU_X, _JPICU_Y)
        pjss = sc * table_lookup(sopc_raw, _JPSCU_X, _JPSCU_Y)
        pjas = al * table_lookup(aiph, _JPH_X, _JPH_Y)
        jobs = pjis + pjss + pjas

        luf = jobs / max(effective_labor, 1.0)
        cuf = table_lookup(lufd, _CUF_X, _CUF_Y)
        
        d_lufd = (luf - lufd) / max(_LUFDT, 1e-6)

        # ── Industrial output ─────────────────────────────────────────
        # Selection is capability-based: only an installed human-capital
        # provider unlocks the Cobb-Douglas extension. A stray
        # human_capital_multiplier key cannot switch modes.
        if not ctx_has_capability(ctx, CAPABILITY_HUMAN_CAPITAL):
            # World3-03: output is proportional to capital so reinvested
            # output compounds. Keep ICOR effective.
            io_raw = (
                ic
                * max(1.0 - fcaor, 0.0)
                * cuf
                / max(self.icor, 1e-9)
            )
        else:
            # Cobb-Douglas (Q81): IO = A · K^α · R^β · H^γ · CUF
            #   K = IC (industrial capital)
            #   R = (1 - FCAOR) — resource availability (0-1)
            #   H = human_capital_multiplier (0-1 index),
            #       neutral 1.0 if the active provider has not written yet
            h_q = inputs.get(
                "human_capital_multiplier",
                Quantity(1.0, "dimensionless"),
            )
            k_input = max(ic, 1.0)
            r_input = max(1.0 - fcaor, 1e-6)
            h_input = max(h_q.magnitude, 1e-6)
            io_raw = (
                _CD_TFP
                * k_input ** _CD_ALPHA
                * r_input ** self.resource_elasticity
                * h_input ** _CD_GAMMA
                * cuf
            )

        # Gini inequality tax: high inequality (low resource_share_bot90) reduces
        # effective labor productivity because the working majority is resource-starved.
        # Neutral = 0.50; egalitarian (>0.50) yields a small bonus; oligarchic (<0.50) penalty.
        resource_share_bot90 = inputs.get(
            "resource_share_bot90", Quantity(0.50, "dimensionless")
        ).magnitude
        resource_share_bot90 = max(0.0, min(resource_share_bot90, 1.0))
        _INEQ_COEFF = 0.5  # 1% output change per 2pp shift in resource_share
        inequality_labor_mult = max(
            0.5,
            min(1.5, 1.0 + _INEQ_COEFF * (resource_share_bot90 - 0.50)),
        )

        io = io_raw * inequality_labor_mult
        iopc = io / max(pop, 1.0)

        # ── Service output ────────────────────────────────────────────
        so = sc * cuf / self.scor
        sopc = so / max(pop, 1.0)

        # ── IO allocation fractions ───────────────────────────────────
        # FIOAA: read from shared state (computed by agriculture sector)

        # FIOAS: services allocation based on service adequacy
        # ISOPC is dynamic in W3-03: rises with IOPC (economic development)
        isopc = table_lookup(iopc, _ISOPC_X, _ISOPC_Y)
        sopc_ratio = sopc / max(isopc, 1.0)
        fioas = table_lookup(sopc_ratio, _FIOAS_X, _FIOAS_Y)

        # FIOAC: constant consumption share in World3-03 until IET=4000
        fioac = self.fioac

        # FIOAI: industrial investment is the residual
        fioai = max(1.0 - fioaa - fioas - fioac, 0.0)

        # Energy supply constraint: only meaningful when an energy supply
        # provider is installed. Without one the gate is neutral even if a
        # stray energy_supply_factor key holds a non-neutral value.
        if ctx_has_capability(ctx, CAPABILITY_ENERGY_SUPPLY):
            esf = inputs.get(
                "energy_supply_factor", Quantity(1.0, "dimensionless")
            ).magnitude
            esf = max(0.0, min(esf, 1.0))
        else:
            esf = 1.0

        # Financial resilience: gate investment when balance sheets are stressed
        fin_res = inputs.get(
            "financial_resilience", Quantity(1.0, "dimensionless")
        ).magnitude
        fin_res = max(0.0, min(fin_res, 1.0))

        investment_gate = esf * fin_res

        # Tech R&D cost: fraction of IO spent on technology advancement
        tech_cost_fraction = inputs.get(
            "tech_cost_fraction", Quantity(0.0, "dimensionless")
        ).magnitude
        tech_cost_fraction = max(0.0, min(tech_cost_fraction, 1.0))  # clamp to valid fraction
        tech_rd_cost = io * tech_cost_fraction

        # ── Energy sector IO draw (capital conservation) ──────────────
        # Subtract energy sector investments before allocating remaining IO
        fossil_inv = inputs.get(
            "fossil_sector_investment", Quantity(0.0, "capital_units")
        ).magnitude
        tech_inv = inputs.get(
            "tech_sector_investment", Quantity(0.0, "capital_units")
        ).magnitude
        sust_inv = inputs.get(
            "sust_sector_investment", Quantity(0.0, "capital_units")
        ).magnitude
        energy_sector_draw = fossil_inv + tech_inv + sust_inv
        io_for_capital = max(io - energy_sector_draw - tech_rd_cost, 0.0)

        # ── Investment and depreciation flows ─────────────────────────
        ic_investment = io_for_capital * fioai * investment_gate
        sc_investment = io_for_capital * fioas * investment_gate
        phi = depreciation_multiplier(maintenance_ratio)
        ic_depreciation = (ic / self.alic) * phi
        sc_depreciation = (sc / self.alsc) * phi

        # Trapped capital refund: tech metals scarcity strands energy investment;
        # those funds return to the productive capital pool
        trapped_capital_refund = inputs.get(
            "trapped_capital", Quantity(0.0, "capital_units")
        ).magnitude

        energy_demand_capital = io * _ENERGY_INTENSITY_CAPITAL

        return {
            "d_IC": Quantity(
                ic_investment - ic_depreciation + trapped_capital_refund, "capital_units"
            ),
            "d_SC": Quantity(sc_investment - sc_depreciation, "capital_units"),
            "d_LUFD": Quantity(d_lufd, "dimensionless"),
            "industrial_output": Quantity(io, "industrial_output_units"),
            "industrial_output_per_capita": Quantity(iopc, "industrial_output_units"),
            "service_output": Quantity(so, "service_output_units"),
            "service_output_per_capita": Quantity(sopc, "service_output_units"),
            "frac_io_to_industry": Quantity(fioai, "dimensionless"),
            "frac_io_to_services": Quantity(fioas, "dimensionless"),
            "frac_io_to_consumption": Quantity(fioac, "dimensionless"),
            "labor_force": Quantity(labor_force, "persons"),
            "capacity_utilization_fraction": Quantity(cuf, "dimensionless"),
            "energy_demand_capital": Quantity(energy_demand_capital, "energy_units"),
        }

    def declares_reads(self) -> list[str]:
        return [
            "fcaor",
            "POP",
            "P2",
            "P3",
            "AL",
            "aiph",
            "food_per_capita",
            "frac_io_to_agriculture",
            "industrial_output_per_capita",
            "service_output_per_capita",
            "maintenance_ratio",
            "human_capital_multiplier",
            "labor_force_multiplier",
            "energy_supply_factor",
            "financial_resilience",
            "fossil_sector_investment",
            "tech_sector_investment",
            "sust_sector_investment",
            "trapped_capital",
            "resource_share_bot90",
            "tech_cost_fraction",
        ]

    def declares_writes(self) -> list[str]:
        return [
            "IC",
            "SC",
            "LUFD",
            "industrial_output",
            "industrial_output_per_capita",
            "service_output",
            "service_output_per_capita",
            "frac_io_to_industry",
            "frac_io_to_services",
            "frac_io_to_consumption",
            "labor_force",
            "capacity_utilization_fraction",
            "energy_demand_capital",
        ]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return [
            {
                "name": "capital_pollution_loop",
                "variables": [
                    "industrial_output",
                    "pollution_index",
                    "pollution_efficiency",
                ],
                "scope": "cross_sector",
                "solver": "fixed_point",
                "tol": 1e-10,
                "max_iter": 100,
            }
        ]

    def metadata(self) -> dict[str, object]:
        return {
            "validation_status": ValidationStatus.EMPIRICALLY_ANCHORED,
            "equation_source": EquationSource.SYNTHESIZED_FROM_PRIMARY_LITERATURE,
            "world7_alignment": WORLD7Alignment.APPROXIMATE,
            "approximations": [
                "Cobb-Douglas IO = A·K^1.00·R^0.20·H^0.55·CUF (Q81 extension) is used only when a human-capital provider is installed",
                "Cobb-Douglas exponents sum to 1.75 (increasing returns) rather than Q81's 1.0 so capital accumulation and H decay do not stall the full 200-year run",
                "FIOAC fixed at FIOAC1=0.43; variable FIOACV after IET=4000 not implemented",
                "R proxy: (1-FCAOR) resource availability",
            ],
            "free_parameters": [
                "icor", "scor", "alic", "alsc", "fioac", "maintenance_ratio",
                "_CD_TFP", "_CD_ALPHA", "_CD_BETA", "_CD_GAMMA",
            ],
            "conservation_groups": [],
            "observables": [
                "IC",
                "SC",
                "industrial_output",
                "industrial_output_per_capita",
                "service_output",
                "service_output_per_capita",
                "labor_force",
                "capacity_utilization_fraction",
            ],
            "unit_notes": "capital_units, industrial_output_units",
        }
