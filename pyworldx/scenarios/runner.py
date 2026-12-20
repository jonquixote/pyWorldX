"""Parallel scenario runner (Section 11.4).

Executes multiple scenarios against a common model definition
and emits harmonized RunResult sets.
"""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ProcessPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Any

import numpy as np

from pyworldx.core.engine import StockApplier
from pyworldx.core.quantities import Quantity
from pyworldx.core.result import RunResult
from pyworldx.scenarios.scenario import PolicyEvent, Scenario


@dataclass
class ScenarioRunResult:
    """Result of running a single scenario."""

    scenario_name: str
    result: RunResult
    parameter_overrides: dict[str, float]
    tags: list[str]


@dataclass
class ScenarioSuiteResult:
    """Result of running a suite of scenarios."""

    results: dict[str, ScenarioRunResult] = field(default_factory=dict)
    failed: dict[str, str] = field(default_factory=dict)

    @property
    def n_completed(self) -> int:
        return len(self.results)

    @property
    def n_failed(self) -> int:
        return len(self.failed)


class PolicyApplier:
    """Anchored parameter-policy applier exposing its target names."""

    policy_targets: frozenset[str]

    def __init__(self, parameter_events: list[PolicyEvent]) -> None:
        self.policy_targets = frozenset(
            event.target for event in parameter_events
        )
        self._parameter_events = parameter_events
        self._baselines: dict[str, float] | None = None

    def __call__(
        self, values: dict[str, float], t: float
    ) -> dict[str, float]:
        if self._baselines is None:
            baselines: dict[str, float] = {}
            for event in self._parameter_events:
                if (
                    event.target in values
                    and event.target not in baselines
                ):
                    baselines[event.target] = values[event.target]
            self._baselines = baselines
        baselines = self._baselines

        result = dict(values)
        offsets: dict[str, float] = {}
        for event in self._parameter_events:
            baseline = baselines.get(event.target)
            if baseline is None:
                continue
            offsets[event.target] = offsets.get(event.target, 0.0) + (
                event.apply(baseline, t) - baseline
            )
        for target, offset in offsets.items():
            result[target] = baselines[target] + offset
        return result


def build_policy_applier(
    scenario: Scenario,
) -> PolicyApplier | None:
    """Build an anchored policy applier from a Scenario's policy events.

    Parameter events are evaluated against a per-run baseline captured on
    the first policy-slot call, so STEP/PULSE/RAMP do not compound on
    their own previous output (the historical bug). The returned callable
    exposes ``policy_targets`` for the engine's multiplier seeding and
    registrar interaction.
    """
    parameter_events = [
        event
        for event in scenario.policy_events
        if event.target_kind == "parameter"
    ]
    if not parameter_events:
        return None
    return PolicyApplier(parameter_events)


def build_stock_applier(scenario: Scenario) -> StockApplier | None:
    """Build a one-shot stock-event applier from a Scenario.

    Events are identified by their index in ``scenario.policy_events`` and
    applied when the master step crosses ``event.t_start``
    (``prev_t < t_start <= t``). Each event mutates ``all_stocks`` in
    place (``after = before * (1 - magnitude)``) and returns a provenance
    record. Unknown stock names raise ``KeyError`` rather than being
    silently skipped.
    """
    stock_events = [
        (index, event)
        for index, event in enumerate(scenario.policy_events)
        if event.target_kind == "stock"
    ]
    if not stock_events:
        return None

    def applier(
        all_stocks: dict[str, Quantity],
        prev_t: float,
        t: float,
        applied: set[int],
    ) -> tuple[list[dict[str, Any]], set[int]]:
        records: list[dict[str, Any]] = []
        newly_applied: set[int] = set()
        for index, event in stock_events:
            if index in applied or index in newly_applied:
                continue
            if not (prev_t < event.t_start <= t):
                continue
            if event.target not in all_stocks:
                raise KeyError(
                    f"Stock policy event targets unknown stock "
                    f"'{event.target}'"
                )
            stock = all_stocks[event.target]
            before = stock.magnitude
            fraction = event.magnitude if event.magnitude is not None else 0.0
            after = before * (1.0 - fraction)
            all_stocks[event.target] = Quantity(after, stock.unit)
            records.append(
                {
                    "target": event.target,
                    "t": t,
                    "before": before,
                    "after": after,
                }
            )
            newly_applied.add(index)
        return records, applied | newly_applied

    return applier


def build_exogenous_injector(
    scenario: Scenario,
) -> Callable[[float], dict[str, float]] | None:
    """Build an exogenous injector callable from a Scenario's exogenous overrides."""
    if not scenario.exogenous_overrides:
        return None

    def injector(t: float) -> dict[str, float]:
        result: dict[str, float] = {}
        for name, series in scenario.exogenous_overrides.items():
            idx = series.index
            if t <= idx.min():
                result[name] = float(series.iloc[0])
            elif t >= idx.max():
                result[name] = float(series.iloc[-1])
            else:
                result[name] = float(
                    np.interp(t, idx.astype(float), np.asarray(series.values, dtype=float))
                )
        return result

    return injector


def _run_single_scenario(
    scenario: Scenario,
    sector_factory: Any,
    engine_kwargs: dict[str, Any],
) -> ScenarioRunResult:
    """Run a single scenario (picklable for multiprocessing)."""
    from pyworldx.core.engine import Engine

    sectors = sector_factory(scenario.parameter_overrides)
    engine = Engine(
        sectors=sectors,
        t_start=float(scenario.start_year - 1900),
        t_end=float(scenario.end_year - 1900),
        policy_applier=build_policy_applier(scenario),
        stock_applier=build_stock_applier(scenario),
        exogenous_injector=build_exogenous_injector(scenario),
        **engine_kwargs,
    )
    result = engine.run()
    return ScenarioRunResult(
        scenario_name=scenario.name,
        result=result,
        parameter_overrides=scenario.parameter_overrides,
        tags=scenario.tags,
    )


def run_scenarios(
    scenarios: list[Scenario],
    sector_factory: Any,
    engine_kwargs: dict[str, Any] | None = None,
    max_workers: int = 1,
) -> ScenarioSuiteResult:
    """Run multiple scenarios, optionally in parallel.

    Args:
        scenarios: list of Scenario objects to execute
        sector_factory: callable(parameter_overrides) -> list[sector]
        engine_kwargs: additional kwargs for Engine (master_dt, etc.)
        max_workers: number of parallel workers (1 = serial)

    Returns:
        ScenarioSuiteResult with per-scenario results
    """
    if engine_kwargs is None:
        engine_kwargs = {}

    suite = ScenarioSuiteResult()

    if max_workers <= 1:
        # Serial execution
        for scenario in scenarios:
            try:
                sr = _run_single_scenario(
                    scenario, sector_factory, engine_kwargs
                )
                suite.results[scenario.name] = sr
            except Exception as e:
                suite.failed[scenario.name] = str(e)
    else:
        # Parallel execution
        with ProcessPoolExecutor(max_workers=max_workers) as executor:
            futures = {
                executor.submit(
                    _run_single_scenario,
                    scenario,
                    sector_factory,
                    engine_kwargs,
                ): scenario
                for scenario in scenarios
            }
            for future in as_completed(futures):
                scenario = futures[future]
                try:
                    sr = future.result()
                    suite.results[scenario.name] = sr
                except Exception as e:
                    suite.failed[scenario.name] = str(e)

    return suite
