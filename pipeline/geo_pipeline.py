"""
Downloads the NY State county shapefile from Census TIGER and joins
NYSERDA workforce data to produce a GeoDataFrame ready for choropleth mapping.

Shapefile source: US Census Bureau TIGER/Line 2022, NY State counties
https://www2.census.gov/geo/tiger/TIGER2022/COUNTY/tl_2022_36_county.zip

TIGER county NAME field values for NYC boroughs:
    Bronx, Kings (Brooklyn), New York (Manhattan), Queens, Richmond (Staten Island)
These match the county_province values in the NYSERDA dataset.
"""

from __future__ import annotations

from typing import Optional
import geopandas as gpd
import pandas as pd
import requests
from pathlib import Path

RAW_DIR = Path(__file__).parents[1] / "data" / "raw"
PROCESSED_DIR = Path(__file__).parents[1] / "data" / "processed"

# Census TIGER publishes a single national county file; NY is extracted via STATEFP == '36'.
# A per-state county file (tl_2022_36_county.zip) does not exist in the TIGER release.
TIGER_URL = "https://www2.census.gov/geo/tiger/TIGER2022/COUNTY/tl_2022_us_county.zip"
TIGER_LOCAL = RAW_DIR / "tl_2022_us_county.zip"
OUTPUT_GEOJSON = PROCESSED_DIR / "nys_counties_workforce.geojson"

NY_STATE_FIPS = "36"


