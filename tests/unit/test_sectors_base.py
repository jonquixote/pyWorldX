"""Tests for the base sector contract and RunContext."""

from __future__ import annotations

import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.sectors.base import RunContext


class TestRunContext:
    def test_defaults_and_per_instance_shared_state(self) -> None:
        first = RunContext()
        second = RunContext()
        assert first.master_dt == 1.0
        assert (first.t_start, first.t_end) == (0.0, 200.0)
        first.shared_state["ready"] = Quantity(1.0, "dimensionless")
        assert second.shared_state == {}

    def test_get_input_returns_present_value(self) -> None:
        expected = Quantity(7.0, "units")
        ctx = RunContext(shared_state={"x": expected})
        assert ctx.get_input("x") is expected

    def test_get_input_missing_raises_with_available_names(self) -> None:
        ctx = RunContext(shared_state={"a": Quantity(1.0, "dimensionless")})
        with pytest.raises(KeyError, match="Required input 'b' not found") as exc:
            ctx.get_input("b")
        assert "'a'" in str(exc.value)
