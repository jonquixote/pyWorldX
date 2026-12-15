"""Unit tests for scripts/check_coverage.py (threshold gate logic)."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "check_coverage",
    Path(__file__).resolve().parents[2] / "scripts" / "check_coverage.py",
)
assert _spec is not None and _spec.loader is not None
check_coverage = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(check_coverage)


def _data(lines: float, branches: float, combined: float, functions: dict) -> dict:
    return {
        "totals": {
            "percent_statements_covered": lines,
            "percent_branches_covered": branches,
            "percent_covered": combined,
        },
        "files": {
            "m.py": {
                "functions": {
                    "": {"executed_lines": [1]},
                    **functions,
                }
            }
        },
    }


def _thresholds(tmp_path: Path, **overrides: float) -> Path:
    import json

    values = {"lines": 90, "branches": 78, "functions": 85, "statements": 90, "combined": 88}
    values.update(overrides)
    path = tmp_path / "thresholds.json"
    path.write_text(json.dumps({"thresholds": values}), encoding="utf-8")
    return path


def _write_cov(tmp_path: Path, data: dict) -> Path:
    import json

    path = tmp_path / "coverage.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class TestComputeMetrics:
    def test_functions_exclude_module_pseudo_function(self) -> None:
        data = _data(95.0, 80.0, 90.0, {
            "a": {"executed_lines": [1]},
            "b": {"executed_lines": []},
            "c": {"executed_lines": [2]},
            "d": {"executed_lines": [3]},
        })
        metrics = check_coverage.compute_metrics(data)
        assert metrics["functions"] == pytest.approx(75.0)
        assert metrics["lines"] == metrics["statements"] == 95.0

    def test_no_functions_is_100(self) -> None:
        metrics = check_coverage.compute_metrics(_data(90.0, 80.0, 88.0, {}))
        assert metrics["functions"] == 100.0


class TestMain:
    def test_passes_at_floors(self, tmp_path: Path) -> None:
        cov = _write_cov(tmp_path, _data(90.0, 78.0, 88.0, {
            name: {"executed_lines": [1]} for name in "abcdefg"
        } | {"h": {"executed_lines": []}}))
        # 7/8 functions = 87.5% >= 85
        assert check_coverage.main([str(cov), str(_thresholds(tmp_path))]) == 0

    def test_fails_below_branch_floor_even_if_combined_passes(
        self, tmp_path: Path
    ) -> None:
        # lines 93 / branches 75 -> combined ~89.5 would pass a combined-only
        # gate, but the branches floor (78) must fail it.
        cov = _write_cov(tmp_path, _data(93.0, 75.0, 89.5, {
            name: {"executed_lines": [1]} for name in "abcdefgh"
        }))
        assert check_coverage.main([str(cov), str(_thresholds(tmp_path))]) == 1

    def test_fails_below_functions_floor(self, tmp_path: Path) -> None:
        cov = _write_cov(tmp_path, _data(95.0, 90.0, 94.0, {
            "a": {"executed_lines": [1]},
            "b": {"executed_lines": []},
            "c": {"executed_lines": []},
        }))
        assert check_coverage.main([str(cov), str(_thresholds(tmp_path))]) == 1
