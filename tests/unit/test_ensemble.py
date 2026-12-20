"""Tests for ensemble forecasting layer."""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.forecasting.ensemble import (
    DistributionType,
    EnsembleResult,
    EnsembleSpec,
    ParameterDistribution,
    ThresholdQuery,
    UncertaintyType,
    UndeclaredThresholdQueryError,
    run_ensemble,
)
from pyworldx.scenarios.scenario import Scenario
from pyworldx.sectors.base import RunContext


class _LinearSector:
    """Minimal deterministic sector exposing X(t) = t and a constant stock."""

    name = "linear"
    version = "1.0"
    timestep_hint: float | None = None

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"S": Quantity(10.0, "units")}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        return {
            "X": Quantity(float(t), "units"),
            "d_S": Quantity(0.0, "units"),
        }

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"preferred_substep_integrator": "rk4"}

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return ["X", "d_S"]


def _linear_sector_factory(overrides: dict[str, float]) -> list[_LinearSector]:
    return [_LinearSector()]


def _simple_sector_factory(overrides: dict[str, float]) -> list[Any]:
    """Build minimal RIP sectors for ensemble testing."""
    from pyworldx.sectors.rip_sectors import (
        IndustrySector,
        PollutionSector,
        ResourceSector,
    )

    return [ResourceSector(), IndustrySector(), PollutionSector()]


class TestParameterDistribution:
    def test_uniform_sample(self) -> None:
        pd = ParameterDistribution(
            DistributionType.UNIFORM,
            {"low": 0.0, "high": 1.0},
            "stream1",
            UncertaintyType.PARAMETER,
        )
        rng = np.random.default_rng(42)
        samples = pd.sample(rng, 100)
        assert len(samples) == 100
        assert np.all(samples >= 0.0)
        assert np.all(samples <= 1.0)

    def test_normal_sample(self) -> None:
        pd = ParameterDistribution(
            DistributionType.NORMAL,
            {"mean": 5.0, "std": 1.0},
            "stream1",
            UncertaintyType.PARAMETER,
        )
        rng = np.random.default_rng(42)
        samples = pd.sample(rng, 1000)
        assert abs(np.mean(samples) - 5.0) < 0.2

    def test_truncated_normal(self) -> None:
        pd = ParameterDistribution(
            DistributionType.TRUNCATED_NORMAL,
            {"mean": 0.5, "std": 0.1, "low": 0.0, "high": 1.0},
            "stream1",
            UncertaintyType.INITIAL_CONDITION,
        )
        rng = np.random.default_rng(42)
        samples = pd.sample(rng, 100)
        assert np.all(samples >= 0.0)
        assert np.all(samples <= 1.0)

    def test_uncertainty_type_mandatory(self) -> None:
        # uncertainty_type has no default — must be set explicitly
        pd = ParameterDistribution(
            DistributionType.UNIFORM,
            {"low": 0.0, "high": 1.0},
            "stream1",
            UncertaintyType.PARAMETER,
        )
        assert pd.uncertainty_type == UncertaintyType.PARAMETER

    def test_lognormal_sample(self) -> None:
        pd = ParameterDistribution(
            DistributionType.LOGNORMAL,
            {"mean": 0.0, "sigma": 0.25},
            "stream1",
            UncertaintyType.PARAMETER,
        )
        samples = pd.sample(np.random.default_rng(42), 100)
        assert len(samples) == 100
        assert np.all(samples > 0.0)

    def test_truncated_normal_fallback_clips(self) -> None:
        # Narrow bounds reject all oversampled draws, forcing the clip fallback.
        pd = ParameterDistribution(
            DistributionType.TRUNCATED_NORMAL,
            {"mean": 0.5, "std": 1.0, "low": 0.0, "high": 1e-12},
            "stream1",
            UncertaintyType.PARAMETER,
        )
        samples = pd.sample(np.random.default_rng(42), 10)
        assert len(samples) == 10
        assert np.all((samples >= 0.0) & (samples <= 1e-12))

    def test_unknown_distribution_raises(self) -> None:
        pd = ParameterDistribution(
            "bogus", {}, "stream1", UncertaintyType.PARAMETER  # type: ignore[arg-type]
        )
        with pytest.raises(ValueError, match="Unknown distribution type"):
            pd.sample(np.random.default_rng(42), 1)


class TestThresholdQuery:
    def test_frozen(self) -> None:
        tq = ThresholdQuery("q1", "NR", "below", 5e11, 2050)
        assert tq.name == "q1"
        # Frozen dataclass — cannot mutate
        with pytest.raises(AttributeError):
            tq.name = "changed"  # type: ignore[misc]


