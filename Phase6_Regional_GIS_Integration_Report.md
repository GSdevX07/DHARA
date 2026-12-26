# Phase 6 — Indian and Singapore Regional GIS Data Integration Report

**Date:** December 16, 2026  
**Project:** Data Center Sustainability Platform (Water, Energy & GIS Environmental Analysis)  
**Target Environment:** Local Windows installation (FastAPI + React/Vite + SQLite + n8n Community Edition + Live Gemini API)  
**Database Preservation Rule:** Non-destructive, duplicate-safe, in-place migration only. **This patch ZIP strictly excludes `data/sustainability_platform.db` and `.env`** so your live local 128-record SQLite database and API keys are never overwritten.

---

## 1. Completed Data Imports vs. Pending Manual Portal Downloads

| Source / Agency | Scope & Regions | Phase 6 Status | What Was Integrated / Verified |
|---|---|---|---|
| **IMD Pune** (`0.25° × 0.25°` Daily Gridded Rainfall, Pai et al. 2014) | 5 Indian study locations (Hyderabad/Rangareddy, Mumbai/Thane, Navi Mumbai/Panvel/Raigad, Chennai, Greater Noida) | **COMPLETED (Automated Import)** | Downloaded 5 full official NetCDF-3 files (`2021–2025`, ~25.4 MB/yr) from `imdpune.gov.in`. Extracted annual, SW Monsoon (JJAS), and monthly rainfall for nearest valid land grid cells into `environmental_observations_v4` (`+25` rows, `observation_type = 'Historical observation'`), kept strictly separate from NASA POWER `2001–2020` climatology. Added lightweight Leaflet GeoJSON layer `imd_rainfall_grid_points.geojson`. |
| **Singapore PUB / SingStat / MSE** | Singapore national water supply & demand (`2015–2025` sales, `1996–2026` prices, Four National Taps policy) | **COMPLETED (Automated Import)** | Downloaded official `Water Sales, Annual` (`d_9db4902c7a47357441dac7d2806032a5`) and `Water Prices, Annual` (`d_f979ebe9adca8ac412a60d3f59b40f98`) from `data.gov.sg`, plus verified MSE/PUB Four National Taps policy specs (updated Nov 9, 2026). Stored in isolated `regional_water_context` table (`59` rows) with explicit **non-attribution rule** (never assigned to individual data centers). |
| **ISRO Bhuvan (OGC WMS)** | Maharashtra, Telangana, Tamil Nadu (`1:50,000` LULC) | **COMPLETED (Live WMS + QGIS `.qlr`)** | Verified live `image/png` OGC WMS responses from `https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms` for `lulc:MH_LULC50K_1516`, `lulc:TS_LULC50K_1516`, and `lulc:TN_LULC50K_1516`. Integrated toggleable `WMSTileLayer` overlay in `MapExplorer.jsx` and created QGIS-compatible layer definition `data/qgis/isro_bhuvan_lulc_wms_layers.qlr`. |
| **n8n Ingestion & Spatial Matching** | Existing live USGS & Singapore NEA automation (`128` -> `153` rows) | **COMPLETED (Software & Workflow Upgrade)** | Backfilled `19` previously `NULL` `observation_type` rows from earlier n8n runs; updated `backend/main.py` `/api/environmental/ingest` to auto-classify observation types and auto-refresh `facility_environmental_matches` (`140` matches); updated `workflows/n8n_usgs_nea_ingestion_workflow.json` with explicit Phase 6 metadata fields. |
| **USGS Groundwater Time-Series** | US study facilities (e.g., `US-IA-01C`) | **COMPLETED (Schema + UI Graph)** | Seeded `22` verified USGS groundwater depth records into `groundwater_timeseries`; added `/api/groundwater-timeseries/{record_id}` with OLS linear slope (`m/yr` or `ft/yr`) and Recharts `LineChart` in `FacilityDashboard.jsx` displaying a mandatory non-causal attribution warning. |
| **CGWB Groundwater Observation Wells** | Hyderabad/Rangareddy, Mumbai/Thane, Navi Mumbai/Panvel/Raigad, Chennai, Greater Noida | **PENDING MANUAL BROWSER DOWNLOAD** | Direct API POST calls to `indiawris.gov.in` timed out from the cloud VM. **Zero fabricated well readings were created.** Ready-to-run local importer (`scripts/import_phase6_manual_portals.py --cgwb-csv`) computes OLS `m/yr` trends, flags non-causal attribution, and refreshes spatial matches immediately upon CSV import. |
| **India-WRIS Surface Water, Reservoirs & River Basins** | Indian study states / basins | **PENDING MANUAL BROWSER DOWNLOAD** | Portal requires interactive browser session / regional routing. Ready-to-run local importer (`scripts/import_phase6_manual_portals.py --wris-reservoir-csv`) ingests downloaded reservoir CSVs duplicate-safely and refreshes spatial matches. |
| **ISRO Bhuvan Vector Shapefiles / UP LULC / Water Bodies** | Uttar Pradesh (`UP_LULC50K_1516`), India water bodies (`wbis:wb_india`), NOEDA vector downloads | **PENDING MANUAL PORTAL DOWNLOAD** | `lulc:UP_LULC50K_1516` and `wbis:wb_india` timed out on WMS; Bhuvan NOEDA vector downloads require user registration/login. Ready-to-run GeoJSON importer (`scripts/import_phase6_manual_portals.py --gis-geojson --layer-name ...`) adds downloaded layers directly to Leaflet. |

