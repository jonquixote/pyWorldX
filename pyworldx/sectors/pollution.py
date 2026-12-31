"""World3-03 Persistent Pollution sector.

Calibrated to wrld3-03.mdl (Vensim, September 29 2005).

Stocks: PPOL (persistent pollution)
Flows:  PPAPR (pollution appearance rate), PPASR (pollution assimilation rate)
Key auxiliaries: PPOLX (pollution index), AHLM, AHL

  dPPOL/dt = PPAPR - PPASR
  PPASR    = PPOL / (AHL70 * AHLM(PPOLX) * 1.4)
  PPOLX    = PPOL / PPOL70

Pollution generation uses the PCRUM chain from resources, not IO directly:
  PPGIO = PCRUM * POP * FRPM * IMEF * IMTI   (NRUR = PCRUM*POP in base run)
  PPGAO = AIPH * AL * FIPM * AMTI
  PPGR  = (PPGIO + PPGAO) * PPGF
  PPAPR = DELAY3(PPGR, PPTD)

The DELAY3 is implemented as a unity-gain 3-stage cascade of first-order
lags, each with time constant PPTD/3. The output is the third stage itself
(PPAPR = PPDL3), so a constant PPGR eventually yields PPAPR == PPGR for any
PPTD. Stages are initialized to the baseline 1900 generation rate so a
constant baseline forcing does not create an artificial startup ramp.
World3-03 uses PPTD = 20 years; the corrected Nebel et al. (2024)
recalibration uses PPTD = 116.38 years (corrigendum DOI 10.1111/jiec.70042;
provenance and extraction caveats in ``docs/plans/PLAN_NEBEL_NORMALIZE.md``).
"""

from __future__ import annotations

import math

from pyworldx.core.metadata import EquationSource, ValidationStatus, WORLD7Alignment
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import RunContext
from pyworldx.sectors.table_functions import table_lookup

# ── W3-03 canonical tables ────────────────────────────────────────────

# Absorption half-life multiplier: AHLM(PPOLX)
# MDL: AHLM#145.1  X=pollution index (PPOL/PPOL70)
_AHLM_X = (1.0, 251.0, 501.0, 751.0, 1001.0)
_AHLM_Y = (1.0, 11.0, 21.0, 31.0, 41.0)

# Life-expectancy multiplier from pollution (LMPT) -- used by population
# but kept here for cross-reference: same as in population.py
_LMPP_X = (0.0, 10.0, 20.0, 30.0, 40.0, 50.0, 60.0, 70.0, 80.0, 90.0, 100.0)
_LMPP_Y = (1.0, 0.99, 0.97, 0.95, 0.90, 0.85, 0.75, 0.65, 0.55, 0.40, 0.20)

# ── W3-03 constants ───────────────────────────────────────────────────

_PPOL70 = 1.36e8    # persistent pollution in 1970 (reference level)
_AHL70 = 1.5        # absorption half-life in 1970 (years)
_FRPM = 0.02        # fraction of resources as pollution material
_IMEF = 0.1         # industrial material emissions factor
_IMTI = 10.0        # industrial material toxicity index
_AMTI = 1.0         # agricultural material toxicity index
_FIPM = 0.001       # fraction of inputs as pollution material (ag)
_PPTD = 20.0        # World3-03 persistent pollution transmission delay (years); Nebel corrected override = 116.38
_PPGF1 = 1.0        # persistent pollution generation factor (pre-policy)
_AHL_FACTOR = 1.4   # absorption rate divisor factor from MDL
_PPOL0 = 2.5e7      # initial PPOL in 1900

# Baseline 1900 persistent-pollution generation used to initialize the
# DELAY3 stages at steady state (PPGAO0 + PPGIO0):
#   PPGAO0 = 3.5467 * 0.9e9 * 0.001 * 1.0 = 3.192e6
#   PPGIO0 = 2.82625e8 * 0.02 * 0.1 * 10 = 5.6525e6
_INITIAL_PPGR = 8.8445e6


