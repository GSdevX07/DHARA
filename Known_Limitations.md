# Known Limitations, Spatial Eligibility Thresholds & Pending Tests (Phase 4 Final)

This document records all empirical data boundaries, spatial-matching limits, external portal access constraints, and pending vs. executed tests honestly. Zero values were fabricated and zero unexecuted tests are reported as passed.

## 1. Environmental Observation Classification Boundaries
The SQLite table `environmental_observations_v4` (`109` records) strictly distinguishes four observation types rather than treating all records as live observations:
- **Real-time observation (36 records):** Singapore NEA Real-Time API v2 physical weather stations (`5-min` rainfall in `mm`, air temperature in `deg C`, relative humidity in `%`).
- **Historical observation (36 records):** USGS Water Data OGC API v1 (`16` groundwater depth-to-water `72019` records + `20` stream discharge `00060` records, spanning `2020–2026`). Records older than `365` days are explicitly flagged as `Stale Historical Warning (>1 yr old)`.
- **Long-term climatology (27 records):** NASA POWER API v2 `2001–2020` 20-year annual mean gridded estimates (`0.5° × 0.625°`, ~55 km grid cell; `mm/day`, `deg C`, `%`). **Not a physical on-site gauge** and strictly separated from Singapore NEA `5-min` station rainfall (`mm`).
- **Modelled environmental indicator (10 unique HydroBASINS Level 6 polygons; 19/19 verified sites intersected):** Official **WRI Aqueduct 4.0** (`Aq40_Y2023D07M05.gdb`, `1979–2019` PCR-GLOBWB 2 baseline, July 2023 release).

## 2. Scientific Caution & Spatial Eligibility Thresholds
- **No Causal Attribution:** Regional rainfall, stream discharge, groundwater depth-to-water, and WRI Aqueduct 4.0 basin water-stress scores provide **spatial context only**. They do **not** prove data-center-caused groundwater depletion.
- **Singapore Aqueduct 4.0 Caveat:** WRI Aqueduct 4.0 scores Singapore (`pfaf_id=444055`) as `Low (<10%)` based on coarse HydroBASINS Level 6 runoff-withdrawal modeling, which does not capture Singapore's island-scale reliance on imported Johor water, NEWater reclamation, and desalination (PUB).
- **Parameter-Specific Spatial Thresholds (Replacing Arbitrary Universal Radii):**
  - **Groundwater (`USGS 72019`):** `<= 15 km` = Local Proxy (verify shared aquifer unit); `15–50 km` = Regional Context Only with explicit `DISTANT STATION WARNING` (e.g., Council Bluffs `41.54 km`, Mesa `36.83–37.16 km`, Pryor `33.74 km`); `> 50 km` = Excluded (`Unavailable locally`).
  - **Surface Water Discharge (`USGS 00060`):** `<= 25 km` = Watershed Context (verify same HUC-8 sub-basin); `25–50 km` = Regional Context Only with explicit `DISTANT STREAMGAGE WARNING` (e.g., Council Bluffs `36.81 km`); `> 50 km` = Excluded (`Unavailable locally` — removing the prior `148.02 km` `US-OR-02` match).
  - **Physical Weather Stations (`NEA`):** `<= 10 km` = Local Station; `10–25 km` = Regional Station Warning; `> 25 km` = Excluded.
  - **Gridded Climatology (`NASA POWER`):** Tagged strictly as gridded `~55 km` cell estimate, never an on-site physical measurement.
- **Original Unmatched Entity (`US-IA-02` Meta Altoona):** Previously unmatched among the 19 verified sites because it lies ~195 km east of the Council Bluffs query hub (outside the initial 150 km radius). It is now matched to its exact WRI Aqueduct 4.0 basin (`pfaf_id=742843`, `Low (<10%)`), while local USGS groundwater/streamgage and NASA POWER hub matches remain explicitly `Unavailable locally`.

## 3. Portals Requiring Manual Local Download (Still Pending Local Import)
Automated integration is **completed** for WRI Aqueduct 4.0, USGS, Singapore NEA, and NASA POWER. The following portals remain **PENDING manual local download and import** (no data fabricated; executable importer provided at `scripts/import_manual_gis_layers.py`):
- **ISRO Bhuvan** (`https://bhuvan.nrsc.gov.in/`): Interactive WMS/LULC/water-body portal.
- **CGWB & India-WRIS** (`https://cgwb.gov.in/`, `https://indiawris.gov.in/wris/`): Session/CAPTCHA-gated district/block groundwater portals for Thane/Raigad (Mumbai/Panvel) and Rangareddy (Hyderabad).
- **IMD** (`https://www.imdpune.gov.in/`): Gridded rainfall/temperature downloads.
- **Singapore PUB** (`https://www.pub.gov.sg/`): Municipal water demand/NEWater/reservoir statistics (not exposed via automated `data.gov.sg` real-time API).

## 4. Pending Verification Items (Explicitly Not Marked Passed)
- **Live Gemini API Generation:** PENDING (no `GEMINI_API_KEY` provisioned in sandbox; `deterministic_sqlite_fallback` mode verified live).
- **Interactive Browser UI Testing & Screenshots:** PENDING on local workstation (sandbox Chromium/Chrome blocked by container IPC `zygote GetTerminationStatus` / missing `/run/dbus/system_bus_socket`; `scripts/capture_ui_screenshots.py` provided).
- **Microphone STT & SpeechSynthesis Audio Playback:** PENDING on local workstation with audio hardware (explicit `Male Voice / Female Voice / Text Only` choice gate compiled and verified in React bundle).
- **Actual n8n Runtime Execution:** PENDING on local n8n server (workflow JSON schema and target FastAPI endpoint verified).
- **Manual Regional GIS Dataset Integration (India-WRIS, CGWB, IMD, ISRO Bhuvan, PUB):** PENDING local user download and `scripts/import_manual_gis_layers.py` execution.