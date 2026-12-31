"""World3-03 validation: structural reference checks vs empirical Nebel fit.

This module keeps two deliberately separate validation concepts:

1. **Structural validation** (``validate_structural_world3``): compares a
   World3-03 run with the approximate decadal World3 Standard Run structural
   reference (``data_pipeline.connectors.world3_reference``). That reference
   is digitized/approximate, not empirical data, and no pass/fail bounds are
   applied. Reports are explicitly labeled ``structural``.

2. **Empirical Nebel validation** (``validate_empirical_nebel``): compares
   model output with caller-supplied empirical series using Nebel et al.
   (2024) paper weights and NRMSD methods. Missing required series are
   explicit and yield ``status == "insufficient_data"`` with
   ``overall_passed is False``; an empty dataset never passes. The values in
   ``NEBEL_2023_REPRODUCTION_TARGETS`` are the Recalibration23 NRMSD values
   reported in Table 1, i.e. reproduction targets rather than universal
   paper-defined bounds.

The full 8-variable Nebel empirical dataset is not vendored in this repo.
Callers must supply all required empirical series; the official publisher SI
covers only population/HWI and unlicensed sources are not vendored. The paper
also applies two-direction smoothing to industrial output, food, pollution,
resource and service series before scoring; callers should pass series
prepared according to that protocol (the article does not fully specify the
filter parameters, and raw empirical series are not bundled here).

See ``docs/STANDARD_RUN_COMPARISON.md`` for the final remediation report and
``docs/plans/PLAN_NEBEL_NORMALIZE.md`` for the corrigendum provenance.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from pyworldx.calibration.metrics import (
    NEBEL_2023_CALIBRATION_CONFIG,
    NEBEL_2023_REPRODUCTION_TARGETS,
    NEBEL_2023_TOTAL_REPRODUCTION_TARGET,
    NEBEL_2023_WEIGHTS,
    CrossValidationConfig,
    nrmsd_change_rate,
    nrmsd_direct,
    weighted_nrmsd,
)

# Approximate structural reference variables and their comparison methods.
# These names match data_pipeline.connectors.world3_reference.Reference keys.
STRUCTURAL_VARIABLE_METHODS: dict[str, str] = {
    "population": "direct",
    "industrial_output": "change_rate",
    "food_per_capita": "change_rate",
    "nr_fraction_remaining": "change_rate",
    "pollution_index": "change_rate",
    "life_expectancy": "direct",
    "human_welfare_index": "direct",
    "ecological_footprint": "direct",
}

# Engine trajectory key -> approximate structural reference variable name.
STRUCTURAL_ENGINE_TO_REFERENCE: dict[str, str] = {
    "population": "POP",
    "industrial_output": "industrial_output",
    "food_per_capita": "food_per_capita",
    "nr_fraction_remaining": "nr_fraction_remaining",
    "pollution_index": "pollution_index",
    "life_expectancy": "life_expectancy",
    "human_welfare_index": "human_welfare_index",
    "ecological_footprint": "ecological_footprint",
}

# Required empirical variables in paper order and their engine trajectory keys.
NEBEL_REQUIRED_VARIABLES: tuple[str, ...] = tuple(NEBEL_2023_WEIGHTS)
NEBEL_EMPIRICAL_TO_ENGINE: dict[str, str] = {
    "population": "POP",
    "industrial_output": "industrial_output",
    "food_per_capita": "food_per_capita",
    "pollution": "pollution_index",
    "nonrenewable_resources": "nr_fraction_remaining",
    "service_per_capita": "service_output_per_capita",
    "human_welfare_hdi": "human_welfare_index",
    "ecological_footprint": "ecological_footprint",
}


def _structural_caveats() -> list[str]:
    return [
        (
            "Structural comparison only: reference trajectories are approximate "
            "decadal World3-03 values, not empirical observations."
        ),
        (
            "No Nebel empirical reproduction targets or overall pass/fail status "
            "are applied to structural reports."
        ),
        (
            "Do not interpret this report as empirical validation against "
            "Nebel et al. (2024)."
        ),
    ]


def _empirical_caveats() -> list[str]:
    return [
        (
            "NEBEL_2023_REPRODUCTION_TARGETS are the Recalibration23 NRMSD values "
            "reported in Nebel et al. (2024) Table 1, not paper-defined universal "
            "pass/fail bounds."
        ),
        (
            "Paper weights: population 1.0; NR/IO/service/pollution 0.5; "
            "food/HWI/EF 0.7."
        ),
        (
            "Paper protocol smooths IO/food/pollution/resource/service empirical "
            "series in both time directions before scoring; callers must pass "
            "empirical series prepared accordingly. Raw empirical data is not "
            "vendored in this repository."
        ),
        (
            "Default window is config.train_start..train_end inclusive "
            "(1970-2020); the paper describes the most recent 50 years and 30 "
            "years for service where only 30 years exist."
        ),
    ]


@dataclass
class StructuralVariableValidation:
    """Structural NRMSD result for one approximate reference variable."""

    variable: str
    nrmsd: float
    nrmsd_function: str  # "direct" or "change_rate"


@dataclass
class StructuralValidationReport:
    """Structural World3-03 comparison report (no pass/fail bounds)."""

    validation_kind: str = "structural"
    source_label: str = "approximate_world3_03_decadal_reference"
    window_start: int = 1900
    window_end: int = 2100
    variable_results: list[StructuralVariableValidation] = field(
        default_factory=list
    )
    mean_nrmsd: float | None = None
    notes: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=_structural_caveats)

    @property
    def n_evaluated(self) -> int:
        return len(self.variable_results)


@dataclass
class VariableValidation:
    """Empirical Nebel validation result for one required variable."""

    variable: str
    nrmsd: float | None
    reproduction_target: float
    nrmsd_function: str  # "direct" or "change_rate"
    weight: float
    status: str
    passed: bool | None = None
    notes: str = ""

    @property
    def upper_bound(self) -> float:
        """Legacy alias for the Table 1 reproduction target."""
        return self.reproduction_target


@dataclass
class World3ValidationReport:
    """Empirical Nebel et al. (2024) validation report."""

    config: CrossValidationConfig
    validation_kind: str = "empirical"
    source_label: str = "Nebel et al. (2024) empirical validation"
    variable_results: list[VariableValidation] = field(default_factory=list)
    weighted_nrmsd: float | None = None
    total_reproduction_target: float = NEBEL_2023_TOTAL_REPRODUCTION_TARGET
    status: str = "insufficient_data"
    overall_passed: bool = False
    notes: list[str] = field(default_factory=list)
    caveats: list[str] = field(default_factory=_empirical_caveats)

    @property
    def total_nrmsd(self) -> float | None:
        """Legacy alias for weighted_nrmsd."""
        return self.weighted_nrmsd

    @property
    def total_bound(self) -> float:
        """Legacy alias for total_reproduction_target."""
        return self.total_reproduction_target

    @property
    def n_passed(self) -> int:
        return sum(1 for v in self.variable_results if v.passed is True)

    @property
    def n_total(self) -> int:
        return len(self.variable_results)

    @property
    def n_evaluated(self) -> int:
        return sum(1 for v in self.variable_results if v.nrmsd is not None)

    @property
    def missing_variables(self) -> list[str]:
        return [v.variable for v in self.variable_results if v.nrmsd is None]


def validate_structural_world3(
    model_output: dict[str, pd.Series[Any]],
    reference_data: dict[str, pd.Series[Any]],
    *,
    start_year: int = 1900,
    end_year: int = 2100,
) -> StructuralValidationReport:
    """Compare model trajectories with the approximate structural reference.

    No empirical bounds or overall pass/fail classification are attached.
    Args:
        model_output: engine/model series keyed by structural reference name
        reference_data: approximate World3 decadal reference series
        start_year: first year included in comparison
        end_year: last year included in comparison
    """
    report = StructuralValidationReport(
        window_start=start_year,
        window_end=end_year,
    )
    scores: list[float] = []

    for var, fn_name in STRUCTURAL_VARIABLE_METHODS.items():
        if var not in reference_data:
            report.notes.append(f"Missing structural reference series: {var}")
            continue
        if var not in model_output:
            report.notes.append(f"Missing model output: {var}")
            continue

        true = reference_data[var]
        pred = model_output[var]
        mask = (true.index >= start_year) & (true.index <= end_year)
        true_window = true.loc[mask]
        if true_window.empty:
            report.notes.append(
                f"No structural reference data for {var} in "
                f"{start_year}-{end_year}"
            )
            continue

        pred_window = pred.reindex(true_window.index)
        valid = true_window.notna() & pred_window.notna()
        true_window = true_window.loc[valid]
        pred_window = pred_window.loc[valid]
        min_points = 3 if fn_name == "change_rate" else 2
        if len(true_window) < min_points:
            report.notes.append(
                f"Insufficient overlapping structural data for {var}: "
                f"{len(true_window)} points (need {min_points})"
            )
            continue

        try:
            if fn_name == "direct":
                score = nrmsd_direct(true_window, pred_window)
            else:
                score = nrmsd_change_rate(true_window, pred_window)
        except (ValueError, ZeroDivisionError) as exc:
            report.notes.append(f"Could not compute NRMSD for {var}: {exc}")
            continue
        if not np.isfinite(score):
            report.notes.append(f"Non-finite NRMSD for {var}")
            continue

        scores.append(score)
        report.variable_results.append(
            StructuralVariableValidation(
                variable=var,
                nrmsd=score,
                nrmsd_function=fn_name,
            )
        )

    if scores:
        report.mean_nrmsd = sum(scores) / len(scores)
    return report


def _add_unavailable(
    report: World3ValidationReport,
    variable: str,
    target: float,
    fn_name: str,
    weight: float,
    status: str,
    message: str,
) -> None:
    report.notes.append(message)
    report.variable_results.append(
        VariableValidation(
            variable=variable,
            nrmsd=None,
            reproduction_target=target,
            nrmsd_function=fn_name,
            weight=weight,
            status=status,
            passed=None,
            notes=message,
        )
    )


def validate_empirical_nebel(
    model_output: dict[str, pd.Series[Any]],
    historical_data: dict[str, pd.Series[Any]],
    config: CrossValidationConfig | None = None,
    weights: dict[str, float] | None = None,
) -> World3ValidationReport:
    """Validate model output against empirical data using Nebel et al. rules.

    All eight required variables (including ``service_per_capita``) must be
    present in both mappings with usable overlap in the configured window.
    Missing/invalid series yield explicit per-variable statuses, notes, and
    report-level ``status == "insufficient_data"`` / ``overall_passed False``.

    Args:
        model_output: model predictions keyed by Nebel variable names
        historical_data: empirical series keyed by Nebel variable names
        config: validation window (defaults to 1970-2020 inclusive)
        weights: optional weight override; defaults to paper weights
    """
    if config is None:
        config = NEBEL_2023_CALIBRATION_CONFIG
    resolved_weights = dict(NEBEL_2023_WEIGHTS if weights is None else weights)
    missing_weights = [
        var
        for var in NEBEL_REQUIRED_VARIABLES
        if resolved_weights.get(var, 0.0) <= 0.0
    ]
    if missing_weights:
        raise ValueError(
            "Weights must be positive for all required variables: "
            f"{', '.join(missing_weights)}"
        )

    report = World3ValidationReport(config=config)
    scores: dict[str, float] = {}

    for var in NEBEL_REQUIRED_VARIABLES:
        target, fn_name = NEBEL_2023_REPRODUCTION_TARGETS[var]
        weight = resolved_weights[var]

        if var not in historical_data:
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "missing_empirical",
                f"Missing empirical series for {var}",
            )
            continue
        if var not in model_output:
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "missing_model",
                f"Missing model output for {var}",
            )
            continue

        true = historical_data[var]
        pred = model_output[var]
        train_mask = (true.index >= config.train_start) & (
            true.index <= config.train_end
        )
        true_train = true.loc[train_mask]
        if true_train.empty:
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "no_overlap",
                (
                    f"No overlapping data for {var}: empirical series has no "
                    f"points in {config.train_start}-{config.train_end}"
                ),
            )
            continue

        pred_train = pred.reindex(true_train.index)
        valid = true_train.notna() & pred_train.notna()
        true_train = true_train.loc[valid]
        pred_train = pred_train.loc[valid]
        min_points = 3 if fn_name == "change_rate" else 2
        if len(true_train) < min_points:
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "no_overlap",
                (
                    f"No overlapping data for {var}: "
                    f"{len(true_train)} usable points in window "
                    f"(need {min_points})"
                ),
            )
            continue

        try:
            if fn_name == "direct":
                score = nrmsd_direct(true_train, pred_train)
            else:
                score = nrmsd_change_rate(true_train, pred_train)
        except (ValueError, ZeroDivisionError) as exc:
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "not_evaluable",
                f"Could not compute NRMSD for {var}: {exc}",
            )
            continue
        if not np.isfinite(score):
            _add_unavailable(
                report,
                var,
                target,
                fn_name,
                weight,
                "not_evaluable",
                f"Non-finite NRMSD for {var}",
            )
            continue

        passed = bool(score <= target)
        status = "within_target" if passed else "above_target"
        scores[var] = score
        report.variable_results.append(
            VariableValidation(
                variable=var,
                nrmsd=score,
                reproduction_target=target,
                nrmsd_function=fn_name,
                weight=weight,
                status=status,
                passed=passed,
            )
        )

    if len(scores) != len(NEBEL_REQUIRED_VARIABLES):
        report.status = "insufficient_data"
        report.overall_passed = False
        report.weighted_nrmsd = None
    else:
        report.weighted_nrmsd = weighted_nrmsd(scores, resolved_weights)
        report.overall_passed = bool(
            report.weighted_nrmsd <= report.total_reproduction_target
        )
        report.status = "passed" if report.overall_passed else "failed"

    return report


# Compatibility name: the historical name pointed at the old approximate-W3
# implementation. It now delegates to empirical Nebel validation semantics.
def validate_against_nebel2023(
    model_output: dict[str, pd.Series[Any]],
    historical_data: dict[str, pd.Series[Any]],
    config: CrossValidationConfig | None = None,
) -> World3ValidationReport:
    """Compatibility alias for :func:`validate_empirical_nebel`."""
    return validate_empirical_nebel(model_output, historical_data, config=config)


def build_world3_validation_sectors(preset_name: str = "world3_03") -> list[Any]:
    """Instantiate the six validation sectors and apply a preset explicitly."""
    from pyworldx.scenarios.scenario import Scenario, apply_parameter_overrides
    from pyworldx.sectors.agriculture import AgricultureSector
    from pyworldx.sectors.capital import CapitalSector
    from pyworldx.sectors.pollution import PollutionSector
    from pyworldx.sectors.population import PopulationSector
    from pyworldx.sectors.resources import ResourcesSector
    from pyworldx.sectors.welfare import WelfareSector

    sectors: list[Any] = [
        PopulationSector(),
        CapitalSector(),
        AgricultureSector(),
        ResourcesSector(),
        PollutionSector(),
        WelfareSector(),
    ]
    scenario = Scenario.from_preset(preset_name)
    apply_parameter_overrides(scenario, sectors)
    return sectors


def run_world3_trajectories(preset_name: str = "world3_03") -> pd.DataFrame:
    """Run the six-sector model with a preset applied and return yearly data."""
    from pyworldx.core.engine import Engine

    sectors = build_world3_validation_sectors(preset_name)
    result = Engine(
        sectors=sectors,
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()
    years = np.rint(np.asarray(result.time_index, dtype=float) + 1900.0).astype(
        int
    )
    frame: dict[str, Any] = {"year": years}
    for name, values in result.trajectories.items():
        frame[name] = np.asarray(values)
    return pd.DataFrame(frame).set_index("year")


def render_structural_report(report: StructuralValidationReport) -> str:
    """Render a structural report as markdown (no empirical pass/fail)."""
    lines = [
        "# World3-03 Structural Validation Report (Approximate Reference)",
        "",
        f"- Validation kind: {report.validation_kind}",
        f"- Reference source: {report.source_label}",
        f"- Window: {report.window_start}–{report.window_end}",
        f"- Variables evaluated: {report.n_evaluated}",
        "- Mean structural NRMSD: "
        + (
            f"{report.mean_nrmsd:.4f}"
            if report.mean_nrmsd is not None
            else "n/a"
        ),
        "",
        "## Per-variable structural results",
        "",
        "| variable | nrmsd | function |",
        "|---|---|---|",
    ]
    for result in report.variable_results:
        lines.append(
            f"| {result.variable} | {result.nrmsd:.4f} | "
            f"{result.nrmsd_function} |"
        )
    lines += ["", "## Caveats", ""] + [f"- {c}" for c in report.caveats]
    if report.notes:
        lines += ["", "## Notes", ""] + [f"- {n}" for n in report.notes]
    return "\n".join(lines) + "\n"


def render_empirical_report(report: World3ValidationReport) -> str:
    """Render an empirical Nebel validation report as markdown."""
    weighted = (
        f"{report.weighted_nrmsd:.4f}"
        if report.weighted_nrmsd is not None
        else "n/a (insufficient data)"
    )
    lines = [
        "# Nebel et al. (2024) Empirical Validation Report",
        "",
        f"- Validation kind: {report.validation_kind}",
        f"- Source: {report.source_label}",
        f"- Window: {report.config.train_start}–{report.config.train_end}",
        f"- Status: {report.status}",
        f"- Variables evaluated: {report.n_evaluated}/{report.n_total}",
        f"- Weighted NRMSD: {weighted}",
        f"- Total reproduction target: {report.total_reproduction_target:.4f}",
        (
            f"- Overall passed (within reproduction target): "
            f"{report.overall_passed}"
        ),
        "",
        "## Per-variable results",
        "",
        (
            "| variable | nrmsd | reproduction_target | function | weight | "
            "status | passed |"
        ),
        "|---|---|---|---|---|---|---|",
    ]
    for result in report.variable_results:
        nrmsd = (
            f"{result.nrmsd:.4f}" if result.nrmsd is not None else "n/a"
        )
        passed = (
            str(result.passed) if result.passed is not None else "n/a"
        )
        lines.append(
            f"| {result.variable} | {nrmsd} | "
            f"{result.reproduction_target:.4f} | "
            f"{result.nrmsd_function} | {result.weight:.1f} | "
            f"{result.status} | {passed} |"
        )
    lines += ["", "## Caveats", ""] + [f"- {c}" for c in report.caveats]
    if report.notes:
        lines += ["", "## Notes", ""] + [f"- {n}" for n in report.notes]
    return "\n".join(lines) + "\n"
