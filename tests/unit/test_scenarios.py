"""Tests for scenario management."""

from __future__ import annotations

import pytest

from pyworldx.scenarios.scenario import (
    BUILTIN_SCENARIOS,
    OverrideApplicationError,
    PolicyEvent,
    PolicyShape,
    Scenario,
    apply_parameter_overrides,
    baseline_world3,
)


class TestPolicyEvent:
    def test_step_before_start(self) -> None:
        pe = PolicyEvent("x", PolicyShape.STEP, t_start=50.0, magnitude=10.0)
        assert pe.apply(100.0, 30.0) == 100.0

    def test_step_after_start(self) -> None:
        pe = PolicyEvent("x", PolicyShape.STEP, t_start=50.0, magnitude=10.0)
        assert pe.apply(100.0, 60.0) == 110.0

    def test_step_with_end(self) -> None:
        pe = PolicyEvent(
            "x", PolicyShape.STEP, t_start=50.0, t_end=80.0, magnitude=10.0
        )
        assert pe.apply(100.0, 60.0) == 110.0
        assert pe.apply(100.0, 90.0) == 100.0  # after t_end

    def test_ramp(self) -> None:
        pe = PolicyEvent(
            "x", PolicyShape.RAMP, t_start=10.0, t_end=20.0, rate=5.0
        )
        assert pe.apply(100.0, 5.0) == 100.0  # before start
        assert pe.apply(100.0, 15.0) == 125.0  # 5 years * rate 5
        assert pe.apply(100.0, 25.0) == 150.0  # capped at t_end-t_start=10

    def test_pulse(self) -> None:
        pe = PolicyEvent(
            "x", PolicyShape.PULSE, t_start=10.0, t_end=15.0, magnitude=50.0
        )
        assert pe.apply(100.0, 12.0) == 150.0
        assert pe.apply(100.0, 20.0) == 100.0

    def test_custom(self) -> None:
        pe = PolicyEvent(
            "x",
            PolicyShape.CUSTOM,
            t_start=0.0,
            custom_fn=lambda base, t: base * (1 + t / 100),
        )
        assert pe.apply(100.0, 50.0) == 150.0

    def test_custom_without_fn_returns_baseline(self) -> None:
        pe = PolicyEvent("x", PolicyShape.CUSTOM, t_start=0.0)
        assert pe.apply(100.0, 50.0) == 100.0

    def test_invalid_target_kind_raises(self) -> None:
        with pytest.raises(ValueError, match="target_kind must be"):
            PolicyEvent(
                "x",
                PolicyShape.STEP,
                t_start=0.0,
                target_kind="bogus",  # type: ignore[arg-type]
            )


class TestScenario:
    def test_baseline(self) -> None:
        s = baseline_world3()
        assert s.name == "baseline_world3"
        assert len(s.parameter_overrides) == 0

    def test_apply_policies(self) -> None:
        s = Scenario(
            name="test",
            description="test",
            start_year=1900,
            end_year=2100,
            policy_events=[
                PolicyEvent("x", PolicyShape.STEP, t_start=50.0, magnitude=10.0)
            ],
        )
        result = s.apply_policies({"x": 100.0, "y": 200.0}, t=60.0)
        assert result["x"] == 110.0
        assert result["y"] == 200.0

    def test_apply_policies_skips_stock_and_unknown_targets(self) -> None:
        s = Scenario(
            name="test",
            description="test",
            start_year=1900,
            end_year=2100,
            policy_events=[
                PolicyEvent(
                    "stock_var",
                    PolicyShape.STEP,
                    t_start=0.0,
                    magnitude=0.5,
                    target_kind="stock",
                ),
                PolicyEvent(
                    "missing",
                    PolicyShape.STEP,
                    t_start=0.0,
                    magnitude=10.0,
                ),
            ],
        )
        assert s.apply_policies({"x": 100.0}, t=1.0) == {"x": 100.0}

    def test_builtin_scenarios(self) -> None:
        assert len(BUILTIN_SCENARIOS) >= 5
        for name, factory in BUILTIN_SCENARIOS.items():
            s = factory()
            assert s.name == name
            assert s.start_year < s.end_year


