"""
NY Renewable Workforce Impact — Streamlit entry point.

Layout
------
Sidebar  : scenario radio, tech multiselect, metric dropdown, zone multiselect
Main     : KPI cards → choropleth + bar chart → scenario comparison table

Run
---
    streamlit run app/main.py
"""
from __future__ import annotations

import warnings
warnings.filterwarnings("ignore")

import streamlit as st
import pandas as pd
import geopandas as gpd

from pipeline.nyserda_loader import NYSERDALoader
from pipeline.geo_pipeline import GeoPipeline, OUTPUT_GEOJSON
from pipeline.jedi_model import estimate_jobs, JEDI_MULTIPLIERS, _jedi_col
from pipeline.scenario_engine import ScenarioEngine, SCENARIOS

from app.components.sidebar import render_sidebar
from app.components.choropleth import build_choropleth
from app.components.metrics import (
    render_kpi_cards,
    render_top_counties_bar,
    render_scenario_table,
)

# ── Page config ────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="NY Renewable Workforce Impact",
    page_icon="⚡",
    layout="wide",
    initial_sidebar_state="expanded",
)


# ── Data loading — cached as a shared resource ─────────────────────────────

@st.cache_resource(show_spinner="Loading NYSERDA projects and county shapefile…")
def _load_base_gdf() -> gpd.GeoDataFrame:
    """
    Full pipeline: NYSERDA API → TIGER shapefile → per-tech MW pivot.

    Uses @st.cache_resource (not cache_data) because GeoDataFrames
    are large objects that benefit from being shared across reruns
    without serialisation overhead.

    Result is the un-scored base GDF — job columns are NOT yet added.
    """
    # Use the saved GeoJSON if already on disk (avoids re-downloading TIGER)
    if OUTPUT_GEOJSON.exists():
        return gpd.read_file(OUTPUT_GEOJSON)

    projects = NYSERDALoader(cache=True).run()
    geo = GeoPipeline()
    return geo.run(projects)   # also saves OUTPUT_GEOJSON for next time


def _apply_tech_filter(
    gdf: gpd.GeoDataFrame,
    tech_cols: list,
) -> gpd.GeoDataFrame:
    """
    Re-compute job columns using only the selected per-tech MW columns.

    Called when the user restricts to a technology subset (e.g. "Solar only").
    The MW values in ``gdf`` are already scenario-scaled by ScenarioEngine,
    so no additional scaling is needed here.

    Parameters
    ----------
    gdf       : Post-estimate_jobs GeoDataFrame (scenario-scaled MW + full jobs).
    tech_cols : List of column names (e.g. ["solar_pv_mw"]) to include.
                An empty list means "all techs — skip filter."
    """
    if not tech_cols:
        return gdf

    gdf = gdf.copy()
    construction = pd.Series(0.0, index=gdf.index)
    operations   = pd.Series(0.0, index=gdf.index)

    for jedi_tech, rates in JEDI_MULTIPLIERS.items():
        col = _jedi_col(jedi_tech)
        if col in tech_cols and col in gdf.columns:
            mw = gdf[col].fillna(0.0)
            construction += mw * rates["construction_jobs_per_mw"]
            operations   += mw * rates["operations_jobs_per_mw"]

    gdf["construction_jobs"]     = construction.round(1)
    gdf["operations_jobs"]       = operations.round(1)
    gdf["total_jobs"]            = (construction + operations).round(1)
    gdf["economic_output_m_usd"] = ((construction + operations) * 0.085).round(2)
    # Reflect filtered capacity in total_mw
    gdf["total_mw"] = sum(
        gdf[col].fillna(0.0) for col in tech_cols if col in gdf.columns
    )
    return gdf


# ── Main ───────────────────────────────────────────────────────────────────

def main() -> None:
    # ── Controls ──────────────────────────────────────────────────────────
    filters     = render_sidebar()
    scenario    = filters["scenario"]
    tech_cols   = filters["tech_cols"]
    metric      = filters["metric"]
    zone_filter = filters["zone_filter"]   # list[str], empty = all zones

    # ── Pipeline ───────────────────────────────────────────────────────────
    base_gdf = _load_base_gdf()

    engine   = ScenarioEngine(base_gdf)
    all_gdfs = engine.run_all()   # {"baseline": gdf, "accelerated": gdf, "conservative": gdf}

    # Apply technology filter to every scenario GDF consistently
    if tech_cols:
        all_gdfs = {k: _apply_tech_filter(v, tech_cols) for k, v in all_gdfs.items()}

    active_gdf     = all_gdfs[scenario]
    baseline_gdf   = all_gdfs["baseline"]
    scenario_label = SCENARIOS[scenario]["label"]

    # ── Page header ────────────────────────────────────────────────────────
    st.markdown(
        f"""
        <div style='display:flex; align-items:baseline; gap:10px; margin-bottom:2px;'>
            <span style='font-size:26px; font-weight:700; color:#1B5E20;'>
                ⚡ NY Renewable Workforce Impact
            </span>
        </div>
        <p style='color:#555; margin-top:2px; font-size:13px;'>
            NYISO Capacity Zone Analysis &nbsp;·&nbsp;
            <strong>Active scenario: {scenario_label}</strong>
        </p>
        """,
        unsafe_allow_html=True,
    )

    # ── 1. KPI cards ───────────────────────────────────────────────────────
    render_kpi_cards(
        active_gdf,
        baseline_gdf=baseline_gdf if scenario != "baseline" else None,
    )
    st.divider()

    # ── 2. Choropleth  +  3. Bar chart ─────────────────────────────────────
    map_col, bar_col = st.columns([3, 2], gap="medium")

    with map_col:
        fig_map = build_choropleth(
            active_gdf,
            metric=metric,
            scenario=scenario,
            zone_filter=zone_filter or None,
            show_zone_outlines=True,
        )
        st.plotly_chart(fig_map, use_container_width=True)

    with bar_col:
        st.markdown("<div style='margin-top:40px'></div>", unsafe_allow_html=True)
        fig_bar = render_top_counties_bar(active_gdf, metric=metric, top_n=10)
        st.plotly_chart(fig_bar, use_container_width=True)

    st.divider()

    # ── 4. Scenario comparison table ───────────────────────────────────────
    st.markdown("### Scenario Comparison by County")
    st.caption(
        "All counties with active or completed NYSERDA projects · "
        "Displacement risk scores reflect historical fossil-fuel employment exposure. "
        "🔴 High risk (≥ 0.7)  🟡 Moderate risk (≥ 0.5)"
    )
    render_scenario_table(all_gdfs, zone_filter=zone_filter or None)

    # ── Footer ─────────────────────────────────────────────────────────────
    st.divider()
    st.caption(
        "**Data:** NYSERDA Large-scale Renewable Projects (NY Open Data, dataset dprp-55ye) · "
        "NREL JEDI workforce multipliers (approximate public values) · "
        "US Census Bureau TIGER/Line 2022 county boundaries · "
        "Job estimates are model approximations, not official projections."
    )


if __name__ == "__main__":
    main()
