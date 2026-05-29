"""
Sidebar controls — NY Renewable Workforce Impact dashboard.
"""
from __future__ import annotations

import streamlit as st
from pipeline.scenario_engine import SCENARIOS

# ── Metric options ─────────────────────────────────────────────────────────
# Keys are GeoDataFrame column names produced by estimate_jobs().
METRIC_OPTIONS: dict[str, str] = {
    "total_jobs":        "Total Jobs",
    "construction_jobs": "Construction Jobs",
    "operations_jobs":   "Operations Jobs",
    "displacement_risk": "Displacement Risk Score",
    "total_mw":          "Capacity MW",
}

# ── Technology options ─────────────────────────────────────────────────────
# Keys are the JEDI category labels shown to the user.
# Values are the per-tech MW column names written by GeoPipeline.merge_projects().
TECH_OPTIONS: dict[str, str] = {
    "Solar PV":       "solar_pv_mw",
    "Wind Onshore":   "wind_onshore_mw",
    "Wind Offshore":  "wind_offshore_mw",
    "Hydroelectric":  "hydroelectric_mw",
    "Energy Storage": "energy_storage_mw",
}

# ── Zone options ───────────────────────────────────────────────────────────
NYISO_ZONES = list("ABCDEFGHIJK")
ZONE_LABELS: dict[str, str] = {
    "A": "A — West",
    "B": "B — Genesee",
    "C": "C — Central",
    "D": "D — North",
    "E": "E — Mohawk Valley",
    "F": "F — Capital",
    "G": "G — Hudson Valley",
    "H": "H — Millwood",
    "I": "I — Dunwoodie",
    "J": "J — NYC",
    "K": "K — Long Island",
}

_ALL_TECH_COLS = list(TECH_OPTIONS.values())


def render_sidebar() -> dict:
    """
    Render all sidebar widgets.

    Returns
    -------
    dict
        scenario   : str         "baseline" | "accelerated" | "conservative"
        tech_cols  : list[str]   Per-tech MW column names to include; empty = all techs.
        metric     : str         GDF column name for the active display metric.
        zone_filter: list[str]   NYISO zone letters to show; empty = all zones.
    """
    # ── Branding ──────────────────────────────────────────────────────────
    st.sidebar.markdown(
        """
        <div style='text-align:center; padding:10px 0 6px 0;'>
            <div style='font-size:32px; line-height:1;'>⚡</div>
            <div style='font-size:15px; font-weight:700; color:#1B5E20;
                        letter-spacing:0.3px; margin-top:4px;'>
                NY Renewable Workforce Impact
            </div>
            <div style='font-size:11px; color:#666; margin-top:2px;'>
                NYISO Capacity Zone Analysis
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )
    st.sidebar.divider()

    # ── Scenario — radio buttons ───────────────────────────────────────────
    st.sidebar.markdown("**Scenario**")
    keys   = list(SCENARIOS.keys())
    labels = [SCENARIOS[k]["label"] for k in keys]

    scenario_idx = st.sidebar.radio(
        label="Select scenario",
        options=range(len(keys)),
        format_func=lambda i: labels[i],
        label_visibility="collapsed",
    )
    scenario = keys[scenario_idx]
    st.sidebar.caption(SCENARIOS[scenario]["description"])
    st.sidebar.divider()

    # ── Map metric — dropdown ──────────────────────────────────────────────
    st.sidebar.markdown("**Map Metric**")
    metric = st.sidebar.selectbox(
        label="Display metric",
        options=list(METRIC_OPTIONS.keys()),
        format_func=lambda k: METRIC_OPTIONS[k],
        label_visibility="collapsed",
    )
    st.sidebar.divider()

    # ── Technology filter — multiselect ────────────────────────────────────
    st.sidebar.markdown("**Technology Filter**")
    selected_techs = st.sidebar.multiselect(
        label="Technology types",
        options=list(TECH_OPTIONS.keys()),
        default=list(TECH_OPTIONS.keys()),
        label_visibility="collapsed",
    )
    # Map display labels → column names; treat "all selected" as "no filter"
    chosen_cols = [TECH_OPTIONS[t] for t in selected_techs]
    tech_cols   = [] if set(chosen_cols) == set(_ALL_TECH_COLS) else chosen_cols
    st.sidebar.divider()

    # ── NYISO Zone filter — multiselect ────────────────────────────────────
    st.sidebar.markdown("**NYISO Zone Filter**")
    zone_filter = st.sidebar.multiselect(
        label="Zones",
        options=NYISO_ZONES,
        default=[],
        placeholder="All zones shown",
        format_func=lambda z: ZONE_LABELS[z],
        label_visibility="collapsed",
    )
    st.sidebar.divider()

    # ── Footer ─────────────────────────────────────────────────────────────
    st.sidebar.caption(
        "📊 **Data sources**\n\n"
        "NYSERDA Large-scale Renewables (NY Open Data) · "
        "NREL JEDI workforce multipliers · "
        "US Census TIGER 2022 county boundaries"
    )

    return {
        "scenario":    scenario,
        "tech_cols":   tech_cols,
        "metric":      metric,
        "zone_filter": zone_filter,
    }
