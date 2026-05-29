"""
Metrics components — KPI cards, top-counties bar chart, scenario comparison table.
"""
from __future__ import annotations

from typing import Optional
import geopandas as gpd
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

METRIC_LABELS: dict[str, str] = {
    "total_jobs":        "Total Jobs",
    "construction_jobs": "Construction Jobs",
    "operations_jobs":   "Operations Jobs",
    "displacement_risk": "Displacement Risk",
    "total_mw":          "Capacity (MW)",
}

BAR_COLOR_SCALE: dict[str, str] = {
    "total_jobs":        "YlGn",
    "construction_jobs": "YlGn",
    "operations_jobs":   "YlGn",
    "displacement_risk": "YlOrRd",
    "total_mw":          "Blues",
}


# ── KPI cards ──────────────────────────────────────────────────────────────

def render_kpi_cards(
    gdf: gpd.GeoDataFrame,
    baseline_gdf: Optional[gpd.GeoDataFrame] = None,
) -> None:
    """
    Four statewide KPI metric cards.

    Shows delta arrows vs baseline when ``baseline_gdf`` is provided and
    the active scenario is not already the baseline.

    Cards
    -----
    1. Total Jobs Created
    2. Total Capacity MW
    3. Counties Impacted   (counties where total_jobs > 0)
    4. Avg Displacement Risk  (mean across counties with any projects)
    """
    with_projects = gdf[gdf["total_mw"] > 0]

    total_jobs  = float(gdf["total_jobs"].sum())
    total_mw    = float(gdf["total_mw"].sum())
    counties_n  = int((gdf["total_jobs"] > 0).sum())
    avg_risk    = (
        float(with_projects["displacement_risk"].mean())
        if len(with_projects) > 0 else 0.0
    )

    # Compute deltas vs baseline if supplied
    def _delta(val: float, col: str, fmt: str = ".0f") -> Optional[str]:
        if baseline_gdf is None:
            return None
        base_val = float(baseline_gdf[col].sum())
        d = val - base_val
        if abs(base_val) < 1e-9:
            return None
        return f"{d:+{fmt}}"

    col1, col2, col3, col4 = st.columns(4)

    col1.metric(
        label="Total Jobs Created",
        value=f"{total_jobs:,.0f}",
        delta=_delta(total_jobs, "total_jobs"),
    )
    col2.metric(
        label="Total Capacity",
        value=f"{total_mw:,.0f} MW",
        delta=_delta(total_mw, "total_mw", ".0f"),
    )
    col3.metric(
        label="Counties Impacted",
        value=str(counties_n),
    )
    col4.metric(
        label="Avg Displacement Risk",
        value=f"{avg_risk:.2f}",
        help=(
            "Mean fossil-fuel workforce displacement risk score (0 = low, 1 = high) "
            "across counties with renewable energy projects."
        ),
    )


# ── Top-counties bar chart ─────────────────────────────────────────────────

def render_top_counties_bar(
    gdf: gpd.GeoDataFrame,
    metric: str = "total_jobs",
    top_n: int = 10,
) -> go.Figure:
    """
    Horizontal bar chart — top ``top_n`` counties by the selected metric.

    Parameters
    ----------
    gdf : GeoDataFrame
        Active scenario GDF with job and risk columns.
    metric : str
        Column to rank and display.
    top_n : int
        How many counties to show (default 10).
    """
    label = METRIC_LABELS.get(metric, metric)
    color_scale = BAR_COLOR_SCALE.get(metric, "YlGn")

    data = gdf[gdf[metric] > 0][["county", "capacity_zone", metric]].copy()
    top  = (
        data.nlargest(top_n, metric)
            .sort_values(metric, ascending=True)   # ascending so longest bar is at top
    )

    fig = px.bar(
        top,
        x=metric,
        y="county",
        orientation="h",
        color=metric,
        color_continuous_scale=color_scale,
        custom_data=["capacity_zone"],
        labels={metric: label, "county": ""},
        title=f"Top {top_n} Counties — {label}",
    )
    fig.update_traces(
        hovertemplate=(
            "<b>%{y}</b> (Zone %{customdata[0]})<br>"
            f"{label}: %{{x:,.1f}}<extra></extra>"
        )
    )
    fig.update_layout(
        height=370,
        showlegend=False,
        coloraxis_showscale=False,
        margin={"l": 10, "r": 20, "t": 44, "b": 10},
        xaxis_title=label,
        yaxis_title="",
    )
    return fig


