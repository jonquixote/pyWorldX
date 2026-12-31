"""World3-03 Agriculture sector with optional Cobb-Douglas yield function.

Direct-mode tables and equations are reconstructed from wrld3-03.mdl
(Vensim, September 29 2005). Phase 2 adds an optional Cobb-Douglas
land-yield extension (Q71, Q84), gated on installed energy-supply or
phosphorus-provider sectors; it is not part of the World3-03 standard run.

Stocks: AL (arable land), LFERT (land fertility),
        PAL (undeveloped potentially arable land),
        PFR (perceived food ratio), CAI (smoothed agricultural inputs,
        implementing canonical ``AI``)
Flows:  land development, land erosion, land urbanization
        land fertility degradation, land fertility regeneration
        PAL depletion, perceived-food-ratio adjustment

  food = AL * LY * LFH * (1 - PL)
  LY   = LFERT * LYMC(AIPH) * LYMAP           (World3-03 direct mode)
  LY   = LFERT * LYMC_CD * LYMAP              (only when an energy or
                                               phosphorus provider is installed)
  LYMC_CD = A_ag * E^0.60 * M^0.20 * P^0.20   (Cobb-Douglas extension, Q71)
  AIPH = AI * (1 - FALM) / AL
  FALM = FALM_table(PFR)
  d_PFR = (FPC / SFPC - PFR) / FSPD
  DCPH = DCPH_table(PAL / PALT)
  MPLD = LY / (DCPH * SD)
  MPAI = ALAI * LY * MLYMC(AIPH) / LYMC
  MPAI/MPLD feed FIALD(MPLD / MPAI); MPLD uses the effective yield LY
  (including LYMAP and, when active, extension multipliers).

Mode selection depends on RunContext capabilities (installed provider
sectors), never on raw shared-state key presence.

Known direct-mode approximations (also listed in ``metadata()``):
  - CAI stock stores canonical smoothed agricultural inputs (canonical AI),
    initialized to the 1900 equilibrium estimate 3.325e9.
  - Land fertility degradation/regeneration uses simplified pollution and
    inherent-fertility terms rather than the full LFDR/LFRT chains.
  - Urban-industrial land use uses a capped per-capita flow rather than the
    canonical UIL stock / UILPC table.
  - PYEAR table-pair switching, non-unit LYF, and non-standard FIOAA2/
    IFPC2/LYMAP2/LLMY2/ALAI2 branches are not implemented (their standard-run
    values are identical to the implemented branch).
  - CD mode uses the canonical MLYMC table with LYMC_CD rather than an
    analytic derivative of the Cobb-Douglas expression.
"""

from __future__ import annotations

from pyworldx.core.metadata import EquationSource, ValidationStatus, WORLD7Alignment
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import (
    CAPABILITY_ENERGY_SUPPLY,
    CAPABILITY_PHOSPHORUS,
    RunContext,
    ctx_has_capability,
)
from pyworldx.sectors.table_functions import table_lookup

# ── W3-03 canonical tables ────────────────────────────────────────────

# Land yield multiplier from capital: LYMC(AIPH)
# Source: wrld3-03.mdl, land yield multiplier from capital table
# (LYMCT#102.1; LYMC#102). X = agricultural input per hectare ($/ha/yr).
_LYMC_X = (
    0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0, 320.0, 360.0,
    400.0, 440.0, 480.0, 520.0, 560.0, 600.0, 640.0, 680.0, 720.0, 760.0,
    800.0, 840.0, 880.0, 920.0, 960.0, 1000.0,
)
_LYMC_Y = (
    1.0, 3.0, 4.5, 5.0, 5.3, 5.6, 5.9, 6.1, 6.35, 6.6,
    6.9, 7.2, 7.4, 7.6, 7.8, 8.0, 8.2, 8.4, 8.6, 8.8,
    9.0, 9.2, 9.4, 9.6, 9.8, 10.0,
)

# Marginal land yield multiplier from capital: MLYMC(AIPH)
# Source: wrld3-03.mdl, marginal land yield multiplier from capital table
# (MLYMCT#111.1; MLYMC#111). X = agricultural input per hectare ($/ha/yr).
_MLYMC_X = (
    0.0, 40.0, 80.0, 120.0, 160.0, 200.0, 240.0, 280.0,
    320.0, 360.0, 400.0, 440.0, 480.0, 520.0, 560.0, 600.0,
)
_MLYMC_Y = (
    0.075, 0.03, 0.015, 0.011, 0.009, 0.008, 0.007, 0.006,
    0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005, 0.005,
)

