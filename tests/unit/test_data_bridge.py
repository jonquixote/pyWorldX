"""Tests for Phase 2: DataBridge, World3ReferenceConnector, EmpiricalCalibrationRunner.

Covers:
  - DataBridge: target loading, NRMSD comparison, objective building, normalization
  - World3ReferenceConnector: trajectory access, interpolation, calibration targets
  - EmpiricalCalibrationRunner: reference validation, quick evaluation
  - Alignment map: world3_reference entries present
"""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from data_pipeline.alignment.map import ONTOLOGY_MAP
from data_pipeline.connectors.world3_reference import (
    World3ReferenceConnector,
)
from pyworldx.calibration.empirical import (
    EmpiricalCalibrationReport,
    EmpiricalCalibrationRunner,
)
from pyworldx.data.bridge import (
    ENTITY_TO_ENGINE_MAP,
    NRMSD_METHOD,
    BridgeResult,
    CalibrationTarget,
    DataBridge,
)

# ── Helpers ──────────────────────────────────────────────────────────────

def _make_target(
    name: str = "POP",
    years: np.ndarray | None = None,
    values: np.ndarray | None = None,
    weight: float = 1.0,
    method: str = "direct",
) -> CalibrationTarget:
    if years is None:
        years = np.array([1900, 1950, 2000, 2050, 2100])
    if values is None:
        values = np.array([1.0, 2.0, 3.0, 2.5, 2.0])
    return CalibrationTarget(
        variable_name=name,
        years=years,
        values=values,
        unit="test_units",
        weight=weight,
        source="test",
        nrmsd_method=method,
    )


def _trivial_engine(params: dict[str, float]):
    """Engine factory that produces simple trajectories for testing."""
    time = np.arange(1900, 2101, dtype=float)
    scale = params.get("scale", 1.0)
    trajs = {
        "POP": np.linspace(1.0, 3.0, len(time)) * scale,
        "industrial_output": np.linspace(100, 1000, len(time)) * scale,
        "pollution_index": np.linspace(0.1, 10.0, len(time)) * scale,
    }
    return trajs, time


# ═══════════════════════════════════════════════════════════════════════
# DataBridge tests
# ═══════════════════════════════════════════════════════════════════════

class TestCalibrationTarget:
    def test_defaults(self):
        t = CalibrationTarget(
            variable_name="POP",
            years=np.array([2000]),
            values=np.array([6e9]),
            unit="persons",
        )
        assert t.weight == 1.0
        assert t.nrmsd_method == "direct"
        assert t.source == ""

    def test_all_fields(self):
        t = _make_target(weight=2.5, method="change_rate")
        assert t.weight == 2.5
        assert t.nrmsd_method == "change_rate"


class TestEntityMapping:
    def test_all_engine_targets_exist(self):
        """Every engine variable in ENTITY_TO_ENGINE_MAP has an NRMSD method."""
        for engine_var in ENTITY_TO_ENGINE_MAP.values():
            assert engine_var in NRMSD_METHOD, (
                f"Engine variable {engine_var} missing from NRMSD_METHOD"
            )

    def test_expected_mappings(self):
        assert ENTITY_TO_ENGINE_MAP["population.total"] == "POP"
        assert ENTITY_TO_ENGINE_MAP["gdp.current_usd"] == "industrial_output"
        assert ENTITY_TO_ENGINE_MAP["emissions.co2_fossil"] == "pollution_generation"
        assert ENTITY_TO_ENGINE_MAP["hdi.human_development_index"] == "human_welfare_index"


