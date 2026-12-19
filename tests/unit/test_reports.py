"""Tests for deterministic and ensemble forecast report builders."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from pyworldx.core.result import RunResult
from pyworldx.forecasting.ensemble import ThresholdQuery, ThresholdQueryResult
from pyworldx.observability.manifest import RunManifest
from pyworldx.observability.reports import (
    build_deterministic_report,
    build_ensemble_report,
)


def _summary_frame(
    years: list[int], mean: list[float]
) -> pd.DataFrame:
    size = len(years)
    return pd.DataFrame(
        {
            "mean": mean,
            "median": mean,
            "p05": [m - 1.0 for m in mean],
            "p95": [m + 1.0 for m in mean],
            "min": [m - 2.0 for m in mean],
            "max": [m + 2.0 for m in mean],
        }
        if size
        else {
            "mean": [],
            "median": [],
            "p05": [],
            "p95": [],
            "min": [],
            "max": [],
        },
        index=pd.Index(years, name="year"),
    )


class TestBuildDeterministicReport:
    def test_manifest_variables_and_audit_counts(self) -> None:
        t = np.array([0.0, 1.0, 2.0])
        result = RunResult(
            time_index=t,
            trajectories={
                "POP": np.array([10.0, 20.0, -5.0]),
                "GDP": np.array([1.0, 3.0, 2.0]),
            },
            warnings=["w1", "w2"],
            balance_audits=[
                {"status": "PASS"},
                {"status": "WARN"},
                {"status": "FAIL"},
                {},
                {"status": "INFO"},
            ],
        )
        manifest = RunManifest(scenario_name="demo", git_commit="abc")
        report = build_deterministic_report(
            result, manifest=manifest, variables=["POP", "ABSENT"]
        )
        assert report.report_type == "deterministic"
        assert report.manifest == manifest.to_dict()
        assert report.manifest["scenario_name"] == "demo"
        assert report.warnings == ["w1", "w2"]
        assert report.balance_audit_summary == {
            "PASS": 2,
            "WARN": 1,
            "FAIL": 1,
            "INFO": 1,
        }
        assert report.final_values == {"POP": -5.0}
        assert report.peak_values == {"POP": 20.0}
        assert report.peak_times == {"POP": 1.0}

    def test_defaults_without_manifest_or_variable_subset(self) -> None:
        t = np.array([0.0, 1.0, 2.0])
        result = RunResult(
            time_index=t,
            trajectories={"A": np.array([1.0, -4.0, 2.0])},
        )
        report = build_deterministic_report(result)
        assert report.manifest == {}
        assert report.warnings == []
        assert report.balance_audit_summary == {"PASS": 0, "WARN": 0, "FAIL": 0}
        assert report.final_values == {"A": 2.0}
        assert report.peak_values == {"A": -4.0}
        assert report.peak_times == {"A": 1.0}


class TestBuildEnsembleReport:
    def test_manifest_thresholds_and_empty_summary_skip(self) -> None:
        summary = {
            "X": _summary_frame([2020, 2021], [1.0, 2.0]),
            "EMPTY": _summary_frame([], []),
        }
        manifest = RunManifest(scenario_name="ensemble-demo")
        threshold_query = ThresholdQuery("q1", "X", "above", 1.5, 2021)
        threshold_results = {
            "q1": ThresholdQueryResult(
                query=threshold_query, probability=0.75, member_count=4
            ),
            "q2": "plain-result",
        }
        report = build_ensemble_report(
            summary,
            threshold_results=threshold_results,
            manifest=manifest,
            ensemble_size=10,
        )
        assert report.report_type == "ensemble"
        assert report.ensemble_size == 10
        assert report.manifest == manifest.to_dict()
        assert "EMPTY" not in report.percentile_bands
        assert report.percentile_bands["X"] == {
            "mean": 2.0,
            "median": 2.0,
            "p05": 1.0,
            "p95": 3.0,
            "min": 0.0,
            "max": 4.0,
        }
        assert report.final_values == {"X": 2.0}
        assert report.threshold_results == {
            "q1": {"probability": 0.75, "member_count": 4},
            "q2": {"raw": "plain-result"},
        }

    def test_only_empty_summary_writes_no_parquet(self, tmp_path: Path) -> None:
        report = build_ensemble_report(
            {"EMPTY": _summary_frame([], [])},
            output_dir=tmp_path,
        )
        assert not (tmp_path / "ensemble_trajectories.parquet").exists()
        assert report.percentile_bands == {}

    def test_parquet_without_year_column(self, tmp_path: Path) -> None:
        pytest.importorskip("pyarrow")
        frame = pd.DataFrame(
            {
                "mean": [1.0, 2.0],
                "median": [1.0, 2.0],
                "p05": [0.0, 1.0],
                "p95": [2.0, 3.0],
                "min": [0.0, 1.0],
                "max": [3.0, 4.0],
            },
            index=[10, 11],
        )
        build_ensemble_report({"NONYEAR": frame}, output_dir=tmp_path)
        out = pd.read_parquet(tmp_path / "ensemble_trajectories.parquet")
        assert "year" not in out.columns
        assert out["variable"].tolist() == ["NONYEAR", "NONYEAR"]