---

## 2. Verified IMD Pune `0.25° × 0.25°` Historical Rainfall (2021–2025)

- **Official Source:** India Meteorological Department (IMD), Pune — High Spatial Resolution (`0.25° × 0.25°`) Daily Gridded Rainfall Dataset (Pai et al., 2014).  
- **Source URL:** `https://www.imdpune.gov.in/cmpg/Griddata/Rainfall_25_NetCDF.html` (retrieved `2026-12-16`).  
- **Separation from NASA POWER:** Stored with `observation_type = 'Historical observation'` and `parameter = 'imd_annual_rainfall_025deg'`, completely separate from NASA POWER `2001–2020` `Long-term climatology` (`annual_mean_rainfall_climatology`).

| Station ID | Study Location | IMD Grid Cell (Lat, Lon) | Nearest Land-Cell Offset | 2021 (mm) | 2022 (mm) | 2023 (mm) | 2024 (mm) | 2025 (mm) |
|---|---|---|---|---:|---:|---:|---:|---:|
| `IMD-HYD` | Hyderabad / Rangareddy | `17.50°N, 78.25°E` | `12.43 km` | 979.08 | 1,189.17 | 1,032.84 | 994.47 | 1,164.60 |
| `IMD-MUM` | Mumbai / Thane | `19.00°N, 73.00°E` | `12.41 km` | 3,936.92 | 3,286.31 | 3,543.61 | 3,778.83 | 3,969.04 |
| `IMD-NMUM` | Navi Mumbai / Panvel / Raigad | `19.00°N, 73.00°E` | `18.36 km` | 3,936.92 | 3,286.31 | 3,543.61 | 3,778.83 | 3,969.04 |
| `IMD-CHN` | Chennai | `12.75°N, 80.00°E` | `26.50 km` (snapped from offshore `-999.0` cell `12.75°N, 80.25°E`) | 2,179.02 | 992.45 | 1,392.40 | 1,061.52 | 825.44 |
| `IMD-GNOIDA` | Greater Noida / Gautam Buddha Nagar | `28.50°N, 77.50°E` | `2.87 km` | 598.86 | 430.54 | 421.87 | 499.63 | 537.94 |

---

## 3. Verified Singapore PUB / SingStat National Water Context (Non-Attributed)

> **Strict Methodological Rule:** All Singapore PUB / SingStat figures are **national-level aggregates** stored in `regional_water_context`. They provide macro water-supply and policy context for Singapore data centers and are **never** assigned, apportioned, or attributed to individual data center facilities.

