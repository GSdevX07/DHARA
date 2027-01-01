# V1.8 International Holdout Benchmark (Reproducibility Bundle)

This folder contains the standalone, standard-library Python reproducibility bundle for the DHARA / AEC-PI V1.8 international holdout benchmark (All-10, Clean-9, OVH-8, and Europe-6 subsets, plus numerator and archetype ablations).

## Contents

- `reproduce_holdout_v1_8.py` — Standalone Python runner (standard library only; no `pip install` required).
- `era5_holdout_cache.json` — Cached FY25 hourly ERA5 weather series (`2024-09-01` to `2025-08-31`, UTC) for all 10 benchmark sites (`NREL_ESIF`, `OVH_RBX`, `OVH_GRA`, `OVH_SBG`, `OVH_ERI`, `OVH_LIM`, `OVH_WAW`, `OVH_VIN`, `OVH_HIL`, `OVH_BHS`). Canonical JSON SHA-256 prefix: `c12760bd183bd35f`.
- `holdout_results_v1_8.json` — Saved output from running the script against `era5_holdout_cache.json`.

## How to Run

From inside this directory:

```bash
python reproduce_holdout_v1_8.py
```

When `era5_holdout_cache.json` is present in the working directory, the script runs completely offline and writes `holdout_results_v1_8.json`.

## Data Sources

- **Meteorology:** Open-Meteo Historical Weather API (ERA5 reanalysis, hourly `temperature_2m`, `relative_humidity_2m`, and `surface_pressure`, `2024-09-01` to `2025-08-31`, UTC).
- **Benchmark observations:** Public FY2025 site KPI disclosures for OVHcloud (9 campuses) and NREL ESIF (`NREL/TP-2C00-72196`, Golden, CO — audited and purged from untouched holdout claims due to prior V1.4 appearance).

## Scope & Known Exclusions

- This private release contains the DHARA application codebase, tests, and this holdout reproducibility bundle.
- **Not included yet:** Full research SQLite databases (`*.db`), restricted remote-sensing rasters (`*.tif`, `*.nc`), private `.env` secrets, and some v7 manuscript figures and inventory files (only `scripts/phase9_figures_and_excel.py` is currently in this repo).
- **Parameter note:** The embedded `FROZEN_ARCHITECTURES` dictionary in `reproduce_holdout_v1_8.py` shares the same activation temperatures (`t_c = 10.0 / 16.0 / 24.0 / 27.0 / 50.0 °C`) as `dynamic_cooling_v1_8.py`, with minor documented differences on secondary constants (`k`, `t_on`, `t_full`, `rh_cut`, `coc`, `w_nc`, `d_frac`).
