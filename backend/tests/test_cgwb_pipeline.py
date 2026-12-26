"""
Automated Unit Tests for CGWB Groundwater Processing Pipeline (Phase 7)
Covers extraction, district alias mapping, ISO date handling, m bgl unit rules,
duplicates & zero-reading retention, coordinate validation, location matching,
and OLS / Theil-Sen trend calculations.
"""

from __future__ import annotations

import logging
import sys
import unittest
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[2] / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import process_cgwb_groundwater as cgwb  # noqa: E402


class TestCgwbPipeline(unittest.TestCase):
    def setUp(self) -> None:
        self.logger = logging.getLogger("test_cgwb")
        self.logger.addHandler(logging.NullHandler())

    def test_01_district_aliases_and_no_improper_merging(self) -> None:
        self.assertEqual(cgwb.normalize_district("Rangareddy"), "Ranga Reddy")
        self.assertEqual(cgwb.normalize_district("Kanchipuram"), "Kancheepuram")
        self.assertEqual(cgwb.normalize_district("Gautam Budh Nagar"), "Gautam Buddha Nagar")
        # Distinct admin districts must NEVER merge
        self.assertNotEqual(cgwb.normalize_district("Mumbai"), cgwb.normalize_district("Mumbai Suburban"))
        self.assertNotEqual(cgwb.normalize_district("Chennai"), cgwb.normalize_district("Chengalpattu"))

    def test_02_date_handling_iso_and_missing(self) -> None:
        self.assertEqual(cgwb.parse_iso_date("30-05-25"), "2025-05-30")
        self.assertEqual(cgwb.parse_iso_date("10-01-2025"), "2025-01-10")
        self.assertEqual(cgwb.parse_iso_date("2023-11-10 00:00:00"), "2023-11-10")
        self.assertIsNone(cgwb.parse_iso_date("NA"))
        self.assertIsNone(cgwb.parse_iso_date(None))
        self.assertIsNone(cgwb.parse_iso_date("99-99-99"))

    def test_03_unit_and_missing_value_never_zero(self) -> None:
        self.assertEqual(cgwb.parse_depth_m_bgl("7.56", unit_confirmed=True), 7.56)
        self.assertEqual(cgwb.parse_depth_m_bgl(0, unit_confirmed=True), 0.0)
        self.assertIsNone(cgwb.parse_depth_m_bgl("", unit_confirmed=True))
        self.assertIsNone(cgwb.parse_depth_m_bgl("NA", unit_confirmed=True))
        self.assertIsNone(cgwb.parse_depth_m_bgl(None, unit_confirmed=True))
        self.assertIsNone(cgwb.parse_depth_m_bgl("7.56", unit_confirmed=False))

    def test_04_coordinate_validation(self) -> None:
        lat, lon, miss, inv = cgwb.validate_coordinates(17.38875, 78.51809)
        self.assertEqual((lat, lon, miss, inv), (17.38875, 78.51809, False, False))
        self.assertEqual(cgwb.validate_coordinates(None, 78.5)[2:], (True, False))
        self.assertEqual(cgwb.validate_coordinates(0.0, 0.0)[2:], (False, True))
        self.assertEqual(cgwb.validate_coordinates(55.0, 78.5)[2:], (False, True))  # Outside India

    def test_05_validation_retains_duplicates_zeros_and_outliers(self) -> None:
        sample = [
            {
                "observation_uid": "U1", "season": "Pre-monsoon", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "Amberpet",
                "village": "Malakpet", "latitude": 17.37168, "longitude": 78.49473,
                "observation_date": "2024-05-24", "observation_year": 2024,
                "depth_to_water_m_bgl": 7.5, "original_row_reference": "r1",
                "_missing_coord": False, "_invalid_coord": False, "_invalid_date": False,
                "_non_numeric_depth": False, "_missing_depth": False,
            },
            # Exact duplicate of U1
            {
                "observation_uid": "U2", "season": "Pre-monsoon", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "Amberpet",
                "village": "Malakpet", "latitude": 17.37168, "longitude": 78.49473,
                "observation_date": "2024-05-24", "observation_year": 2024,
                "depth_to_water_m_bgl": 7.5, "original_row_reference": "r2",
                "_missing_coord": False, "_invalid_coord": False, "_invalid_date": False,
                "_non_numeric_depth": False, "_missing_depth": False,
            },
            # Same coord & date, different depth + zero reading + different village name
            {
                "observation_uid": "U3", "season": "Pre-monsoon", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "Amberpet",
                "village": "Malakpet West", "latitude": 17.37168, "longitude": 78.49473,
                "observation_date": "2024-05-24", "observation_year": 2024,
                "depth_to_water_m_bgl": 0.0, "original_row_reference": "r3",
                "_missing_coord": False, "_invalid_coord": False, "_invalid_date": False,
                "_non_numeric_depth": False, "_missing_depth": False,
            },
            # Same village name, different coordinate, high outlier
            {
                "observation_uid": "U4", "season": "Pre-monsoon", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "Amberpet",
                "village": "Malakpet", "latitude": 17.38100, "longitude": 78.50100,
                "observation_date": "2025-05-24", "observation_year": 2025,
                "depth_to_water_m_bgl": 52.0, "original_row_reference": "r4",
                "_missing_coord": False, "_invalid_coord": False, "_invalid_date": False,
                "_non_numeric_depth": False, "_missing_depth": False,
            },
        ]
        res = cgwb.validate_and_flag_records(sample, self.logger)
        self.assertEqual(len(sample), 4)  # Never auto-deleted
        self.assertTrue(sample[0]["flag_exact_duplicate"])
        self.assertTrue(sample[1]["flag_exact_duplicate"])
        self.assertTrue(sample[2]["flag_possible_duplicate"])
        self.assertTrue(sample[2]["flag_zero_reading"])
        self.assertTrue(sample[2]["flag_same_coord_different_village"])
        self.assertTrue(sample[3]["flag_different_monitoring_location"])
        self.assertTrue(sample[3]["flag_suspected_outlier"])
        self.assertEqual(res["summary"]["flag_exact_duplicate"], 2)

    def test_06_location_matching_preserves_distinct_wells(self) -> None:
        rows = [
            {
                "observation_uid": "A1", "season": "January", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "B1",
                "village": "V1", "latitude": 17.37, "longitude": 78.49,
                "observation_date": "2020-01-10", "observation_year": 2020,
                "flag_same_coord_different_village": False, "flag_different_monitoring_location": True,
            },
            {
                "observation_uid": "A2", "season": "January", "state": "Telangana",
                "district": "Hyderabad", "canonical_district": "Hyderabad", "block": "B1",
                "village": "V1", "latitude": 17.372, "longitude": 78.49,
                "observation_date": "2021-01-10", "observation_year": 2021,
                "flag_same_coord_different_village": False, "flag_different_monitoring_location": True,
            },
        ]
        loc = cgwb.identify_monitoring_locations(rows, self.logger)
        self.assertEqual(len(loc["candidates"]), 2)  # Same village, ~222m apart -> kept distinct!
        self.assertIn("CGWB-LOC-000", loc["candidates"][0]["candidate_pair_matches"])

    def test_07_trend_calculation_ols_theil_sen_and_min_rule(self) -> None:
        # Too few observations -> Insufficient
        short = [("2021-05-15", 5.0), ("2022-05-15", 6.0), ("2023-05-15", 7.0)]
        t_short = cgwb.compute_trend_metrics(short)
        self.assertFalse(t_short["meets_min_data_rule"])
        self.assertEqual(t_short["trend_classification"], "Insufficient observations")
        self.assertIsNone(t_short["ols_slope_m_per_yr"])

        # Clear deepening trend: +0.5 m/yr over 6 years
        deepening = [
            ("2018-05-15", 5.0),
            ("2019-05-15", 5.5),
            ("2020-05-15", 6.0),
            ("2021-05-15", 6.5),
            ("2022-05-15", 7.0),
            ("2023-05-15", 7.5),
        ]
        t_deep = cgwb.compute_trend_metrics(deepening)
        self.assertTrue(t_deep["meets_min_data_rule"])
        self.assertAlmostEqual(t_deep["ols_slope_m_per_yr"], 0.5, places=2)
        self.assertAlmostEqual(t_deep["theil_sen_slope_m_per_yr"], 0.5, places=2)
        self.assertGreater(t_deep["r_squared"], 0.99)
        self.assertLess(t_deep["ols_p_value"], 0.001)
        self.assertEqual(t_deep["trend_classification"], "Groundwater depth increasing")

    def test_08_phase7_fastapi_cgwb_endpoints_and_centroid_exclusion(self) -> None:
        from fastapi.testclient import TestClient
        from backend.main import app

        client = TestClient(app)

        r_sum = client.get("/api/cgwb/summary")
        self.assertEqual(r_sum.status_code, 200)
        d_sum = r_sum.json()
        self.assertEqual(d_sum["total_observations"], 10943)
        self.assertEqual(d_sum["study_window_2016_2025"], 5044)
        self.assertEqual(d_sum["candidate_locations"], 358)

        r_tr = client.get("/api/cgwb/trends?district=Hyderabad&sufficient_only=true")
        self.assertEqual(r_tr.status_code, 200)
        self.assertGreater(r_tr.json()["total_matching"], 0)

        # Verified Indian facility (CtrlS Hyderabad) must return eligible CGWB matches
        r_hyd = client.get("/api/cgwb/spatial-matches/IN-TG-01")
        self.assertEqual(r_hyd.status_code, 200)
        d_hyd = r_hyd.json()
        self.assertTrue(d_hyd["eligible"])
        self.assertGreater(d_hyd["match_count"], 0)
        self.assertGreater(len(d_hyd["matches"][0]["observations"]), 0)

        # Approximate centroid (AWS Hyderabad Region) must be excluded
        r_cent = client.get("/api/cgwb/spatial-matches/IN-TG-02")
        self.assertEqual(r_cent.status_code, 200)
        self.assertFalse(r_cent.json()["eligible"])
        self.assertEqual(r_cent.json()["matches"], [])

        r_geo = client.get("/api/geojson/cgwb_groundwater_observations")
        self.assertEqual(r_geo.status_code, 200)
        self.assertEqual(len(r_geo.json()["features"]), 358)


if __name__ == "__main__":
    unittest.main()
