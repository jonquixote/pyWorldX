"""Generate a deterministic CSV comparing World3 standard-run trajectories.

The CSV contains yearly 1900-2100 outputs for the explicit six-sector
``world3_03`` and ``nebel_2024`` presets, plus the interpolated approximate
decadal structural reference from
``data_pipeline.connectors.world3_reference`` (not empirical data).

Usage:
    PYTHONHASHSEED=0 .venv/bin/python \
        scripts/generate_standard_run_comparison.py \
        --output output/standard-run-comparison.csv

The script is deterministic for the installed dependency versions and writes
only the requested output path; the SHA-256 of the written bytes is printed.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
from pathlib import Path

from data_pipeline.connectors.world3_reference import World3ReferenceConnector
from pyworldx.validation.world3_reference import run_world3_trajectories

_PRESETS = ("world3_03", "nebel_2024")
_ENGINE_COLUMNS = (
    "POP",
    "industrial_output",
    "food_per_capita",
    "nr_fraction_remaining",
    "pollution_index",
    "life_expectancy",
    "human_welfare_index",
    "ecological_footprint",
    "service_output_per_capita",
)
_REFERENCE_COLUMNS = (
    "population",
    "industrial_output",
    "food_per_capita",
    "nr_fraction_remaining",
    "pollution_index",
    "life_expectancy",
    "human_welfare_index",
    "ecological_footprint",
)
_FLOAT_FORMAT = ".12g"


def generate_rows() -> tuple[list[str], list[list[str]]]:
    """Return the CSV header and formatted rows for all years and columns."""
    frames = {preset: run_world3_trajectories(preset) for preset in _PRESETS}
    base_years = frames["world3_03"].index.to_numpy()
    for preset, frame in frames.items():
        if not (frame.index.to_numpy() == base_years).all():
            raise ValueError(f"year index mismatch for preset {preset}")

    connector = World3ReferenceConnector()
    references = {
        name: connector.fetch_interpolated(name, 1900, 2100)
        for name in _REFERENCE_COLUMNS
    }

    header = ["year"]
    header.extend(
        f"{preset}_{column}"
        for preset in _PRESETS
        for column in _ENGINE_COLUMNS
    )
    header.extend(f"reference_{name}" for name in _REFERENCE_COLUMNS)

    rows: list[list[str]] = []
    for year in base_years:
        row = [str(int(year))]
        for preset in _PRESETS:
            frame = frames[preset]
            for column in _ENGINE_COLUMNS:
                row.append(format(float(frame.loc[year, column]), _FLOAT_FORMAT))
        for name in _REFERENCE_COLUMNS:
            series = references[name]
            if series is None:
                raise ValueError(f"missing structural reference series: {name}")
            row.append(format(float(series.loc[year]), _FLOAT_FORMAT))
        rows.append(row)
    return header, rows


def write_csv(output_path: Path) -> str:
    """Write the comparison CSV to ``output_path`` and return its SHA-256."""
    header, rows = generate_rows()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(header)
        writer.writerows(rows)
    return hashlib.sha256(output_path.read_bytes()).hexdigest()


def main(argv: list[str] | None = None) -> str:
    """CLI entry point; returns the SHA-256 checksum of the written file."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("output/standard-run-comparison.csv"),
        help="destination CSV path (default: output/standard-run-comparison.csv)",
    )
    args = parser.parse_args(argv)
    checksum = write_csv(args.output)
    print(f"wrote {args.output} ({checksum})")
    return checksum


if __name__ == "__main__":
    main()
