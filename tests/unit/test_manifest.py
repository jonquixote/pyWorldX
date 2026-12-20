"""Tests for observability manifest."""

from __future__ import annotations

import subprocess

from pyworldx.observability.manifest import (
    RunManifest,
    _get_git_commit,
    build_manifest,
    finalize_manifest,
)
from pyworldx.sectors.rip_sectors import (
    IndustrySector,
    PollutionSector,
    ResourceSector,
)


class TestRunManifest:
    def test_to_dict(self) -> None:
        m = RunManifest(
            pyworldx_version="0.2.9",
            scenario_name="test",
            active_sectors=["resources", "industry"],
        )
        d = m.to_dict()
        assert d["pyworldx_version"] == "0.2.9"
        assert d["scenario_name"] == "test"
        assert "resources" in d["active_sectors"]

    def test_build_manifest(self) -> None:
        sectors = [ResourceSector(), IndustrySector(), PollutionSector()]
        m = build_manifest(
            sectors=sectors,
            parameter_values={"icor": 3.0},
            scenario_name="baseline",
        )
        assert m.pyworldx_version == "0.2.9"
        assert "resources" in m.active_sectors
        assert m.parameter_values["icor"] == 3.0
        assert m.started_at != ""
        assert m.hostname != ""
        assert m.python_version != ""

    def test_finalize_manifest(self) -> None:
        sectors = [ResourceSector()]
        m = build_manifest(sectors=sectors)
        finalize_manifest(m)
        assert m.completed_at != ""
        assert m.wall_clock_seconds >= 0.0

    def test_sector_versions_captured(self) -> None:
        sectors = [ResourceSector(), IndustrySector(), PollutionSector()]
        m = build_manifest(sectors=sectors)
        assert "resources" in m.sector_versions

    def test_get_git_commit_success(self, monkeypatch) -> None:
        class _Result:
            returncode = 0
            stdout = "abcdef1234567890\n"

        def fake_run(*args, **kwargs):
            return _Result()

        monkeypatch.setattr(subprocess, "run", fake_run)
        assert _get_git_commit() == "abcdef123456"

    def test_get_git_commit_failure_returns_unknown(self, monkeypatch) -> None:
        class _Result:
            returncode = 128
            stdout = ""

        monkeypatch.setattr(subprocess, "run", lambda *a, **k: _Result())
        assert _get_git_commit() == "unknown"

        def raise_timeout(*args, **kwargs):
            raise subprocess.TimeoutExpired(cmd="git", timeout=5)

        monkeypatch.setattr(subprocess, "run", raise_timeout)
        assert _get_git_commit() == "unknown"

    def test_finalize_manifest_invalid_started_at_resets_wall_clock(self) -> None:
        m = RunManifest(started_at="not-an-iso-timestamp")
        finalize_manifest(m)
        assert m.completed_at != ""
        assert m.wall_clock_seconds == 0.0

    def test_finalize_manifest_empty_started_at_leaves_wall_clock_zero(self) -> None:
        m = RunManifest(started_at="")
        finalize_manifest(m)
        assert m.completed_at != ""
        assert m.wall_clock_seconds == 0.0