class TestDataBridgeCompare:
    def test_perfect_match_zero_nrmsd(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1900, 1950, 2000])
        values = np.array([1.0, 2.0, 3.0])
        target = _make_target(years=years, values=values)

        engine_traj = np.array([1.0, 2.0, 3.0])
        engine_time = np.array([1900, 1950, 2000], dtype=float)

        result = bridge.compare([target], {"POP": engine_traj}, engine_time)
        assert isinstance(result, BridgeResult)
        assert result.n_targets == 1
        assert result.composite_nrmsd == pytest.approx(0.0, abs=1e-10)
        assert result.per_variable_nrmsd["POP"] == pytest.approx(0.0, abs=1e-10)

    def test_nonzero_nrmsd(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1900, 1950, 2000])
        obs = np.array([1.0, 2.0, 3.0])
        target = _make_target(years=years, values=obs)

        model = np.array([1.1, 2.2, 3.3])
        time = np.array([1900, 1950, 2000], dtype=float)

        result = bridge.compare([target], {"POP": model}, time)
        assert result.composite_nrmsd > 0

    def test_missing_variable_skipped(self):
        bridge = DataBridge(normalize=False)
        target = _make_target(name="NONEXISTENT")
        result = bridge.compare([target], {"POP": np.array([1.0])}, np.array([2000.0]))
        assert result.n_targets == 0
        assert np.isnan(result.composite_nrmsd)

    def test_weighted_composite(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1900, 1950, 2000])
        t1 = _make_target(name="POP", years=years, values=np.array([1.0, 2.0, 3.0]), weight=2.0)
        t2 = _make_target(
            name="industrial_output", years=years,
            values=np.array([100.0, 200.0, 300.0]), weight=1.0,
            method="direct",
        )

        trajs = {
            "POP": np.array([1.0, 2.0, 3.0]),      # perfect match
            "industrial_output": np.array([110.0, 220.0, 330.0]),  # 10% off
        }
        time = np.array([1900, 1950, 2000], dtype=float)

        result = bridge.compare([t1, t2], trajs, time)
        assert result.n_targets == 2
        # POP NRMSD = 0, so composite = (2*0 + 1*nrmsd_io) / 3
        assert result.per_variable_nrmsd["POP"] == pytest.approx(0.0, abs=1e-10)
        assert result.per_variable_nrmsd["industrial_output"] > 0
        expected_composite = (
            2.0 * 0.0 + 1.0 * result.per_variable_nrmsd["industrial_output"]
        ) / 3.0
        assert result.composite_nrmsd == pytest.approx(expected_composite, abs=1e-10)

    def test_coverage_recorded(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1960, 1980, 2000, 2020])
        target = _make_target(years=years, values=np.ones(4))
        trajs = {"POP": np.ones(201)}
        time = np.arange(1900, 2101, dtype=float)

        result = bridge.compare([target], trajs, time)
        assert result.coverage["POP"] == (1960, 2020)

    def test_change_rate_method(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1970, 1980, 1990, 2000])
        obs = np.array([100.0, 120.0, 144.0, 172.8])  # 20% growth each decade
        target = _make_target(years=years, values=obs, method="change_rate")

        # Engine matches perfectly
        time = np.array([1970, 1980, 1990, 2000], dtype=float)
        result = bridge.compare([target], {"POP": obs.copy()}, time)
        assert result.per_variable_nrmsd["POP"] == pytest.approx(0.0, abs=1e-10)

    def test_normalization_to_reference_year(self):
        bridge = DataBridge(reference_year=1970, normalize=True)
        years = np.array([1950, 1970, 1990])
        obs = np.array([100.0, 200.0, 300.0])
        target = _make_target(years=years, values=obs)

        # Engine has same shape but different scale
        engine = np.array([50.0, 100.0, 150.0])
        time = np.array([1950, 1970, 1990], dtype=float)

        result = bridge.compare([target], {"POP": engine}, time)
        # After normalizing to 1970: obs=[0.5, 1.0, 1.5], engine=[0.5, 1.0, 1.5]
        assert result.per_variable_nrmsd["POP"] == pytest.approx(0.0, abs=1e-10)


class TestDataBridgeBuildObjective:
    def test_returns_callable(self):
        bridge = DataBridge(normalize=False)
        target = _make_target()
        obj = bridge.build_objective([target], _trivial_engine)
        assert callable(obj)

    def test_objective_returns_float(self):
        bridge = DataBridge(normalize=False)
        target = _make_target()
        obj = bridge.build_objective([target], _trivial_engine)
        val = obj({"scale": 1.0})
        assert isinstance(val, float)
        assert np.isfinite(val)

    def test_objective_inf_on_exception(self):
        bridge = DataBridge(normalize=False)
        target = _make_target()

        def failing_engine(params):
            raise RuntimeError("boom")

        obj = bridge.build_objective([target], failing_engine)
        assert obj({}) == float("inf")


