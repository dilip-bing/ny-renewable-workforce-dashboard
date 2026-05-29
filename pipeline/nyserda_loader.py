"""
Loads and normalizes NYSERDA large-scale renewable energy project data.

Data source: "Large-scale Renewable Projects Reported by NYSERDA: Beginning 2004"
NY Open Data API — dataset ID dprp-55ye, no authentication required.
URL: https://data.ny.gov/resource/dprp-55ye.json

Note: The originally specified dataset ID (vgah-zqdr) returns 404.
dprp-55ye is the correct current identifier for this dataset.
"""

import pandas as pd
import requests
from pathlib import Path

RAW_DIR = Path(__file__).parents[1] / "data" / "raw"
PROCESSED_DIR = Path(__file__).parents[1] / "data" / "processed"

NYSERDA_URL = "https://data.ny.gov/resource/dprp-55ye.json"
PAGE_SIZE = 1000  # Socrata default max; dataset is ~313 rows so one page suffices

# The dataset uses "Operational" where our domain model says "Active".
# "Under Development" is excluded — no capacity is online yet.
ACTIVE_STATUSES = {"Operational", "Completed"}

# nyiso_zone values as they appear in the raw data → zone letter.
# The dataset is inconsistent: some rows use the full name, others use the letter.
ZONE_NAME_TO_LETTER: dict[str, str] = {
    "West": "A",
    "Genesee": "B",
    "Central": "C",
    "North": "D",
    "Mohawk Valley": "E",
    "Capital": "F",
    "Hudson Valley": "G",
    "Millwood": "H",
    "Dunwoodie": "I",
    "New York City": "J",
    "J": "J",
    "K": "K",
    "Long Island": "K",
}

# County → NYISO zone letter, used as fallback when nyiso_zone is null.
# Westchester spans zones H and I at the sub-county level; mapped to H at county level.
# NYC boroughs use TIGER/NYSERDA county names (Kings=Brooklyn, Richmond=Staten Island).
COUNTY_TO_ZONE: dict[str, str] = {
    # A — West
    "Allegany": "A", "Cattaraugus": "A", "Chautauqua": "A", "Erie": "A", "Niagara": "A",
    # B — Genesee
    "Genesee": "B", "Livingston": "B", "Monroe": "B", "Orleans": "B", "Wayne": "B", "Wyoming": "B",
    # C — Central
    "Cayuga": "C", "Chemung": "C", "Ontario": "C", "Schuyler": "C",
    "Seneca": "C", "Steuben": "C", "Tioga": "C", "Tompkins": "C", "Yates": "C",
    # D — North
    "Clinton": "D", "Essex": "D", "Franklin": "D", "Hamilton": "D",
    "Jefferson": "D", "Lewis": "D", "Oswego": "D", "St. Lawrence": "D",
    # E — Mohawk Valley
    "Broome": "E", "Chenango": "E", "Cortland": "E", "Herkimer": "E",
    "Madison": "E", "Oneida": "E", "Otsego": "E",
    # F — Capital
    "Albany": "F", "Columbia": "F", "Delaware": "F", "Fulton": "F",
    "Greene": "F", "Montgomery": "F", "Rensselaer": "F", "Saratoga": "F",
    "Schenectady": "F", "Schoharie": "F", "Warren": "F", "Washington": "F",
    # G — Hudson Valley
    "Dutchess": "G", "Orange": "G", "Putnam": "G", "Sullivan": "G", "Ulster": "G",
    # H — Millwood (most of Westchester)
    "Westchester": "H",
    # I — Dunwoodie
    "Rockland": "I",
    # J — NYC
    "Bronx": "J", "Kings": "J", "New York": "J", "Queens": "J", "Richmond": "J",
    # K — Long Island
    "Nassau": "K", "Suffolk": "K",
}

# Actual API column → clean output column
_COLUMN_MAP = {
    "project_name": "project_name",
    "county_province": "county",
    "renewable_technology": "technology_type",
    "new_renewable_capacity_mw": "capacity_mw",
    "year_of_commercial_operation": "year_approved",
    "project_status": "status",
    "nyiso_zone": "_raw_zone",  # kept for zone mapping; dropped after
}

OUTPUT_COLUMNS = ["project_name", "county", "technology_type", "capacity_mw", "year_approved", "status", "capacity_zone"]


