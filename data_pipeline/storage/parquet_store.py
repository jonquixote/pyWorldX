"""pyWorldX Data Pipeline — Parquet storage layer."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd


def write_raw(
    df: pd.DataFrame,
    source_id: str,
    raw_dir: Path,
) -> Path:
    """Write a DataFrame to the raw Parquet store.

    Args:
        df: DataFrame with at least the raw store columns.
        source_id: Source identifier (used in filename).
        raw_dir: Directory for raw Parquet files.

    Returns:
        Path to the written Parquet file.
    """
    raw_dir.mkdir(parents=True, exist_ok=True)
    path = raw_dir / f"{source_id}.parquet"
    df.to_parquet(path, index=False, engine="pyarrow")
    return path


def read_raw(source_id: str, raw_dir: Path) -> pd.DataFrame | None:
    """Read a DataFrame from the raw Parquet store.

    Returns None if the file doesn't exist.
    """
    path = raw_dir / f"{source_id}.parquet"
    if not path.exists():
        return None
    return pd.read_parquet(path)


def write_aligned(
    df: pd.DataFrame,
    entity: str,
    aligned_dir: Path,
) -> Path:
    """Write a DataFrame to the aligned Parquet store.

    If the entity file already exists, merges with existing data
    (deduplicating on source_id + year plus discriminator columns
    present in both frames, so multi-series output survives re-runs
    and legacy-schema files update in place; latest row wins).

    Args:
        df: DataFrame with aligned store columns.
        entity: pyWorldX ontology entity name.
        aligned_dir: Directory for aligned Parquet files.

    Returns:
        Path to the written Parquet file.
    """
    aligned_dir.mkdir(parents=True, exist_ok=True)
    # Sanitize entity name for filename
    safe_name = entity.replace(".", "_")
    path = aligned_dir / f"{safe_name}.parquet"

    # Merge with existing data if file exists
    if path.exists():
        try:
            existing = pd.read_parquet(path)
            # Schema transition: incoming discriminator columns absent
            # in the legacy file carry no series identity there, so
            # drop legacy rows matching incoming (source_id, year)
            # keys before merging (incoming replaces them wholesale).
            incoming_disc = [
                c for c in ("country_code", "source_variable", "sheet_name")
                if c in df.columns and c not in existing.columns
            ]
            if (
                incoming_disc
                and "source_id" in existing.columns and "year" in existing.columns
                and "source_id" in df.columns and "year" in df.columns
            ):
                incoming_keys = set(zip(df["source_id"], df["year"]))
                existing = existing[
                    ~pd.Series(
                        list(zip(existing["source_id"], existing["year"]))
                    ).isin(incoming_keys).to_numpy()
                ]
            combined = pd.concat([existing, df], ignore_index=True)
            # Deduplicate on source_id + year plus discriminator columns
            # present in the INCOMING frame, so multi-series output
            # (e.g. WEO) is not collapsed on re-runs (keep latest) and
            # legacy-schema files (which lack the discriminators, hence
            # NaN there after concat — their matching rows were dropped
            # by the transition step above) update in place instead of
            # doubling. `entity` is the file partition and `unit` an
            # attribute, not identity: both excluded.
            if "source_id" in combined.columns and "year" in combined.columns:
                subset = [
                    c for c in (
                        "source_id", "country_code",
                        "source_variable", "sheet_name", "year",
                    )
                    if c in df.columns
                ]
                combined = combined.drop_duplicates(subset=subset, keep="last")
            df = combined
        except Exception:
            pass  # If merge fails, just overwrite

    df.to_parquet(path, index=False, engine="pyarrow")
    return path


def read_aligned(entity: str, aligned_dir: Path) -> pd.DataFrame | None:
    """Read a DataFrame from the aligned Parquet store.

    Returns None if the file doesn't exist.
    """
    safe_name = entity.replace(".", "_")
    path = aligned_dir / f"{safe_name}.parquet"
    if not path.exists():
        return None
    return pd.read_parquet(path)


def list_sources(raw_dir: Path) -> list[str]:
    """List all source IDs in the raw store (temp dotfiles excluded)."""
    if not raw_dir.exists():
        return []
    return [
        p.stem for p in raw_dir.glob("*.parquet") if not p.name.startswith(".")
    ]


def list_entities(aligned_dir: Path) -> list[str]:
    """List all entity names in the aligned store."""
    if not aligned_dir.exists():
        return []
    return [
        p.stem.replace("_", ".")
        for p in aligned_dir.glob("*.parquet")
        if not p.name.startswith(".")
    ]


def query_across_sources(
    query: str,
    raw_dir: Path,
    aligned_dir: Path,
) -> pd.DataFrame:
    """Run a DuckDB SQL query across raw and aligned stores.

    Args:
        query: SQL query referencing raw_* and aligned_* tables.
        raw_dir: Directory for raw Parquet files.
        aligned_dir: Directory for aligned Parquet files.

    Returns:
        Query result as DataFrame.
    """
    con = duckdb.connect()
    # Register all Parquet files as tables
    if raw_dir.exists():
        for p in raw_dir.glob("*.parquet"):
            if p.name.startswith("."):  # skip in-flight temp publishes
                continue
            table_name = f"raw_{p.stem}"
            con.register(table_name, con.read_parquet(str(p)))
    if aligned_dir.exists():
        for p in aligned_dir.glob("*.parquet"):
            if p.name.startswith("."):  # skip in-flight temp publishes
                continue
            table_name = f"aligned_{p.stem}"
            con.register(table_name, con.read_parquet(str(p)))
    result = con.execute(query).fetchdf()
    con.close()
    return result
