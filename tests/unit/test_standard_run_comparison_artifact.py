"""Reproducibility checks for the committed standard-run comparison CSV.

The generator writes only to a caller-supplied output path; this test uses
``tmp_path`` and compares the fresh output with the committed artifact.
"""

from __future__ import annotations

import csv
import importlib.util
import math
from pathlib import Path
from types import ModuleType

_REPO_ROOT = Path(__file__).resolve().parents[2]
_SCRIPT = _REPO_ROOT / "scripts" / "generate_standard_run_comparison.py"
_COMMITTED_CSV = _REPO_ROOT / "output" / "standard-run-comparison.csv"


def _load_generator() -> ModuleType:
    spec = importlib.util.spec_from_file_location(
        "generate_standard_run_comparison", _SCRIPT
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generator_reproduces_committed_standard_run_csv(tmp_path: Path) -> None:
    generator = _load_generator()
    out_path = tmp_path / "standard-run-comparison.csv"
    checksum = generator.main(["--output", str(out_path)])

    assert out_path.exists()
    assert len(checksum) == 64
    assert _COMMITTED_CSV.exists(), "committed comparison artifact is missing"

    with out_path.open(newline="", encoding="utf-8") as generated_file:
        generated = list(csv.reader(generated_file))
    with _COMMITTED_CSV.open(newline="", encoding="utf-8") as committed_file:
        committed = list(csv.reader(committed_file))

    assert generated[0] == committed[0]
    assert generated[0][:3] == [
        "year",
        "world3_03_POP",
        "world3_03_industrial_output",
    ]
    assert generated[0][-1] == "reference_ecological_footprint"
    assert len(generated) == len(committed) == 202
    assert generated[1][0] == "1900"
    assert generated[-1][0] == "2100"

    for gen_row, com_row in zip(generated[1:], committed[1:], strict=True):
        assert len(gen_row) == len(com_row)
        for gen_val, com_val in zip(gen_row, com_row, strict=True):
            assert math.isclose(
                float(gen_val),
                float(com_val),
                rel_tol=1e-9,
                abs_tol=1e-12,
            )
