# NY Renewable Workforce Dashboard

This dashboard analyzes how NYISO capacity zone renewable energy deployments translate into county-level workforce impacts across New York State, using NYSERDA project data, NREL JEDI workforce multipliers, and NY State shapefiles.

## What it does

- Loads renewable energy project records from the **NYSERDA open data portal** (Renewable Portfolio Standard & Clean Energy Standard registries)
- Maps each project to its **NYISO capacity zone** (A–K) and county
- Applies **NREL JEDI workforce multipliers** to translate installed MW capacity into construction jobs, operations & maintenance jobs, and economic output estimates
- Renders an interactive **Plotly choropleth** on a NY State basemap, filterable by zone, technology type, and scenario
- Supports **four build-out scenarios**: Baseline, CLCPA 2030 Target, Accelerated, and Conservative

## Project structure

```
ny-renewable-workforce-dashboard/
├── data/
│   ├── raw/           # Downloaded shapefiles and NYSERDA CSVs
│   └── processed/     # Cleaned parquet files and enriched GeoJSON
├── pipeline/
│   ├── nyserda_loader.py    # Fetch + normalize NYSERDA project data
│   ├── jedi_model.py        # Apply NREL JEDI workforce multipliers
│   ├── geo_pipeline.py      # Load shapefile, join data, tag zones
│   └── scenario_engine.py   # Project impacts under alternative scenarios
├── app/
│   ├── main.py              # Streamlit entry point
│   └── components/
│       ├── choropleth.py    # County choropleth map
│       ├── sidebar.py       # Filter & scenario controls
│       └── metrics.py       # KPI cards and supporting charts
├── notebooks/
│   └── exploration.ipynb    # Data exploration and multiplier validation
└── requirements.txt
```

## Getting started

### 1. Install dependencies

```bash
pip install -r requirements.txt
```

> `geopandas` requires GDAL. On macOS: `brew install gdal`. On Ubuntu: `apt install gdal-bin libgdal-dev`.

### 2. Run the pipeline

```python
from pipeline.nyserda_loader import NYSERDALoader
from pipeline.jedi_model import JEDIModel
from pipeline.geo_pipeline import GeoPipeline

loader = NYSERDALoader()
capacity_df = loader.run()            # fetches + caches NYSERDA data

jedi = JEDIModel()
workforce_df = jedi.county_summary(capacity_df)

geo = GeoPipeline()
gdf = geo.run(workforce_df)           # downloads shapefile + saves GeoJSON
```

### 3. Launch the dashboard

```bash
streamlit run app/main.py
```

## Data sources

| Source | Description | Access |
|--------|-------------|--------|
| [NYSERDA Open Data](https://data.ny.gov) | RPS & CES project registries | Public API |
| [NREL JEDI Model](https://www.nrel.gov/analysis/jedi/) | Jobs & economic impact multipliers | Free download |
| [NY State Civil Boundaries](https://data.ny.gov/Government-Finance/NYS-Civil-Boundaries/bhzh-e9x3) | County shapefiles | Public API |

## Scenarios

| Scenario | Scale Factor | Description |
|----------|-------------|-------------|
| Baseline | 1.0× | Current NYSERDA project pipeline |
| CLCPA 2030 Target | 1.8× | 70% renewable electricity per Climate Act |
| Accelerated | 2.0× | 2× capacity growth across all technologies |
| Conservative | 0.8× | 20% below current pipeline |

## Notes

- JEDI multipliers in `pipeline/jedi_model.py` are illustrative placeholders. Replace them with values exported from the NREL JEDI spreadsheet models for each technology type and NY-specific economic data.
- The NYSERDA dataset URL in `pipeline/nyserda_loader.py` is a placeholder. Update it to the live NY Open Data Socrata endpoint for the relevant dataset.
- The shapefile column name `NAME` in `pipeline/geo_pipeline.py` may differ from the actual field in the downloaded shapefile — verify with `gdf.columns` after loading.