class TestDataBridgeLoadTargetsFromResults:
    def test_loads_from_result_dict(self):
        bridge = DataBridge()

        class FakeResult:
            series = pd.Series(
                [1e9, 2e9, 3e9, 4e9],
                index=[1970, 1980, 1990, 2000],
            )
            unit = "persons"

        results = {"population.total": FakeResult()}
        targets = bridge.load_targets_from_results(results)
        assert len(targets) == 1
        assert targets[0].variable_name == "POP"
        assert targets[0].unit == "persons"
        assert len(targets[0].years) == 4

    def test_skips_unmapped_entities(self):
        bridge = DataBridge()

        class FakeResult:
            series = pd.Series([1, 2, 3], index=[2000, 2001, 2002])
            unit = "widgets"

        results = {"nonexistent.entity": FakeResult()}
        targets = bridge.load_targets_from_results(results)
        assert len(targets) == 0

    def test_skips_missing_empty_and_short_series(self):
        bridge = DataBridge()

        class FakeResult:
            def __init__(self, series, unit="widgets"):
                self.series = series
                self.unit = unit

        results = {
            "population.total": FakeResult(None),
            "gdp.current_usd": FakeResult(pd.Series(dtype=float)),
            "land.arable_hectares": FakeResult(
                pd.Series([1.0, np.nan], index=[2000, 2001])
            ),
        }
        assert bridge.load_targets_from_results(results) == []


try:
    import pyarrow  # noqa: F401
    _HAS_PYARROW = True
except ImportError:
    _HAS_PYARROW = False

try:
    import duckdb  # noqa: F401
    _HAS_DUCKDB = True
except ImportError:
    _HAS_DUCKDB = False


@pytest.mark.skipif(not _HAS_PYARROW, reason="pyarrow required for parquet tests")
class TestDataBridgeLoadTargets:
    def test_load_from_aligned_parquet(self, tmp_path):
        """Integration test: write a parquet file and load targets from it."""
        aligned = tmp_path / "aligned"
        aligned.mkdir()

        df = pd.DataFrame({
            "year": [1970, 1980, 1990, 2000, 2010],
            "value": [3.7e9, 4.4e9, 5.3e9, 6.1e9, 6.9e9],
            "country_code": ["WLD"] * 5,
            "unit": ["persons"] * 5,
        })
        df.to_parquet(aligned / "population_total.parquet")

        bridge = DataBridge()
        targets = bridge.load_targets(aligned)
        pop_targets = [t for t in targets if t.variable_name == "POP"]
        assert len(pop_targets) == 1
        assert len(pop_targets[0].years) == 5
        assert pop_targets[0].source == "pipeline:population.total"

    def test_skips_short_series(self, tmp_path):
        aligned = tmp_path / "aligned"
        aligned.mkdir()

        df = pd.DataFrame({
            "year": [2000, 2010],
            "value": [1.0, 2.0],
            "country_code": ["WLD", "WLD"],
        })
        df.to_parquet(aligned / "population_total.parquet")

        bridge = DataBridge()
        targets = bridge.load_targets(aligned)
        # Only 2 data points — should be skipped (minimum is 3)
        pop_targets = [t for t in targets if t.variable_name == "POP"]
        assert len(pop_targets) == 0


# ═══════════════════════════════════════════════════════════════════════
# World3ReferenceConnector tests
# ═══════════════════════════════════════════════════════════════════════

