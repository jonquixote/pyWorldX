"""Connector normalization layer — transforms raw connector output into standard format.

Each connector produces raw data in its own format. This layer provides
normalization functions that convert each format to a standard DataFrame
with columns: [year, value, country_code (optional), unit (optional), source_id].

The normalized data can then be processed by the transform chain.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pandas as pd

# Registry of normalizer functions by source_id prefix
NORMALIZER_REGISTRY: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {}


def register_normalizer(prefix: str) -> Callable[[Any], Any]:
    """Decorator to register a normalizer function for a source_id prefix."""
    def decorator(
        func: Callable[[pd.DataFrame], pd.DataFrame],
    ) -> Callable[[pd.DataFrame], pd.DataFrame]:
        NORMALIZER_REGISTRY[prefix] = func
        return func
    return decorator


def normalize_source(df: pd.DataFrame, source_id: str) -> pd.DataFrame:
    """Normalize raw data from a connector to standard format.
    
    Args:
        df: Raw DataFrame from connector.
        source_id: Source identifier (e.g. "world_bank_SP.POP.TOTL").
    
    Returns:
        Normalized DataFrame with standard columns:
        [year, value, country_code (optional), unit (optional), source_id]
    """
    # Find matching normalizer by prefix
    for prefix, normalizer in NORMALIZER_REGISTRY.items():
        if source_id.startswith(prefix):
            return normalizer(df)
    
    # No normalizer found — return as-is with warning columns
    return df


@register_normalizer("gcb_")
def normalize_gcb(df: pd.DataFrame) -> pd.DataFrame:
    """Stamp GCB's global rows with explicit World country provenance."""
    result = df.copy()
    if "country_code" in result.columns:
        result["country_code"] = result["country_code"].fillna("World")
    else:
        result["country_code"] = "World"
    return result


# ── World Bank Normalizer ──────────────────────────────────────────────

