"""Tests for forecasting extras: thresholds, summaries, uncertainty."""

from __future__ import annotations

import json

import numpy as np
import pandas as pd
import pytest

from pyworldx.core.result import RunResult
from pyworldx.forecasting.ensemble import (
    EnsembleResult,
    ThresholdQuery,
    ThresholdQueryResult,
    UncertaintyType,
    UndeclaredThresholdQueryError,
)
from pyworldx.forecasting.summaries import compute_summary, extract_percentile_band
from pyworldx.forecasting.thresholds import probability_of_threshold
from pyworldx.forecasting.uncertainty import (
    decompose_uncertainty,
    format_decomposition_report,
)
from pyworldx.observability.reports import ForecastReport


class TestProbabilityOfThreshold:
    def test_declared_threshold(self) -> None:
        query = ThresholdQuery("test_q", "R", "below", 5e11, 2050)
        result = EnsembleResult(
            members=None,
            summary={},
            threshold_results={
                "test_q": ThresholdQueryResult(
                    query=query, probability=0.75, member_count=15
                )
            },
            uncertainty_decomposition={},
        )
        prob = probability_of_threshold(result, "test_q")
        assert prob == 0.75

    def test_undeclared_raises(self) -> None:
        result = EnsembleResult(
            members=None,
            summary={},
            threshold_results={},
            uncertainty_decomposition={},
        )
        with pytest.raises(UndeclaredThresholdQueryError):
            probability_of_threshold(result, "nonexistent")


class TestComputeSummary:
    def test_produces_correct_columns(self) -> None:
        rng = np.random.default_rng(42)
        trajectories = {
            "X": [rng.random(10) for _ in range(20)],
        }
        summary = compute_summary(trajectories)
        assert "X" in summary
        df = summary["X"]
        expected_cols = {"mean", "median", "p05", "p25", "p75", "p95", "min", "max"}
        assert expected_cols == set(df.columns)

    def test_with_time_index(self) -> None:
        t = np.arange(5, dtype=float)
        trajectories = {
            "Y": [np.ones(5) for _ in range(3)],
        }
        summary = compute_summary(trajectories, time_index=t)
        df = summary["Y"]
        assert df.index.name == "t"
        assert len(df) == 5

    def test_empty_trajectories_skipped(self) -> None:
        trajectories = {"Z": []}
        summary = compute_summary(trajectories)
        assert "Z" not in summary


class TestExtractPercentileBand:
    def test_returns_arrays(self) -> None:
        trajectories = {
            "X": [np.arange(10, dtype=float) + i for i in range(20)],
        }
        summary = compute_summary(trajectories)
        lower, upper = extract_percentile_band(summary, "X")
        assert isinstance(lower, np.ndarray)
        assert isinstance(upper, np.ndarray)
        assert len(lower) == 10
        assert len(upper) == 10
        # p05 should be <= p95
        assert np.all(lower <= upper)

    def test_missing_variable_raises(self) -> None:
        summary: dict[str, pd.DataFrame] = {}
        with pytest.raises(KeyError):
            extract_percentile_band(summary, "nonexistent")


