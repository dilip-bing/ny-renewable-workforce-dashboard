"""
Simplified NREL JEDI (Jobs and Economic Development Impact) workforce estimator.

Reference: NREL JEDI model — https://www.nrel.gov/analysis/jedi/
Multiplier values are approximations from published NREL JEDI model outputs
for utility-scale projects in the northeastern US.
"""

from __future__ import annotations

from typing import Optional
import geopandas as gpd
import pandas as pd
import numpy as np

# ---------------------------------------------------------------------------
# JEDI multipliers — jobs created per installed MW
# ---------------------------------------------------------------------------
# Each entry covers:
#   construction_jobs_per_mw : one-time jobs during build phase
#   operations_jobs_per_mw   : permanent jobs once operational (annual FTE)
#
# Source: NREL JEDI model, approximate public values.
# Offshore Wind reflects higher fabrication and marine logistics intensity.
# Hydroelectric operations jobs are higher due to maintenance complexity.

JEDI_MULTIPLIERS: dict[str, dict[str, float]] = {
    "Solar PV": {
        "construction_jobs_per_mw": 4.5,
        "operations_jobs_per_mw":   0.3,
    },
    "Wind Onshore": {
        "construction_jobs_per_mw": 3.0,
        "operations_jobs_per_mw":   0.2,
    },
    "Wind Offshore": {
        "construction_jobs_per_mw": 5.5,
        "operations_jobs_per_mw":   0.4,
    },
    "Hydroelectric": {
        "construction_jobs_per_mw": 2.0,
        "operations_jobs_per_mw":   0.5,
    },
    "Energy Storage": {
        "construction_jobs_per_mw": 3.5,
        "operations_jobs_per_mw":   0.15,
    },
    # Biomass / biogas not in user spec — reasonable NREL analog values
    "Biomass": {
        "construction_jobs_per_mw": 2.5,
        "operations_jobs_per_mw":   0.6,
    },
}

# Default for any tech type not explicitly listed above
_DEFAULT_MULTIPLIER: dict[str, float] = {
    "construction_jobs_per_mw": 3.0,
    "operations_jobs_per_mw":   0.2,
}

# ---------------------------------------------------------------------------
# NYSERDA technology name → JEDI category
# ---------------------------------------------------------------------------
# Derived from the actual values returned by the dprp-55ye API endpoint.
# "Maintenance *" entries carry 0 MW in practice but are mapped for safety.

NYSERDA_TO_JEDI: dict[str, str] = {
    "Land-based Wind":        "Wind Onshore",
    "Offshore Wind":          "Wind Offshore",
    "Solar":                  "Solar PV",
    "Hydroelectric":          "Hydroelectric",
    "Maintenance Hydroelectric": "Hydroelectric",
    "Fuel Cell":              "Energy Storage",
    "Biogas - LFG":           "Biomass",
    "Biogas - ADG":           "Biomass",
    "Biomass":                "Biomass",
    "Maintenance Biomass":    "Biomass",
}

# ---------------------------------------------------------------------------
# Scenario capacity scale factors
# ---------------------------------------------------------------------------

SCENARIO_SCALES: dict[str, float] = {
    "baseline":    1.0,
    "accelerated": 1.5,   # NY accelerates renewable targets
    "conservative": 0.7,  # slower-than-planned buildout
}

# ---------------------------------------------------------------------------
# Displacement risk scores
# ---------------------------------------------------------------------------
# Scale 0.0–1.0.  Reflects the historical share of fossil-fuel employment
# (direct + indirect) in each county's workforce.
#
# Methodology:
#   - Southern Tier (Chemung, Tioga, Broome): adjacent to PA Marcellus Shale
#     gas field; significant natural-gas extraction and pipeline employment.
#   - Capital Region (Schenectady, Albany, Rensselaer): General Electric
#     power-equipment manufacturing; gas-utility headquarters.
#   - Niagara / Erie: historical chemical and heavy industrial base that
#     consumed large volumes of fossil fuels.
#   - NYC metro (Westchester): Con Edison fossil-generation facilities.
#
# A score of 1.0 indicates the county workforce is most exposed to job losses
# if fossil-fuel industries contract; counties not listed score 0.0 (minimal
# direct fossil-fuel exposure at the county level).

DISPLACEMENT_RISK: dict[str, float] = {
    "Chemung":     0.85,
    "Tioga":       0.80,
    "Broome":      0.70,
    "Schenectady": 0.65,
    "Niagara":     0.60,
    "Erie":        0.55,
    "Rensselaer":  0.50,
    "Albany":      0.45,
    "Oneida":      0.40,
    "Westchester": 0.35,
}


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _jedi_col(jedi_tech: str) -> str:
    """Convert a JEDI category name to its GeoDataFrame column name.

    Examples:
        "Solar PV"      → "solar_pv_mw"
        "Wind Onshore"  → "wind_onshore_mw"
        "Hydroelectric" → "hydroelectric_mw"
    """
    return jedi_tech.lower().replace(" ", "_") + "_mw"


# ---------------------------------------------------------------------------
# Primary public function
# ---------------------------------------------------------------------------

