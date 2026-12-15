"""Check coverage.py JSON output against .coverage-thresholds.json floors.

Usage: coverage run --branch -m pytest && coverage json -o coverage.json
       python scripts/check_coverage.py [coverage.json] [thresholds.json]

Metrics (from the coverage JSON totals):
- lines / statements: percent_statements_covered (coverage.py treats
  statements as the line metric; both threshold keys map to it)
- branches: percent_branches_covered
- functions: fraction of named functions (coverage JSON ``functions``
  entries excluding the module pseudo-function ``''``) with non-empty
  ``executed_lines``; methods included, zero-statement defs included.
- combined: percent_covered (weighted lines+branches, coverage.py)

Exits 1 if any metric is below its floor, else 0. Floors are read from
the thresholds file (defaults: repo .coverage-thresholds.json).
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def compute_metrics(data: dict) -> dict[str, float]:
    totals = data["totals"]
    functions_total = 0
    functions_covered = 0
    for info in data.get("files", {}).values():
        for name, fn in info.get("functions", {}).items():
            if not name:  # module pseudo-function ''
                continue
            functions_total += 1
            if fn.get("executed_lines"):
                functions_covered += 1
    statements = float(totals["percent_statements_covered"])
    return {
        "lines": statements,
        "statements": statements,
        "branches": float(totals["percent_branches_covered"]),
        "functions": (
            100.0 * functions_covered / functions_total if functions_total else 100.0
        ),
        "combined": float(totals["percent_covered"]),
    }


def load_thresholds(path: Path) -> dict[str, float]:
    raw = json.loads(Path(path).read_text(encoding="utf-8"))
    thresholds = {k: float(v) for k, v in raw["thresholds"].items()}
    thresholds.setdefault("combined", 88.0)
    return thresholds


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    cov_path = Path(args[0]) if args else Path("coverage.json")
    thr_path = Path(args[1]) if len(args) > 1 else Path(".coverage-thresholds.json")
    metrics = compute_metrics(json.loads(cov_path.read_text(encoding="utf-8")))
    thresholds = load_thresholds(thr_path)
    failed = False
    for name in ("lines", "statements", "branches", "functions", "combined"):
        floor = thresholds.get(name)
        if floor is None:
            continue
        status = "PASS" if metrics[name] >= floor else "FAIL"
        if status == "FAIL":
            failed = True
        print(f"{name:12s} {metrics[name]:6.2f}%  floor {floor:.0f}%  {status}")
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