class TestDecomposeUncertainty:
    def test_returns_dict(self) -> None:
        t = np.arange(5, dtype=float)
        results = [
            RunResult(
                time_index=t,
                trajectories={"X": np.array([1.0, 2.0, 3.0, 4.0, 5.0]) + i},
            )
            for i in range(10)
        ]
        labels = [
            {"param_a": UncertaintyType.PARAMETER} for _ in range(10)
        ]
        decomp = decompose_uncertainty(results, labels, variables=["X"])
        assert "X" in decomp
        assert isinstance(decomp["X"], dict)
        assert "parameter" in decomp["X"]

    def test_empty_results(self) -> None:
        decomp = decompose_uncertainty([], [])
        assert decomp == {}

    @staticmethod
    def _member(**trajectories: list[float]) -> RunResult:
        length = max((len(v) for v in trajectories.values()), default=0)
        return RunResult(
            time_index=np.arange(length, dtype=float),
            trajectories={
                name: np.asarray(values, dtype=float)
                for name, values in trajectories.items()
            },
        )

    def test_variables_default_and_member_missing_variable(self) -> None:
        results = [
            self._member(X=[1.0, 5.0]),
            self._member(X=[2.0, 6.0]),
            self._member(Y=[3.0, 4.0]),
        ]
        labels = [
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
        ]
        decomp = decompose_uncertainty(results, labels)
        assert set(decomp) == {"X"}
        assert decomp["X"]["parameter"] == pytest.approx(1.0)
        assert decomp["X"]["scenario"] == 0.0

    def test_short_trajectory_leaves_too_few_values(self) -> None:
        results = [
            self._member(X=[1.0, 5.0]),
            self._member(Y=[2.0, 6.0]),
            self._member(X=[]),
        ]
        labels = [
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
        ]
        decomp = decompose_uncertainty(results, labels, variables=["X"], time_index=0)
        assert decomp["X"] == {
            "parameter": 0.0,
            "scenario": 0.0,
            "exogenous_input": 0.0,
            "initial_condition": 0.0,
        }

    def test_constant_values_return_zero_fractions(self) -> None:
        results = [
            self._member(X=[2.0, 2.0]),
            self._member(X=[2.0, 2.0]),
        ]
        labels = [
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
        ]
        decomp = decompose_uncertainty(results, labels, variables=["X"])
        assert all(value == 0.0 for value in decomp["X"].values())

    def test_grouping_skips_short_missing_unlabelled_and_structural(self) -> None:
        results = [
            self._member(X=[0.0, 4.0]),
            self._member(X=[0.0, 6.0]),
            self._member(X=[]),
            self._member(Y=[0.0, 5.0]),
            self._member(X=[0.0, 6.0]),
        ]
        labels = [
            {"p": UncertaintyType.PARAMETER, "note": UncertaintyType.STRUCTURAL_NOTE},
            {"s": UncertaintyType.SCENARIO},
        ]
        decomp = decompose_uncertainty(
            results, labels, variables=["X"], time_index=1
        )
        assert decomp["X"] == {
            "parameter": 0.0,
            "scenario": 0.0,
            "exogenous_input": 0.0,
            "initial_condition": 0.0,
        }

    def test_multi_type_fractions_normalized_to_sum_one(self) -> None:
        results = [
            self._member(X=[1.0, 1.0]),
            self._member(X=[3.0, 3.0]),
            self._member(X=[5.0, 5.0]),
            self._member(X=[7.0, 7.0]),
        ]
        labels = [
            {"p": UncertaintyType.PARAMETER},
            {"p": UncertaintyType.PARAMETER},
            {"s": UncertaintyType.SCENARIO},
            {"s": UncertaintyType.SCENARIO},
        ]
        decomp = decompose_uncertainty(results, labels, variables=["X"])
        # Within-group variance (1.0 each) is only 40% of the total
        # variance (5.0 over values 1,3,5,7); normalization must rescale
        # both attributed types from 0.2 to 0.5 (sum 1.0).
        assert decomp["X"]["parameter"] == pytest.approx(0.5)
        assert decomp["X"]["scenario"] == pytest.approx(0.5)
        assert sum(decomp["X"].values()) == pytest.approx(1.0)


class TestFormatDecompositionReport:
    def test_formats_sorted_percentages_and_bars(self) -> None:
        report = format_decomposition_report(
            {"X": {"parameter": 0.75, "scenario": 0.25}}
        )
        lines = report.splitlines()
        assert lines[:3] == [
            "Uncertainty Decomposition Report",
            "=" * 40,
            "",
        ]
        assert lines[3] == "X:"
        assert lines[4].startswith("  parameter") and lines[4].endswith("#" * 37)
        assert "75.0%" in lines[4]
        assert lines[5].startswith("  scenario") and lines[5].endswith("#" * 12)
        assert "25.0%" in lines[5]

    def test_empty_decomposition(self) -> None:
        assert format_decomposition_report({}) == (
            "Uncertainty Decomposition Report\n" + "=" * 40
        )


class TestForecastReport:
    def test_to_json_produces_valid_json(self) -> None:
        report = ForecastReport(
            report_type="deterministic",
            final_values={"POP": 8e9},
            peak_values={"POP": 8e9},
            peak_times={"POP": 2050.0},
            warnings=["test warning"],
        )
        json_str = report.to_json()
        parsed = json.loads(json_str)
        assert parsed["report_type"] == "deterministic"
        assert parsed["final_values"]["POP"] == 8e9
        assert "test warning" in parsed["warnings"]

    def test_ensemble_report(self) -> None:
        report = ForecastReport(
            report_type="ensemble",
            ensemble_size=100,
            percentile_bands={"X": {"mean": 1.0, "p05": 0.5, "p95": 1.5}},
        )
        json_str = report.to_json()
        parsed = json.loads(json_str)
        assert parsed["report_type"] == "ensemble"
        assert parsed["ensemble_size"] == 100
        assert "X" in parsed["percentile_bands"]