def estimate_jobs(
    gdf: gpd.GeoDataFrame,
    scenario: str = "baseline",
) -> gpd.GeoDataFrame:
    """
    Apply NREL JEDI workforce multipliers to a county GeoDataFrame and return
    an enriched copy with job-impact and displacement-risk columns added.

    Parameters
    ----------
    gdf : GeoDataFrame
        County-level GeoDataFrame produced by ``GeoPipeline.run()``.
        Must contain per-JEDI-technology MW columns added by
        ``GeoPipeline.merge_projects()`` (e.g. ``wind_onshore_mw``,
        ``solar_pv_mw``, …).  If a column is absent it is treated as zero.
    scenario : str
        One of ``"baseline"``, ``"accelerated"``, or ``"conservative"``.
        Scales all capacity values before applying multipliers.

    Returns
    -------
    GeoDataFrame
        Same rows as ``gdf`` with these columns added/updated:

        construction_jobs : float
            One-time jobs created during the construction phase.
        operations_jobs : float
            Permanent annual FTE jobs once projects are operational.
        total_jobs : float
            construction_jobs + operations_jobs.
        economic_output_m_usd : float
            Rough economic output estimate ($M), proportional to total jobs
            using a $85k average annual wage proxy.
        displacement_risk : float
            0.0–1.0 score reflecting historical fossil-fuel employment
            exposure.  Higher = more workers at risk of displacement.
        scenario : str
            The scenario name applied.
    """
    if scenario not in SCENARIO_SCALES:
        raise ValueError(
            f"Unknown scenario '{scenario}'. "
            f"Valid options: {list(SCENARIO_SCALES.keys())}"
        )

    scale = SCENARIO_SCALES[scenario]
    gdf = gdf.copy()

    construction = pd.Series(0.0, index=gdf.index)
    operations   = pd.Series(0.0, index=gdf.index)

    for jedi_tech, rates in JEDI_MULTIPLIERS.items():
        col = _jedi_col(jedi_tech)
        mw = gdf[col].fillna(0.0) * scale if col in gdf.columns else 0.0
        construction += mw * rates["construction_jobs_per_mw"]
        operations   += mw * rates["operations_jobs_per_mw"]

    # Also pick up any "other_mw" not covered by named categories
    if "other_mw" in gdf.columns:
        other_mw = gdf["other_mw"].fillna(0.0) * scale
        construction += other_mw * _DEFAULT_MULTIPLIER["construction_jobs_per_mw"]
        operations   += other_mw * _DEFAULT_MULTIPLIER["operations_jobs_per_mw"]

    gdf["construction_jobs"]    = construction.round(1)
    gdf["operations_jobs"]      = operations.round(1)
    gdf["total_jobs"]           = (construction + operations).round(1)

    # Rough economic output: (construction + ops jobs) × $85k average wage
    gdf["economic_output_m_usd"] = ((construction + operations) * 0.085).round(2)

    gdf["displacement_risk"] = (
        gdf["county"].map(DISPLACEMENT_RISK).fillna(0.0)
    )
    gdf["scenario"] = scenario

    return gdf


# ---------------------------------------------------------------------------
# Legacy class — kept for backward compatibility with app/main.py
# ---------------------------------------------------------------------------

class JEDIModel:
    """Thin wrapper around estimate_jobs for callers that use the class API."""

    def __init__(self, multipliers: Optional[dict] = None):
        # Custom multipliers override only the named entries; others are unchanged.
        self._custom = multipliers or {}

    def _effective_multipliers(self) -> dict[str, dict[str, float]]:
        merged = dict(JEDI_MULTIPLIERS)
        merged.update(self._custom)
        return merged

    def compute_jobs(self, df: pd.DataFrame) -> pd.DataFrame:
        """Apply per-row JEDI multipliers to a per-project DataFrame."""
        mults = self._effective_multipliers()
        df = df.copy()
        df["construction_jobs"] = df.apply(
            lambda r: r["capacity_mw"] * mults.get(
                NYSERDA_TO_JEDI.get(r.get("technology_type", ""), ""),
                _DEFAULT_MULTIPLIER,
            )["construction_jobs_per_mw"],
            axis=1,
        )
        df["operations_jobs"] = df.apply(
            lambda r: r["capacity_mw"] * mults.get(
                NYSERDA_TO_JEDI.get(r.get("technology_type", ""), ""),
                _DEFAULT_MULTIPLIER,
            )["operations_jobs_per_mw"],
            axis=1,
        )
        df["total_jobs"] = df["construction_jobs"] + df["operations_jobs"]
        return df

    def county_summary(self, df: pd.DataFrame) -> pd.DataFrame:
        """Aggregate per-project job estimates to county level."""
        df = self.compute_jobs(df)
        return (
            df.groupby("county", as_index=False)
            .agg(
                total_mw=("capacity_mw", "sum"),
                construction_jobs=("construction_jobs", "sum"),
                operations_jobs=("operations_jobs", "sum"),
                total_jobs=("total_jobs", "sum"),
            )
            .sort_values("total_jobs", ascending=False)
            .reset_index(drop=True)
        )
