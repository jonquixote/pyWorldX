"""Re-export shim modules delegate to their canonical implementation modules.

The calibration and observability packages expose spec-required filenames
that only re-export names from the real modules.  These tests pin that
identity (not just equality) so the shims stay importable and cannot drift
into duplicate definitions.
"""

from __future__ import annotations

import importlib

import pytest

_SHIMS: dict[str, tuple[str, tuple[str, ...]]] = {
    "pyworldx.calibration.morris": (
        "pyworldx.calibration.sensitivity",
        ("MorrisResult", "run_morris_screening"),
    ),
    "pyworldx.calibration.profile_likelihood": (
        "pyworldx.calibration.sensitivity",
        (
            "IdentifiabilityReport",
            "IdentifiabilityResult",
            "run_profile_likelihood",
        ),
    ),
    "pyworldx.calibration.sobol": (
        "pyworldx.calibration.sensitivity",
        ("SobolResult", "run_sobol_analysis"),
    ),
    "pyworldx.calibration.workflow": (
        "pyworldx.calibration.pipeline",
        ("PipelineReport", "run_calibration_pipeline"),
    ),
    "pyworldx.observability.provenance": (
        "pyworldx.observability.manifest",
        ("RunManifest", "build_manifest", "finalize_manifest"),
    ),
    "pyworldx.observability.trace": (
        "pyworldx.observability.tracing",
        (
            "CausalTrace",
            "CausalTraceRef",
            "SnapshotRingBuffer",
            "StaleTraceRefError",
            "TraceCollector",
            "TraceLevel",
        ),
    ),
}


@pytest.mark.parametrize("shim_name", sorted(_SHIMS))
def test_shim_reexports_identical_objects(shim_name: str) -> None:
    source_name, names = _SHIMS[shim_name]
    shim = importlib.import_module(shim_name)
    source = importlib.import_module(source_name)

    assert list(shim.__all__) == list(names)
    for name in names:
        assert getattr(shim, name) is getattr(source, name)