# ── Scenario comparison table ──────────────────────────────────────────────

def render_scenario_table(
    all_gdfs: dict[str, gpd.GeoDataFrame],
    zone_filter: Optional[list] = None,
) -> None:
    """
    Render a side-by-side county stats table for all three scenarios.

    Columns
    -------
    County | Zone | Baseline Jobs | Accelerated Jobs | Conservative Jobs
    | Displacement Risk

    Row highlighting
    ----------------
    Red background   : displacement_risk >= 0.7  (high risk)
    Yellow background: displacement_risk >= 0.5  (moderate risk)
    """
    frames: dict[str, pd.DataFrame] = {}

    for key, gdf in all_gdfs.items():
        df = pd.DataFrame(
            gdf[["county", "capacity_zone", "total_mw",
                 "total_jobs", "displacement_risk"]]
        )
        if zone_filter:
            df = df[df["capacity_zone"].isin(zone_filter)]
        # Only counties with at least some capacity
        df = df[df["total_mw"] > 0].copy()
        frames[key] = df

    if not frames or all(v.empty for v in frames.values()):
        st.info(
            "No counties match the current filters. "
            "Try broadening the zone or technology selection."
        )
        return

    base = frames.get("baseline", pd.DataFrame())
    acc  = frames.get("accelerated", pd.DataFrame())
    con  = frames.get("conservative", pd.DataFrame())

    if base.empty:
        st.warning("Baseline scenario data unavailable.")
        return

    # Merge all three scenarios on county
    table = (
        base[["county", "capacity_zone", "total_jobs", "displacement_risk"]]
        .rename(columns={"total_jobs": "Baseline Jobs"})
        .merge(
            acc[["county", "total_jobs"]].rename(columns={"total_jobs": "Accelerated Jobs"}),
            on="county",
            how="left",
        )
        .merge(
            con[["county", "total_jobs"]].rename(columns={"total_jobs": "Conservative Jobs"}),
            on="county",
            how="left",
        )
        .sort_values("Baseline Jobs", ascending=False)
        .reset_index(drop=True)
    )

    table = table.rename(
        columns={"county": "County", "capacity_zone": "Zone",
                 "displacement_risk": "Risk Score"}
    )

    for col in ("Baseline Jobs", "Accelerated Jobs", "Conservative Jobs"):
        table[col] = table[col].fillna(0).round(0).astype(int)

    table["Risk Score"] = table["Risk Score"].map("{:.2f}".format)

    # Colour rows by displacement risk
    def _row_style(row: pd.Series):
        risk = float(row["Risk Score"])
        if risk >= 0.7:
            return ["background-color:#FFCDD2; color:#000"] * len(row)
        if risk >= 0.5:
            return ["background-color:#FFF9C4; color:#000"] * len(row)
        return [""] * len(row)

    styled = table.style.apply(_row_style, axis=1).format(
        {"Baseline Jobs":    "{:,}",
         "Accelerated Jobs": "{:,}",
         "Conservative Jobs":"{:,}"}
    )

    st.dataframe(styled, use_container_width=True, hide_index=True)

    # Legend
    lcol1, lcol2, _ = st.columns([1, 1, 4])
    lcol1.markdown(
        "<span style='background:#FFCDD2;padding:2px 8px;border-radius:3px;"
        "font-size:12px;'>High risk (≥ 0.7)</span>",
        unsafe_allow_html=True,
    )
    lcol2.markdown(
        "<span style='background:#FFF9C4;padding:2px 8px;border-radius:3px;"
        "font-size:12px;'>Moderate risk (≥ 0.5)</span>",
        unsafe_allow_html=True,
    )
