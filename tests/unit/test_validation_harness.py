"""Tests for validation harness modules (sector tests and regression tests)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pyworldx.core.quantities import Quantity
from pyworldx.core.result import RunResult
from pyworldx.sectors.base import RunContext
from pyworldx.validation.regression_tests import (
    RegressionCheckResult,
    RegressionReport,
    check_regression,
    load_reference_trajectory,
)
from pyworldx.validation.sector_tests import (
    SectorTestResult,
    SectorValidationReport,
    check_metadata_completeness,
    check_nonnegative_stocks,
    check_unit_consistency,
    validate_sector,
)

_COMPLETE_METADATA: dict[str, object] = {
    "validation_status": "tested",
    "equation_source": "test",
    "world7_alignment": [],
    "approximations": [],
    "free_parameters": {},
    "conservation_groups": [],
    "observables": [],
    "unit_notes": "",
}


class _FakeSector:
    def __init__(
        self,
        *,
        stocks: dict[str, Quantity] | None = None,
        outputs: dict[str, object] | None = None,
        reads: list[str] | None = None,
        metadata: dict[str, object] | None = None,
        error: Exception | None = None,
    ) -> None:
        self.name = "fake"
        self._stocks = (
            stocks if stocks is not None else {"S": Quantity(1.0, "units")}
        )
        self._outputs = (
            outputs if outputs is not None else {"S": Quantity(1.0, "units")}
        )
        self._reads = reads if reads is not None else []
        self._metadata = (
            metadata if metadata is not None else dict(_COMPLETE_METADATA)
        )
        self._error = error
        self.received_inputs: dict[str, Quantity] | None = None
        self.received_ctx: RunContext | None = None

    def init_stocks(self, ctx: RunContext) -> dict[str, Quantity]:
        self.received_ctx = ctx
        return self._stocks

    def declares_reads(self) -> list[str]:
        return self._reads

    def compute(
        self,
        t: float,
        stocks: dict[str, Quantity],
        inputs: dict[str, Quantity],
        ctx: RunContext,
    ) -> dict[str, object]:
        self.received_inputs = inputs
        if self._error is not None:
            raise self._error
        return self._outputs

    def metadata(self) -> dict[str, object]:
        return self._metadata


class TestSectorValidationReport:
    def test_empty_report_is_passing(self) -> None:
        report = SectorValidationReport()
        assert report.all_passed
        assert report.n_passed == 0
        assert report.n_total == 0
        assert report.failures() == []

    def test_counts_and_failures(self) -> None:
        passed = SectorTestResult("demo", "a", True)
        failed = SectorTestResult("demo", "b", False, "bad")
        report = SectorValidationReport(results=[passed, failed])
        assert not report.all_passed
        assert report.n_passed == 1
        assert report.n_total == 2
        assert report.failures() == [failed]


class TestSectorChecks:
    def test_unit_consistency_passes_with_default_inputs(self) -> None:
        ctx = RunContext()
        sector = _FakeSector(reads=["a", "b"])
        result = check_unit_consistency(sector, ctx)
        assert result.sector_name == "fake"
        assert result.test_name == "unit_consistency"
        assert result.passed is True
        assert result.message == ""
        assert sector.received_inputs == {
            "a": Quantity(1.0, "dimensionless"),
            "b": Quantity(1.0, "dimensionless"),
        }

    def test_unit_consistency_flags_non_quantity_output(self) -> None:
        sector = _FakeSector(outputs={"bad": 1.0})
        result = check_unit_consistency(sector, RunContext())
        assert result.passed is False
        assert result.message == (
            "Output 'bad' is not a Quantity: <class 'float'>"
        )

    def test_unit_consistency_catches_compute_exception(self) -> None:
        sector = _FakeSector(error=RuntimeError("boom"))
        result = check_unit_consistency(sector, RunContext())
        assert result.passed is False
        assert result.message == "boom"

    def test_nonnegative_stocks_pass_and_fail(self) -> None:
        passing = check_nonnegative_stocks(
            _FakeSector(stocks={"zero": Quantity(0.0, "units")}),
            RunContext(),
        )
        assert passing.passed is True
        assert passing.test_name == "nonneg_stocks"

        failing = check_nonnegative_stocks(
            _FakeSector(stocks={"bad": Quantity(-2.5, "units")}),
            RunContext(),
        )
        assert failing.passed is False
        assert failing.message == "Stock 'bad' is negative: -2.5"

    def test_metadata_completeness_flags_missing_fields(self) -> None:
        sector = _FakeSector(metadata={"validation_status": "ok"})
        result = check_metadata_completeness(sector)
        assert result.passed is False
        assert "Missing metadata fields:" in result.message
        assert "equation_source" in result.message

    def test_validate_sector_default_context_and_failures(self) -> None:
        good = _FakeSector()
        report = validate_sector(good)
        assert report.n_total == 3
        assert report.all_passed
        assert [r.test_name for r in report.results] == [
            "unit_consistency",
            "nonneg_stocks",
            "metadata_completeness",
        ]
        assert isinstance(good.received_ctx, RunContext)
        assert good.received_ctx.master_dt == 1.0

        bad = _FakeSector(
            stocks={"S": Quantity(-1.0, "units")},
            outputs={"out": "not-a-quantity"},
            metadata={},
        )
        explicit_ctx = RunContext(master_dt=0.5)
        bad_report = validate_sector(bad, explicit_ctx)
        assert not bad_report.all_passed
        assert bad_report.n_passed == 0
        assert bad_report.n_total == 3
        assert len(bad_report.failures()) == 3
        assert bad.received_ctx is explicit_ctx


class TestRegressionReport:
    def test_n_passed_and_all_passed(self) -> None:
        passed = RegressionCheckResult("A", 0.0, 0.0, 1e-4, True)
        failed = RegressionCheckResult("B", 1.0, 1.0, 1e-4, False)
        report = RegressionReport(
            reference_file="ref.csv", results=[passed, failed]
        )
        assert report.n_passed == 1
        assert not report.all_passed


class TestLoadReferenceTrajectory:
    def test_skips_comments_blank_lines_and_extra_columns(
        self, tmp_path: Path
    ) -> None:
        path = tmp_path / "ref.csv"
        path.write_text(
            "# comment\n\n t , X \n0,10,999\n1,20,888\n", encoding="utf-8"
        )
        reference = load_reference_trajectory(path)
        np.testing.assert_array_equal(reference["t"], np.array([0.0, 1.0]))
        np.testing.assert_array_equal(reference["X"], np.array([10.0, 20.0]))

    def test_missing_file_message(self, tmp_path: Path) -> None:
        missing = tmp_path / "missing.csv"
        with pytest.raises(
            FileNotFoundError,
            match=f"Reference trajectory not found: {missing}",
        ):
            load_reference_trajectory(missing)


class TestCheckRegressionEdgeCases:
    def _result(self, trajectories: dict[str, np.ndarray]) -> RunResult:
        t = np.array([0.0, 1.0, 2.0])
        return RunResult(time_index=t, trajectories=trajectories)

    def test_default_variables_uses_common_names(self) -> None:
        result = self._result({"X": np.array([1.0, 2.0, 3.0])})
        reference = {
            "t": np.array([0.0, 1.0, 2.0]),
            "X": np.array([1.0, 2.0, 3.0]),
            "REF_ONLY": np.array([1.0, 1.0, 1.0]),
        }
        report = check_regression(result, reference)
        assert [r.variable for r in report.results] == ["X"]
        assert report.all_passed

    def test_missing_variable_notes_name_side(self) -> None:
        result = self._result({"PRESENT": np.array([1.0, 2.0, 3.0])})
        reference = {
            "t": np.array([0.0, 1.0, 2.0]),
            "PRESENT": np.array([1.0, 2.0, 3.0]),
            "ONLY_REF": np.array([1.0, 2.0, 3.0]),
        }
        report = check_regression(
            result,
            reference,
            variables=["PRESENT", "ONLY_REF", "ONLY_MODEL"],
        )
        by_var = {r.variable: r for r in report.results}
        assert by_var["PRESENT"].passed
        assert by_var["ONLY_REF"].notes == "Missing from model"
        assert by_var["ONLY_MODEL"].notes == "Missing from reference"
        assert report.n_passed == 1

    def test_hybrid_both_windows_fail(self) -> None:
        t = np.array([0.0, 1.0, 3.0, 4.0])
        result = RunResult(
            time_index=t,
            trajectories={"X": np.array([2.0, 1.0, 1e-3, 1e-12])},
        )
        reference = {
            "t": t,
            "X": np.array([1.0, 1.0, 1e-12, 1e-12]),
        }
        report = check_regression(
            result,
            reference,
            variables=["X"],
            relative_tol=1e-4,
            absolute_tol=1e-6,
            hybrid_crossover_time=2.0,
        )
        check = report.results[0]
        assert not check.passed
        assert check.max_relative_error == pytest.approx(1.0)
        assert check.max_absolute_error == pytest.approx(1e-3)
        assert check.worst_time == pytest.approx(3.0)
        assert check.notes.startswith("hybrid:")

    def test_hybrid_both_windows_pass(self) -> None:
        t = np.array([0.0, 1.0, 3.0, 4.0])
        result = RunResult(
            time_index=t,
            trajectories={"X": np.array([1.00001, 1.0, 1e-12, 1e-12])},
        )
        reference = {
            "t": t,
            "X": np.array([1.0, 1.0, 1e-12, 1e-12]),
        }
        report = check_regression(
            result,
            reference,
            variables=["X"],
            hybrid_crossover_time=2.0,
        )
        assert report.all_passed
        assert report.results[0].max_relative_error == pytest.approx(1e-5)
        assert report.results[0].max_absolute_error == 0.0

    def test_hybrid_window_without_early_samples(self) -> None:
        t = np.array([3.0, 4.0])
        values = np.array([2.0, 3.0])
        result = RunResult(time_index=t, trajectories={"X": values})
        report = check_regression(
            result,
            {"t": t, "X": values},
            variables=["X"],
            hybrid_crossover_time=2.0,
        )
        assert report.all_passed
        assert report.results[0].max_relative_error == 0.0

    def test_hybrid_window_without_late_samples(self) -> None:
        t = np.array([0.0, 1.0])
        values = np.array([2.0, 3.0])
        result = RunResult(time_index=t, trajectories={"X": values})
        report = check_regression(
            result,
            {"t": t, "X": values},
            variables=["X"],
            hybrid_crossover_time=2.0,
        )
        assert report.all_passed
        assert report.results[0].max_absolute_error == 0.0
