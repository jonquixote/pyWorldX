"""Structural vs empirical World3-03 validation integration tests.

Structural checks compare real preset-driven six-sector runs with the
approximate decadal World3 reference. They are explicitly labeled structural
and never claim empirical Nebel validation.

Empirical Nebel validation requires all eight caller-supplied empirical
series; the full dataset is not vendored in this repository. Synthetic
complete-data weighting and missing-data semantics are covered by unit tests.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from data_pipeline.connectors.world3_reference import World3ReferenceConnector
from pyworldx.validation.world3_reference import (
    NEBEL_EMPIRICAL_TO_ENGINE,
    NEBEL_REQUIRED_VARIABLES,
    STRUCTURAL_ENGINE_TO_REFERENCE,
    STRUCTURAL_VARIABLE_METHODS,
    build_world3_validation_sectors,
    render_structural_report,
    run_world3_trajectories,
    validate_empirical_nebel,
    validate_structural_world3,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_TRACKED_REPORT = _REPO_ROOT / "validation_report_nebel2023.md"


@pytest.fixture(scope="module")
def world3_df() -> pd.DataFrame:
    return run_world3_trajectories("world3_03")


@pytest.fixture(scope="module")
def nebel_df() -> pd.DataFrame:
    return run_world3_trajectories("nebel_2024")


def _build_structural_model_output(df: pd.DataFrame) -> dict[str, pd.Series]:
    model: dict[str, pd.Series] = {}
    for ref_name, engine_name in STRUCTURAL_ENGINE_TO_REFERENCE.items():
        if engine_name in df.columns:
            model[ref_name] = df[engine_name].rename(ref_name)
    return model


def _build_structural_reference() -> dict[str, pd.Series]:
    conn = World3ReferenceConnector()
    hist: dict[str, pd.Series] = {}
    for ref_name in STRUCTURAL_VARIABLE_METHODS:
        series = conn.fetch_interpolated(ref_name, 1900, 2100)
        if series is not None:
            hist[ref_name] = series.rename(ref_name)
    return hist


def _build_nebel_model_output(df: pd.DataFrame) -> dict[str, pd.Series]:
    model: dict[str, pd.Series] = {}
    for nebel_name, engine_name in NEBEL_EMPIRICAL_TO_ENGINE.items():
        model[nebel_name] = df[engine_name].rename(nebel_name)
    return model


def test_presets_apply_to_actual_sectors_and_change_trajectory(
    world3_df: pd.DataFrame,
    nebel_df: pd.DataFrame,
) -> None:
    """Both presets are applied to real sectors, not just metadata."""
    world3_sectors = build_world3_validation_sectors("world3_03")
    nebel_sectors = build_world3_validation_sectors("nebel_2024")

    world3_pollution = next(
        s for s in world3_sectors if s.name == "pollution"
    )
    nebel_pollution = next(s for s in nebel_sectors if s.name == "pollution")
    world3_capital = next(s for s in world3_sectors if s.name == "capital")
    nebel_capital = next(s for s in nebel_sectors if s.name == "capital")

    assert world3_pollution.pptd == pytest.approx(20.0)
    assert nebel_pollution.pptd == pytest.approx(116.38)
    assert world3_capital.alic == pytest.approx(14.0)
    assert nebel_capital.alic == pytest.approx(15.24)
    assert nebel_capital.icor == pytest.approx(3.2)

    assert not np.allclose(
        np.asarray(world3_df["PPOL"]),
        np.asarray(nebel_df["PPOL"]),
    )
    assert not np.allclose(
        np.asarray(world3_df["industrial_output"]),
        np.asarray(nebel_df["industrial_output"]),
    )


def test_nebel_mapping_includes_service_per_capita(
    nebel_df: pd.DataFrame,
) -> None:
    model = _build_nebel_model_output(nebel_df)
    assert set(model) == set(NEBEL_REQUIRED_VARIABLES)
    assert NEBEL_EMPIRICAL_TO_ENGINE["service_per_capita"] == (
        "service_output_per_capita"
    )
    assert "service_per_capita" in model
    assert model["service_per_capita"].notna().all()


def test_structural_validation_report_is_labeled_and_finite(
    world3_df: pd.DataFrame,
) -> None:
    model = _build_structural_model_output(world3_df)
    reference = _build_structural_reference()
    report = validate_structural_world3(model, reference)

    assert report.validation_kind == "structural"
    assert report.source_label == "approximate_world3_03_decadal_reference"
    assert report.n_evaluated == len(STRUCTURAL_VARIABLE_METHODS)
    assert report.mean_nrmsd is not None
    assert np.isfinite(report.mean_nrmsd)
    for result in report.variable_results:
        assert np.isfinite(result.nrmsd)
    assert not hasattr(report, "overall_passed")
    assert not hasattr(report, "total_reproduction_target")
    assert any("approximate" in c.lower() for c in report.caveats)


def test_structural_report_artifact_writes_only_to_tmp_path(
    world3_df: pd.DataFrame,
    tmp_path: Path,
) -> None:
    tracked_before = (
        _TRACKED_REPORT.read_bytes() if _TRACKED_REPORT.exists() else None
    )
    model = _build_structural_model_output(world3_df)
    reference = _build_structural_reference()
    report = validate_structural_world3(model, reference)

    out_path = tmp_path / "structural_validation_report.md"
    out_path.write_text(render_structural_report(report), encoding="utf-8")

    text = out_path.read_text(encoding="utf-8")
    assert "Structural Validation Report" in text
    assert "Validation kind: structural" in text
    tracked_after = (
        _TRACKED_REPORT.read_bytes() if _TRACKED_REPORT.exists() else None
    )
    assert tracked_after == tracked_before


def test_empirical_validation_reports_missing_required_data(
    nebel_df: pd.DataFrame,
) -> None:
    """The approximate structural reference is never substituted for data."""
    model = _build_nebel_model_output(nebel_df)
    report = validate_empirical_nebel(model, {})

    assert report.validation_kind == "empirical"
    assert report.status == "insufficient_data"
    assert report.overall_passed is False
    assert report.weighted_nrmsd is None
    assert report.n_evaluated == 0
    assert set(report.missing_variables) == set(NEBEL_REQUIRED_VARIABLES)
    for variable in NEBEL_REQUIRED_VARIABLES:
        assert any(variable in note for note in report.notes)


@pytest.mark.skip(
    reason=(
        "Full 8-variable Nebel empirical dataset is not vendored: the "
        "official SI provides only population/HWI and unlicensed sources "
        "are not used. Synthetic complete-data validation is tested in "
        "tests/unit/test_validation.py."
    )
)
def test_empirical_validation_against_full_external_dataset() -> None:
    """Optional external-data check when a complete licensed dataset exists."""
