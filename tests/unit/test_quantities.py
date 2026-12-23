"""Tests for Quantity arithmetic and unit checking."""

import math

import pytest

from pyworldx.core.quantities import (
    CAPITAL_UNITS,
    DIMENSIONLESS,
    PEOPLE,
    PER_YEAR,
    POLLUTION_UNITS,
    RESOURCE_UNITS,
    YEARS,
    Quantity,
    UnitMismatchError,
)

# ---------------------------------------------------------------------------
# Addition / subtraction — same unit only
# ---------------------------------------------------------------------------

class TestAdditiveArithmetic:
    def test_add_same_unit(self) -> None:
        a = Quantity(10.0, PEOPLE)
        b = Quantity(5.0, PEOPLE)
        result = a + b
        assert result.magnitude == 15.0
        assert result.unit == PEOPLE

    def test_sub_same_unit(self) -> None:
        a = Quantity(10.0, RESOURCE_UNITS)
        b = Quantity(3.0, RESOURCE_UNITS)
        result = a - b
        assert result.magnitude == 7.0

    def test_add_different_units_raises(self) -> None:
        a = Quantity(10.0, PEOPLE)
        b = Quantity(5.0, CAPITAL_UNITS)
        with pytest.raises(UnitMismatchError, match="Cannot add"):
            _ = a + b

    def test_sub_different_units_raises(self) -> None:
        a = Quantity(10.0, POLLUTION_UNITS)
        b = Quantity(5.0, YEARS)
        with pytest.raises(UnitMismatchError, match="Cannot subtract"):
            _ = a - b

    def test_negation(self) -> None:
        a = Quantity(7.0, PEOPLE)
        result = -a
        assert result.magnitude == -7.0
        assert result.unit == PEOPLE

    def test_add_non_quantity_returns_not_implemented(self) -> None:
        a = Quantity(1.0, PEOPLE)
        assert a.__add__(1.0) is NotImplemented
        with pytest.raises(TypeError):
            _ = a + 1.0

    def test_sub_non_quantity_returns_not_implemented(self) -> None:
        a = Quantity(1.0, PEOPLE)
        assert a.__sub__(1.0) is NotImplemented
        with pytest.raises(TypeError):
            _ = a - 1.0


# ---------------------------------------------------------------------------
# Multiplication / division
# ---------------------------------------------------------------------------

class TestMultiplicativeArithmetic:
    def test_mul_dimensionless(self) -> None:
        a = Quantity(10.0, PEOPLE)
        b = Quantity(2.0, DIMENSIONLESS)
        result = a * b
        assert result.magnitude == 20.0
        assert result.unit == PEOPLE

    def test_mul_left_dimensionless(self) -> None:
        result = Quantity(2.0, DIMENSIONLESS) * Quantity(3.0, PEOPLE)
        assert result.magnitude == 6.0
        assert result.unit == PEOPLE

    def test_mul_compound_units(self) -> None:
        result = Quantity(2.0, PEOPLE) * Quantity(3.0, CAPITAL_UNITS)
        assert result.magnitude == 6.0
        assert result.unit == "people*capital_units"

    def test_mul_scalar(self) -> None:
        a = Quantity(5.0, RESOURCE_UNITS)
        result = a * 3.0
        assert result.magnitude == 15.0
        assert result.unit == RESOURCE_UNITS

    def test_mul_non_quantity_returns_not_implemented(self) -> None:
        a = Quantity(2.0, PEOPLE)
        assert a.__mul__("x") is NotImplemented
        with pytest.raises(TypeError):
            _ = a * "x"

    def test_rmul_scalar(self) -> None:
        a = Quantity(5.0, RESOURCE_UNITS)
        result = 3.0 * a
        assert result.magnitude == 15.0
        assert result.unit == RESOURCE_UNITS

    def test_rmul_non_number_returns_not_implemented(self) -> None:
        a = Quantity(2.0, PEOPLE)
        assert a.__rmul__("x") is NotImplemented
        with pytest.raises(TypeError):
            _ = "x" * a

    def test_div_same_unit_yields_dimensionless(self) -> None:
        a = Quantity(10.0, PEOPLE)
        b = Quantity(5.0, PEOPLE)
        result = a / b
        assert result.magnitude == 2.0
        assert result.unit == DIMENSIONLESS

    def test_div_by_dimensionless_preserves_unit(self) -> None:
        result = Quantity(10.0, PEOPLE) / Quantity(2.0, DIMENSIONLESS)
        assert result.magnitude == 5.0
        assert result.unit == PEOPLE

    def test_div_compound_units(self) -> None:
        result = Quantity(10.0, PEOPLE) / Quantity(2.0, YEARS)
        assert result.magnitude == 5.0
        assert result.unit == "people/years"

    def test_div_scalar(self) -> None:
        a = Quantity(10.0, CAPITAL_UNITS)
        result = a / 2.0
        assert result.magnitude == 5.0
        assert result.unit == CAPITAL_UNITS

    def test_div_non_number_returns_not_implemented(self) -> None:
        a = Quantity(2.0, PEOPLE)
        assert a.__truediv__("x") is NotImplemented
        with pytest.raises(TypeError):
            _ = a / "x"

    def test_rtruediv_scalar(self) -> None:
        result = 1.0 / Quantity(2.0, PEOPLE)
        assert result.magnitude == 0.5
        assert result.unit == "dimensionless/people"

    def test_rtruediv_non_number_returns_not_implemented(self) -> None:
        a = Quantity(2.0, PEOPLE)
        assert a.__rtruediv__("x") is NotImplemented
        with pytest.raises(TypeError):
            _ = "x" / a

    def test_per_year_times_years(self) -> None:
        rate = Quantity(0.05, PER_YEAR)
        dt = Quantity(1.0, YEARS)
        result = rate * dt
        assert result.unit == DIMENSIONLESS
        assert math.isclose(result.magnitude, 0.05)

    def test_years_times_per_year(self) -> None:
        result = Quantity(2.0, YEARS) * Quantity(0.5, PER_YEAR)
        assert result.unit == DIMENSIONLESS
        assert math.isclose(result.magnitude, 1.0)

    def test_power(self) -> None:
        a = Quantity(4.0, DIMENSIONLESS)
        result = a ** 0.5
        assert math.isclose(result.magnitude, 2.0)
        assert result.unit == DIMENSIONLESS

    def test_power_dimensioned_unit(self) -> None:
        result = Quantity(3.0, PEOPLE) ** 2
        assert result.magnitude == 9.0
        assert result.unit == "people^2"

    def test_power_non_number_returns_not_implemented(self) -> None:
        a = Quantity(2.0, PEOPLE)
        assert a.__pow__("x") is NotImplemented  # type: ignore[arg-type]
        with pytest.raises(TypeError):
            _ = a ** "x"  # type: ignore[operator]


