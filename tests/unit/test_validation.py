"""Tests for validation module."""

from __future__ import annotations

import tempfile

import numpy as np
import pandas as pd
import pytest

from pyworldx.calibration.metrics import (
    NEBEL_2023_REPRODUCTION_TARGETS,
    NEBEL_2023_WEIGHTS,
    CrossValidationConfig,
)
from pyworldx.core.result import RunResult
from pyworldx.sectors.welfare import WelfareSector
from pyworldx.validation.regression_tests import (
    RegressionCheckResult,
    check_regression,
    load_reference_trajectory,
)
from pyworldx.validation.sector_tests import (
    SectorTestResult,
    check_metadata_completeness,
)
from pyworldx.validation.world3_reference import (
    NEBEL_REQUIRED_VARIABLES,
    STRUCTURAL_VARIABLE_METHODS,
    World3ValidationReport,
    render_empirical_report,
    render_structural_report,
    validate_against_nebel2023,
    validate_empirical_nebel,
    validate_structural_world3,
)


class TestSectorTestResult:
    def test_construction(self) -> None:
        r = SectorTestResult(
            sector_name="test_sector",
            test_name="unit_check",
            passed=True,
            message="",
        )
        assert r.sector_name == "test_sector"
        assert r.passed is True

    def test_with_failure_message(self) -> None:
        r = SectorTestResult(
            sector_name="test_sector",
            test_name="unit_check",
            passed=False,
            message="Something failed",
        )
        assert not r.passed
        assert "failed" in r.message


class TestCheckMetadataCompleteness:
    def test_welfare_sector_passes(self) -> None:
        sector = WelfareSector()
        result = check_metadata_completeness(sector)
        assert result.passed

    def test_sector_name_in_result(self) -> None:
        sector = WelfareSector()
        result = check_metadata_completeness(sector)
        assert result.sector_name == "welfare"


class TestRegressionCheckResult:
    def test_construction(self) -> None:
        r = RegressionCheckResult(
            variable="POP",
            max_relative_error=0.001,
            max_absolute_error=1000.0,
            tolerance=0.01,
            passed=True,
            worst_time=1980.0,
        )
        assert r.variable == "POP"
        assert r.passed is True
        assert r.worst_time == 1980.0


class TestLoadReferenceTrajectory:
    def test_load_csv(self) -> None:
        csv_content = "t,POP,R\n0,1.65e9,1e12\n1,1.7e9,9.8e11\n2,1.75e9,9.6e11\n"
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            f.write(csv_content)
            f.flush()
            ref = load_reference_trajectory(f.name)

        assert "t" in ref
        assert "POP" in ref
        assert "R" in ref
        assert len(ref["t"]) == 3

    def test_missing_file_raises(self) -> None:
        try:
            load_reference_trajectory("/nonexistent/path/to/file.csv")
            assert False, "Should have raised"
        except FileNotFoundError:
            pass

    def test_with_comment_lines(self) -> None:
        csv_content = "# This is a comment\nt,X\n0,10\n1,20\n"
        with tempfile.NamedTemporaryFile(
            mode="w", suffix=".csv", delete=False
        ) as f:
            f.write(csv_content)
            f.flush()
            ref = load_reference_trajectory(f.name)

        assert "t" in ref
        assert "X" in ref
        assert len(ref["t"]) == 2


class TestCheckRegression:
    def test_matching_data_passes(self) -> None:
        t = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
        pop = np.array([1.65e9, 1.7e9, 1.75e9, 1.8e9, 1.85e9])
        result = RunResult(
            time_index=t,
            trajectories={"POP": pop},
        )
        reference = {
            "t": t,
            "POP": pop,  # exact match
        }
        report = check_regression(result, reference, variables=["POP"])
        assert report.all_passed

    def test_divergent_data_fails(self) -> None:
        t = np.array([0.0, 1.0, 2.0])
        result = RunResult(
            time_index=t,
            trajectories={"X": np.array([1.0, 2.0, 3.0])},
        )
        reference = {
            "t": t,
            "X": np.array([1.0, 2.0, 100.0]),  # big divergence at t=2
        }
        report = check_regression(
            result, reference, variables=["X"], relative_tol=0.01
        )
        assert not report.all_passed

    def test_missing_time_column(self) -> None:
        result = RunResult(
            time_index=np.array([0.0]),
            trajectories={"X": np.array([1.0])},
        )
        reference = {"X": np.array([1.0])}  # no "t"
        report = check_regression(result, reference)
        assert not report.all_passed