# Fraction of IO to agriculture: FIOAA1(FPC/IFPC)
# MDL: FIOAA1  X = food per capita / indicated food per capita
_FIOAA_X = (0.0, 0.5, 1.0, 1.5, 2.0, 2.5)
_FIOAA_Y = (0.4, 0.2, 0.1, 0.025, 0.0, 0.0)

# Indicated food per capita: IFPC(IOPC) — rising food expectation with development
# MDL: IFPC1T / IFPC2T (identical in Standard Run)
_IFPC_X = (0.0, 200.0, 400.0, 600.0, 800.0, 1000.0, 1200.0, 1400.0, 1600.0)
_IFPC_Y = (230.0, 480.0, 690.0, 850.0, 970.0, 1070.0, 1150.0, 1210.0, 1250.0)

# Land yield multiplier from air pollution: LYMAP1(IO/IO70)
# MDL: LYMAP1#106  X = pollution proxy (IO relative to 1970)
_LYMAP1_X = (0.0, 10.0, 20.0, 30.0)
_LYMAP1_Y = (1.0, 1.0, 0.7, 0.4)

# Land life multiplier from land yield: LLMY1(LY/ILF)
# MDL: LLMY1#112  X = land yield / inherent land fertility
_LLMY1_X = (0.0, 1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0)
_LLMY1_Y = (1.2, 1.0, 0.63, 0.36, 0.16, 0.055, 0.04, 0.025, 0.015, 0.01)

# Fraction of inputs to land development: FIALD(MPLD/MPAI)
# MDL: FIALDT  X = marginal productivity ratio (land/ag-input)
_FIALD_X = (0.0, 0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 1.75, 2.0)
_FIALD_Y = (0.0, 0.05, 0.15, 0.30, 0.50, 0.70, 0.85, 0.95, 1.0)

# Development cost per hectare: DCPH(PAL/PALT)
# MDL: DCPHT  X = remaining potential arable fraction (PAL/PALT)
_DCPH_X = (0.0, 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0)
_DCPH_Y = (100000.0, 7400.0, 5200.0, 3500.0, 2400.0, 1500.0,
           750.0, 300.0, 150.0, 75.0, 50.0)

# Fraction of agricultural inputs to land maintenance: FALM(PFR)
# MDL: FALMT  X = perceived food ratio (FPC/SFPC, smoothed)
_FALM_X = (0.0, 1.0, 2.0, 3.0, 4.0)
_FALM_Y = (0.0, 0.04, 0.07, 0.09, 0.10)

# ── W3-03 constants ───────────────────────────────────────────────────

_AL0 = 0.9e9         # initial arable land (hectares, 1900)
_PAL0 = 2.3e9        # initial undeveloped potentially arable land (PAL)
_PALT = 3.2e9        # total potential arable land (PALT)
_LFERT0 = 600.0      # initial land fertility (veg equiv kg/ha/yr)
_LFH = 0.7           # land fraction harvested
_PL = 0.1            # processing loss fraction
_IO70 = 7.9e11       # industrial output in 1970 (reference)
_SFPC = 230.0        # subsistence food per capita
_ILF = 600.0         # inherent land fertility (for LLMY normalization)
_ALLN = 6000.0       # average life of land (years, normal)
_UILDT = 10.0        # urban-industrial land development time
_UILPC = 0.005       # urban-industrial land per capita (ha)
_ALAI = 2.0          # average lifetime of agricultural inputs (years)
_SD = 0.07           # social discount / marginal-productivity denominator
_FSPD = 2.0          # food shortage perception delay (years)
_PFR0 = 1.0          # initial perceived food ratio

# ── Cobb-Douglas LYMC parameters (Q71, Q84) ─────────────────────────
#
# LYMC_CD = A_ag · E^0.60 · M^0.20 · P^0.20
#   E = energy supply factor (normalized, 1.0 at baseline)
#   M = LYMC(AIPH) / LYMC(AIPH_baseline) — material/capital input
#   P = phosphorus availability (0-1, from PhosphorusSector)
#
# At 1900: AIPH_baseline ≈ 3.547, LYMC_baseline ≈ 1.177
# A_ag = LYMC_baseline so that at E=1, M=1, P=1 we get the original
_CD_AG_ENERGY_EXP = 0.60   # energy elasticity
_CD_AG_MATERIAL_EXP = 0.20  # material/capital elasticity
_CD_AG_PHOSPHORUS_EXP = 0.20  # phosphorus elasticity
_AIPH_BASELINE = 3.547     # 1900 equilibrium AIPH