class TestWorld3ReferenceConnector:
    def setup_method(self):
        self.connector = World3ReferenceConnector()

    def test_available_variables(self):
        variables = self.connector.available_variables()
        assert len(variables) == 8
        expected = {
            "population", "industrial_output", "food_per_capita",
            "nr_fraction_remaining", "pollution_index", "life_expectancy",
            "human_welfare_index", "ecological_footprint",
        }
        assert set(variables) == expected

    def test_fetch_returns_series(self):
        series = self.connector.fetch("population")
        assert isinstance(series, pd.Series)
        assert series.name == "population"
        assert len(series) == 21  # decadal 1900-2100
        assert series.index[0] == 1900
        assert series.index[-1] == 2100

    def test_fetch_nonexistent_returns_none(self):
        assert self.connector.fetch("nonexistent") is None

    def test_fetch_interpolated_annual(self):
        series = self.connector.fetch_interpolated("population")
        assert isinstance(series, pd.Series)
        assert len(series) == 201  # 1900-2100 inclusive
        assert series.index[0] == 1900
        assert series.index[-1] == 2100
        # Interpolated values should be between neighbors
        assert series[1905] > series[1900]

    def test_fetch_interpolated_custom_range(self):
        series = self.connector.fetch_interpolated("population", 1950, 2000)
        assert len(series) == 51  # 1950-2000 inclusive

    def test_fetch_all(self):
        all_data = self.connector.fetch_all()
        assert len(all_data) == 8
        for series in all_data.values():
            assert isinstance(series, pd.Series)

    def test_fetch_all_interpolated(self):
        all_data = self.connector.fetch_all_interpolated()
        assert len(all_data) == 8
        for series in all_data.values():
            assert len(series) == 201

    def test_get_unit(self):
        assert self.connector.get_unit("population") == "persons"
        assert self.connector.get_unit("life_expectancy") == "years"
        assert self.connector.get_unit("pollution_index") == "dimensionless"
        assert self.connector.get_unit("nonexistent") is None

    def test_population_1970(self):
        """W3-03 population at 1970 should be ~3.7e9."""
        series = self.connector.fetch("population")
        pop_1970 = series[1970]
        assert 3.5e9 < pop_1970 < 4.0e9

    def test_nrfr_monotonic_decrease(self):
        """Nonrenewable resource fraction should monotonically decrease."""
        series = self.connector.fetch("nr_fraction_remaining")
        for i in range(len(series) - 1):
            assert series.iloc[i] >= series.iloc[i + 1]

    def test_population_peaks_and_declines(self):
        """Standard Run population peaks around 2030 then declines."""
        series = self.connector.fetch("population")
        peak_year = series.idxmax()
        assert 2020 <= peak_year <= 2040


class TestWorld3ReferenceCalibrationTargets:
    def test_to_calibration_targets(self):
        connector = World3ReferenceConnector()
        targets = connector.to_calibration_targets(weight=0.5)
        assert len(targets) == 8
        for t in targets:
            assert isinstance(t, dict)
            assert "variable_name" in t
            assert "years" in t
            assert "values" in t
            assert "unit" in t
            assert t["weight"] == 0.5
            assert t["source"].startswith("world3_reference:")

    def test_engine_variable_names(self):
        connector = World3ReferenceConnector()
        targets = connector.to_calibration_targets()
        var_names = {t["variable_name"] for t in targets}
        assert "POP" in var_names
        assert "industrial_output" in var_names
        assert "life_expectancy" in var_names

    def test_nrmsd_methods_assigned(self):
        connector = World3ReferenceConnector()
        targets = connector.to_calibration_targets()
        for t in targets:
            assert t["nrmsd_method"] in ("direct", "change_rate")


# ═══════════════════════════════════════════════════════════════════════
# EmpiricalCalibrationRunner tests
# ═══════════════════════════════════════════════════════════════════════