@register_normalizer("world_bank_")
def normalize_world_bank(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize World Bank API output.
    
    Raw format has dict columns for indicator/country, and nested values.
    """
    result = pd.DataFrame()
    
    # Extract date
    result["year"] = pd.to_numeric(df.get("date", df.get("Date")), errors="coerce")  # type: ignore[call-overload]
    
    # Extract value
    result["value"] = pd.to_numeric(df.get("value", df.get("Value")), errors="coerce")  # type: ignore[call-overload]
    
    # Extract country code
    if "countryiso3code" in df.columns:
        result["country_code"] = df["countryiso3code"]
    elif "Country Code" in df.columns:
        result["country_code"] = df["Country Code"]
    
    # Extract unit
    result["unit"] = df.get("unit", df.get("Unit", "unknown"))
    result["source_id"] = df.get("source_id", df.get("Source ID", ""))
    
    # Drop rows with missing year or value
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── PRIMAP-hist Normalizer ─────────────────────────────────────────────

@register_normalizer("primap_hist")
def normalize_primap(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize PRIMAP-hist wide format to long format.
    
    Raw format has years as column names (1750, 1751, ...).
    """
    # Identify year columns (numeric column names)
    year_cols = [
        c
        for c in df.columns
        if str(c).isdigit() or (str(c).startswith("-") and str(c)[1:].isdigit())
    ]
    
    if not year_cols:
        return df
    
    # Rename any conflicting 'value' column before melt
    rename_map = {}
    if "value" in df.columns:
        rename_map["value"] = "_primap_value_temp"
    if rename_map:
        df = df.rename(columns=rename_map)
    
    # Melt to long format
    id_cols = [c for c in df.columns if c not in year_cols]
    result = df.melt(
        id_vars=id_cols,
        value_vars=year_cols,
        var_name="year",
        value_name="_primap_melt_value",
    )
    
    result["year"] = pd.to_numeric(result["year"], errors="coerce")
    result["value"] = pd.to_numeric(result["_primap_melt_value"], errors="coerce")
    result = result.drop(
        columns=[c for c in result.columns if c.startswith("_primap")],
        errors="ignore",
    )
    
    # Set standard columns
    if "area_(iso3)" in result.columns:
        result["country_code"] = result["area_(iso3)"]
    
    if "unit" in result.columns:
        result["unit"] = result["unit"]
    
    # Filter to World aggregate — PRIMAP uses "EARTH" for World
    world_codes = ["World", "WLD", "EARTH", "GLO"]
    if "country_code" in result.columns:
        world_mask = result["country_code"].isin(world_codes)
        if world_mask.any():
            result = result[world_mask].copy()
    
    # Aggregate by year (sum across IPCC categories)
    if "year" in result.columns and "value" in result.columns:
        result = result.groupby("year", as_index=False).agg(
            value=("value", "sum"),
        )
        # Add back standard columns
        result["unit"] = "kt_CO2"
        result["country_code"] = "EARTH"
        result["source_id"] = "primap_hist"
        result["quality_flag"] = "OK"
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── CEDS Normalizer ────────────────────────────────────────────────────

@register_normalizer("ceds_")
def normalize_ceds(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize CEDS wide format to long format.
    
    Raw format has years as column names (x1750, x1751, ...).
    """
    # Identify year columns (xYYYY pattern)
    year_cols = [c for c in df.columns if str(c).startswith("x") and str(c)[1:].isdigit()]
    
    if not year_cols:
        return df
    
    # Rename any conflicting 'value' column before melt
    rename_map = {}
    if "value" in df.columns:
        rename_map["value"] = "_ceds_value_temp"
    if rename_map:
        df = df.rename(columns=rename_map)
    
    # Melt to long format
    id_cols = [c for c in df.columns if c not in year_cols]
    result = df.melt(
        id_vars=id_cols,
        value_vars=year_cols,
        var_name="year",
        value_name="_ceds_melt_value",
    )
    
    # Clean year column (remove 'x' prefix)
    result["year"] = result["year"].str.replace("x", "").astype(int)
    result["value"] = pd.to_numeric(result["_ceds_melt_value"], errors="coerce")
    result = result.drop(
        columns=[c for c in result.columns if c.startswith("_ceds")],
        errors="ignore",
    )
    
    # Set standard columns
    if "units" in result.columns:
        result["unit"] = result["units"]
    
    # CEDS is already a world aggregate dataset
    result["country_code"] = "World"
    
    # Aggregate by year (sum across sectors/fuels)
    if "year" in result.columns and "value" in result.columns:
        result = result.groupby("year", as_index=False).agg(
            value=("value", "sum"),
        )
        # Add back standard columns
        result["unit"] = "kt"
        result["country_code"] = "World"
        result["source_id"] = "ceds_so2"
        result["quality_flag"] = "OK"
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── UNDP HDR Normalizer ────────────────────────────────────────────────

@register_normalizer("undp_hdr")
def normalize_undp(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize UNDP HDR wide format to long format.
    
    Raw format has HDI values as hdi_YYYY columns.
    """
    # Identify HDI year columns (hdi_YYYY pattern)
    hdi_cols = [c for c in df.columns if str(c).startswith("hdi_") and str(c)[4:].isdigit()]
    
    if not hdi_cols:
        return df
    
    # Rename any conflicting 'value' column before melt
    rename_map = {}
    if "value" in df.columns:
        rename_map["value"] = "_hdi_value_temp"
    if rename_map:
        df = df.rename(columns=rename_map)
    
    # Melt to long format
    id_cols = [c for c in df.columns if c not in hdi_cols]
    result = df.melt(
        id_vars=id_cols,
        value_vars=hdi_cols,
        var_name="year",
        value_name="hdi_val",
    )
    
    # Clean year column (remove 'hdi_' prefix)
    result["year"] = result["year"].str.replace("hdi_", "").astype(int)
    result["value"] = pd.to_numeric(result["hdi_val"], errors="coerce")
    
    # Clean up temp columns
    result = result.drop(
        columns=[c for c in result.columns if c.startswith("_hdi_")],
        errors="ignore",
    )
    
    # Set standard columns
    if "iso3" in result.columns:
        result["country_code"] = result["iso3"]
    
    result["unit"] = "index"
    
    # Filter to World if available
    if "country_code" in result.columns:
        world_codes = ["WLD", "World", "999"]
        world_mask = result["country_code"].isin(world_codes)
        if world_mask.any():
            result = result[world_mask].copy()
        else:
            # Aggregate all countries
            result = result.groupby("year", as_index=False)[["value"]].mean()
            result["country_code"] = "World"
    
    result = result.dropna(subset=["year", "value"])

    return result


# ── EIA Normalizer ──────────────────────────────────────────────────

def _normalize_eia_international(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize EIA v2 international rows without collapsing series.

    International rows carry country/region, product, activity and unit
    dimensions; summing by year would mix units and double-count
    regional aggregates. Keep verified country rows plus the World
    (``WORL``) aggregate. When region type metadata is absent, only the
    World row is trusted rather than aggregating unclassified rows.
    """
    empty_columns = [
        "year", "value", "unit", "country_code", "source_id",
    ]
    if (
        not {"period", "date"} & set(df.columns)
        or "value" not in df.columns
        or not {"countryRegionId", "countryRegionName"} & set(df.columns)
    ):
        return pd.DataFrame(columns=empty_columns)

    result = pd.DataFrame(index=df.index)

    if "period" in df.columns:
        result["year"] = pd.to_numeric(df["period"], errors="coerce").astype("Int64")
    else:
        result["year"] = pd.to_datetime(
            df["date"], errors="coerce"
        ).dt.year

    result["value"] = pd.to_numeric(df["value"], errors="coerce")
    result["unit"] = df.get("unit", df.get("Unit", "unknown"))
    if "countryRegionId" in df.columns:
        result["country_code"] = df["countryRegionId"].replace({"WORL": "World"})
    else:
        result["country_code"] = df["countryRegionName"]
    for col in (
        "productName",
        "activityName",
        "countryRegionTypeId",
        "source_variable",
    ):
        if col in df.columns:
            result[col] = df[col]
    result["source_id"] = df.get("source_id", df.get("Source ID", ""))
    result["quality_flag"] = "OK"

    if "countryRegionTypeId" in result.columns:
        keep = (
            result["countryRegionTypeId"].eq("c")
            | result["country_code"].eq("World")
        )
    else:
        keep = result["country_code"].eq("World")
    result = result[keep]

    return result.dropna(subset=["year", "value", "country_code"])


@register_normalizer("eia_")
def normalize_eia(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize EIA API output.

    EIA data has 'period' as year string and 'value' as string.
    Domestic series aggregate to annual totals across all series;
    international rows keep country/product/activity/unit dimensions.
    """
    if any(
        col in df.columns
        for col in (
            "countryRegionId",
            "productName",
            "activityName",
            "countryRegionTypeId",
        )
    ):
        return _normalize_eia_international(df)

    result = pd.DataFrame()
    
    # Extract year from period
    if "period" in df.columns:
        result["year"] = pd.to_numeric(df["period"], errors="coerce").astype("Int64")
    elif "date" in df.columns:
        result["year"] = pd.to_datetime(df["date"]).dt.year
    
    # Convert value from string to numeric
    if "value" in df.columns:
        result["value"] = pd.to_numeric(df["value"], errors="coerce")
    
    result["unit"] = df.get("unit", df.get("Unit", "unknown"))
    result["country_code"] = "USA"
    result["source_id"] = df.get("source_id", df.get("Source ID", ""))
    result["quality_flag"] = "OK"
    
    # Aggregate to annual total
    if "year" in result.columns and "value" in result.columns:
        result = result.groupby("year", as_index=False).agg(
            value=("value", "sum"),
            unit=("unit", "first"),
            country_code=("country_code", "first"),
            source_id=("source_id", "first"),
            quality_flag=("quality_flag", "first"),
        )
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── USDA SSURGO Normalizer ─────────────────────────────────────────

@register_normalizer("usda_ssurgo")
def normalize_ssurgo(df: pd.DataFrame) -> pd.DataFrame:
    """Aggregate SSURGO horizon rows into a weighted national snapshot.

    SSURGO/STATSGO2 is a static soil survey with one row per horizon and
    no year or country columns. Average each soil property across the
    supplied horizons (ignoring nulls) into a single USA snapshot row
    stamped with the fetch year from ``fetched_at`` (or the current UTC
    year when absent). Weights are map-unit acres × component percent ×
    horizon thickness; missing/non-positive factors fall back to 1.0 so
    legacy frames without weighting columns remain unweighted. The
    connector's SQL summary arrives as a single row, which this path
    preserves as-is.
    """
    property_cols = [
        col for col in (
            "organic_matter_pct",
            "ph_water",
            "total_phosphorus",
            "bray1_phosphorus",
        )
        if col in df.columns
    ]
    if not property_cols:
        return df

    result_cols = [
        "year", "country_code", "source_id", "source_variable",
        *property_cols,
    ]
    if df.empty:
        return pd.DataFrame(columns=result_cols)

    weights = pd.Series(1.0, index=df.index, dtype=float)
    for col in ("mapunit_acres", "component_pct"):
        if col in df.columns:
            values = pd.to_numeric(df[col], errors="coerce")
            weights = weights * values.where(values > 0).fillna(1.0)
    if "hzdept_r" in df.columns and "hzdepb_r" in df.columns:
        thickness = (
            pd.to_numeric(df["hzdepb_r"], errors="coerce")
            - pd.to_numeric(df["hzdept_r"], errors="coerce")
        )
        weights = weights * thickness.where(thickness > 0).fillna(1.0)
    weights = weights.where(weights > 0, 1.0)

    means: dict[str, float] = {}
    for col in property_cols:
        values = pd.to_numeric(df[col], errors="coerce")
        valid = values.notna()
        if valid.any():
            valid_weights = weights[valid]
            means[col] = float(
                (values[valid] * valid_weights).sum()
                / valid_weights.sum()
            )
        else:
            means[col] = float("nan")
    if all(pd.isna(value) for value in means.values()):
        return pd.DataFrame(columns=result_cols)

    snapshot_year = datetime.now(UTC).year
    if "fetched_at" in df.columns:
        fetched_years = pd.to_datetime(
            df["fetched_at"], errors="coerce", utc=True, format="mixed"
        ).dt.year.dropna()
        if not fetched_years.empty:
            snapshot_year = int(fetched_years.iloc[0])

    default_source_id = "usda_ssurgo_phosphorus_soc"
    source_id = default_source_id
    if "source_id" in df.columns:
        valid_source_ids = df["source_id"].dropna()
        if not valid_source_ids.empty:
            source_id = str(valid_source_ids.iloc[0])

    result = pd.DataFrame({
        "year": [snapshot_year],
        "country_code": ["USA"],
        "source_id": [source_id],
        "source_variable": ["soil_properties"],
    })
    for col in property_cols:
        result[col] = [means[col]]
    return result


# ── IMF WEO Normalizer ───────────────────────────────────────────

@register_normalizer("imf_")
def normalize_imf_weo(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize wide IMF WEO sheets to standard country/year/value rows.

    Only exact four-digit column headers (including integral-float forms
    like ``2025.0``) are annual observations; ``2025.1`` is not. WEO
    metadata stays in the raw parquet but is not carried into the
    normalized output. Precedence: already-long input (`year` + `value`
    present) is returned unchanged even if wide year columns also exist
    (required for chain idempotency); otherwise the wide melt applies;
    legacy ``Date`` handling applies only when there are no year columns.
    Value coercion strips thousands separators/currency symbols;
    accounting-parenthesis and percent-suffixed strings coerce to NaN
    and are dropped.
    """
    result = df.copy()
    if result.columns.duplicated().any():
        dups = sorted(
            {str(c) for c in result.columns if list(result.columns).count(c) > 1}
        )
        raise ValueError(f"normalize_imf_weo: duplicate column labels: {dups}")
    if "year" in result.columns and "value" in result.columns:
        return result

    year_cols = [
        c for c in result.columns if re.fullmatch(r"\d{4}(\.0+)?", str(c))
    ]
    if not year_cols:
        if "year" not in result.columns and "Date" in result.columns:
            result["year"] = pd.to_numeric(result["Date"], errors="coerce")
        return result

    # Semantic duplicate years (e.g. "2025" and 2025.0 headers) would
    # melt to duplicate observations: reject at the header level,
    # independent of identifier columns or null patterns.
    normalized_years = [int(str(c).split(".")[0]) for c in year_cols]
    if len(set(normalized_years)) != len(normalized_years):
        dup_years = sorted(
            {y for y in normalized_years if normalized_years.count(y) > 1}
        )
        raise ValueError(
            f"normalize_imf_weo: duplicate year columns after normalisation: {dup_years}"
        )

    # Series discriminator: SERIES_CODE wins; per-row nulls fill from
    # source_variable when both are present. Presence (not non-null)
    # decides, so empty/all-null inputs keep a stable output schema.
    # astype(object): categorical columns reject new categories on fillna.
    if "SERIES_CODE" in result.columns:
        result["SERIES_CODE"] = result["SERIES_CODE"].astype(object)
    if "SERIES_CODE" in result.columns and "source_variable" in result.columns:
        result["SERIES_CODE"] = result["SERIES_CODE"].fillna(result["source_variable"])
    series_col: str | None = None
    if "SERIES_CODE" in result.columns:
        series_col = "SERIES_CODE"
    elif "source_variable" in result.columns:
        series_col = "source_variable"
    # Country id: COUNTRY.ID unless entirely null while country_code is
    # usable (all-null COUNTRY.ID + present country_code -> fallback).
    # Mirror of the series fill: partially-null COUNTRY.ID fills per-row
    # from country_code (astype(object) first for categorical safety).
    if "COUNTRY.ID" in result.columns:
        result["COUNTRY.ID"] = result["COUNTRY.ID"].astype(object)
        if "country_code" in result.columns:
            result["COUNTRY.ID"] = result["COUNTRY.ID"].fillna(result["country_code"])
    country_col: str | None = None
    if "COUNTRY.ID" in result.columns and (
        result["COUNTRY.ID"].notna().any() or "country_code" not in result.columns
    ):
        country_col = "COUNTRY.ID"
    elif "country_code" in result.columns:
        country_col = "country_code"
    elif "COUNTRY.ID" in result.columns:
        country_col = "COUNTRY.ID"
    id_candidates = [
        country_col,
        "COUNTRY",
        series_col,
        "UNIT",
        "source_id",
        "sheet_name",
    ]
    id_cols = [c for c in id_candidates if c and c in result.columns]
    # Melt into a temp value name (chosen collision-free): a pre-existing
    # "value" column (hybrid input) would otherwise collide.
    temp_value = "_weo_melted_value"
    counter = 1
    while temp_value in result.columns:
        counter += 1
        temp_value = f"_weo_melted_value_{counter}"
    result = result.melt(
        id_vars=id_cols,
        value_vars=year_cols,
        var_name="year",
        value_name=temp_value,
    )
    result["year"] = pd.to_numeric(result["year"], errors="raise").astype("int64")
    raw_values = result[temp_value]
    if (
        raw_values.dtype == object
        or str(raw_values.dtype) in ("bool", "category")
        or pd.api.types.is_string_dtype(raw_values)
        or pd.api.types.is_extension_array_dtype(raw_values)
    ):

        def _clean_value(v: object) -> object:
            if isinstance(v, bool):
                return None
            if isinstance(v, bytes):
                try:
                    v = v.decode()
                except UnicodeDecodeError:
                    return v
            if isinstance(v, str):
                return (
                    v.replace(",", "").replace("$", "")
                    .replace("€", "").replace("£", "")
                )
            return v

        raw_values = raw_values.astype(object).map(_clean_value)
    result["value"] = pd.to_numeric(raw_values, errors="coerce").astype(float)
    result = result.dropna(subset=["value"])
    result = result[~result["value"].isin([float("inf"), float("-inf")])]
    result = result.drop(columns=[temp_value])
    # Semantic duplicates (e.g. "2025" and 2025.0 headers) melt to
    # duplicate observations: fail loudly instead of emitting dup keys.
    dup_keys = [
        c for c in [country_col, series_col, "year", "sheet_name"]
        if c and c in result.columns
    ]
    if len(dup_keys) >= 2 and result.duplicated(subset=dup_keys).any():
        dup_rows = result.loc[
            result.duplicated(subset=dup_keys), dup_keys
        ].head(3)
        raise ValueError(
            f"normalize_imf_weo: duplicate observations for {dup_keys}: "
            f"{dup_rows.to_dict('records')}"
        )

    result = result.rename(columns={
        "COUNTRY.ID": "country_code",
        "COUNTRY": "country",
        "SERIES_CODE": "source_variable",
        "UNIT": "unit",
    })
    if "unit" not in result.columns:
        result["unit"] = "unknown"
    else:
        # astype(object): categorical columns reject new categories on setitem.
        result["unit"] = result["unit"].astype(object).fillna("unknown")
        result["unit"] = result["unit"].where(
            result["unit"].astype(str).str.strip() != "", "unknown"
        )
    if "source_id" not in result.columns:
        result["source_id"] = "imf_weo"
    else:
        result["source_id"] = result["source_id"].astype(object).fillna("imf_weo")
        result["source_id"] = result["source_id"].where(
            result["source_id"].astype(str).str.strip() != "", "imf_weo"
        )

    output_cols = [
        c
        for c in [
            "country_code",
            "country",
            "year",
            "value",
            "source_variable",
            "unit",
            "source_id",
            "sheet_name",
        ]
        if c in result.columns
    ]
    return result.loc[:, output_cols].reset_index(drop=True)


# ── Nebel 2023 Normalizer ────────────────────────────────────────

@register_normalizer("nebel_")
def normalize_nebel_2023(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Nebel 2023 supplementary data.
    
    Currently metadata-only (docx file).
    """
    return df.copy()


# ── USGS Normalizer ──────────────────────────────────────────────

USGS_STANDARD_COLUMNS = [
    "country_code",
    "year",
    "value",
    "unit",
    "source_id",
    "source_variable",
]


@register_normalizer("usgs_")
def normalize_usgs(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize USGS sources, branching on input shape.

    The single ``usgs_`` registration serves both ``usgs_mcs`` (the
    MCS PDF metadata frame) and ``usgs_nonrenewable_proxy`` (the
    GCP-CO2 proxy frame), because ``normalize_source`` dispatches by
    first-matching prefix and ``usgs_`` shadowed the separate proxy
    registration. Shape, not source_id, decides the branch:

    - Proxy / long-form input (a ``value`` column is present) ->
      standard long form ``[country_code, year, value, unit,
      source_id, source_variable]``: year/value coerced numeric,
      nulls dropped, ISO ``country_code`` preferred over the
      ``country`` name column, missing unit/provenance defaulted to
      the proxy values (``resource_units`` /
      ``usgs_nonrenewable_proxy`` / ``nonrenewable_resource_proxy``,
      the only value-bearing USGS shape today).
    - Metadata-only input (no ``value`` column: the connector's
      1-row url/file_size/year/fetched_at frame) -> EMPTY frame with
      the standard columns (the Nebel-plan empty-with-schema
      contract). The chain gate then lands at no-output.

    The historical ``fetched_at`` -> ``year`` fallback is preserved
    and runs first: value rows without a year column derive it from
    ``fetched_at``, and fetched_at-only frames still carry a ``year``
    column in the empty output schema.
    """
    result = df.copy()
    if result.columns.duplicated().any():
        dups = sorted(
            {str(c) for c in result.columns if list(result.columns).count(c) > 1}
        )
        raise ValueError(f"normalize_usgs: duplicate column labels: {dups}")
    if "fetched_at" in result.columns:
        fetched_year = pd.to_datetime(
            result["fetched_at"], errors="coerce"
        ).dt.year
        if "year" not in result.columns:
            result["year"] = fetched_year
        else:
            result["year"] = pd.to_numeric(
                result["year"], errors="coerce"
            ).fillna(fetched_year)

    if "value" not in result.columns:
        return pd.DataFrame(columns=USGS_STANDARD_COLUMNS)

    out = pd.DataFrame(index=result.index)
    if "country_code" in result.columns:
        codes = result["country_code"].astype(object)
        codes = codes.mask(codes.astype(str).str.strip() == "")
        if "country" in result.columns:
            codes = codes.fillna(result["country"])
        out["country_code"] = codes
    elif "country" in result.columns:
        out["country_code"] = result["country"]
    else:
        out["country_code"] = pd.Series(
            [None] * len(result), index=result.index, dtype=object
        )
    if "year" in result.columns:
        out["year"] = pd.to_numeric(result["year"], errors="coerce")
    else:
        out["year"] = pd.Series(
            [None] * len(result), index=result.index, dtype=object
        )
    out["value"] = pd.to_numeric(result["value"], errors="coerce")
    if "unit" in result.columns:
        out["unit"] = result["unit"].astype(object).fillna("resource_units")
        out["unit"] = out["unit"].where(
            out["unit"].astype(str).str.strip() != "", "resource_units"
        )
    else:
        out["unit"] = "resource_units"
    if "source_id" in result.columns:
        out["source_id"] = result["source_id"].astype(object).fillna(
            "usgs_nonrenewable_proxy"
        )
        out["source_id"] = out["source_id"].where(
            out["source_id"].astype(str).str.strip() != "",
            "usgs_nonrenewable_proxy",
        )
    else:
        out["source_id"] = "usgs_nonrenewable_proxy"
    if "source_variable" in result.columns:
        out["source_variable"] = result["source_variable"].astype(object).fillna(
            "nonrenewable_resource_proxy"
        )
        out["source_variable"] = out["source_variable"].where(
            out["source_variable"].astype(str).str.strip() != "",
            "nonrenewable_resource_proxy",
        )
    else:
        out["source_variable"] = "nonrenewable_resource_proxy"

    out = out.dropna(subset=["year", "value", "country_code"])
    return out.loc[:, USGS_STANDARD_COLUMNS].reset_index(drop=True)


# ── Climate TRACE Normalizer ───────────────────────────────────────────

@register_normalizer("climate_trace")
def normalize_climate_trace(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Climate TRACE monthly format to annual.
    
    Raw format has monthly columns (jan._2026_total, prev._month, etc.).
    We extract annual totals and yoy change.
    """
    # Find year columns (YYYY_total pattern)
    year_cols = [c for c in df.columns if "_ytd" in c.lower()]
    
    if not year_cols:
        # Try to find any year-like columns
        year_cols = [
            c
            for c in df.columns
            if any(str(c).startswith(str(y)) for y in range(2015, 2030))
        ]
    
    if not year_cols:
        return df
    
    # Rename any conflicting 'value' column before melt
    rename_map = {}
    if "value" in df.columns:
        rename_map["value"] = "_ct_value_temp"
    if rename_map:
        df = df.rename(columns=rename_map)
    
    # Melt to long format
    id_cols = [c for c in df.columns if c not in year_cols]
    result = df.melt(
        id_vars=id_cols,
        value_vars=year_cols,
        var_name="year",
        value_name="_ct_melt_value",
    )
    
    # Extract year from column name
    result["year"] = result["year"].str.extract(r"(\d{4})").astype(int)
    result["value"] = pd.to_numeric(result["_ct_melt_value"], errors="coerce")
    result = result.drop(
        columns=[c for c in result.columns if c.startswith("_ct")],
        errors="ignore",
    )
    
    result["unit"] = "Mt_CO2e"
    result["country_code"] = "Global"
    
    # Aggregate by year (sum across sectors)
    if "year" in result.columns and "value" in result.columns:
        result = result.groupby("year", as_index=False).agg(
            value=("value", "sum"),
        )
        # Add back standard columns
        result["unit"] = "Mt_CO2e"
        result["country_code"] = "Global"
        result["source_id"] = "climate_trace"
        result["quality_flag"] = "OK"
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── FRED Normalizer ────────────────────────────────────────────────────

@register_normalizer("fred_")
def normalize_fred(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FRED API output.
    
    Raw format has 'date' as string and 'value' as string.
    Aggregates to annual mean if there are multiple observations per year.
    """
    result = pd.DataFrame()
    
    # Extract year from date
    if "date" in df.columns:
        result["year"] = pd.to_datetime(df["date"]).dt.year
    elif "DATE" in df.columns:
        result["year"] = pd.to_datetime(df["DATE"]).dt.year
    elif "year" in df.columns:
        result["year"] = pd.to_numeric(df["year"], errors="coerce")
    
    # Extract value
    if "value" in df.columns:
        result["value"] = pd.to_numeric(df["value"], errors="coerce")
    elif "VALUE" in df.columns:
        result["value"] = pd.to_numeric(df["VALUE"], errors="coerce")
    
    result["unit"] = df.get("unit", df.get("UNIT", df.get("units", "unknown")))
    result["source_id"] = df.get("source_id", df.get("Source ID", ""))
    result["country_code"] = "USA"
    result["quality_flag"] = "OK"
    
    # Aggregate to annual mean if there are duplicates
    if "year" in result.columns and "value" in result.columns:
        result = result.groupby("year", as_index=False).agg(
            value=("value", "mean"),
            unit=("unit", "first"),
            source_id=("source_id", "first"),
            country_code=("country_code", "first"),
            quality_flag=("quality_flag", "first"),
        )
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── GCP Normalizer ─────────────────────────────────────────────────────

@register_normalizer("gcp_")
def normalize_gcp(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize GCP data (already in standard format, just ensure columns)."""
    result = df.copy()
    
    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]
    
    if "co2_mt" in result.columns and "value" not in result.columns:
        result["value"] = result["co2_mt"]
    
    if "country" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["country"]
    
    return result


# ── NOAA Normalizer ────────────────────────────────────────────────────

@register_normalizer("noaa_")
def normalize_noaa(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize NOAA CO2 data (already standard, ensure columns)."""
    result = df.copy()
    
    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]
    
    if "co2_ppm" in result.columns and "value" not in result.columns:
        result["value"] = result["co2_ppm"]
    
    result["unit"] = "ppm"
    result["country_code"] = "Global"
    
    return result


# ── NASA GISS Normalizer ───────────────────────────────────────────────

@register_normalizer("nasa_giss")
def normalize_nasa_giss(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize NASA GISS data (already standard)."""
    result = df.copy()
    
    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]
    
    if "anomaly_c" in result.columns and "value" not in result.columns:
        result["value"] = result["anomaly_c"]
    
    result["unit"] = "degC_anomaly"
    result["country_code"] = "Global"
    
    return result


# ── FAOSTAT Normalizer ─────────────────────────────────────────────────

@register_normalizer("faostat_")
def normalize_faostat(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT data (already standard from new API)."""
    result = df.copy()
    
    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]
    
    if "value" not in result.columns and "Value" in result.columns:
        result["value"] = pd.to_numeric(result["Value"], errors="coerce")
    
    if "area_code" in result.columns:
        result["country_code"] = result["area_code"]
    elif "Area Code" in result.columns:
        result["country_code"] = result["Area Code"]

    return result


# ── Carbon Atlas Normalizer ────────────────────────────────────────────────

@register_normalizer("global_carbon_atlas")
def normalize_carbon_atlas(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Carbon Atlas data (now numeric from GCP)."""
    result = df.copy()

    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]

    if "total" in result.columns and "value" not in result.columns:
        result["value"] = pd.to_numeric(result["total"], errors="coerce")

    if "country" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["country"]

    result["unit"] = "Mt_CO2"

    # Drop rows with null values first
    result = result.dropna(subset=["year", "value"])

    # Filter to World aggregate
    world_codes = ["World", "Global", "WLD"]
    if "country_code" in result.columns:
        world_mask = result["country_code"].isin(world_codes)
        if not world_mask.any():
            # Sum all countries by year
            result = result.groupby("year", as_index=False).agg(
                value=("value", "sum"),
            )
            result["country_code"] = "World"
            result["unit"] = "Mt_CO2"
        else:
            result = result[world_mask].copy()

    return result


# ── FRED Normalizer (generic) ────────────────────────────────────────────

@register_normalizer("fred_FEDFUNDS")
def normalize_fred_fedfunds(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FRED Federal Funds Rate."""
    result = pd.DataFrame()
    if "date" in df.columns:
        result["year"] = pd.to_datetime(df["date"]).dt.year
    elif "DATE" in df.columns:
        result["year"] = pd.to_datetime(df["DATE"]).dt.year
    if "value" in df.columns:
        result["value"] = pd.to_numeric(df["value"], errors="coerce")
    result["unit"] = "percent"
    result["country_code"] = "USA"
    result["source_id"] = "fred_FEDFUNDS"
    result["quality_flag"] = "OK"
    return result.dropna(subset=["year", "value"])


@register_normalizer("fred_MICH")
def normalize_fred_mich(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FRED Consumer Sentiment."""
    result = pd.DataFrame()
    if "date" in df.columns:
        result["year"] = pd.to_datetime(df["date"]).dt.year
    elif "DATE" in df.columns:
        result["year"] = pd.to_datetime(df["DATE"]).dt.year
    if "value" in df.columns:
        result["value"] = pd.to_numeric(df["value"], errors="coerce")
    result["unit"] = "index"
    result["country_code"] = "USA"
    result["source_id"] = "fred_MICH"
    result["quality_flag"] = "OK"
    return result.dropna(subset=["year", "value"])


# ── UN Comtrade Normalizer ──────────────────────────────────────────────

@register_normalizer("comtrade_")
@register_normalizer("un_comtrade")
def normalize_comtrade(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize UN Comtrade data."""
    result = df.copy()
    if "year" not in result.columns and "Year" in result.columns:
        result["year"] = result["Year"]
    if "value" not in result.columns and "Value" in result.columns:
        result["value"] = pd.to_numeric(result["Value"], errors="coerce")
    if "country_code" not in result.columns:
        if "Country Code" in result.columns:
            result["country_code"] = result["Country Code"]
        elif "iso_alpha3" in result.columns:
            result["country_code"] = result["iso_alpha3"]
    return result


# ── OECD Normalizer ──────────────────────────────────────────────

# OECD REF_AREA code mapping (from SNA_TABLE4 defaults)
OECD_COUNTRY_CODES = {
    "0": "AUS", "1": "AUT", "2": "BEL", "3": "CAN", "4": "CHL", "5": "COL",
    "6": "CRI", "7": "CZE", "8": "DNK", "9": "EST", "10": "FIN", "11": "FRA",
    "12": "DEU", "13": "GRC", "14": "HUN", "15": "ISL", "16": "IRL", "17": "ISR",
    "18": "ITA", "19": "JPN", "20": "KOR", "21": "LVA", "22": "LTU", "23": "LUX",
    "24": "MEX", "25": "NLD", "26": "NZL", "27": "NOR", "28": "POL", "29": "PRT",
    "30": "SVK", "31": "SVN", "32": "ESP", "33": "SWE", "34": "CHE", "35": "TUR",
    "36": "GBR", "37": "USA",
}

# TIME_PERIOD: base year is 1949, index 0 = 1949
OECD_TIME_BASE = 1949


@register_normalizer("oecd_")
def normalize_oecd(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize OECD SDMX-JSON output.
    
    SDMX-JSON uses numeric indices for dimensions.
    REF_AREA codes map to ISO3, TIME_PERIOD is offset from 1949.
    """
    result = df.copy()
    
    # Map REF_AREA indices to ISO3 codes
    if "REF_AREA" in result.columns:
        result["country_code"] = result["REF_AREA"].map(OECD_COUNTRY_CODES).fillna(
            result["REF_AREA"]
        )
    
    # Map TIME_PERIOD indices to actual years
    if "TIME_PERIOD" in result.columns:
        result["year"] = pd.to_numeric(result["TIME_PERIOD"], errors="coerce")
        if result["year"].notna().any():
            result["year"] = (result["year"] + OECD_TIME_BASE).astype("Int64")
    
    # Rename OBS_VALUE to value
    if "OBS_VALUE" in result.columns and "value" not in result.columns:
        result["value"] = pd.to_numeric(result["OBS_VALUE"], errors="coerce")
    
    result = result.dropna(subset=["year", "value"])
    
    return result


# ── OWID Normalizer ──────────────────────────────────────────────

@register_normalizer("owid_")
def normalize_owid(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize OWID search results or parquet data.
    
    Search results are metadata only.
    Parquet data has columns: [country, year, {column_name}].
    """
    result = df.copy()
    
    # Check if this is actual data (has year column)
    if "year" in result.columns:
        result["year"] = pd.to_numeric(result["year"], errors="coerce")
        if "value" not in result.columns:
            # Try to find the data column (might be named differently)
            for col in result.columns:
                if col not in ["year", "country", "country_code", "entity", "source_id", 
                               "source_variable", "indicator_id", "original_column",
                               "quality_flag"]:
                    result["value"] = pd.to_numeric(result[col], errors="coerce")
                    break
        
        if "country" in result.columns and "country_code" not in result.columns:
            result["country_code"] = result["country"]
        
        result = result.dropna(subset=["year", "value"])

    return result


# ── IHME GBD Normalizer ──────────────────────────────────────────────

@register_normalizer("ihme_gbd_")
def normalize_ihme_gbd(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize IHME GBD data from OWID API."""
    result = df.copy()
    if "entity" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["entity"]
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── HMD Normalizer ──────────────────────────────────────────────

@register_normalizer("hmd_")
def normalize_hmd(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize HMD data from OWID API."""
    result = df.copy()
    if "entity" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["entity"]
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── EDGAR Normalizer ──────────────────────────────────────────

@register_normalizer("edgar_")
def normalize_edgar(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize EDGAR GHG emissions data."""
    result = df.copy()
    col_map = {}
    for col in result.columns:
        lower = col.lower().replace(" ", "_")
        if "country" in lower or "iso" in lower or "area" in lower:
            col_map[col] = "country_code"
        elif "year" in lower or "time" in lower:
            col_map[col] = "year"
        elif "emission" in lower or "value" in lower or "co2" in lower:
            col_map[col] = "value"
    if col_map:
        result = result.rename(columns=col_map)
    if "year" in result.columns:
        result["year"] = pd.to_numeric(result["year"], errors="coerce")
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── Gapminder Normalizer ──────────────────────────────────────

@register_normalizer("gapminder_")
def normalize_gapminder(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Gapminder data from World Bank API."""
    result = df.copy()
    if "date" in result.columns and "year" not in result.columns:
        result["year"] = pd.to_numeric(result["date"], errors="coerce").astype("Int64")
    if "countryiso3code" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["countryiso3code"]
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── UNIDO Normalizer ──────────────────────────────────────────────

@register_normalizer("unido_")
def normalize_unido(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize UNIDO data from World Bank API."""
    result = df.copy()
    if "date" in result.columns and "year" not in result.columns:
        result["year"] = pd.to_numeric(result["date"], errors="coerce").astype("Int64")
    if "countryiso3code" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["countryiso3code"]
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── Footprint Network Normalizer ──────────────────────────────────

@register_normalizer("footprint_network")
def normalize_footprint_network(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Footprint Network data from OWID API."""
    result = df.copy()
    if "entity" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["entity"]
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── Service Per Capita Normalizer ──────────────────────────────────

@register_normalizer("gdp_per_capita_service_proxy")
def normalize_service_per_capita_proxy(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize service per capita proxy data.
    
    Uses GDP per capita as a proxy for service output per capita.
    """
    result = df.copy()
    if "entity" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["entity"]
    if "date" in result.columns and "year" not in result.columns:
        result["year"] = pd.to_numeric(result["date"], errors="coerce").astype("Int64")
    if "countryiso3code" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["countryiso3code"]
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    if "year" in result.columns and "value" in result.columns:
        result = result.dropna(subset=["year", "value"])
    return result


# ── OWID Daily Caloric Supply Normalizer ─────────────────────────────

@register_normalizer("owid_daily_caloric_supply")
def normalize_owid_daily_caloric_supply(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize OWID daily caloric supply data.
    
    OWID provides FAO-sourced daily caloric supply per capita (1274-2023).
    This fills the gap for FAOSTAT data (2010-2023) to cover 1970-2009.
    
    OWID uses numeric entity IDs. Entity 15 = World.
    """
    result = df.copy()
    
    # Map OWID entity IDs to country codes
    # Entity 15 is World in the OWID catalog
    if "entity" in result.columns:
        entity_map = {15: "World"}
        result["country_code"] = result["entity"].map(entity_map)
        # For unmapped entities, keep the entity ID as string
        result["country_code"] = result["country_code"].fillna(result["entity"].astype(str))
    
    if "year" in result.columns and "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
        result = result.dropna(subset=["year", "value"])
    return result


# ── PWT Normalizer ──────────────────────────────────────────────

@register_normalizer("pwt")
def normalize_pwt(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize Penn World Table 11.0 data.
    
    PWT columns include: countrycode, year, rnna (capital stock at
    constant 2017 national prices), rgdpo (real GDP), pop (population).
    """
    result = df.copy()
    
    # Standardize country code column
    if "countrycode" in result.columns and "country_code" not in result.columns:
        result["country_code"] = result["countrycode"]
    
    # Ensure year is numeric
    if "year" in result.columns:
        result["year"] = pd.to_numeric(result["year"], errors="coerce")
    
    # Ensure rnna (capital stock) is numeric
    if "rnna" in result.columns:
        result["rnna"] = pd.to_numeric(result["rnna"], errors="coerce")
    
    # Set source metadata if not present
    if "source_id" not in result.columns:
        result["source_id"] = "pwt"
    if "source_variable" not in result.columns:
        result["source_variable"] = "pwt110"
    
    return result


# ── FAOSTAT Historical Normalizer ──────────────────────────────────

@register_normalizer("faostat_food_balance_historical")
def normalize_faostat_historical(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT FBSH historical data (1961-2013).
    
    FBSH has different column structure than FBS.
    Maps to same entities: food.supply.kcal_per_capita and population.total.
    """
    result = df.copy()
    
    # Standardize columns
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    
    if "value" not in result.columns and "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"  # World only
    
    result["source_id"] = "faostat_food_balance_historical"
    
    return result


# ── FAOSTAT OA Population Normalizer ───────────────────────────────

@register_normalizer("faostat_oa_population")
def normalize_faostat_oa(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT OA population data."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT RL Land Use Normalizer ──────────────────────────────────

@register_normalizer("faostat_rl_land_use")
def normalize_faostat_rl(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT RL land use data."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT MK Macro Normalizer ─────────────────────────────────────

@register_normalizer("faostat_mk_macro")
def normalize_faostat_mk(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT MK macro indicators data."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT TCL Trade Normalizer ───────────────────────────────────

@register_normalizer("faostat_tcl_trade")
def normalize_faostat_tcl(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT TCL trade data."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT CP Consumer Prices Normalizer ───────────────────────────

@register_normalizer("faostat_cp_consumer_prices")
def normalize_faostat_cp(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT CP consumer price indices."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT FS Food Security Normalizer ─────────────────────────────

@register_normalizer("faostat_fs_food_security")
def normalize_faostat_fs(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT FS food security indicators."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT PD Deflators Normalizer ─────────────────────────────────

@register_normalizer("faostat_pd_deflators")
def normalize_faostat_pd(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT PD deflators."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT RL Full Land Use Normalizer ─────────────────────────────

@register_normalizer("faostat_rl_full")
def normalize_faostat_rl_full(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT RL full land use data (1961-2023)."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT EM Emissions Normalizer ─────────────────────────────────

@register_normalizer("faostat_em_emissions")
def normalize_faostat_em(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT EM agrifood emissions indicators."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT GT Emissions Totals Normalizer ──────────────────────────

@register_normalizer("faostat_gt_totals")
def normalize_faostat_gt(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT GT agrifood emissions totals."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT GN Energy Normalizer ────────────────────────────────────

@register_normalizer("faostat_gn_energy")
def normalize_faostat_gn(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT GN energy use in agriculture."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT CB Non-Food Normalizer ──────────────────────────────────

@register_normalizer("faostat_cb_nonfood")
def normalize_faostat_cb(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT CB commodity balances (non-food)."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result


# ── FAOSTAT CBH Non-Food Historical Normalizer ──────────────────────

@register_normalizer("faostat_cbh_nonfood")
def normalize_faostat_cbh(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize FAOSTAT CBH commodity balances historical (non-food)."""
    result = df.copy()
    if "year" not in result.columns and "year_code" in result.columns:
        result["year"] = pd.to_numeric(result["year_code"], errors="coerce")
    if "country_code" not in result.columns:
        result["country_code"] = "WLD"
    if "value" in result.columns:
        result["value"] = pd.to_numeric(result["value"], errors="coerce")
    return result