class NYSERDALoader:
    """Fetches, normalizes, and filters NYSERDA large-scale renewable project records."""

    def __init__(self, cache: bool = True):
        self.cache = cache
        self._raw_path = RAW_DIR / "nyserda_projects.csv"

    # ------------------------------------------------------------------
    # 1. Download
    # ------------------------------------------------------------------

    def fetch(self) -> pd.DataFrame:
        """
        Download all records from the NYSERDA open data API.

        Uses Socrata's $limit / $offset pagination so the function is
        correct even if the dataset grows past PAGE_SIZE rows.
        Returns the raw DataFrame with original column names intact.
        """
        if self.cache and self._raw_path.exists():
            return pd.read_csv(self._raw_path)

        RAW_DIR.mkdir(parents=True, exist_ok=True)
        frames: list[pd.DataFrame] = []
        offset = 0

        while True:
            resp = requests.get(
                NYSERDA_URL,
                params={"$limit": PAGE_SIZE, "$offset": offset},
                timeout=30,
            )
            resp.raise_for_status()
            batch = resp.json()
            if not batch:
                break
            frames.append(pd.DataFrame(batch))
            if len(batch) < PAGE_SIZE:
                break
            offset += PAGE_SIZE

        df = pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
        df.to_csv(self._raw_path, index=False)
        return df

    # ------------------------------------------------------------------
    # 2. Normalize columns
    # ------------------------------------------------------------------

    def normalize(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Rename API columns to clean output names, cast types, and
        drop any columns not needed downstream.
        """
        # Keep only columns we care about; ignore extras gracefully
        available = {k: v for k, v in _COLUMN_MAP.items() if k in df.columns}
        df = df[list(available.keys())].rename(columns=available)

        df["capacity_mw"] = pd.to_numeric(df.get("capacity_mw"), errors="coerce")
        df["year_approved"] = pd.to_numeric(df.get("year_approved"), errors="coerce").astype("Int64")

        # Title-case county so it joins cleanly to the shapefile NAME field
        if "county" in df.columns:
            df["county"] = df["county"].str.strip().str.title()

        return df

    # ------------------------------------------------------------------
    # 3. Map counties → NYISO capacity zones
    # ------------------------------------------------------------------

    def map_zones(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Derive `capacity_zone` (letter A–K) for each row.

        Priority:
        1. `_raw_zone` field from the API (already zone name or letter)
        2. County-level fallback via COUNTY_TO_ZONE
        """
        df = df.copy()

        def _resolve(row) -> str:
            raw = str(row.get("_raw_zone", "") or "").strip()
            if raw and raw in ZONE_NAME_TO_LETTER:
                return ZONE_NAME_TO_LETTER[raw]
            return COUNTY_TO_ZONE.get(str(row.get("county", "")).strip(), "Unknown")

        df["capacity_zone"] = df.apply(_resolve, axis=1)
        df = df.drop(columns=["_raw_zone"], errors="ignore")
        return df

    # ------------------------------------------------------------------
    # 4. Filter to active / completed projects
    # ------------------------------------------------------------------

    def filter_active(self, df: pd.DataFrame) -> pd.DataFrame:
        """
        Keep only rows whose `status` is "Operational" (≈ Active) or "Completed".
        Excludes "Cancelled" and "Under Development".
        """
        return df[df["status"].isin(ACTIVE_STATUSES)].reset_index(drop=True)

    # ------------------------------------------------------------------
    # 5. Load already-processed file
    # ------------------------------------------------------------------

    def load_processed(self) -> pd.DataFrame:
        """Return the persisted clean DataFrame without re-fetching."""
        path = PROCESSED_DIR / "nyserda_projects_clean.parquet"
        if path.exists():
            return pd.read_parquet(path)
        raise FileNotFoundError(
            "Processed file not found — run NYSERDALoader().run() first."
        )

    # ------------------------------------------------------------------
    # 6. Full pipeline
    # ------------------------------------------------------------------

    def run(self) -> pd.DataFrame:
        """
        End-to-end ETL:  fetch → normalize → map zones → filter → persist.

        Returns a clean DataFrame with columns:
            project_name, county, technology_type, capacity_mw,
            year_approved, status, capacity_zone
        """
        raw = self.fetch()
        df = self.normalize(raw)
        df = self.map_zones(df)
        df = self.filter_active(df)

        # Enforce consistent output column order; fill any missing columns
        for col in OUTPUT_COLUMNS:
            if col not in df.columns:
                df[col] = pd.NA

        df = df[OUTPUT_COLUMNS]

        PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
        df.to_parquet(PROCESSED_DIR / "nyserda_projects_clean.parquet", index=False)
        return df
