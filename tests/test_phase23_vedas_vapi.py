"""
Phase 23 Final — Official VEDAS VAPI v0.3 Integration Acceptance Tests
======================================================================
Covers SDK request construction, service-name aliasing, YYYYMMDD validation,
lon/lat ordering, polygon closure, AEQD geodesic polygon construction,
NDVI/NDMI value & nodata validation, forecast vs observation classification,
credential isolation, pricing & licensing enforcement, and Gemini registration.
"""

from __future__ import annotations

import hashlib
import os
import unittest
from pathlib import Path
from unittest.mock import patch

from backend import gemini_chat_router as gcr
from backend import satellite_license_registry as lic
from backend import vedas_client as ved

BASE_DIR = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE_DIR / "data" / "private_research" / "India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE_DIR / "backend" / "calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE_DIR / "backend" / "aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase23VedasVapiTests(unittest.TestCase):
    def test_01_sdk_metadata_and_service_name_aliases(self):
        self.assertEqual(ved.VAPI_SDK_VERSION, "0.3")
        self.assertEqual(ved.VAPI_SDK_SHA256, "cdc0c78853ea2477c4093e072d3c535b45613dbff1290fb5d8cec5c9a6281f07")
        self.assertEqual(ved.resolve_service_name("sentinel2_ndvi"), "NDVI")
        self.assertEqual(ved.resolve_service_name("NDVI"), "NDVI")
        self.assertEqual(ved.resolve_service_name("sentinel2_NDMI_CLOUD_MASK"), "NDMI")
        self.assertEqual(ved.resolve_service_name("modis_ndvi"), "modis_ndvi")
        self.assertIsNone(ved.resolve_service_name("nonexistent_layer"))

    def test_02_point_request_construction_and_validation(self):
        url, pl = ved.build_vapi_chart_request(78.4867, 17.3850, "sentinel2_NDVI", "20241001", "20250331", key="DUMMY_TEST_KEY")
        self.assertIn("https://vedas.sac.gov.in/vapi/ridam_server3/info/?X-API-KEY=DUMMY_TEST_KEY", url)
        self.assertEqual(pl["layer"], "T5S1I1")
        self.assertEqual(pl["args"]["dataset_id"], "T3S1P1")
        self.assertEqual(pl["args"]["lon"], 78.4867)
        self.assertEqual(pl["args"]["lat"], 17.385)
        self.assertFalse(pl["args"]["composite"])

        # Reversed lat,lon MUST be rejected (17.385 is not an Indian longitude!)
        with self.assertRaises(ValueError):
            ved.build_vapi_chart_request(17.3850, 78.4867, "NDVI", "20241001", "20250331", key="K")
        # Invalid date format / inverted range rejected
        with self.assertRaises(ValueError):
            ved.build_vapi_chart_request(78.4867, 17.3850, "NDVI", "2025-01-01", "20250331", key="K")
        with self.assertRaises(ValueError):
            ved.build_vapi_chart_request(78.4867, 17.3850, "NDVI", "20250331", "20241001", key="K")

    def test_03_polygon_closure_and_geodesic_buffer_construction(self):
        poly5 = ved.build_geodesic_polygon(17.3850, 78.4867, 5.0)
        poly10 = ved.build_geodesic_polygon(17.3850, 78.4867, 10.0)
        self.assertEqual(poly5[0], poly5[-1])
        self.assertEqual(len(poly5), 17)
        url, pl = ved.build_vapi_polygon_request(poly10, "NDMI", "20241001", "20241130", key="DUMMY")
        self.assertIn("ridam_server3/info/", url)
        self.assertEqual(pl["layer"], "T5S1I2")
        self.assertEqual(pl["args"]["dataset_id"], "T3S6P1")
        self.assertEqual(pl["args"]["interval"], 10)
        self.assertEqual(pl["args"]["merge_method"], "max")

        # Unclosed polygon rejected
        with self.assertRaises(ValueError):
            ved.build_vapi_polygon_request(poly5[:-1], "NDVI", "20241001", "20241130", key="DUMMY")
        # Unsupported polygon dataset (WRF) rejected
        with self.assertRaises(ValueError):
            ved.build_vapi_polygon_request(poly5, "WRF", "20241001", "20241130", key="DUMMY")

    def test_04_ndvi_ndmi_value_and_forecast_classification(self):
        self.assertEqual(ved.validate_index_value(0.45, index_name="NDVI")["scale"], "physical_normalized")
        self.assertFalse(ved.validate_index_value(145, index_name="NDVI")["valid"])
        self.assertEqual(ved.validate_index_value(145, index_name="NDVI")["scale"], "byte_scaled_unverified_divisor")
        self.assertIsNone(ved.validate_index_value(145, index_name="NDVI")["value"])
        self.assertFalse(ved.validate_index_value(None)["valid"])
        self.assertFalse(ved.validate_index_value(-9999.0)["valid"])
        self.assertFalse(ved.validate_index_value(500.0)["valid"])
        self.assertEqual(ved.VAPI_SERVICE_CATALOG["WRF"]["kind"], "forecast")
        self.assertEqual(ved.VAPI_SERVICE_CATALOG["TEMPERATURE_FORECAST"]["kind"], "forecast")
        self.assertEqual(ved.VAPI_SERVICE_CATALOG["NDVI"]["kind"], "historical_observation")

    def test_05_credential_isolation_and_pricing_enforcement(self):
        # Pricing gate strictly blocks DS-10 numerical retrieval under ₹0.00 policy
        ok_ds, msg = lic.check_dataset_action_allowed("DS-10", "numerical_analysis")
        self.assertFalse(ok_ds)
        self.assertIn("PRICING_UNCONFIRMED", msg)
        with patch.dict(os.environ, {"VEDAS_API_KEY": "bad key with space"}):
            st = ved.get_vedas_status()
            self.assertFalse(st["credential_format_valid"])
            self.assertEqual(st["service_status"], "invalid_api_key_format")
            self.assertNotIn("bad key with space", str(st))
            r = ved.get_vapi_chart_data(78.4867, 17.3850, "NDVI", "20241001", "20241130")
            self.assertFalse(r["ok"])
            self.assertEqual(r["classification"], "pricing_restriction")

    def test_06_new_water_resource_gemini_tool_registered(self):
        self.assertIn("get_water_resource_observations", gcr.TOOL_DISPATCH)
        self.assertTrue(any(d["name"] == "get_water_resource_observations" for d in gcr.GEMINI_FUNCTION_DECLARATIONS))
        self.assertEqual(len(gcr.TOOL_DISPATCH), 25)

    def test_07_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            self.assertEqual(hashlib.sha256(p.read_bytes()).hexdigest(), expected)


if __name__ == "__main__":
    unittest.main(verbosity=2)