- **Four National Taps (`https://www.mse.gov.sg/policies/water/`, updated Nov 9, 2026):**
  1. **Local Catchment Water:** ~2/3 of Singapore's land area, >8,000 km of drains/canals/rivers, 17 reservoirs.
  2. **Imported Water:** Up to 250 MGD from Johor River under the 1962 Water Agreement (expiring 2061; Singapore supplies Johor with treated water up to 2% of imported volume).
  3. **NEWater:** 4 operational NEWater factories using 3-step microfiltration (MF), reverse osmosis (RO), and UV disinfection.
  4. **Desalinated Water:** 5 operational desalination plants, with feasibility studies underway for a 6th plant.
- **Official Water Sales, Annual (`2015–2025`, Million m³/year — `https://data.gov.sg/datasets/d_9db4902c7a47357441dac7d2806032a5/view`):**
  - Sales of Potable Water: `514.7` (2015) → `509.5` (2023) → `517.6` (2024) → `515.5` (2025)
  - Domestic Use: `297.1` (2015) → `300.2` (2023) → `303.9` (2024) → `304.4` (2025)
  - Non-Domestic Use: `217.6` (2015) → `209.3` (2023) → `213.7` (2024) → `211.1` (2025)
  - Sales of NEWater: `124.8` (2015) → `145.1` (2023) → `148.3` (2024) → `153.8` (2025)
  - Sales of Industrial Water: `25.0` (2015) → `13.7` (2023) → `na` (2024–2025)
- **Official Water Prices, Annual (`1996–2026` — `https://data.gov.sg/datasets/d_f979ebe9adca8ac412a60d3f59b40f98/view`):**
  - Domestic `0–40 m³`: `S$2.94/m³` (2024) → `S$3.24/m³` (2025–2026).

---

## 4. ISRO Bhuvan Live WMS & QGIS Usage

- **Live OGC WMS Endpoint:** `https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms`
- **Verified Live Layers:**
  - `lulc:MH_LULC50K_1516` (Maharashtra 1:50k Land Use / Land Cover)
  - `lulc:TS_LULC50K_1516` (Telangana 1:50k Land Use / Land Cover)
  - `lulc:TN_LULC50K_1516` (Tamil Nadu 1:50k Land Use / Land Cover)
- **In Leaflet (`MapExplorer.jsx`):** Toggle the **"ISRO Bhuvan 1:50k LULC (WMS)"** layer directly in the Map Explorer sidebar.
- **In QGIS Desktop:** Open QGIS → **Layer → Add from Layer Definition File...** → select `data/qgis/isro_bhuvan_lulc_wms_layers.qlr`.

---

## 5. Exact Step-by-Step Instructions for Pending Manual Portal Downloads

### A. CGWB / India-WRIS Groundwater Observation Wells
1. Open **India-WRIS** in your Windows browser: `https://indiawris.gov.in/wris/#/groundWater` (or CGWB GW-Data portal `https://cgwb.gov.in/` → *Ground Water Level Data*).
2. Select **Ground Water Level → Manual / Telemetric (DWLR)** and set the time period to **2015–2026** (or the longest available multi-year window covering pre-monsoon May and post-monsoon November readings).
3. Filter and download CSV files for each of the 5 study districts:
   - **Telangana:** `Hyderabad`, `Rangareddy`
   - **Maharashtra:** `Mumbai`, `Mumbai Suburban`, `Thane`, `Raigad` (covers Navi Mumbai / Panvel)
   - **Tamil Nadu:** `Chennai`, `Kancheepuram`, `Chengalpattu`
   - **Uttar Pradesh:** `Gautam Buddha Nagar` (covers Greater Noida)
4. Save downloaded CSVs into `data/phase6_manual_downloads/` (e.g., `cgwb_telangana_rangareddy.csv`).
5. Import duplicate-safely into your live SQLite DB using PowerShell:
   ```powershell
   .\.venv\Scripts\python.exe scripts\import_phase6_manual_portals.py `
     --cgwb-csv data\phase6_manual_downloads\cgwb_telangana_rangareddy.csv `
     --source-url "https://indiawris.gov.in/wris/#/groundWater"
   ```
   The script automatically parses station coordinates, depth (`m bgl`), aquifer context, computes OLS `m/yr` trends (with a non-causal warning), inserts into `groundwater_timeseries` + `environmental_observations_v4`, and refreshes `facility_environmental_matches`.