class TestEmpiricalCalibrationRunner:
    def test_init(self, tmp_path):
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        assert runner.aligned_dir == tmp_path
        assert runner.bridge is not None

    def test_load_reference_targets_no_connector(self, tmp_path):
        """Without a reference connector, returns empty list."""
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        targets = runner.load_reference_targets()
        assert targets == []

    def test_load_reference_targets_with_connector(self, tmp_path):
        connector = World3ReferenceConnector()
        runner = EmpiricalCalibrationRunner(
            aligned_dir=tmp_path,
            reference_connector=connector,
        )
        targets = runner.load_reference_targets(weight=0.5)
        assert len(targets) == 8
        for t in targets:
            assert isinstance(t, CalibrationTarget)
            assert t.weight == 0.5

    def test_validate_against_reference_no_connector(self, tmp_path):
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        result = runner.validate_against_reference(_trivial_engine, {})
        assert result is None

    def test_validate_against_reference_with_connector(self, tmp_path):
        connector = World3ReferenceConnector()
        runner = EmpiricalCalibrationRunner(
            aligned_dir=tmp_path,
            reference_connector=connector,
            normalize=False,
        )
        result = runner.validate_against_reference(_trivial_engine, {"scale": 1.0})
        # Only POP is in the trivial engine, so only 1 target matches
        assert result is not None
        assert isinstance(result, BridgeResult)
        assert result.n_targets >= 1

    @pytest.mark.skipif(not _HAS_PYARROW, reason="pyarrow required")
    def test_quick_evaluate(self, tmp_path):
        """Quick evaluate with parquet targets."""
        aligned = tmp_path / "aligned"
        aligned.mkdir()

        df = pd.DataFrame({
            "year": list(range(1900, 2101, 10)),
            "value": np.linspace(1.0, 3.0, 21),
            "country_code": ["WLD"] * 21,
            "unit": ["persons"] * 21,
        })
        df.to_parquet(aligned / "population_total.parquet")

        runner = EmpiricalCalibrationRunner(aligned_dir=aligned, normalize=False)
        result = runner.quick_evaluate(_trivial_engine, {"scale": 1.0})
        assert isinstance(result, BridgeResult)
        assert result.n_targets >= 1

    @pytest.mark.skipif(not _HAS_DUCKDB, reason="duckdb required for pipeline store")
    def test_run_no_targets_returns_empty_report(self, tmp_path):
        """With no aligned data, run() returns an empty report."""
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        from pyworldx.calibration.parameters import ParameterRegistry
        registry = ParameterRegistry()
        report = runner.run(registry, _trivial_engine)
        assert isinstance(report, EmpiricalCalibrationReport)
        assert report.empirical_targets_loaded == 0
        assert not report.converged

    def test_report_dataclass_defaults(self):
        report = EmpiricalCalibrationReport()
        assert report.reference_result is None
        assert report.empirical_targets_loaded == 0
        assert report.empirical_result is None
        assert report.pipeline_report is None
        assert report.calibrated_parameters == {}
        assert report.converged is False
        assert report.total_evaluations == 0


# ═══════════════════════════════════════════════════════════════════════
# Alignment map tests
# ═══════════════════════════════════════════════════════════════════════

class TestAlignmentMapWorld3Reference:
    def test_all_reference_variables_mapped(self):
        """Every variable in World3ReferenceConnector has an ONTOLOGY_MAP entry."""
        expected_source_ids = [
            "world3_reference_population",
            "world3_reference_industrial_output",
            "world3_reference_food_per_capita",
            "world3_reference_nr_fraction_remaining",
            "world3_reference_pollution_index",
            "world3_reference_life_expectancy",
            "world3_reference_human_welfare_index",
            "world3_reference_ecological_footprint",
        ]
        for source_id in expected_source_ids:
            assert source_id in ONTOLOGY_MAP, f"Missing ONTOLOGY_MAP entry: {source_id}"

    def test_reference_entries_have_reference_quality(self):
        """All world3_reference entries should have REFERENCE quality flag."""
        for key, mappings in ONTOLOGY_MAP.items():
            if key.startswith("world3_reference_"):
                for m in mappings:
                    assert m.quality_flag == "REFERENCE", (
                        f"{key} should have REFERENCE quality flag"
                    )

    def test_reference_entries_no_country_filter(self):
        """Reference trajectories are global — no country filtering."""
        for key, mappings in ONTOLOGY_MAP.items():
            if key.startswith("world3_reference_"):
                for m in mappings:
                    assert m.country_filter is None, (
                        f"{key} should have None country_filter"
                    )


# ═══════════════════════════════════════════════════════════════════════
# NRMSD computation tests
# ═══════════════════════════════════════════════════════════════════════

class TestNRMSDComputation:
    def test_direct_nrmsd_formula(self):
        """Verify direct NRMSD = RMSD / mean(|reference|)."""
        bridge = DataBridge(normalize=False)
        model = np.array([1.0, 2.0, 3.0])
        ref = np.array([1.1, 2.1, 3.1])
        nrmsd = bridge._compute_nrmsd(model, ref, "direct")

        rmsd = np.sqrt(np.mean((model - ref) ** 2))
        expected = rmsd / np.mean(np.abs(ref))
        assert nrmsd == pytest.approx(expected, abs=1e-10)

    def test_change_rate_nrmsd(self):
        """Change rate NRMSD compares percent changes, not levels."""
        bridge = DataBridge(normalize=False)
        # Both grow at same rate -> NRMSD should be 0
        model = np.array([100.0, 110.0, 121.0])  # 10% growth
        ref = np.array([200.0, 220.0, 242.0])    # same 10% growth
        nrmsd = bridge._compute_nrmsd(model, ref, "change_rate")
        assert nrmsd == pytest.approx(0.0, abs=1e-10)

    def test_empty_arrays_return_nan(self):
        bridge = DataBridge(normalize=False)
        assert np.isnan(bridge._compute_nrmsd(np.array([]), np.array([]), "direct"))

    def test_change_rate_nonfinite_changes_return_nan(self):
        bridge = DataBridge(normalize=False)
        model = np.array([1.0, np.nan, 2.0])
        ref = np.array([1.0, 1.0, 2.0])
        assert np.isnan(bridge._compute_nrmsd(model, ref, "change_rate"))

    def test_change_rate_zero_mean_reference_returns_nan(self):
        bridge = DataBridge(normalize=False)
        model = np.array([1.0, 2.0, 3.0])
        ref = np.array([10.0, 10.0, 10.0])
        assert np.isnan(bridge._compute_nrmsd(model, ref, "change_rate"))

    def test_direct_zero_reference_returns_nan(self):
        bridge = DataBridge(normalize=False)
        model = np.array([1.0, 2.0, 3.0])
        ref = np.array([0.0, 0.0, 0.0])
        assert np.isnan(bridge._compute_nrmsd(model, ref, "direct"))


