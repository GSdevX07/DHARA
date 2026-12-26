# Data Center Resource Depletion & Sustainability Platform (Phase 4 Final)

An evidence-grounded full-stack GIS, provenance, comparison, and sustainability analysis platform built on the **frozen v4 research baseline** (`29` entity records, `24` unique physical/regional entities, `110` measurement-level provenance rows, `5` documented US community concerns) integrated with **109 classified environmental records** (`36` Singapore NEA real-time weather observations, `36` USGS historical groundwater/streamgage observations, `27` NASA POWER `2001–2020` gridded climatology estimates, and `10` WRI Aqueduct 4.0 HydroBASINS Level 6 modelled basins covering **19/19 verified sites**) and **97 spatial matches** using parameter-specific **screening criteria** (where aquifer or watershed compatibility has not yet been independently established).

## Prerequisites
- **Python 3.11+** (`python` on Windows / `python3` on Linux & macOS)
- **Node.js 18+** & **npm 9+**

---

## Option A: Windows PowerShell Installation & Startup

### 1. Create Environment File & Virtual Environment
```powershell
cd dc_sustainability_platform
Copy-Item .env.example .env
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```
Edit `.env` in Notepad or VS Code:
- `GEMINI_API_KEY` *(optional)*: Set to enable **Live Gemini API Mode** on the backend. Leave blank for **Deterministic SQLite Fallback Mode**.
- `INGEST_API_KEY`: Shared secret header (`X-Ingest-Key`) required by `POST /api/environmental/ingest` and n8n.
- `ALLOWED_ORIGINS`: Defaults to `http://localhost:5173,http://127.0.0.1:5173`.

### 2. Start Backend (FastAPI on Port 8000 — Terminal 1)
```powershell
cd dc_sustainability_platform
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "backend;."
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Start Frontend (React + Vite on Port 5173 — Terminal 2)
```powershell
cd dc_sustainability_platform\frontend
npm ci
npm run dev
```
Open `http://127.0.0.1:5173` in Chrome, Edge, or Firefox.

### 4. Run Automated Tests (32 Tests — PowerShell)
```powershell
cd dc_sustainability_platform
.\.venv\Scripts\Activate.ps1
$env:PYTHONPATH = "backend;."
python -m unittest -v backend/tests/test_calculation_engine_v4.py
python -m unittest -v backend/tests/test_api_e2e.py
```

---

## Option B: Linux / macOS Installation & Startup

### 1. Create Environment File & Virtual Environment
```bash
cd dc_sustainability_platform
cp .env.example .env
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Start Backend (FastAPI on Port 8000 — Terminal 1)
```bash
PYTHONPATH=backend:. python3 -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### 3. Start Frontend (React + Vite on Port 5173 — Terminal 2)
```bash
cd frontend
npm ci
npm run dev
```
Open `http://127.0.0.1:5173` in Chrome, Edge, or Firefox.

### 4. Run Automated Tests (32 Tests — Linux / macOS)
```bash
PYTHONPATH=backend:. python3 -m unittest -v backend/tests/test_calculation_engine_v4.py
PYTHONPATH=backend:. python3 -m unittest -v backend/tests/test_api_e2e.py
```

---

## Live Environmental Refresh, Manual GIS Import, Screenshots & n8n
- **Refresh Automated Environmental Sources (USGS + Singapore NEA + NASA POWER):**
  ```bash
  python3 scripts/fetch_live_gis_and_env.py
  ```
- **Import Manually Downloaded Regional CSVs (CGWB, India-WRIS, IMD, Singapore PUB):**
  ```bash
  python3 scripts/import_manual_gis_layers.py --csv path/to/data.csv --source "CGWB India" --category Groundwater --obs-type "Historical observation" --unit "m bgl"
  ```
- **Capture Local UI Screenshots (requires local Chrome/Chromium):**
  ```bash
  python3 scripts/capture_ui_screenshots.py
  ```
- **n8n Workflow:** Import `workflows/n8n_usgs_nea_ingestion_workflow.json` into your local n8n instance and configure the `X-Ingest-Key` header to match `INGEST_API_KEY` in `.env`.

## Scientific Integrity & Pending Local Verification
- Regional rainfall, stream discharge, groundwater depth-to-water, and WRI Aqueduct 4.0 water stress provide **spatial context only** and do **not** prove data-center-caused groundwater depletion.
- Spatial distance cutoffs (`15 km` groundwater, `25 km` streamgage, `10 km` physical weather station) are **screening criteria** where local aquifer or watershed compatibility has not been independently established.
- Pending local verification items: Live Gemini API generation (with your own `GEMINI_API_KEY`), interactive browser UI testing, microphone STT & speech synthesis playback, local n8n server execution, and manual download/import of India-WRIS / CGWB / IMD / ISRO Bhuvan / Singapore PUB datasets.
