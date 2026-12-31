"""World3-03 six-sector drift detector and 1900 IO baseline.

This file is a **drift detector, not correctness or empirical validation**. It
pins the current explicit ``world3_03`` preset run so accidental configuration,
preset, or physics changes surface as drift. Independent shape/equation checks
live in ``test_standard_run_growth.py`` and ``test_world3_core_equations.py``.

Snapshot provenance
-------------------
- Fixture: ``tests/integration/fixtures/world3_03_standard_run_snapshot.npz``
- Model: ``build_world3_validation_sectors("world3_03")`` — six sectors
  (Population, Capital, Agriculture, Resources, Pollution, Welfare) with the
  ``world3_03`` preset explicitly applied.
- Run: ``Engine(master_dt=1.0, t_start=0.0, t_end=200.0).run()``.
- Regenerate only deliberately after a reviewed model change, never to hide
  unexpected drift:

```bash
cd /srv/agent-work/pyWorldX
.venv/bin/python - <<'PY'
import numpy as np
from pyworldx.core.engine import Engine
from pyworldx.validation.world3_reference import build_world3_validation_sectors

result = Engine(
    sectors=build_world3_validation_sectors("world3_03"),
    master_dt=1.0,
    t_start=0.0,
    t_end=200.0,
).run()
np.savez_compressed(
    "tests/integration/fixtures/world3_03_standard_run_snapshot.npz",
    **{
        key: np.asarray(values, dtype=float)
        for key, values in sorted(result.trajectories.items())
        if np.asarray(values).ndim == 1
    },
)
PY
```
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.result import RunResult
from pyworldx.validation.world3_reference import build_world3_validation_sectors

_SNAPSHOT = (
    Path(__file__).parent
    / "fixtures"
    / "world3_03_standard_run_snapshot.npz"
)


def _run_standard_run() -> RunResult:
    return Engine(
        sectors=build_world3_validation_sectors("world3_03"),
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()


@pytest.fixture(scope="module")
def standard_run() -> RunResult:
    return _run_standard_run()


def test_1900_baseline_io_pinned(standard_run: RunResult) -> None:
    """industrial_output at t=0 (year 1900) must stay in its pinned range."""
    io_1900 = float(standard_run.trajectories["industrial_output"][0])
    assert 6.5e10 <= io_1900 <= 6.8e10, (
        f"IO(1900) = {io_1900:.3e}; expected 6.5e10–6.8e10"
    )


def test_world3_03_standard_run_drift_within_tolerance(
    standard_run: RunResult,
) -> None:
    """Six-sector world3_03 run stays within 1.5% RMS of the pinned snapshot."""
    assert _SNAPSHOT.exists(), f"missing drift snapshot: {_SNAPSHOT}"
    with np.load(_SNAPSHOT) as snapshot:
        assert len(snapshot.files) > 0, "snapshot is empty"

        for key in sorted(snapshot.files):
            assert key in standard_run.trajectories, (
                f"pinned trajectory key missing from run: {key}"
            )
            current = np.asarray(standard_run.trajectories[key], dtype=float)
            pinned = np.asarray(snapshot[key], dtype=float)
            assert pinned.shape == (201,), (
                f"{key}: unexpected snapshot shape {pinned.shape}"
            )
            assert current.shape == pinned.shape, (
                f"{key}: shape drifted from {pinned.shape} to {current.shape}"
            )
            scale = max(float(np.mean(np.abs(pinned))), 1e-12)
            rms_err = float(
                np.sqrt(np.mean((current - pinned) ** 2)) / scale
            )
            assert rms_err < 0.015, (
                f"{key} drifted {rms_err * 100:.2f}% from pinned snapshot"
            )