class TestDataBridgeLoadTargetBranches:
    @pytest.mark.skipif(not _HAS_DUCKDB, reason="duckdb required for pipeline store")
    def test_column_and_filter_fallbacks(self, tmp_path, monkeypatch):
        aligned = tmp_path / "aligned"
        aligned.mkdir()
        frames = {
            # Country filter removes every row.
            "a_b": pd.DataFrame({
                "country_code": ["USA"],
                "year": [2000],
                "value": [1.0],
            }),
            # Missing year column.
            "c_d": pd.DataFrame({"country_code": ["WLD"], "value": [1.0]}),
            # No numeric value candidate besides year.
            "e_f": pd.DataFrame({
                "year": [2000, 2001, 2002],
                "country_code": ["WLD"] * 3,
                "label": ["a", "b", "c"],
            }),
            # Numeric value fallback, no unit column.
            "g_h": pd.DataFrame({
                "year": [2000, 2001, 2002],
                "country_code": ["WLD"] * 3,
                "population": [1.0, 2.0, 3.0],
            }),
            # Unit column present but all missing.
            "i_j": pd.DataFrame({
                "year": [2000, 2001, 2002],
                "country_code": ["WLD"] * 3,
                "value": [1.0, 2.0, 3.0],
                "unit": [None, None, None],
            }),
            # No country_code column; unit populated.
            "k_l": pd.DataFrame({
                "year": [2000, 2001, 2002],
                "value": [4.0, 5.0, 6.0],
                "unit": ["tonnes"] * 3,
            }),
        }
        from data_pipeline.storage import parquet_store
        monkeypatch.setattr(
            parquet_store,
            "read_aligned",
            lambda entity, aligned_dir: frames.get(entity),
        )
        entity_map = {
            "a.b": "VA",
            "c.d": "VC",
            "e.f": "VE",
            "g.h": "VG",
            "i.j": "VI",
            "k.l": "VK",
        }
        bridge = DataBridge(entity_map=entity_map)
        targets = bridge.load_targets(aligned)
        by_var = {t.variable_name: t for t in targets}
        assert set(by_var) == {"VG", "VI", "VK"}
        assert by_var["VG"].values.tolist() == [1.0, 2.0, 3.0]
        assert by_var["VG"].unit == "unknown"
        assert by_var["VI"].unit == "unknown"
        assert by_var["VK"].unit == "tonnes"

    def test_import_error_in_parquet_store_returns_empty(self, tmp_path, monkeypatch):
        import builtins

        aligned = tmp_path / "aligned"
        aligned.mkdir()
        real_import = builtins.__import__

        def fake_import(name, *args, **kwargs):
            if name.startswith("data_pipeline.storage.parquet_store"):
                raise ModuleNotFoundError("simulated missing pipeline extras")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)
        assert DataBridge().load_targets(aligned) == []


