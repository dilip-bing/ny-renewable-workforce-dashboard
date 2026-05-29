"""
Scenario engine — projects renewable workforce impacts under three
alternative NY State build-out assumptions.

Each scenario scales the per-technology MW capacity in the county GeoDataFrame
and re-runs estimate_jobs() to produce a fresh set of job estimates.

Scenarios
---------
baseline     Current NYSERDA project portfolio, no adjustment.
accelerated  1.5× capacity across all technologies (NY accelerates targets).
conservative 0.7× capacity across all technologies (slower buildout).
"""

from __future__ import annotations

from typing import Optional
import geopandas as gpd
import pandas as pd
import numpy as np

from .jedi_model import estimate_jobs, SCENARIO_SCALES, _jedi_col, JEDI_MULTIPLIERS

# All MW columns written by GeoPipeline.merge_projects()
_TECH_MW_COLS = [_jedi_col(tech) for tech in JEDI_MULTIPLIERS] + ["other_mw"]


# ---------------------------------------------------------------------------
# Scenario definitions
# ---------------------------------------------------------------------------

SCENARIOS: dict[str, dict] = {
    "baseline": {
        "label":       "Baseline",
        "description": "Current NYSERDA project portfolio as-is (1.0× capacity).",
        "scale":       1.0,
    },
    "accelerated": {
        "label":       "Accelerated",
        "description": (
            "NY accelerates renewable targets — 1.5× capacity across all "
            "technologies, consistent with meeting CLCPA 70% by 2030."
        ),
        "scale":       1.5,
    },
    "conservative": {
        "label":       "Conservative",
        "description": (
            "Slower-than-planned buildout — 0.7× capacity, reflecting "
            "supply-chain delays or reduced policy support."
        ),
        "scale":       0.7,
    },
}


# ---------------------------------------------------------------------------
# ScenarioEngine
# ---------------------------------------------------------------------------

class ScenarioEngine:
    """
    Applies scenario capacity multipliers to a county GeoDataFrame and
    computes JEDI job estimates for each scenario.

    Parameters
    ----------
    base_gdf : GeoDataFrame
        County GeoDataFrame returned by ``GeoPipeline.run()``.  Must contain
        per-JEDI-tech MW columns (``wind_onshore_mw``, ``solar_pv_mw``, …).
    """

    def __init__(self, base_gdf: gpd.GeoDataFrame):
        self.base_gdf = base_gdf.copy()

    # ------------------------------------------------------------------
    # Scale helper
    # ------------------------------------------------------------------

    def _scale_gdf(self, gdf: gpd.GeoDataFrame, scale: float) -> gpd.GeoDataFrame:
        """Return a copy of gdf with all per-tech MW columns multiplied by scale."""
        gdf = gdf.copy()
        for col in _TECH_MW_COLS:
            if col in gdf.columns:
                gdf[col] = gdf[col] * scale
        # Keep total_mw in sync for display purposes
        if "total_mw" in gdf.columns:
            gdf["total_mw"] = gdf["total_mw"] * scale
        return gdf

    # ------------------------------------------------------------------
    # Single scenario
    # ------------------------------------------------------------------

    def run_scenario(self, scenario_key: str) -> gpd.GeoDataFrame:
        """
        Apply one scenario and return an enriched GeoDataFrame.

        Parameters
        ----------
        scenario_key : str
            One of ``"baseline"``, ``"accelerated"``, ``"conservative"``.

        Returns
        -------
        GeoDataFrame
            County GeoDataFrame with job-impact columns added by
            ``estimate_jobs()``.
        """
        if scenario_key not in SCENARIOS:
            raise ValueError(
                f"Unknown scenario '{scenario_key}'. "
                f"Valid options: {list(SCENARIOS.keys())}"
            )
        scale = SCENARIOS[scenario_key]["scale"]
        scaled = self._scale_gdf(self.base_gdf, scale)
        return estimate_jobs(scaled, scenario=scenario_key)

    # ------------------------------------------------------------------
    # All scenarios
    # ------------------------------------------------------------------

    def run_all(self) -> dict[str, gpd.GeoDataFrame]:
        """
        Run all three scenarios and return a dict keyed by scenario name.

        Returns
        -------
        dict[str, GeoDataFrame]
            ``{"baseline": gdf, "accelerated": gdf, "conservative": gdf}``
            Each GeoDataFrame has the same geometry and county columns as the
            input, plus job-impact columns from estimate_jobs():
                construction_jobs, operations_jobs, total_jobs,
                economic_output_m_usd, displacement_risk, scenario.
        """
        return {key: self.run_scenario(key) for key in SCENARIOS}

    # ------------------------------------------------------------------
    # Comparison helpers
    # ------------------------------------------------------------------

    def statewide_totals(self) -> pd.DataFrame:
        """
        Return a summary DataFrame with one row per scenario showing
        statewide aggregated metrics.

        Columns: scenario, label, total_mw, construction_jobs,
                 operations_jobs, total_jobs, economic_output_m_usd.
        """
        rows = []
        for key, meta in SCENARIOS.items():
            gdf = self.run_scenario(key)
            rows.append(
                {
                    "scenario":             key,
                    "label":               meta["label"],
                    "total_mw":            gdf["total_mw"].sum(),
                    "construction_jobs":   gdf["construction_jobs"].sum(),
                    "operations_jobs":     gdf["operations_jobs"].sum(),
                    "total_jobs":          gdf["total_jobs"].sum(),
                    "economic_output_m_usd": gdf["economic_output_m_usd"].sum(),
                }
            )
        return pd.DataFrame(rows)

    def job_delta(self, scenario_key: str) -> pd.DataFrame:
        """
        Return county-level job difference between a scenario and baseline.

        Columns: county, baseline_jobs, projected_jobs, job_delta, pct_change.
        """
        base = self.run_scenario("baseline")[["county", "total_jobs"]].rename(
            columns={"total_jobs": "baseline_jobs"}
        )
        proj = self.run_scenario(scenario_key)[["county", "total_jobs"]].rename(
            columns={"total_jobs": "projected_jobs"}
        )
        merged = base.merge(proj, on="county", how="outer").fillna(0)
        merged["job_delta"] = merged["projected_jobs"] - merged["baseline_jobs"]
        merged["pct_change"] = np.where(
            merged["baseline_jobs"] > 0,
            (merged["job_delta"] / merged["baseline_jobs"]) * 100,
            np.nan,
        )
        return merged.sort_values("job_delta", ascending=False).reset_index(drop=True)

    def high_displacement_counties(self, threshold: float = 0.5) -> pd.DataFrame:
        """
        Return counties above the displacement risk threshold, with job
        estimates for all three scenarios side by side.

        Parameters
        ----------
        threshold : float
            Minimum displacement_risk score to include (default 0.5).
        """
        all_gdfs = self.run_all()
        frames = []
        for key, gdf in all_gdfs.items():
            subset = gdf[gdf["displacement_risk"] >= threshold][
                ["county", "displacement_risk", "total_jobs", "scenario"]
            ]
            frames.append(subset)

        combined = pd.concat(frames, ignore_index=True)
        return (
            combined.pivot_table(
                index=["county", "displacement_risk"],
                columns="scenario",
                values="total_jobs",
            )
            .reset_index()
            .sort_values("displacement_risk", ascending=False)
        )