class PollutionSector:
    """World3-03 Persistent Pollution sector.

    Stocks: PPOL (persistent pollution),
            PPDL1/PPDL2/PPDL3 (3-stage delay pipeline for DELAY3)
    Reads:  nrur, aiph, AL, pollution_tech_mult
    Writes: PPOL, pollution_index, pollution_generation, pollution_efficiency
    """

    name = "pollution"
    version = "3.03"
    timestep_hint: float | None = None

    # Parameters
    initial_ppol: float = _PPOL0
    ppol_1970: float = _PPOL70
    ahl70: float = _AHL70
    pptd: float = _PPTD
    initial_pollution_generation: float = _INITIAL_PPGR

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        # Each DELAY3 stage starts at the baseline generation rate, i.e.
        # steady state for constant forcing at that rate (unity DC gain).
        init_gen = self.initial_pollution_generation
        return {
            "PPOL": Quantity(self.initial_ppol, "pollution_units"),
            "PPDL1": Quantity(init_gen, "pollution_units"),
            "PPDL2": Quantity(init_gen, "pollution_units"),
            "PPDL3": Quantity(init_gen, "pollution_units"),
        }

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        ppol = stocks["PPOL"].magnitude
        dl1 = stocks["PPDL1"].magnitude
        dl2 = stocks["PPDL2"].magnitude
        dl3 = stocks["PPDL3"].magnitude

        # Missing inputs default to zero generation (no invented proxies).
        nrur = inputs.get("nrur", Quantity(0.0, "resource_units")).magnitude
        aiph = inputs.get(
            "aiph", Quantity(0.0, "agricultural_inputs_per_hectare")
        ).magnitude
        al = inputs.get("AL", Quantity(0.0, "hectares")).magnitude

        # ── Pollution generation ──────────────────────────────────────
        # Industrial: NRUR = PCRUM * POP * NRUF (base run NRUF=1).
        ppgio = nrur * _FRPM * _IMEF * _IMTI

        # Agricultural (canonical World3-03): AIPH * AL * FIPM * AMTI
        ppgao = aiph * al * _FIPM * _AMTI

        # Technology abatement: higher pollution_tech_mult → cleaner production
        pol_tech = inputs.get(
            "pollution_tech_mult", Quantity(1.0, "dimensionless")
        ).magnitude
        pol_tech = max(pol_tech, 1e-6)

        # Total generation rate (before delay)
        ppgf = _PPGF1  # base run: no technology change
        ppgr = (ppgio + ppgao) * ppgf / pol_tech
        pollution_generation = ppgr

        # ── DELAY3 pipeline (unity-gain 3-stage cascade) ──────────────
        if not math.isfinite(self.pptd) or self.pptd <= 0.0:
            raise ValueError(
                f"PPTD must be positive and finite, got {self.pptd!r}"
            )
        stage_delay = self.pptd / 3.0
        d_dl1 = (ppgr - dl1) / stage_delay
        d_dl2 = (dl1 - dl2) / stage_delay
        d_dl3 = (dl2 - dl3) / stage_delay
        # Output of DELAY3 = output of 3rd stage (unity DC gain)
        ppapr = dl3  # appearance rate

        # ── Pollution index ───────────────────────────────────────────
        ppolx = ppol / self.ppol_1970

        # ── Absorption ────────────────────────────────────────────────
        ahlm = table_lookup(ppolx, _AHLM_X, _AHLM_Y)
        ahl = self.ahl70 * ahlm
        ppasr = ppol / (ahl * _AHL_FACTOR)

        # ── Pollution effect on life expectancy (for population sector)
        pe = table_lookup(ppolx, _LMPP_X, _LMPP_Y)

        return {
            "d_PPOL": Quantity(ppapr - ppasr, "pollution_units"),
            "d_PPDL1": Quantity(d_dl1, "pollution_units"),
            "d_PPDL2": Quantity(d_dl2, "pollution_units"),
            "d_PPDL3": Quantity(d_dl3, "pollution_units"),
            "pollution_index": Quantity(ppolx, "dimensionless"),
            "pollution_efficiency": Quantity(pe, "dimensionless"),
            "pollution_generation": Quantity(pollution_generation, "pollution_units"),
        }

    def declares_reads(self) -> list[str]:
        return ["nrur", "aiph", "AL", "pollution_tech_mult"]

    def declares_writes(self) -> list[str]:
        return [
            "PPOL",
            "PPDL1",
            "PPDL2",
            "PPDL3",
            "pollution_index",
            "pollution_efficiency",
            "pollution_generation",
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
            "equation_source": EquationSource.MEADOWS_SPEC,
            "world7_alignment": WORLD7Alignment.NONE,
            "approximations": [
                "DELAY3 as unity-gain 3-stage first-order cascade (each stage PPTD/3); stages initialized to baseline 1900 generation",
                "PPGF fixed at 1.0 (no pollution technology in base run); pollution_tech_mult divides PPGR as an extension",
                "Industrial generation uses NRUR (PCRUM*POP*NRUF; base run NRUF=1) rather than expanding PCRUM*POP directly",
            ],
            "free_parameters": [
                "initial_ppol",
                "ppol_1970",
                "ahl70",
                "pptd",
                "initial_pollution_generation",
            ],
            "conservation_groups": [],
            "observables": [
                "PPOL",
                "pollution_index",
                "pollution_efficiency",
                "pollution_generation",
            ],
            "unit_notes": "pollution_units, dimensionless; PPTD in years, canonical World3-03 default 20, Nebel corrigendum 116.38",
        }
