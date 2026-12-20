"""Coverage-focused engine tests for FULL tracing and bootstrap paths."""

from __future__ import annotations

import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.graph import LoopInfo
from pyworldx.core.metadata import EquationSource
from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import RunContext


class _TraceSector:
    def __init__(self, name: str, equation_source: object) -> None:
        self.name = name
        self.version = "1.0"
        self.timestep_hint: float | None = None
        self.equation_source = equation_source

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {f"S_{self.name}": Quantity(10.0, "units")}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        return {
            f"{self.name}_out": Quantity(1.0 + t, "units"),
            f"d_S_{self.name}": Quantity(0.0, "units"),
        }

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"equation_source": self.equation_source}

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return [f"{self.name}_out", f"d_S_{self.name}"]


class _FastSector:
    """Sub-stepped sector that can fail on a chosen compute call."""

    def __init__(self, fail_on_call: int | None = None) -> None:
        self.name = "fast"
        self.version = "1.0"
        self.timestep_hint = 0.5
        self.fail_on_call = fail_on_call
        self.calls = 0

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"S": Quantity(10.0, "units")}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        self.calls += 1
        if self.fail_on_call is not None and self.calls == self.fail_on_call:
            raise KeyError("missing input")
        return {
            "OUT": Quantity(1.0, "units"),
            "d_S": Quantity(0.0, "units"),
        }

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"preferred_substep_integrator": "rk4"}

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return ["OUT", "d_S"]


def test_full_trace_emits_refs_and_handles_equation_sources() -> None:
    sectors = [
        _TraceSector("trace_enum", EquationSource.MEADOWS_SPEC),
        _TraceSector("trace_str", "empirical_fit"),
        _TraceSector("trace_bad", "not_a_real_source"),
    ]
    engine = Engine(
        sectors=sectors,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
        trace_level="FULL",
    )
    result = engine.run()
    refs = result.trace_ref
    assert refs is not None
    assert isinstance(refs, list)
    by_sector = {ref.sector: ref.equation_source for ref in refs}
    assert by_sector["trace_enum"] is EquationSource.MEADOWS_SPEC
    assert by_sector["trace_str"] is EquationSource.EMPIRICAL_FIT
    assert by_sector["trace_bad"] is EquationSource.PLACEHOLDER
    assert len(refs) == 3


def test_substepped_loop_entries_are_skipped() -> None:
    sector = _FastSector()
    engine = Engine(
        sectors=[sector],
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    engine.dep_graph.loops.append(
        LoopInfo(
            name="substepped_only",
            sector_names=[sector.name],
            variables=[],
            declared=True,
        )
    )
    result = engine.run()
    assert len(result.time_index) == 2


def test_strict_bootstrap_pass1_raises_substepped_error() -> None:
    engine = Engine(
        sectors=[_FastSector(fail_on_call=1)],
        strict_bootstrap=True,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    with pytest.raises(KeyError):
        engine.run()


def test_nonstrict_bootstrap_pass1_swallows_substepped_error() -> None:
    engine = Engine(
        sectors=[_FastSector(fail_on_call=1)],
        strict_bootstrap=False,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    result = engine.run()
    assert len(result.time_index) == 2


def test_strict_bootstrap_pass3b_raises_substepped_error() -> None:
    engine = Engine(
        sectors=[_FastSector(fail_on_call=2)],
        strict_bootstrap=True,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    with pytest.raises(KeyError):
        engine.run()


def test_nonstrict_bootstrap_pass3b_swallows_substepped_error() -> None:
    engine = Engine(
        sectors=[_FastSector(fail_on_call=2)],
        strict_bootstrap=False,
        t_start=0.0,
        t_end=1.0,
        master_dt=1.0,
    )
    result = engine.run()
    assert len(result.time_index) == 2
