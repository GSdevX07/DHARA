# Phase 22 — Local n8n Research Automation Documentation

Strictly local development setup. Never expose n8n or internal automation endpoints publicly.

## Architecture
Official public sources & Phase 21 community events -> n8n (`http://127.0.0.1:5678`) -> FastAPI internal endpoints (`X-Automation-Key`) -> SSRF-safe retrieval & validation -> staging DB (`data/automation/research_automation_v1.db`) -> private Admin Review (`/admin/contributions` -> Research Automation tab) -> **separate** approval (`approved_research_overlay` with `approval_status='approved'`) -> **explicit** human publication -> website & Gemini synchronization.

`India_Data_Center_Map_v8.db`, `sustainability_platform.db`, `calculation_engine_v4.py`, and `aec_pi_engine.py` are **never** written by any workflow.

## Installation & Environment
- **Method:** Local npm global installation (`n8n` v2.50.14 on Node.js v26.15.0)
- **User folder (persistent):** `%USERPROFILE%\.n8n\` (SQLite DB + encryption key in `config`)
- **Timezone:** `Asia/Kolkata`
- **Backend URL:** `http://127.0.0.1:8000`
- **Secrets (in gitignored `.env`, never in workflow JSONs or Git):**
  - `N8N_AUTOMATION_TOKEN` (used as `X-Automation-Key` between n8n and FastAPI)
  - `N8N_ENCRYPTION_KEY` (only applied if `~/.n8n/config` does not already exist)
  - `GEMINI_API_KEY` (reused from backend `.env`)

## Starting and Stopping n8n
```powershell
# Start locally (http://127.0.0.1:5678)
powershell -ExecutionPolicy Bypass -File phase22_n8n\start_n8n.ps1

# Stop cleanly
powershell -ExecutionPolicy Bypass -File phase22_n8n\stop_n8n.ps1
```

## Implemented Workflows (All 12 Imported, Inactive by Default)
| Code | Export File | Default Schedule (IST) | Purpose |
|---|---|---|---|
| A | `01_workflow_a_discover_new_data_centers.json` | Daily 02:00 | Checks permitted discovery directories (respects robots.txt; never bypasses paywalls/bots) |
| B | `02_workflow_b_existing_facility_monitoring.json` | Weekly Sun 03:00 | Checks documented V8 facility source URLs for content-hash changes |
| C | `03_workflow_c_recover_missing_parameters.json` | Weekly Mon 04:00 | Scans V8 input availability matrix gaps (`operational_it_mw`) without fabricating values |
| D | `04_workflow_d_community_contribution_processing.json` | Every 15 min | Processes Phase 21 `n8n_integration_events` with URL/injection checks; no auto-approval or emails |
| E | `05_workflow_e_scientific_source_verification.json` | On demand / Webhook | Reusable SSRF-safe source verifier (`verify-research-source`) |
| F | `06_workflow_f_cgwb_groundwater_monitoring.json` | Monthly 1st 05:00 | Monitors CGWB portal availability; preserves historical years |
| G | `07_workflow_g_climate_rainfall_monitoring.json` | Monthly 2nd 05:00 | Checks NASA POWER climatology API & IMD portal (keeps reanalysis vs station distinct) |
| H | `08_workflow_h_electricity_carbon_monitoring.json` | Monthly 3rd 05:00 | Monitors CEA portal; preserves factor definitions and island restrictions |
| I | `09_workflow_i_scientific_literature_monitoring.json` | Weekly Wed 04:00 | Queries live OpenAlex & Crossref APIs with DOI/title deduplication |
| J | `10_workflow_j_research_data_quality_audit.json` | Weekly Sat 02:30 | Audits V8 DB for duplicates, `operational_it_mw=0`, missing sources, restricted coords |
| K | `11_workflow_k_database_backup_recovery.json` | Daily 01:30 | SQLite-safe `Connection.backup()` + workflow JSONs + SHA-256 + isolated restore verify |
| L | `12_workflow_l_weekly_research_summary.json` | Weekly Sun 09:00 | Generates admin-only weekly research summary |

## Security & Governance Limits
- Scheduled triggers remain **disabled/inactive** in n8n until individually tested and explicitly enabled by the administrator.
- External directory sites may block automated HTTP requests or require login/licensing; blocked sites are logged honestly and never bypassed.
- Backups exclude `.env` and API keys.
- All workflow JSON exports contain zero hardcoded credentials.
- No emails, RTI requests, or public deployments are performed.

## Backup & Restoration
Workflow K creates versioned folders under `data/automation/backups/backup_YYYYMMDD_HHMMSS/` containing:
- `community_contributions_v1.db` (SQLite online backup)
- `research_automation_v1.db` (SQLite online backup)
- `workflows/*.json` (credential-free exports)
- `SHA256_manifest.json`

Retains the latest 14 backups by default (`AUTOMATION_BACKUP_RETENTION`). Every backup runs an isolated temporary restore and `PRAGMA integrity_check`.