class TestEnsembleResult:
    def test_undeclared_threshold_raises(self) -> None:
        er = EnsembleResult(
            members=None,
            summary={},
            threshold_results={},
            uncertainty_decomposition={},
        )
        with pytest.raises(UndeclaredThresholdQueryError):
            er.probability_of_threshold("nonexistent")


class TestRunEnsemble:
    def test_small_ensemble(self) -> None:
        spec = EnsembleSpec(
            n_runs=3,
            base_scenario=Scenario(
                "test", "test run", 1900, 1910,
            ),
            parameter_distributions={},
            seed=42,
            store_member_runs=True,
        )
        result = run_ensemble(
            spec, _simple_sector_factory,
            engine_kwargs={"master_dt": 1.0},
        )
        assert result.members is not None
        assert len(result.members) == 3
        assert "R" in result.summary
        df = result.summary["R"]
        assert "mean" in df.columns
        assert "p05" in df.columns
        assert "p95" in df.columns

    def test_ensemble_without_storage(self) -> None:
        spec = EnsembleSpec(
            n_runs=2,
            base_scenario=Scenario("test", "test", 1900, 1905),
            parameter_distributions={},
            seed=42,
            store_member_runs=False,
        )
        result = run_ensemble(
            spec, _simple_sector_factory,
            engine_kwargs={"master_dt": 1.0},
        )
        assert result.members is None

    def test_threshold_query(self) -> None:
        spec = EnsembleSpec(
            n_runs=5,
            base_scenario=Scenario("test", "test", 1900, 1920),
            parameter_distributions={},
            threshold_queries=[
                ThresholdQuery("nr_depletion", "R", "below", 5e11, 1920),
            ],
            seed=42,
        )
        result = run_ensemble(
            spec, _simple_sector_factory,
            engine_kwargs={"master_dt": 1.0},
        )
        assert "nr_depletion" in result.threshold_results
        prob = result.probability_of_threshold("nr_depletion")
        assert 0.0 <= prob <= 1.0

    def test_default_engine_kwargs_and_ic_perturbation(self) -> None:
        ic_dist = ParameterDistribution(
            DistributionType.UNIFORM,
            {"low": 0.0, "high": 1.0},
            "ic",
            UncertaintyType.INITIAL_CONDITION,
        )
        spec = EnsembleSpec(
            n_runs=1,
            base_scenario=Scenario("defaults", "test", 1900, 1902),
            parameter_distributions={},
            initial_condition_perturbations={"S": ic_dist},
            seed=42,
        )
        # Omit engine_kwargs to exercise the None default.
        result = run_ensemble(spec, _simple_sector_factory)
        assert "R" in result.summary
        assert result.members is None

    def test_threshold_queries_cover_ops_and_bounds(self) -> None:
        spec = EnsembleSpec(
            n_runs=2,
            base_scenario=Scenario("ops", "test", 1900, 1910),
            parameter_distributions={},
            threshold_queries=[
                ThresholdQuery("missing", "NOPE", "below", 1.0, 1905),
                ThresholdQuery("too_early", "X", "below", 1.0, 1899),
                ThresholdQuery("too_late", "X", "below", 1.0, 1920),
                ThresholdQuery("below_hit", "X", "below", 3.5, 1903),
                ThresholdQuery("above_hit", "X", "above", 3.5, 1908),
                ThresholdQuery("above_miss", "X", "above", 100.0, 1908),
                ThresholdQuery("crosses_hit", "X", "crosses", 3.5, 1908),
                ThresholdQuery("crosses_miss", "X", "crosses", 100.0, 1905),
                ThresholdQuery("unknown_op", "X", "sideways", 3.5, 1908),
            ],
            seed=42,
        )
        result = run_ensemble(
            spec, _linear_sector_factory, engine_kwargs={"master_dt": 1.0},
        )
        tr = result.threshold_results
        assert tr["missing"].member_count == 0
        assert tr["missing"].probability == 0.0
        assert tr["too_early"].member_count == 0
        assert tr["too_late"].member_count == 0
        assert tr["below_hit"].probability == 1.0
        assert tr["above_hit"].probability == 1.0
        assert tr["above_miss"].probability == 0.0
        assert tr["crosses_hit"].probability == 1.0
        assert tr["crosses_miss"].probability == 0.0
        assert tr["unknown_op"].probability == 0.0