class TestDataBridgeCompareBranches:
    def test_nonfinite_nrmsd_is_excluded_from_composite(self):
        bridge = DataBridge(normalize=False)
        years = np.array([1990, 2000, 2010])
        bad = _make_target(
            name="ZERO", years=years, values=np.zeros(len(years))
        )
        good = _make_target(
            name="POP", years=years, values=np.ones(len(years))
        )
        time = years.astype(float)
        result = bridge.compare(
            [bad, good],
            {"ZERO": np.ones(len(years)), "POP": np.ones(len(years))},
            time,
        )
        assert result.n_targets == 1
        assert "ZERO" not in result.per_variable_nrmsd
        assert "ZERO" not in result.coverage
        assert "POP" in result.per_variable_nrmsd

    def test_normalization_handles_zero_reference_values(self):
        bridge = DataBridge(reference_year=2000, normalize=True)
        years = np.array([1990, 2000, 2010])
        zeros = np.zeros(len(years))
        target = _make_target(name="POP", years=years, values=zeros)
        result = bridge.compare(
            [target], {"POP": zeros}, years.astype(float)
        )
        # Zero refs are replaced with 1.0, avoiding division by zero.
        assert result.n_targets == 0
        assert np.isnan(result.composite_nrmsd)

    def test_validation_score_engine_error_returns_empty_result(self):
        bridge = DataBridge(normalize=False)
        target = _make_target()

        def failing_engine(params):
            raise RuntimeError("boom")

        result = bridge.calculate_validation_score(
            [target], failing_engine, {}, validate_start=1950, validate_end=2000
        )
        assert result.n_targets == 0
        assert result.per_variable_nrmsd == {}
        assert np.isnan(result.composite_nrmsd)


