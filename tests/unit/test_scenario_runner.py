"""Execution-path tests for scenarios/runner.py (serial and parallel)."""

from __future__ import annotations

import pandas as pd
import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.scenarios.runner import (
    PolicyApplier,
    ScenarioRunResult,
    ScenarioSuiteResult,
    build_policy_applier,
    run_scenarios,
)
from pyworldx.scenarios.scenario import PolicyEvent, PolicyShape, Scenario
from pyworldx.sectors.base import RunContext


class _RunnerSector:
    """Minimal sector used to verify runner wiring end to end."""

    name = "runner_stub"
    substep_ratio: int | None = None
    timestep_hint: float | None = None

    def __init__(self, offset: float = 0.0) -> None:
        self.offset = offset

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"S": Quantity(10.0, "units")}

    def declares_reads(self) -> list[str]:
        return ["aux_var"]

    def declares_writes(self) -> list[str]:
        return ["aux_var", "policy_var", "driver", "d_S"]

    def declares_stocks(self) -> list[str]:
        return ["S"]

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"equation_source": "PLACEHOLDER"}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        return {
            "aux_var": Quantity(self.offset + t, "units"),
            "d_S": Quantity(0.0, "units"),
        }


def _runner_sector_factory(
    overrides: dict[str, float],
) -> list[_RunnerSector]:
    """Picklable factory for serial and ProcessPoolExecutor tests."""
    if overrides.get("fail"):
        raise ValueError("factory boom")
    return [_RunnerSector(offset=overrides.get("offset", 0.0))]


def _wiring_scenario(name: str = "wiring") -> Scenario:
    return Scenario(
        name=name,
        description="runner wiring test",
        start_year=1900,
        end_year=1903,
        parameter_overrides={"offset": 7.0},
        exogenous_overrides={
            "driver": pd.Series([1.0, 3.0], index=[0.0, 2.0]),
        },
        policy_events=[
            PolicyEvent(
                "policy_var", PolicyShape.STEP, t_start=1.0, magnitude=5.0
            ),
            PolicyEvent(
                "S",
                PolicyShape.STEP,
                t_start=1.0,
                magnitude=0.5,
                target_kind="stock",
            ),
        ],
        tags=["runner", "wiring"],
    )


class TestRunScenariosSerial:
    def test_serial_execution_wires_factory_policies_and_overrides(self) -> None:
        suite = run_scenarios(
            [_wiring_scenario()],
            _runner_sector_factory,
            engine_kwargs={"master_dt": 1.0},
        )

        assert isinstance(suite, ScenarioSuiteResult)
        assert suite.n_completed == 1
        assert suite.n_failed == 0
        assert list(suite.results) == ["wiring"]
        assert suite.failed == {}

        sr = suite.results["wiring"]
        assert isinstance(sr, ScenarioRunResult)
        assert sr.scenario_name == "wiring"
        assert sr.parameter_overrides == {"offset": 7.0}
        assert sr.tags == ["runner", "wiring"]

        result = sr.result
        # Factory received parameter_overrides={"offset": 7.0}.
        assert result.trajectories["aux_var"][0] == pytest.approx(7.0)
        assert result.trajectories["aux_var"][-1] == pytest.approx(9.0)
        # Parameter policy applied once (not compounding).
        assert result.trajectories["policy_var"][0] == pytest.approx(0.0)
        assert result.trajectories["policy_var"][-1] == pytest.approx(5.0)
        # Stock policy destruction recorded in provenance and trajectory.
        assert result.provenance["stock_events"] == [
            {
                "target": "S",
                "t": 1.0,
                "before": 10.0,
                "after": 5.0,
            }
        ]
        assert result.trajectories["S"].tolist() == pytest.approx(
            [10.0, 10.0, 5.0, 5.0]
        )
        # Exogenous injector interpolates at t=1 and clamps at boundaries.
        assert result.trajectories["driver"].tolist() == pytest.approx(
            [0.0, 1.0, 2.0, 3.0]
        )

    def test_default_engine_kwargs(self) -> None:
        scenario = Scenario(
            name="defaults",
            description="default engine kwargs",
            start_year=1900,
            end_year=1902,
        )
        suite = run_scenarios([scenario], _runner_sector_factory)
        assert suite.n_completed == 1
        assert suite.failed == {}
        assert suite.results["defaults"].result.trajectories["S"][-1] == (
            pytest.approx(10.0)
        )

    def test_serial_failure_captured_per_scenario(self) -> None:
        good = Scenario(
            name="good",
            description="",
            start_year=1900,
            end_year=1902,
        )
        bad = Scenario(
            name="bad",
            description="",
            start_year=1900,
            end_year=1902,
            parameter_overrides={"fail": 1.0},
        )
        suite = run_scenarios(
            [good, bad],
            _runner_sector_factory,
            engine_kwargs={"master_dt": 1.0},
        )
        assert list(suite.results) == ["good"]
        assert suite.failed == {"bad": "factory boom"}
        assert suite.n_completed == 1
        assert suite.n_failed == 1


class TestRunScenariosParallel:
    def test_parallel_execution_and_failure_capture(self) -> None:
        good = _wiring_scenario("parallel_good")
        bad = Scenario(
            name="parallel_bad",
            description="",
            start_year=1900,
            end_year=1902,
            parameter_overrides={"fail": 1.0},
        )
        suite = run_scenarios(
            [good, bad],
            _runner_sector_factory,
            engine_kwargs={"master_dt": 1.0},
            max_workers=2,
        )
        assert suite.n_completed == 1
        assert suite.n_failed == 1
        assert list(suite.results) == ["parallel_good"]
        assert suite.failed == {"parallel_bad": "factory boom"}
        result = suite.results["parallel_good"].result
        assert result.provenance["stock_events"][0]["after"] == pytest.approx(5.0)
        assert result.trajectories["driver"][-1] == pytest.approx(3.0)


class TestPolicyApplierMissingBaseline:
    def test_target_missing_at_first_call_is_skipped(self) -> None:
        scenario = Scenario(
            name="missing_target",
            description="",
            start_year=1900,
            end_year=1910,
            policy_events=[
                PolicyEvent(
                    "missing", PolicyShape.STEP, t_start=0.0, magnitude=5.0
                )
            ],
        )
        applier = build_policy_applier(scenario)
        assert isinstance(applier, PolicyApplier)
        assert applier.policy_targets == frozenset({"missing"})
        assert applier({"other": 1.0}, t=0.0) == {"other": 1.0}
        # Baseline was captured on first call and lacks the target, so even
        # a later call containing it leaves it untouched.
        assert applier({"missing": 2.0}, t=5.0) == {"missing": 2.0}