# ---------------------------------------------------------------------------
# Comparison
# ---------------------------------------------------------------------------

class TestComparison:
    def test_lt(self) -> None:
        assert Quantity(1.0, PEOPLE) < Quantity(2.0, PEOPLE)

    def test_le(self) -> None:
        assert Quantity(1.0, PEOPLE) <= Quantity(1.0, PEOPLE)
        assert Quantity(1.0, PEOPLE) <= Quantity(2.0, PEOPLE)

    def test_gt(self) -> None:
        assert Quantity(5.0, PEOPLE) > Quantity(2.0, PEOPLE)

    def test_ge(self) -> None:
        assert Quantity(5.0, PEOPLE) >= Quantity(5.0, PEOPLE)
        assert Quantity(5.0, PEOPLE) >= Quantity(2.0, PEOPLE)

    @pytest.mark.parametrize(
        "dunder",
        ["__lt__", "__le__", "__gt__", "__ge__"],
    )
    def test_compare_non_quantity_returns_not_implemented(self, dunder: str) -> None:
        q = Quantity(1.0, PEOPLE)
        assert getattr(q, dunder)(1.0) is NotImplemented

    def test_compare_different_units_raises(self) -> None:
        with pytest.raises(UnitMismatchError, match="Cannot compare"):
            _ = Quantity(1.0, PEOPLE) < Quantity(2.0, CAPITAL_UNITS)
        with pytest.raises(UnitMismatchError, match="Cannot compare"):
            _ = Quantity(1.0, PEOPLE) <= Quantity(2.0, CAPITAL_UNITS)
        with pytest.raises(UnitMismatchError, match="Cannot compare"):
            _ = Quantity(1.0, PEOPLE) > Quantity(2.0, CAPITAL_UNITS)
        with pytest.raises(UnitMismatchError, match="Cannot compare"):
            _ = Quantity(1.0, PEOPLE) >= Quantity(2.0, CAPITAL_UNITS)


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

class TestUtility:
    def test_is_finite(self) -> None:
        assert Quantity(1.0, PEOPLE).is_finite()
        assert not Quantity(float("nan"), PEOPLE).is_finite()
        assert not Quantity(float("inf"), PEOPLE).is_finite()

    def test_assert_unit_pass(self) -> None:
        q = Quantity(1.0, PEOPLE)
        assert q.assert_unit(PEOPLE) is q

    def test_assert_unit_fail(self) -> None:
        q = Quantity(1.0, PEOPLE)
        with pytest.raises(UnitMismatchError):
            q.assert_unit(CAPITAL_UNITS)

    def test_float_conversion(self) -> None:
        q = Quantity(42.0, DIMENSIONLESS)
        assert float(q) == 42.0

    def test_repr(self) -> None:
        q = Quantity(42.0, DIMENSIONLESS)
        assert repr(q) == "Quantity(42.0, 'dimensionless')"