_SYNTHETIC_SCORES: dict[str, float] = {
    "population": 0.01,
    "industrial_output": 0.04,
    "food_per_capita": 0.05,
    "pollution": 0.06,
    "nonrenewable_resources": 0.07,
    "service_per_capita": 0.08,
    "human_welfare_hdi": 0.02,
    "ecological_footprint": 0.03,
}


def _synthetic_empirical_dataset(
    scores: dict[str, float],
) -> tuple[dict[str, pd.Series], dict[str, pd.Series]]:
    """Build complete synthetic empirical/model series with known NRMSDs."""
    model: dict[str, pd.Series] = {}
    historical: dict[str, pd.Series] = {}
    for var in NEBEL_REQUIRED_VARIABLES:
        years = (
            np.arange(1991, 2021)
            if var == "service_per_capita"
            else np.arange(1970, 2021)
        )
        _, method = NEBEL_2023_REPRODUCTION_TARGETS[var]
        score = scores[var]
        if method == "direct":
            true = pd.Series(np.full(len(years), 100.0), index=years)
            pred = pd.Series(
                np.full(len(years), 100.0 * (1.0 + score)),
                index=years,
            )
        else:
            step = np.arange(len(years))
            true = pd.Series(
                100.0 * (1.0 + 0.02) ** step,
                index=years,
            )
            pred = pd.Series(
                100.0 * (1.0 + 0.02 * (1.0 + score)) ** step,
                index=years,
            )
        historical[var] = true
        model[var] = pred
    return model, historical


def _structural_dataset() -> tuple[
    dict[str, pd.Series], dict[str, pd.Series]
]:
    years = np.arange(1970, 2021)
    model: dict[str, pd.Series] = {}
    reference: dict[str, pd.Series] = {}
    for var, method in STRUCTURAL_VARIABLE_METHODS.items():
        if method == "direct":
            values = np.full(len(years), 100.0)
        else:
            values = 100.0 * (1.02 ** np.arange(len(years)))
        series = pd.Series(values, index=years)
        reference[var] = series
        model[var] = series.copy()
    return model, reference


class TestStructuralValidation:
    def test_structural_report_is_labeled_and_has_no_pass_fail(self) -> None:
        model, reference = _structural_dataset()
        report = validate_structural_world3(model, reference)
        assert report.validation_kind == "structural"
        assert report.n_evaluated == len(STRUCTURAL_VARIABLE_METHODS)
        assert report.mean_nrmsd == pytest.approx(0.0)
        assert not hasattr(report, "overall_passed")
        assert not hasattr(report, "total_reproduction_target")
        for result in report.variable_results:
            assert np.isfinite(result.nrmsd)

    def test_structural_missing_series_notes(self) -> None:
        report = validate_structural_world3({}, {})
        assert report.n_evaluated == 0
        assert report.mean_nrmsd is None
        assert any(
            note.startswith("Missing structural reference series:")
            for note in report.notes
        )

    def test_structural_edge_cases_and_notes_rendering(self) -> None:
        reference_only = {
            "population": pd.Series([100.0, 101.0], index=[1970, 1971])
        }
        missing_model = validate_structural_world3({}, reference_only)
        assert missing_model.n_evaluated == 0
        assert "Missing model output: population" in missing_model.notes

        out_of_window = pd.Series([1.0], index=[1800])
        empty_window = validate_structural_world3(
            {"population": out_of_window},
            {"population": out_of_window},
        )
        assert any(
            note.startswith("No structural reference data for population")
            for note in empty_window.notes
        )

        one_point = pd.Series([100.0], index=[1970])
        two_points = pd.Series([100.0, 102.0], index=[1970, 1971])
        insufficient = validate_structural_world3(
            {"population": one_point, "industrial_output": two_points},
            {"population": one_point, "industrial_output": two_points},
        )
        assert any(
            note.startswith(
                "Insufficient overlapping structural data for population"
            )
            for note in insufficient.notes
        )
        assert any(
            note.startswith(
                "Insufficient overlapping structural data for "
                "industrial_output"
            )
            for note in insufficient.notes
        )

        zero_mean = pd.Series([1.0, -1.0], index=[1970, 1971])
        failed_nrmsd = validate_structural_world3(
            {"population": zero_mean}, {"population": zero_mean}
        )
        assert any(
            note.startswith("Could not compute NRMSD for population")
            for note in failed_nrmsd.notes
        )
        assert failed_nrmsd.n_evaluated == 0

        finite_true = pd.Series(
            [1.0, 2.0, 3.0], index=[1970, 1971, 1972]
        )
        infinite_pred = pd.Series(
            [1.0, np.inf, 3.0], index=[1970, 1971, 1972]
        )
        non_finite = validate_structural_world3(
            {"population": infinite_pred}, {"population": finite_true}
        )
        assert "Non-finite NRMSD for population" in non_finite.notes
        assert non_finite.n_evaluated == 0

        text = render_structural_report(missing_model)
        assert "Mean structural NRMSD: n/a" in text
        assert "## Notes" in text
        assert "- Missing model output: population" in text


