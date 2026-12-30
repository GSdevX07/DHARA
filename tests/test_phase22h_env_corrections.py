"""
Phase 22H — Final Environmental Data Corrections Focused Tests
Covers:
  1. NASA POWER ANN separation & 12 monthly observation preservation (NEVER averages ANN into months)
     + sentinel (-999.0) & non-finite exclusion + day-weighted annual mean.
  2. Complete metadata preservation (units, dataset_version, coordinates, actual date range).
  3. Scientific identity deduplication: identical observations deduplicate; revised values
     and new reporting periods produce DISTINCT dedup keys.
  4. Baseline comparison across all required classifications:
     existing_observation, revised_observation, new_reporting_period,
     newly_discovered_observation, conflicting_observation, incomplete_metadata, announcement_only.
  5. CSV unified metadata mapping (row & raw_row) + reject generic 'climatology' period.
  6. Complete valid stored JSON in validation_findings (zero truncation).
"""

from __future__ import annotations

import json
import math
import shutil
import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import automation_router as auto_r
from backend import environmental_ingestion as env_ing

NASA_SAMPLE = {
    "header": {
        "api": {"version": "v2.10.2", "name": "POWER Climatology API"},
        "sources": ["MERRA2", "POWER"],
        "fill_value": -999.0,
        "range": "25-year Meteorological and Solar Monthly & Annual Climatologies (January 2001 - December 2025)",
    },
    "geometry": {"type": "Point", "coordinates": [78.487, 17.385, 494.59]},
    "parameters": {
        "T2M": {"units": "C", "longname": "Temperature at 2 Meters"},
        "RH2M": {"units": "%", "longname": "Relative Humidity at 2 Meters"},
    },
    "properties": {
        "parameter": {
            "T2M": {
                "JAN": 21.61, "FEB": 24.85, "MAR": 28.67, "APR": 31.73,
                "MAY": 33.30, "JUN": 28.84, "JUL": 26.52, "AUG": 25.53,
                "SEP": 25.18, "OCT": 24.08, "NOV": 22.07, "DEC": 20.76,
                "ANN": 26.10,
            },
            "RH2M": {
                "JAN": 53.0, "FEB": 44.0, "MAR": -999.0, "APR": 38.2,
                "MAY": 42.1, "JUN": 66.5, "JUL": 78.2, "AUG": 80.3,
                "SEP": 79.4, "OCT": 72.0, "NOV": 66.1, "DEC": 62.4,
                "ANN": 60.3,
            },
        }
    },
}