class _DummySector:
    name = "sector"

    def __init__(self, value: float = 1.0) -> None:
        self.value = value


def _scenario(**overrides: float) -> Scenario:
    return Scenario(
        name="test",
        description="test",
        start_year=1900,
        end_year=2100,
        parameter_overrides=overrides,
    )


class TestApplyParameterOverrides:
    def test_success_returns_report_and_mutates(self) -> None:
        sector = _DummySector()
        report = apply_parameter_overrides(
            _scenario(**{"sector.value": 2.0}), [sector]
        )
        assert sector.value == 2.0
        assert report.ok
        assert report.applied == {"sector.value": 2.0}
        assert report.missing == []
        assert report.missing_keys == []

    def test_unknown_attribute_raises_before_any_mutation(self) -> None:
        sector = _DummySector()
        scenario = _scenario(
            **{"sector.value": 2.0, "sector.missing": 3.0}
        )
        with pytest.raises(OverrideApplicationError) as exc_info:
            apply_parameter_overrides(scenario, [sector])
        assert sector.value == 1.0  # strict failure is atomic
        assert exc_info.value.scenario_name == "test"
        assert [issue.key for issue in exc_info.value.missing] == [
            "sector.missing"
        ]
        assert exc_info.value.missing[0].reason == "unknown_attribute"

    def test_unknown_sector_raises(self) -> None:
        with pytest.raises(OverrideApplicationError, match="unknown sector"):
            apply_parameter_overrides(
                _scenario(**{"nonexistent.value": 2.0}), [_DummySector()]
            )

    def test_malformed_key_raises(self) -> None:
        with pytest.raises(
            OverrideApplicationError, match="sector.attribute"
        ):
            apply_parameter_overrides(
                _scenario(no_dot_key=2.0), [_DummySector()]
            )

    def test_empty_sector_or_attribute_part_is_malformed(self) -> None:
        sector = _DummySector()
        with pytest.raises(
            OverrideApplicationError, match="sector.attribute"
        ) as exc_info:
            apply_parameter_overrides(
                _scenario(**{".value": 2.0}), [sector]
            )
        assert exc_info.value.missing[0].reason == "malformed_key"
        assert sector.value == 1.0

        with pytest.raises(
            OverrideApplicationError, match="sector.attribute"
        ) as exc_info:
            apply_parameter_overrides(
                _scenario(**{"sector.": 2.0}), [sector]
            )
        assert exc_info.value.missing[0].reason == "malformed_key"
        assert sector.value == 1.0

    def test_sector_registry_ignores_unnamed_and_duplicate_names(self) -> None:
        first = _DummySector(value=1.0)
        duplicate = _DummySector(value=5.0)
        unnamed = type("UnnamedSector", (), {"value": 9.0})()
        report = apply_parameter_overrides(
            _scenario(**{"sector.value": 2.0}),
            [unnamed, first, duplicate],
        )
        assert report.applied == {"sector.value": 2.0}
        assert first.value == 2.0
        assert duplicate.value == 5.0
        assert unnamed.value == 9.0

        non_string_name = type(
            "NumericNameSector", (), {"name": 7, "value": 3.0}
        )()
        report = apply_parameter_overrides(
            _scenario(**{"sector.value": 4.0}),
            [non_string_name, first],
        )
        assert report.applied == {"sector.value": 4.0}
        assert first.value == 4.0
        assert non_string_name.value == 3.0

    def test_non_strict_returns_structured_report(self) -> None:
        sector = _DummySector()
        scenario = _scenario(
            **{"sector.value": 2.0, "sector.missing": 3.0}
        )
        report = apply_parameter_overrides(
            scenario, [sector], strict=False
        )
        assert sector.value == 2.0
        assert not report.ok
        assert report.applied == {"sector.value": 2.0}
        assert report.missing_keys == ["sector.missing"]

    def test_resolution_errors_prevent_all_mutations(self) -> None:
        sector = _DummySector()
        scenario = _scenario(
            **{"sector.missing": 1.0, "sector.value": 2.0}
        )
        with pytest.raises(OverrideApplicationError):
            apply_parameter_overrides(scenario, [sector])
        assert sector.value == 1.0