class TestEmpiricalNebelValidation:
    def test_paper_weights_match_publication(self) -> None:
        assert NEBEL_2023_WEIGHTS == {
            "population": 1.0,
            "industrial_output": 0.5,
            "food_per_capita": 0.7,
            "pollution": 0.5,
            "nonrenewable_resources": 0.5,
            "service_per_capita": 0.5,
            "human_welfare_hdi": 0.7,
            "ecological_footprint": 0.7,
        }

    def test_complete_synthetic_dataset_weighted_score_and_status(
        self,
    ) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        report = validate_empirical_nebel(model, historical)
        assert report.validation_kind == "empirical"
        assert report.config.train_start == 1970
        assert report.config.train_end == 2020
        assert report.n_total == 8
        assert report.n_evaluated == 8
        assert report.n_passed == 8
        assert set(report.missing_variables) == set()
        assert "service_per_capita" in {
            r.variable for r in report.variable_results
        }
        for result in report.variable_results:
            assert result.nrmsd == pytest.approx(
                _SYNTHETIC_SCORES[result.variable], rel=1e-9
            )
            assert result.weight == NEBEL_2023_WEIGHTS[result.variable]
            assert result.status == "within_target"
            assert result.passed is True
        # Hand calculation: weighted sum = 0.205, total weight = 5.1.
        assert report.weighted_nrmsd == pytest.approx(0.205 / 5.1, rel=1e-9)
        assert report.total_nrmsd == report.weighted_nrmsd
        assert report.status == "passed"
        assert report.overall_passed is True

    def test_complete_dataset_above_target_fails(self) -> None:
        scaled = {
            var: score * 100.0 for var, score in _SYNTHETIC_SCORES.items()
        }
        model, historical = _synthetic_empirical_dataset(scaled)
        report = validate_empirical_nebel(model, historical)
        assert report.status == "failed"
        assert report.overall_passed is False
        assert report.weighted_nrmsd == pytest.approx(
            20.5 / 5.1, rel=1e-9
        )
        assert report.n_passed == 0

    @pytest.mark.parametrize(
        "missing_variable", ["service_per_capita", "population"]
    )
    def test_missing_required_series_is_insufficient_data(
        self, missing_variable: str
    ) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        del historical[missing_variable]
        report = validate_empirical_nebel(model, historical)
        assert report.status == "insufficient_data"
        assert report.overall_passed is False
        assert report.weighted_nrmsd is None
        assert report.n_evaluated == 7
        assert report.missing_variables == [missing_variable]
        assert any(
            missing_variable in note and "Missing empirical series" in note
            for note in report.notes
        )
        missing_result = next(
            r
            for r in report.variable_results
            if r.variable == missing_variable
        )
        assert missing_result.status == "missing_empirical"
        assert missing_result.nrmsd is None
        assert missing_result.passed is None

    def test_missing_model_series_is_insufficient_data(self) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        del model["service_per_capita"]
        report = validate_empirical_nebel(model, historical)
        assert report.status == "insufficient_data"
        assert report.overall_passed is False
        assert report.weighted_nrmsd is None
        assert report.missing_variables == ["service_per_capita"]
        missing_result = next(
            r
            for r in report.variable_results
            if r.variable == "service_per_capita"
        )
        assert missing_result.status == "missing_model"
        assert any("Missing model output" in n for n in report.notes)

    def test_empty_dataset_never_passes(self) -> None:
        report = validate_empirical_nebel({}, {})
        assert report.config.train_start == 1970
        assert report.config.train_end == 2020
        assert report.status == "insufficient_data"
        assert report.overall_passed is False
        assert report.weighted_nrmsd is None
        assert report.n_total == 8
        assert report.n_evaluated == 0
        assert set(report.missing_variables) == set(NEBEL_REQUIRED_VARIABLES)
        assert len(report.notes) == 8

    def test_explicit_config_no_overlap_is_insufficient_data(self) -> None:
        config = CrossValidationConfig(train_start=1970, train_end=2020)
        model = {
            "population": pd.Series([1.0], index=[1800]),
            "industrial_output": pd.Series([np.nan], index=[1980]),
        }
        historical = {
            "population": pd.Series([1.0], index=[1800]),
            "industrial_output": pd.Series([1.0], index=[1980]),
        }
        report = validate_empirical_nebel(
            model, historical, config=config
        )
        assert report.config is config
        assert report.status == "insufficient_data"
        assert report.overall_passed is False
        assert report.weighted_nrmsd is None
        assert report.n_evaluated == 0
        assert any(
            "No overlapping data for population" in note
            for note in report.notes
        )
        assert any(
            "No overlapping data for industrial_output" in note
            for note in report.notes
        )

    def test_legacy_alias_uses_empirical_missing_data_semantics(self) -> None:
        report = validate_against_nebel2023({}, {})
        assert report.status == "insufficient_data"
        assert report.overall_passed is False
        assert report.weighted_nrmsd is None

    def test_invalid_weight_raises(self) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        weights = dict(NEBEL_2023_WEIGHTS)
        weights["population"] = 0.0
        with pytest.raises(ValueError, match="positive"):
            validate_empirical_nebel(model, historical, weights=weights)

    def test_legacy_aliases_and_report_rendering_branches(self) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        report = validate_empirical_nebel(model, historical)
        assert report.total_bound == report.total_reproduction_target
        for result in report.variable_results:
            assert result.upper_bound == result.reproduction_target

        summary = render_empirical_report(report)
        assert "Weighted NRMSD: 0.0402" in summary
        assert "- Overall passed (within reproduction target): True" in summary
        assert "| population | 0.0100 |" in summary
        assert "| within_target | True |" in summary
        assert "## Notes" not in summary

        missing = validate_empirical_nebel({}, {})
        missing_summary = render_empirical_report(missing)
        assert "Weighted NRMSD: n/a (insufficient data)" in missing_summary
        assert "| population | n/a |" in missing_summary
        assert "| missing_empirical | n/a |" in missing_summary
        assert "## Notes" in missing_summary

        empty = World3ValidationReport(config=CrossValidationConfig())
        empty_summary = render_empirical_report(empty)
        assert "Variables evaluated: 0/0" in empty_summary
        assert "| variable | nrmsd | reproduction_target |" in empty_summary
        assert "## Notes" not in empty_summary

    def test_nrmsd_exception_and_non_finite_are_not_evaluable(self) -> None:
        model, historical = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        flat_years = np.arange(1970, 1975)
        flat = pd.Series([100.0] * len(flat_years), index=flat_years)
        model["industrial_output"] = flat
        historical["industrial_output"] = flat.copy()
        failed = validate_empirical_nebel(model, historical)
        failed_result = next(
            r
            for r in failed.variable_results
            if r.variable == "industrial_output"
        )
        assert failed_result.status == "not_evaluable"
        assert failed_result.nrmsd is None
        assert failed_result.passed is None
        assert any(
            "Could not compute NRMSD for industrial_output" in note
            for note in failed.notes
        )
        assert failed.status == "insufficient_data"
        assert failed.weighted_nrmsd is None

        model2, historical2 = _synthetic_empirical_dataset(_SYNTHETIC_SCORES)
        model2["population"] = pd.Series(
            [100.0, np.inf, 100.0], index=np.arange(1970, 1973)
        )
        non_finite = validate_empirical_nebel(model2, historical2)
        non_finite_result = next(
            r
            for r in non_finite.variable_results
            if r.variable == "population"
        )
        assert non_finite_result.status == "not_evaluable"
        assert non_finite_result.nrmsd is None
        assert "Non-finite NRMSD for population" in non_finite.notes
        assert non_finite.status == "insufficient_data"