class TestEmpiricalCalibrationRunnerBranches:
    def test_validate_against_reference_engine_error_returns_none(self, tmp_path):
        runner = EmpiricalCalibrationRunner(
            aligned_dir=tmp_path,
            reference_connector=World3ReferenceConnector(),
        )

        def failing_engine(params):
            raise RuntimeError("boom")

        assert runner.validate_against_reference(failing_engine, {}) is None

    def test_load_usgs_targets_import_error_returns_empty(self, tmp_path, monkeypatch):
        import sys

        monkeypatch.setitem(sys.modules, "data_pipeline.connectors.usgs", None)
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        assert runner.load_usgs_targets() == []

    def test_cross_validate_usgs_engine_error_returns_none(self, tmp_path, monkeypatch):
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        target = _make_target(
            name="resource_extraction_index",
            years=np.array([2000, 2001, 2002]),
            values=np.array([1.0, 2.0, 3.0]),
        )
        monkeypatch.setattr(runner, "load_usgs_targets", lambda weight=0.5: [target])

        def failing_engine(params):
            raise RuntimeError("boom")

        assert runner.cross_validate_usgs(failing_engine, {}) is None

    def test_run_records_reference_and_handles_no_calibration(
        self, tmp_path, monkeypatch
    ):
        import pyworldx.calibration.empirical as emp_module
        from pyworldx.calibration.parameters import ParameterRegistry
        from pyworldx.calibration.pipeline import PipelineReport

        runner = EmpiricalCalibrationRunner(
            aligned_dir=tmp_path,
            reference_connector=World3ReferenceConnector(),
            normalize=False,
        )
        target = _make_target(
            years=np.array([1950, 1970, 2000]),
            values=np.array([1.0, 2.0, 3.0]),
        )
        monkeypatch.setattr(runner, "load_targets", lambda weights=None: [target])
        monkeypatch.setattr(runner, "load_usgs_targets", lambda weight=0.5: [])
        monkeypatch.setattr(
            emp_module, "run_calibration_pipeline", lambda **kwargs: PipelineReport()
        )

        def engine(params):
            time = np.arange(1900, 2101, dtype=float)
            return {"POP": np.linspace(1.0, 3.0, len(time))}, time

        report = runner.run(ParameterRegistry(), engine)
        assert report.reference_result is not None
        assert report.empirical_targets_loaded == 1
        assert report.pipeline_report is not None
        assert report.pipeline_report.calibration is None
        assert report.calibrated_parameters == {}

    def test_run_without_cross_val_config_skips_validation(
        self, tmp_path, monkeypatch
    ):
        import pyworldx.calibration.empirical as emp_module
        from pyworldx.calibration.metrics import (
            CalibrationResult,
            CrossValidationConfig,
        )
        from pyworldx.calibration.parameters import ParameterRegistry
        from pyworldx.calibration.pipeline import PipelineReport

        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        target = _make_target(
            years=np.array([1950, 1970, 2000]),
            values=np.array([1.0, 2.0, 3.0]),
        )
        stub_pipeline = PipelineReport(
            calibration=CalibrationResult(
                parameters={"p": 1.0},
                nrmsd_scores={},
                total_nrmsd=0.5,
                train_config=CrossValidationConfig(),
                iterations=1,
                converged=True,
            )
        )
        monkeypatch.setattr(runner, "load_targets", lambda weights=None: [target])
        monkeypatch.setattr(runner, "load_usgs_targets", lambda weight=0.5: [])
        monkeypatch.setattr(
            emp_module, "run_calibration_pipeline", lambda **kwargs: stub_pipeline
        )

        def engine(params):
            time = np.arange(1900, 2101, dtype=float)
            return {"POP": np.linspace(1.0, 3.0, len(time))}, time

        report = runner.run(ParameterRegistry(), engine)
        assert report.calibrated_parameters == {"p": 1.0}
        assert report.empirical_result is not None
        assert report.validation_nrmsd is None

    def test_run_swallows_post_calibration_error_and_skips_overfit(
        self, tmp_path, monkeypatch
    ):
        import pyworldx.calibration.empirical as emp_module
        from pyworldx.calibration.metrics import (
            CalibrationResult,
            CrossValidationConfig,
        )
        from pyworldx.calibration.parameters import ParameterRegistry
        from pyworldx.calibration.pipeline import PipelineReport

        cv = CrossValidationConfig(
            train_start=1970,
            train_end=2009,
            validate_start=2010,
            validate_end=2023,
        )
        stub_pipeline = PipelineReport(
            calibration=CalibrationResult(
                parameters={"p": 1.0},
                nrmsd_scores={},
                total_nrmsd=0.5,
                train_config=cv,
                iterations=1,
                converged=True,
            )
        )
        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        target = _make_target(
            years=np.arange(1970, 2024),
            values=np.ones(54),
        )
        monkeypatch.setattr(runner, "load_targets", lambda weights=None: [target])
        monkeypatch.setattr(runner, "load_usgs_targets", lambda weight=0.5: [])
        monkeypatch.setattr(
            emp_module, "run_calibration_pipeline", lambda **kwargs: stub_pipeline
        )

        def failing_engine(params):
            raise RuntimeError("boom")

        report = runner.run(
            ParameterRegistry(), failing_engine, cross_val_config=cv
        )
        assert report.empirical_result is None
        assert report.validation_nrmsd is not None
        assert np.isnan(report.validation_nrmsd)
        assert report.overfit_flagged is False

    @pytest.mark.parametrize("usgs_outcome", ["result", "none"])
    def test_run_handles_usgs_cross_validation_outcomes(
        self, tmp_path, monkeypatch, usgs_outcome
    ):
        import pyworldx.calibration.empirical as emp_module
        from pyworldx.calibration.parameters import ParameterRegistry
        from pyworldx.calibration.pipeline import PipelineReport

        runner = EmpiricalCalibrationRunner(aligned_dir=tmp_path)
        target = _make_target(
            years=np.array([1950, 1970, 2000]),
            values=np.array([1.0, 2.0, 3.0]),
        )
        usgs_target = _make_target(
            name="resource_extraction_index",
            years=np.array([2000, 2001, 2002]),
            values=np.array([1.0, 2.0, 3.0]),
        )
        bridge_result = BridgeResult(
            per_variable_nrmsd={"resource_extraction_index": 0.1},
            composite_nrmsd=0.1,
            n_targets=1,
            coverage={"resource_extraction_index": (2000, 2002)},
        )
        monkeypatch.setattr(runner, "load_targets", lambda weights=None: [target])
        monkeypatch.setattr(
            runner, "load_usgs_targets", lambda weight=0.5: [usgs_target]
        )
        monkeypatch.setattr(
            emp_module, "run_calibration_pipeline", lambda **kwargs: PipelineReport()
        )
        monkeypatch.setattr(
            runner,
            "cross_validate_usgs",
            lambda *args, **kwargs: (
                bridge_result if usgs_outcome == "result" else None
            ),
        )
        report = runner.run(ParameterRegistry(), _trivial_engine)
        assert report.usgs_targets_loaded == 1
        if usgs_outcome == "result":
            assert report.usgs_result is bridge_result
        else:
            assert report.usgs_result is None
