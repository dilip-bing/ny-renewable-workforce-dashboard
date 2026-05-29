"""
Choropleth map component — county-level workforce metrics on a NY State basemap.
"""
from __future__ import annotations

import json
from typing import Optional

import geopandas as gpd
import plotly.express as px
import plotly.graph_objects as go

# ── Per-metric display config ──────────────────────────────────────────────
METRIC_CONFIG: dict[str, dict] = {
    "total_jobs": {
        "label":  "Total Jobs",
        "scale":  "YlGn",
        "suffix": "",
    },
    "construction_jobs": {
        "label":  "Construction Jobs",
        "scale":  "YlGn",
        "suffix": "",
    },
    "operations_jobs": {
        "label":  "Operations Jobs",
        "scale":  "YlGn",
        "suffix": "",
    },
    "displacement_risk": {
        "label":  "Displacement Risk",
        "scale":  "YlOrRd",          # yellow→orange→red: higher = more at risk
        "suffix": "",
    },
    "total_mw": {
        "label":  "Capacity (MW)",
        "scale":  "Blues",
        "suffix": " MW",
    },
}

SCENARIO_LABELS: dict[str, str] = {
    "baseline":     "Baseline",
    "accelerated":  "Accelerated (1.5×)",
    "conservative": "Conservative (0.7×)",
}

_DEFAULT_CFG = {"label": "Value", "scale": "YlGn", "suffix": ""}


def build_choropleth(
    gdf: gpd.GeoDataFrame,
    metric: str = "total_jobs",
    scenario: str = "baseline",
    zone_filter: Optional[list] = None,
    show_zone_outlines: bool = True,
) -> go.Figure:
    """
    Build an interactive Plotly choropleth of NY counties coloured by ``metric``.

    Parameters
    ----------
    gdf : GeoDataFrame
        County GeoDataFrame returned by ``ScenarioEngine.run_scenario()`` or
        ``estimate_jobs()``.  Must contain ``county``, ``capacity_zone``,
        ``total_mw``, ``construction_jobs``, ``operations_jobs``,
        ``displacement_risk``, and the column named by ``metric``.
    metric : str
        GDF column to use for fill colour.
    scenario : str
        Scenario key used to build the dynamic map title.
    zone_filter : list[str] | None
        If non-empty, restrict the display to counties in those NYISO zones.
    show_zone_outlines : bool
        Overlay bold zone-boundary lines on top of county fills.

    Returns
    -------
    plotly.graph_objects.Figure
    """
    cfg = METRIC_CONFIG.get(metric, _DEFAULT_CFG)
    label = cfg["label"]
    scenario_label = SCENARIO_LABELS.get(scenario, scenario.title())
    title = f"{scenario_label} — {label} by County"

    # Apply zone filter
    display_gdf = (
        gdf[gdf["capacity_zone"].isin(zone_filter)].copy()
        if zone_filter
        else gdf.copy()
    )
    display_gdf = display_gdf.reset_index(drop=True)

    # Guard: ensure hover columns exist
    for col in ("construction_jobs", "operations_jobs", "displacement_risk",
                "capacity_zone", "total_mw"):
        if col not in display_gdf.columns:
            display_gdf[col] = 0.0

    # GeoJSON via to_json() — handles complex/multipolygon geometries reliably
    geojson = json.loads(display_gdf.to_json())

    max_val = display_gdf[metric].max() if metric in display_gdf.columns else 1.0
    color_max = float(max_val) if max_val and max_val > 0 else 1.0

    fig = px.choropleth_mapbox(
        display_gdf,
        geojson=geojson,
        locations=display_gdf.index,
        color=metric,
        color_continuous_scale=cfg["scale"],
        range_color=[0, color_max],
        mapbox_style="carto-positron",
        zoom=6.1,
        center={"lat": 42.9, "lon": -75.5},
        opacity=0.75,
        custom_data=[
            "county",
            "capacity_zone",
            "total_mw",
            "construction_jobs",
            "operations_jobs",
            "displacement_risk",
        ],
        title=title,
        labels={metric: label},
    )

    # Rich hover tooltip
    fig.update_traces(
        hovertemplate=(
            "<b>%{customdata[0]}</b><br>"
            "NYISO Zone %{customdata[1]}<br>"
            "<br>"
            "Capacity:          %{customdata[2]:,.1f} MW<br>"
            "Construction Jobs: %{customdata[3]:,.0f}<br>"
            "Operations Jobs:   %{customdata[4]:,.0f}<br>"
            "Displacement Risk: %{customdata[5]:.2f}<br>"
            "<extra></extra>"
        )
    )

    fig.update_layout(
        margin={"r": 0, "t": 40, "l": 0, "b": 0},
        title_font_size=14,
        coloraxis_colorbar={
            "title":     label,
            "thickness": 14,
            "len":       0.55,
            "y":         0.5,
        },
    )

    # Optional: NYISO zone boundary outlines drawn as a Scattermapbox trace
    if show_zone_outlines:
        _add_zone_outlines(fig, display_gdf)

    return fig


def _add_zone_outlines(fig: go.Figure, gdf: gpd.GeoDataFrame) -> None:
    """
    Dissolve counties to zone polygons and render their boundaries as
    bold line traces.  Non-critical — silently skipped on geometry errors.
    """
    try:
        valid = gdf[
            gdf["capacity_zone"].notna() & (gdf["capacity_zone"] != "Unknown")
        ]
        if valid.empty:
            return

        zone_gdf = valid.dissolve(by="capacity_zone", as_index=False)

        lats: list = []
        lons: list = []
        texts: list = []

        for _, row in zone_gdf.iterrows():
            geom = row.geometry
            if geom is None or geom.is_empty:
                continue
            polys = list(geom.geoms) if geom.geom_type == "MultiPolygon" else [geom]
            zone_label = f"Zone {row['capacity_zone']}"
            for poly in polys:
                xs, ys = poly.exterior.xy
                lons += list(xs) + [None]
                lats += list(ys) + [None]
                texts += [zone_label] * (len(xs) + 1)

        if lats:
            fig.add_trace(
                go.Scattermapbox(
                    lat=lats,
                    lon=lons,
                    mode="lines",
                    line={"width": 2.0, "color": "rgba(20,20,20,0.65)"},
                    hoverinfo="text",
                    text=texts,
                    name="NYISO Zones",
                    showlegend=True,
                )
            )
    except Exception:
        pass  # zone outlines are decorative — never block the map