class _ParameterLinearSector:
    """Sector whose observable depends linearly on ensemble overrides."""

    name = "param_linear"
    version = "1.0"
    timestep_hint: float | None = None

    def __init__(self, p: float = 0.0, e: float = 0.0, i: float = 0.0) -> None:
        self.p = p
        self.e = e
        self.i = i

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        return {"S": Quantity(1.0, "units")}

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, Quantity]:
        return {
            "Y": Quantity(self.p + 2.0 * self.e + 3.0 * self.i + t, "units"),
            "d_S": Quantity(0.0, "units"),
        }

    def algebraic_loop_hints(self) -> list[dict[str, object]]:
        return []

    def metadata(self) -> dict[str, object]:
        return {"preferred_substep_integrator": "rk4"}

    def declares_reads(self) -> list[str]:
        return []

    def declares_writes(self) -> list[str]:
        return ["Y", "d_S"]


def _parameter_sector_factory(
    overrides: dict[str, float],
) -> list[_ParameterLinearSector]:
    return [
        _ParameterLinearSector(
            p=overrides.get("p", 0.0),
            e=overrides.get("e", 0.0),
            i=overrides.get("i", 0.0),
        )
    ]


class TestSobolCoverage:
    def test_no_distributions_returns_zero_decomposition(self) -> None:
        spec = EnsembleSpec(
            n_runs=1,
            base_scenario=Scenario("empty_sobol", "test", 1900, 1902),
            parameter_distributions={},
            run_sobol=True,
            seed=42,
        )
        result = run_ensemble(
            spec, _linear_sector_factory, engine_kwargs={"master_dt": 1.0}
        )
        zero = {
            "parameter": 0.0,
            "scenario": 0.0,
            "exogenous_input": 0.0,
            "initial_condition": 0.0,
        }
        assert result.uncertainty_decomposition
        for dec in result.uncertainty_decomposition.values():
            assert dec == zero

    def test_sobol_covers_all_uncertainty_groups(self) -> None:
        spec = EnsembleSpec(
            n_runs=2,
            base_scenario=Scenario("groups_sobol", "test", 1900, 1902),
            parameter_distributions={
                "p": ParameterDistribution(
                    DistributionType.UNIFORM,
                    {"low": 0.0, "high": 1.0},
                    "p",
                    UncertaintyType.PARAMETER,
                )
            },
            exogenous_perturbations={
                "e": ParameterDistribution(
                    DistributionType.UNIFORM,
                    {"low": 0.0, "high": 1.0},
                    "e",
                    UncertaintyType.EXOGENOUS_INPUT,
                )
            },
            initial_condition_perturbations={
                "i": ParameterDistribution(
                    DistributionType.UNIFORM,
                    {"low": 0.0, "high": 1.0},
                    "i",
                    UncertaintyType.INITIAL_CONDITION,
                )
            },
            run_sobol=True,
            sobol_n=16,
            force_sobol=True,
            seed=42,
        )
        result = run_ensemble(
            spec, _parameter_sector_factory, engine_kwargs={"master_dt": 1.0}
        )
        dec = result.uncertainty_decomposition["Y"]
        assert set(dec) == {
            "parameter",
            "exogenous_input",
            "initial_condition",
            "scenario",
        }
        assert all(np.isfinite(v) and v >= 0.0 for v in dec.values())
        assert (
            dec["parameter"] + dec["exogenous_input"] + dec["initial_condition"]
            > 0.0
        )

    def test_sobol_missing_output_variable_is_zeroed(self) -> None:
        from pyworldx.forecasting.ensemble import _sobol_decompose

        spec = EnsembleSpec(
            n_runs=1,
            base_scenario=Scenario("missing_sobol", "test", 1900, 1902),
            parameter_distributions={
                "p": ParameterDistribution(
                    DistributionType.UNIFORM,
                    {"low": 0.0, "high": 1.0},
                    "p",
                    UncertaintyType.PARAMETER,
                )
            },
            sobol_n=8,
            force_sobol=True,
            seed=42,
        )
        decomposition = _sobol_decompose(
            spec,
            _parameter_sector_factory,
            {"master_dt": 1.0},
            {"MISSING": [np.array([1.0, 2.0])]},
        )
        assert decomposition["MISSING"] == {
            "parameter": 0.0,
            "scenario": 0.0,
            "exogenous_input": 0.0,
            "initial_condition": 0.0,
        }

    def test_sobol_import_error_is_wrapped(self, monkeypatch) -> None:
        import builtins

        from pyworldx.forecasting.ensemble import _sobol_decompose

        spec = EnsembleSpec(
            n_runs=1,
            base_scenario=Scenario("import_sobol", "test", 1900, 1902),
            parameter_distributions={},
        )
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("SALib"):
                raise ImportError("SALib unavailable")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        with pytest.raises(ImportError, match="SALib is required"):
            _sobol_decompose(spec, _linear_sector_factory, {}, {})