### B. India-WRIS Reservoir & Surface Water Data
1. Open `https://indiawris.gov.in/wris/#/reservoirs` in your browser.
2. Select **Reservoir Storage** → filter by state (`Telangana`, `Maharashtra`, `Tamil Nadu`, `Uttar Pradesh`) and basin (`Krishna`, `Godavari`, `West Flowing Rivers`, `Cauvery / Pennar`, `Ganga / Yamuna`).
3. Export CSV to `data/phase6_manual_downloads/wris_reservoirs.csv` and import:
   ```powershell
   .\.venv\Scripts\python.exe scripts\import_phase6_manual_portals.py `
     --wris-reservoir-csv data\phase6_manual_downloads\wris_reservoirs.csv `
     --source-url "https://indiawris.gov.in/wris/#/reservoirs"
   ```

### C. ISRO Bhuvan NOEDA Vector Layers (Water Bodies / UP LULC / Administrative Boundaries)
1. Sign in to **ISRO Bhuvan NOEDA** (`https://bhuvan-app3.nrsc.gov.in/data/download/index.php`).
2. Download desired state water-body or LULC shapefiles (`.shp`) for Uttar Pradesh, Telangana, Maharashtra, and Tamil Nadu.
3. In QGIS, convert/simplify the shapefile to lightweight WGS84 GeoJSON (`EPSG:4326`) and register it in Leaflet:
   ```powershell
   .\.venv\Scripts\python.exe scripts\import_phase6_manual_portals.py `
     --gis-geojson data\phase6_manual_downloads\bhuvan_water_bodies.geojson `
     --layer-name bhuvan_water_bodies
   ```
   It will immediately be served at `/api/geojson/bhuvan_water_bodies`.

---

## 6. Safe Windows PowerShell Installation & In-Place Migration Guide

**Important:** Stop your running FastAPI and Vite terminals first. Back up your live database before applying the patch.

```powershell
# 1. Navigate to your existing project root
cd C:\path\to\dc_sustainability_platform

# 2. Back up your live 128-record SQLite database
Copy-Item data\sustainability_platform.db data\sustainability_platform_backup_pre_phase6.db

# 3. Extract the Phase 6 patch-only ZIP directly over your project root
#    (Contains NO sustainability_platform.db and NO .env)
Expand-Archive -Path "$env:USERPROFILE\Downloads\dc_sustainability_platform_phase6_patch.zip" -DestinationPath . -Force

# 4. Run the idempotent in-place Phase 6 migration (preserves all 128 existing records)
.\.venv\Scripts\python.exe scripts\phase6_integrate_regional_gis.py

# 5. Re-run all 36 automated tests (20 calculation engine + 16 API E2E)
$env:PYTHONPATH="backend"; .\.venv\Scripts\python.exe -m unittest backend\tests\test_calculation_engine_v4.py -v
$env:PYTHONPATH="."; .\.venv\Scripts\python.exe -m unittest backend\tests\test_api_e2e.py -v

# 6. Restart FastAPI backend (Terminal 1)
.\.venv\Scripts\uvicorn.exe backend.main:app --reload --port 8000

# 7. Restart React frontend (Terminal 2)
cd frontend
npm run dev
```

### Updating Your Existing n8n Workflow (Optional but Recommended)
- Import the updated `workflows/n8n_usgs_nea_ingestion_workflow.json` into your local n8n Community Edition UI (or update the HTTP Request JSON body in your existing workflow) so future daily runs explicitly include `observation_type`, `observation_period`, `spatial_resolution`, and `measurement_basis`.
- Even if you keep your existing n8n workflow unchanged, `backend/main.py` now **automatically classifies** incoming USGS/NEA observations and **automatically refreshes** `facility_environmental_matches` on every `/api/environmental/ingest` call.