class Phase22HEnvCorrectionsTests(unittest.TestCase):
    def test_01_nasa_power_separates_ann_preserves_12_months_and_metadata(self):
        obs_list = env_ing.parse_json_observations(
            json.dumps(NASA_SAMPLE).encode("utf-8"),
            source_name="NASA POWER Climatology API",
            source_url="https://power.larc.nasa.gov/api/temporal/climatology/point",
            domain="climate",
        )
        self.assertEqual(len(obs_list), 2)
        t2m = next(o for o in obs_list if o["parameter"] == "T2M")
        self.assertEqual(t2m["monthly_count"], 12)
        self.assertEqual(len(t2m["monthly_observations"]), 12)
        self.assertNotIn("ANN", t2m["monthly_observations"])
        self.assertEqual(t2m["official_annual_value"], 26.1)
        self.assertEqual(t2m["unit"], "C")
        self.assertEqual(t2m["dataset_version"], "v2.10.2")
        self.assertEqual(t2m["coordinates"], {"lon": 78.487, "lat": 17.385, "elev_m": 494.59})
        self.assertIn("January 2001 - December 2025", t2m["reporting_period"])
        self.assertEqual(t2m["observation_basis"], "reanalysis")
        self.assertIsNotNone(t2m["derived_day_weighted_annual_mean"])
        # Confirm ANN was NOT mixed into the derived weighted mean (verify exact formula!)
        weights = env_ing.MONTH_DAY_WEIGHTS
        expected_w = round(sum(NASA_SAMPLE["properties"]["parameter"]["T2M"][m] * weights[m] for m in env_ing.MONTH_KEYS) / sum(weights.values()), 4)
        self.assertEqual(t2m["derived_day_weighted_annual_mean"], expected_w)

        # RH2M has one -999.0 fill_value sentinel -> must be excluded (11 months, weighted mean None!)
        rh = next(o for o in obs_list if o["parameter"] == "RH2M")
        self.assertEqual(rh["monthly_count"], 11)
        self.assertEqual(rh["excluded_sentinels_count"], 1)
        self.assertNotIn("MAR", rh["monthly_observations"])
        self.assertIsNone(rh["derived_day_weighted_annual_mean"])
        self.assertEqual(rh["official_annual_value"], 60.3)

    def test_02_scientific_dedup_key_identical_vs_revised_vs_new_period(self):
        base_obs = {
            "dataset_id": "NASA_POWER_CLIMATOLOGY",
            "geographic_boundary": "point(17.385,78.487)",
            "parameter": "T2M",
            "unit": "C",
            "reporting_period": "2001-2025",
            "dataset_version": "v2.10.2",
            "official_annual_value": 26.1,
            "monthly_observations": {"JAN": 21.61},
        }
        k_same = env_ing.build_observation_dedup_key(dict(base_obs))
        k_base = env_ing.build_observation_dedup_key(base_obs)
        k_revised = env_ing.build_observation_dedup_key({**base_obs, "official_annual_value": 26.4})
        k_new_period = env_ing.build_observation_dedup_key({**base_obs, "reporting_period": "2002-2026"})
        k_new_ver = env_ing.build_observation_dedup_key({**base_obs, "dataset_version": "v2.11.0"})

        self.assertEqual(k_base, k_same, "Identical observations MUST deduplicate cleanly")
        self.assertNotEqual(k_base, k_revised, "Revised value MUST NOT be silently ignored")
        self.assertNotEqual(k_base, k_new_period, "New reporting period MUST NOT be silently ignored")
        self.assertNotEqual(k_base, k_new_ver, "New dataset version MUST NOT be silently ignored")

    def test_03_baseline_comparison_all_classifications(self):
        baseline = [{
            "parameter": "T2M", "unit": "C", "reporting_period": "2001-2025",
            "geographic_boundary": "point(17.385,78.487)", "value": 26.1,
        }]
        obs_base = {
            "classification": "dataset_observation", "parameter": "T2M", "unit": "C",
            "reporting_period": "2001-2025", "geographic_boundary": "point(17.385,78.487)", "observed_value": 26.1,
        }
        self.assertEqual(env_ing.compare_observation_to_baseline(obs_base, baseline)["comparison_status"], "existing_observation")
        self.assertEqual(env_ing.compare_observation_to_baseline({**obs_base, "observed_value": 26.9}, baseline)["comparison_status"], "revised_observation")
        self.assertEqual(env_ing.compare_observation_to_baseline({**obs_base, "reporting_period": "2002-2026"}, baseline)["comparison_status"], "new_reporting_period")
        self.assertEqual(env_ing.compare_observation_to_baseline({**obs_base, "parameter": "WS10M"}, baseline)["comparison_status"], "newly_discovered_observation")
        self.assertEqual(env_ing.compare_observation_to_baseline({**obs_base, "unit": "K"}, baseline)["comparison_status"], "conflicting_observation")
        self.assertEqual(env_ing.compare_observation_to_baseline(obs_base, baseline, metadata_valid=False)["comparison_status"], "incomplete_metadata")
        self.assertEqual(env_ing.compare_observation_to_baseline({"classification": "announcement"}, baseline)["comparison_status"], "announcement_only")

    def test_04_csv_unified_metadata_and_reject_generic_climatology(self):
        csv_bytes = b"state_ut,district,assessment_year,category,unit,total_extraction,extractable_resource,stage_pct\nTelangana,Rangareddy,2025,Safe,ham,120.5,200.0,60.25\n"
        obs = env_ing.parse_csv_observations(csv_bytes, source_name="CGWB CSV", source_url="https://cgwb.gov.in/test.csv", domain="groundwater")
        self.assertEqual(len(obs), 1)
        self.assertEqual(obs[0]["row"], obs[0]["raw_row"])
        self.assertEqual(obs[0]["state_ut"], "Telangana")
        self.assertEqual(obs[0]["district"], "Rangareddy")
        self.assertEqual(obs[0]["reporting_period"], "2025")
        self.assertEqual(obs[0]["unit"], "ham")

        bad_clim = env_ing.validate_climate_observation({
            "location": "point(17.385,78.487)", "period": "climatology", "parameter": "T2M",
            "unit": "C", "dataset_version": "v2.10.2", "observation_basis": "reanalysis",
            "source_url": "https://power.larc.nasa.gov/",
        })
        self.assertFalse(bad_clim["valid_for_staging"], "Generic 'climatology' MUST NOT pass climate metadata validation")

    def test_05_workflow_stores_valid_complete_json_and_deduplicates_reruns(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22h_envcorr_"))
        try:
            conn = sqlite3.connect(str(tmpdir / "a.db"))
            conn.row_factory = sqlite3.Row
            conn.executescript("""
                CREATE TABLE source_registry(source_key TEXT PRIMARY KEY, name TEXT, url TEXT, last_checked_at TEXT, last_status_code INTEGER);
                CREATE TABLE source_retrieval_history(id INTEGER PRIMARY KEY AUTOINCREMENT, source_key TEXT, url TEXT, http_status INTEGER, accessible INTEGER, content_hash TEXT, etag TEXT, size_bytes INTEGER, classification TEXT, error_message TEXT, retrieved_at TEXT);
                CREATE TABLE validation_findings(id INTEGER PRIMARY KEY AUTOINCREMENT, dedup_key TEXT UNIQUE, workflow_code TEXT, severity TEXT, finding_type TEXT, target_ref TEXT, message TEXT, details_json TEXT, status TEXT, created_at TEXT);
                CREATE TABLE research_activity_log(id INTEGER PRIMARY KEY AUTOINCREMENT, execution_id INTEGER, workflow_code TEXT NOT NULL, objective TEXT NOT NULL, facilities_json TEXT, parameters_json TEXT, queries_json TEXT, sources_retrieved INTEGER NOT NULL DEFAULT 0, sources_unavailable INTEGER NOT NULL DEFAULT 0, gemini_model TEXT, gemini_calls INTEGER NOT NULL DEFAULT 0, observations_extracted INTEGER NOT NULL DEFAULT 0, genuinely_new_count INTEGER NOT NULL DEFAULT 0, duplicate_or_no_change_count INTEGER NOT NULL DEFAULT 0, conflicts_count INTEGER NOT NULL DEFAULT 0, no_result_attempts INTEGER NOT NULL DEFAULT 0, duration_ms INTEGER NOT NULL DEFAULT 0, summary_note TEXT, created_at TEXT NOT NULL, existing_count INTEGER NOT NULL DEFAULT 0, incomplete_metadata_count INTEGER NOT NULL DEFAULT 0, unsupported_or_unresolved_count INTEGER NOT NULL DEFAULT 0, inserted_db_count INTEGER NOT NULL DEFAULT 0, deduped_db_count INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE automation_errors(id INTEGER PRIMARY KEY AUTOINCREMENT, workflow_code TEXT NOT NULL, execution_id INTEGER, error_type TEXT NOT NULL, message TEXT NOT NULL, retry_count INTEGER NOT NULL DEFAULT 0, resolved INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
                INSERT INTO source_registry VALUES ('env_nasa_power', 'NASA POWER Climatology API', 'https://power.larc.nasa.gov/api/temporal/climatology/point', NULL, NULL);
            """)
            parsed_obs = env_ing.parse_json_observations(
                json.dumps(NASA_SAMPLE).encode("utf-8"),
                source_name="NASA POWER Climatology API",
                source_url="https://power.larc.nasa.gov/api/temporal/climatology/point",
                domain="climate",
            )
            fake_ing = {"ok": True, "http_status": 200, "classification": "dataset_observations_staged", "bytes_read": 2048, "observations": parsed_obs, "error": None}
            with patch.object(env_ing, "fetch_and_ingest_environmental_source", return_value=fake_ing), \
                 patch.object(auto_r.re_eng, "search_google_news_rss", return_value={"ok": True, "results": []}):
                r1 = auto_r._run_env_portal_check(conn, "G", 1, ("env_nasa_power",), "Run 1")
                r2 = auto_r._run_env_portal_check(conn, "G", 2, ("env_nasa_power",), "Run 2 (idempotent)")

            self.assertEqual(r1["summary"]["dataset_observations_inserted"], 2)
            self.assertEqual(r2["summary"]["dataset_observations_inserted"], 0)
            self.assertEqual(r2["summary"]["dataset_observations_deduped"], 2)

            rows = conn.execute("SELECT details_json FROM validation_findings").fetchall()
            self.assertEqual(len(rows), 2)
            for row in rows:
                obj = json.loads(row["details_json"])  # MUST parse cleanly as complete valid JSON!
                self.assertIn("monthly_observations", obj)
                self.assertIn("official_annual_value", obj)
                self.assertIn("baseline_comparison", obj)
                self.assertEqual(obj["dataset_version"], "v2.10.2")
            conn.close()
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
