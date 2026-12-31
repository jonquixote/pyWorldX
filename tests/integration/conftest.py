"""Shared integration-test fixtures."""

from __future__ import annotations

import pytest

from pyworldx.core.engine import Engine
from pyworldx.core.result import RunResult
from tests._phase2_helpers import make_phase2_sectors


@pytest.fixture(scope="session")
def phase2_result() -> RunResult:
    """Run the 16-sector Phase 2 stack once and share it across modules.

    The full 200-year run is expensive relative to the assertions built on it,
    so both the integration smoke tests and cross-coupling tests reuse this
    single result.
    """
    return Engine(
        sectors=make_phase2_sectors(),
        master_dt=1.0,
        t_start=0.0,
        t_end=200.0,
    ).run()