class GeoPipeline:
    """Loads the NY State TIGER shapefile and merges NYSERDA project data onto it."""

    def __init__(self):
        RAW_DIR.mkdir(parents=True, exist_ok=True)
        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)

    # ------------------------------------------------------------------
    # 1. Download shapefile
    # ------------------------------------------------------------------

    def download_shapefile(self) -> Path:
        """
        Download the TIGER 2022 NY county shapefile ZIP if not cached.
        Streams the response to avoid holding the full file in memory.
        """
        if TIGER_LOCAL.exists():
            return TIGER_LOCAL

        resp = requests.get(TIGER_URL, timeout=120, stream=True)
        resp.raise_for_status()
        with open(TIGER_LOCAL, "wb") as f:
            for chunk in resp.iter_content(chunk_size=65536):
                f.write(chunk)
        return TIGER_LOCAL

    # ------------------------------------------------------------------
    # 2. Load and clean shapefile
    # ------------------------------------------------------------------

    def load_counties(self, path: Optional[Path] = None) -> gpd.GeoDataFrame:
        """
        Read the TIGER ZIP into a GeoDataFrame.

        Filters to STATEFP == '36' (NY) — redundant for the NY-specific
        download but kept as an explicit safety check.
        Reprojects to EPSG:4326 for Plotly/Mapbox compatibility.
        Returns a GeoDataFrame with a normalised `county` join key.
        """
        if path is None:
            path = self.download_shapefile()

        gdf = gpd.read_file(f"zip://{path}")
        gdf = gdf[gdf["STATEFP"] == NY_STATE_FIPS].copy()
        gdf = gdf.to_crs(epsg=4326)

        # Normalise to title case so the join is case-insensitive
        gdf["county"] = gdf["NAME"].str.strip().str.title()
        return gdf[["county", "GEOID", "NAMELSAD", "geometry"]]

    # ------------------------------------------------------------------
    # 3. Merge NYSERDA data
    # ------------------------------------------------------------------

    def merge_projects(
        self, counties: gpd.GeoDataFrame, projects: pd.DataFrame
    ) -> gpd.GeoDataFrame:
        """
        Left-join aggregated NYSERDA project metrics onto the county GeoDataFrame.

        Aggregates ``projects`` to one row per county before joining.
        In addition to summary columns (total_mw, project_count, technology_types),
        this method adds per-JEDI-category MW columns used by
        ``jedi_model.estimate_jobs()``:

            solar_pv_mw, wind_onshore_mw, wind_offshore_mw,
            hydroelectric_mw, energy_storage_mw, biomass_mw, other_mw

        Counties with no matching projects receive 0 in all numeric columns.
        """
        from .jedi_model import NYSERDA_TO_JEDI, _jedi_col

        projects = projects.copy()
        projects["county"] = projects["county"].str.strip().str.title()

        # ── summary aggregation ──────────────────────────────────────────
        agg = (
            projects.groupby("county", as_index=False)
            .agg(
                total_mw=("capacity_mw", "sum"),
                project_count=("project_name", "count"),
                technology_types=(
                    "technology_type",
                    lambda s: ", ".join(sorted(s.dropna().unique())),
                ),
            )
        )

        # ── per-JEDI-tech MW pivot ───────────────────────────────────────
        # Map each NYSERDA tech name to its JEDI category; anything not in
        # the map lands in "Other".
        projects["jedi_tech"] = (
            projects["technology_type"].map(NYSERDA_TO_JEDI).fillna("Other")
        )
        tech_pivot = (
            projects.groupby(["county", "jedi_tech"])["capacity_mw"]
            .sum()
            .unstack(fill_value=0.0)
            .reset_index()
        )
        # Rename pivot columns to snake_case _mw suffix matching _jedi_col()
        tech_pivot.columns = ["county"] + [
            _jedi_col(col) for col in tech_pivot.columns[1:]
        ]

        # ── join everything onto the shapefile ──────────────────────────
        merged = counties.merge(agg, on="county", how="left")
        merged = merged.merge(tech_pivot, on="county", how="left")

        # Fill NaN for counties that have no projects
        fill_zero = ["total_mw"] + [c for c in merged.columns if c.endswith("_mw")]
        for col in fill_zero:
            merged[col] = merged[col].fillna(0.0)

        merged["project_count"]   = merged["project_count"].fillna(0).astype(int)
        merged["technology_types"] = merged["technology_types"].fillna("")
        return merged

    # ------------------------------------------------------------------
    # 4. Attach capacity zone
    # ------------------------------------------------------------------

    def add_zone_column(
        self, gdf: gpd.GeoDataFrame, projects: pd.DataFrame
    ) -> gpd.GeoDataFrame:
        """
        Tag each county with its NYISO capacity zone letter (A–K).

        Uses the most common zone assigned to that county's projects.
        Falls back to the COUNTY_TO_ZONE dict for counties with no projects.
        """
        from .nyserda_loader import COUNTY_TO_ZONE

        if "capacity_zone" in projects.columns:
            zone_map = (
                projects.dropna(subset=["capacity_zone"])
                .groupby("county")["capacity_zone"]
                .agg(lambda s: s.value_counts().index[0])
            )
            zone_map.index = zone_map.index.str.strip().str.title()
        else:
            zone_map = pd.Series(dtype=str)

        gdf = gdf.copy()
        gdf["capacity_zone"] = gdf["county"].map(zone_map)
        # Fill gaps with the hardcoded county lookup
        missing = gdf["capacity_zone"].isna()
        gdf.loc[missing, "capacity_zone"] = gdf.loc[missing, "county"].map(COUNTY_TO_ZONE)
        gdf["capacity_zone"] = gdf["capacity_zone"].fillna("Unknown")
        return gdf

    # ------------------------------------------------------------------
    # 5. Persist output
    # ------------------------------------------------------------------

    def save(self, gdf: gpd.GeoDataFrame) -> Path:
        """Write the enriched GeoDataFrame to GeoJSON."""
        gdf.to_file(OUTPUT_GEOJSON, driver="GeoJSON")
        return OUTPUT_GEOJSON

    # ------------------------------------------------------------------
    # 6. Full pipeline
    # ------------------------------------------------------------------

    def run(self, projects: pd.DataFrame) -> gpd.GeoDataFrame:
        """
        End-to-end geo pipeline:
            download shapefile → load → merge projects → tag zones → save.

        Parameters
        ----------
        projects : pd.DataFrame
            Clean NYSERDA DataFrame returned by NYSERDALoader.run().
            Must have columns: county, capacity_mw, project_name,
            technology_type, capacity_zone.

        Returns
        -------
        gpd.GeoDataFrame
            62-row GeoDataFrame (one row per NY county) in EPSG:4326 with
            columns: county, GEOID, NAMELSAD, geometry, total_mw,
            project_count, technology_types, capacity_zone.
            Ready to pass directly to choropleth.build_choropleth().
        """
        counties = self.load_counties()
        merged = self.merge_projects(counties, projects)
        enriched = self.add_zone_column(merged, projects)
        self.save(enriched)
        return enriched