class AgricultureSector:
    """World3-03 Agriculture sector with optional Cobb-Douglas yield (Q71).

    Default direct-mode equations are World3-03 reconstructed (LYMC/MLYMC
    tables, PAL/PALT development cost, PFR-smoothed FALM, effective-yield
    marginal productivities). The Cobb-Douglas extension
    LYMC_CD = A_ag · E^0.60 · M^0.20 · P^0.20 is used only when the run
    context has an energy_supply or phosphorus capability (installed
    provider sectors); an individually absent provider factor defaults to
    neutral 1.0. Mode never depends on raw shared-state key presence.

    E = energy supply factor, M = capital input (from LYMC table),
    P = phosphorus availability.

    Stocks: AL (arable land), LFERT (land fertility),
            PAL (undeveloped potentially arable land), PFR (perceived
            food ratio), CAI (smoothed agricultural inputs / canonical AI)
    Reads:  industrial_output, POP, pollution_index,
            phosphorus_availability, heat_shock_multiplier, esp_multiplier,
            energy_supply_factor, soc_resilience_multiplier,
            agriculture_tech_mult, trade_food_loss
    Writes: AL, LFERT, PAL, PFR, CAI, food, food_per_capita, land_yield,
            frac_io_to_agriculture, aiph, fiald, falm, lymc, mlymc, mpai,
            mpld, dcph, pfr
    """

    name = "agriculture"
    version = "3.03"
    timestep_hint: float | None = None

    # Parameters
    initial_arable_land: float = _AL0
    initial_potential_arable_land: float = _PAL0
    total_potential_arable_land: float = _PALT
    initial_land_fertility: float = _LFERT0
    initial_perceived_food_ratio: float = _PFR0
    land_development_rate: float = 0.005  # legacy parameter; not used by W3-03 LDR
    sfpc: float = _SFPC

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        # CAI stores the smoothed agricultural-input stock (canonical AI).
        # Initialize to the 1900 equilibrium estimate so AIPH starts near
        # the canonical 1900 baseline; see module docstring approximation note.
        cai_init = 0.0665e12 * 0.1 * 0.5
        return {
            "AL": Quantity(self.initial_arable_land, "hectares"),
            "LFERT": Quantity(self.initial_land_fertility, "veg_equiv_kg_per_ha_yr"),
            "PAL": Quantity(self.initial_potential_arable_land, "hectares"),
            "PFR": Quantity(self.initial_perceived_food_ratio, "dimensionless"),
            "CAI": Quantity(cai_init, "agricultural_input_units"),
        }

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        al = stocks["AL"].magnitude
        lfert = stocks["LFERT"].magnitude
        cai = stocks["CAI"].magnitude
        pal_q = stocks.get("PAL")
        pal = (
            pal_q.magnitude
            if pal_q is not None
            else self.initial_potential_arable_land
        )
        pfr_q = stocks.get("PFR")
        pfr = (
            pfr_q.magnitude
            if pfr_q is not None
            else self.initial_perceived_food_ratio
        )

        # Read inputs
        io = inputs.get(
            "industrial_output", Quantity(6.65e10, "industrial_output_units")
        ).magnitude
        pop = inputs.get("POP", Quantity(1.65e9, "persons")).magnitude
        pi = inputs.get(
            "pollution_index", Quantity(0.0, "dimensionless")
        ).magnitude

        iopc = io / max(pop, 1.0)

        # ── Perceived food ratio and maintenance share ────────────────
        # FALM depends on the smoothed perceived food ratio PFR (a stock),
        # not on instantaneous food_per_capita input.
        falm = table_lookup(pfr, _FALM_X, _FALM_Y)
        ai_productive = cai * (1.0 - falm)
        aiph = ai_productive / max(al, 1.0)

        # ── Canonical yield lookup tables ─────────────────────────────
        lymc_base = table_lookup(aiph, _LYMC_X, _LYMC_Y)
        mlymc = table_lookup(aiph, _MLYMC_X, _MLYMC_Y)

        # ── Land yield multiplier selection ───────────────────────────
        # Direct World3-03 mode uses LYMC(AIPH). The Cobb-Douglas form
        # (Q71, Q84) applies only when an energy-supply or phosphorus
        # provider sector is installed; absent provider inputs default to
        # neutral 1.0. Raw shared keys never switch the mode.
        has_energy_provider = ctx_has_capability(ctx, CAPABILITY_ENERGY_SUPPLY)
        has_phosphorus_provider = ctx_has_capability(
            ctx, CAPABILITY_PHOSPHORUS
        )
        lymc_baseline = table_lookup(_AIPH_BASELINE, _LYMC_X, _LYMC_Y)
        m_norm = max(lymc_base / lymc_baseline, 1e-6)

        if not (has_energy_provider or has_phosphorus_provider):
            lymc = lymc_base
        else:
            if has_energy_provider:
                e_factor = max(
                    inputs.get(
                        "energy_supply_factor",
                        Quantity(1.0, "dimensionless"),
                    ).magnitude,
                    1e-6,
                )
            else:
                e_factor = 1.0
            if has_phosphorus_provider:
                p_avail = max(
                    inputs.get(
                        "phosphorus_availability",
                        Quantity(1.0, "dimensionless"),
                    ).magnitude,
                    1e-6,
                )
            else:
                p_avail = 1.0
            lymc = (
                lymc_baseline
                * e_factor ** _CD_AG_ENERGY_EXP
                * m_norm ** _CD_AG_MATERIAL_EXP
                * p_avail ** _CD_AG_PHOSPHORUS_EXP
            )

        # Air pollution effect on yield
        io_ratio = io / _IO70
        lymap = table_lookup(io_ratio, _LYMAP1_X, _LYMAP1_Y)

        # Extension yield multipliers (neutral 1.0 when inactive)
        heat_shock = inputs.get(
            "heat_shock_multiplier",
            Quantity(1.0, "dimensionless"),
        ).magnitude
        esp_mult = inputs.get(
            "esp_multiplier",
            Quantity(1.0, "dimensionless"),
        ).magnitude
        soc_resilience = inputs.get(
            "soc_resilience_multiplier",
            Quantity(1.0, "dimensionless"),
        ).magnitude
        ag_tech_mult = inputs.get(
            "agriculture_tech_mult", Quantity(1.0, "dimensionless")
        ).magnitude

        # Effective land yield: LFERT * LYMC * LYMAP plus active extension
        # multipliers. MPLD/MPAI below use this same effective yield.
        ly = (
            lfert
            * lymc
            * lymap
            * heat_shock
            * esp_mult
            * soc_resilience
            * ag_tech_mult
        )
        land_yield = ly

        # ── Food production ───────────────────────────────────────────
        food = al * land_yield * _LFH * (1.0 - _PL)
        # Subtract food lost in trade transit (spoilage published by regional_trade)
        trade_food_loss = max(
            inputs.get("trade_food_loss", Quantity(0.0, "food_units")).magnitude,
            0.0,
        )
        food = max(food - trade_food_loss, 0.0)
        fpc = food / max(pop, 1.0)

        # ── Agricultural input allocation (FPC/IFPC) ──────────────────
        ifpc = table_lookup(iopc, _IFPC_X, _IFPC_Y)
        fpc_ratio_alloc = fpc / max(ifpc, 1.0)
        fioaa = table_lookup(fpc_ratio_alloc, _FIOAA_X, _FIOAA_Y)

        # ── Marginal productivities and allocation split ──────────────
        # DCPH uses remaining potentially arable land PAL relative to PALT.
        pal_fraction = pal / max(self.total_potential_arable_land, 1.0)
        dcph = table_lookup(pal_fraction, _DCPH_X, _DCPH_Y)

        mpld = ly / (max(dcph, 1e-6) * _SD)
        mpai = max(_ALAI * ly * mlymc / max(lymc, 1e-12), 1e-10)
        fiald = table_lookup(mpld / mpai, _FIALD_X, _FIALD_Y)

        # ── TAI and CAI (AI) dynamics ─────────────────────────────────
        tai = io * fioaa
        cai_input = tai * (1.0 - fiald)
        d_cai = (cai_input - cai) / _ALAI

        # ── Land dynamics ─────────────────────────────────────────────
        # LDR = TAI * FIALD / DCPH (W3-03 canonical)
        land_dev = tai * fiald / max(dcph, 1e-6)
        d_pal = -land_dev

        # Land erosion via land life: LLMY determines land lifetime
        ly_ratio = land_yield / _ILF
        llmy = table_lookup(ly_ratio, _LLMY1_X, _LLMY1_Y)
        land_life = _ALLN * llmy
        land_erosion = al / max(land_life, 1.0)

        # Urban-industrial land use (simplified; see module docstring)
        land_urban = pop * _UILPC / _UILDT * min(iopc / 400.0, 2.0)
        land_urban = min(land_urban, al * 0.01)  # cap at 1% of AL per year

        d_al = land_dev - land_erosion - land_urban

        # ── Perceived food ratio dynamics ─────────────────────────────
        fr = fpc / max(self.sfpc, 1e-9)
        d_pfr = (fr - pfr) / _FSPD

        # ── Land fertility dynamics ───────────────────────────────────
        # Degradation from pollution (simplified: use pollution index as proxy)
        lfdr = lfert * 0.1 * max(pi - 1.0, 0.0) / max(pi + 10.0, 1.0)

        # Regeneration toward inherent fertility
        lfr = (_ILF - lfert) * 0.02 if lfert < _ILF else 0.0

        d_lfert = lfr - lfdr

        return {
            "d_AL": Quantity(d_al, "hectares"),
            "d_LFERT": Quantity(d_lfert, "veg_equiv_kg_per_ha_yr"),
            "d_PAL": Quantity(d_pal, "hectares"),
            "d_PFR": Quantity(d_pfr, "dimensionless"),
            "d_CAI": Quantity(d_cai, "agricultural_input_units"),
            "food": Quantity(food, "food_units"),
            "food_per_capita": Quantity(fpc, "food_units_per_person"),
            "land_yield": Quantity(land_yield, "kg_per_hectare_year"),
            "frac_io_to_agriculture": Quantity(fioaa, "dimensionless"),
            "aiph": Quantity(aiph, "agricultural_inputs_per_hectare"),
            "fiald": Quantity(fiald, "dimensionless"),
            "falm": Quantity(falm, "dimensionless"),
            "pfr": Quantity(pfr, "dimensionless"),
            "lymc": Quantity(lymc, "dimensionless"),
            "mlymc": Quantity(mlymc, "dimensionless"),
            "mpai": Quantity(mpai, "kg_per_dollar"),
            "mpld": Quantity(mpld, "kg_per_dollar"),
            "dcph": Quantity(dcph, "dollars_per_hectare"),
        }

    def declares_reads(self) -> list[str]:
        return [
            "industrial_output",
            "POP",
            "pollution_index",
            "phosphorus_availability",
            "heat_shock_multiplier",
            "esp_multiplier",
            "energy_supply_factor",
            "soc_resilience_multiplier",
            "agriculture_tech_mult",
            "trade_food_loss",
        ]

    def declares_writes(self) -> list[str]:
        return [
            "AL",
            "LFERT",
            "PAL",
            "PFR",
            "CAI",
            "food",
            "food_per_capita",
            "land_yield",
            "frac_io_to_agriculture",
            "aiph",
            "fiald",
            "falm",
            "pfr",
            "lymc",
            "mlymc",
            "mpai",
            "mpld",
            "dcph",
        ]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {
            "validation_status": ValidationStatus.EMPIRICALLY_ANCHORED,
            "equation_source": EquationSource.WORLD3_RECONSTRUCTED,
            "world7_alignment": WORLD7Alignment.APPROXIMATE,
            "approximations": [
                "CAI stock implements canonical smoothed agricultural inputs (AI) rather than the canonical algebraic CAI; initialized to 1900 equilibrium estimate 3.325e9",
                "Land fertility degradation/regeneration uses simplified pollution-index and inherent-fertility terms rather than full LFDR/LFRT chains",
                "Urban-industrial land use uses a capped per-capita flow rather than the canonical UIL stock/UILPC table",
                "World3 PYEAR table-pair switching, non-unit LYF, and non-standard FIOAA2/IFPC2/LYMAP2/LLMY2/ALAI2 branches are not implemented; standard-run branches are identical",
                "Cobb-Douglas LYMC = A·E^0.60·M^0.20·P^0.20 (Q71) is an extension used only when an energy-supply or phosphorus provider is installed",
                "CD mode uses the canonical MLYMC(AIPH) table with LYMC_CD as an approximation to the derivative of the Cobb-Douglas expression",
                "M normalized from existing LYMC table",
                "Absent energy/phosphorus provider factor defaults to neutral 1.0",
            ],
            "free_parameters": [
                "initial_arable_land",
                "initial_potential_arable_land",
                "total_potential_arable_land",
                "initial_land_fertility",
                "initial_perceived_food_ratio",
                "land_development_rate",
                "sfpc",
                "_CD_AG_ENERGY_EXP",
                "_CD_AG_MATERIAL_EXP",
                "_CD_AG_PHOSPHORUS_EXP",
            ],
            "conservation_groups": [],
            "observables": [
                "AL",
                "LFERT",
                "PAL",
                "PFR",
                "food",
                "food_per_capita",
                "land_yield",
                "frac_io_to_agriculture",
                "aiph",
                "fiald",
                "falm",
                "lymc",
                "mlymc",
                "mpai",
                "mpld",
                "dcph",
            ],
            "unit_notes": "hectares, food_units, kg/hectare/year; PFR/LYMC/MLYMC dimensionless",
        }
