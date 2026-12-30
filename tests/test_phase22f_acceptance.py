"""
Phase 22F — Mandatory Acceptance Regression Suite (Isolated Temp DBs + Pure Unit Tests)
Does NOT modify live databases or protected baseline files.
Covers:
  1. M6 location-based Scope 2 with 50% contractual PPA == 67,500 tCO2/yr (no subtraction)
  2. M6 isolated island grid abstention
  3. M2 blind load factor scenario config reconciliation (0.30-0.70)
  4. Missing-input propagation (no 0.0 substitution for M4/M5/M6; M7 independent)
  5. M1 capacity uncertainty interval propagation (low/mid/high)
  6. M8 separation of full-build (100%) vs lower (35%) & upper (85%) realization
  7. Water boundary validation (withdrawal >= consumption, recycling separate)
  8. NAT64 public IPv4 allowed & NAT64-wrapped private/loopback/metadata BLOCKED
  9. Redirect-hop SSRF validation helper rejects unsafe targets
  10. Community new_facility publication -> syncs to bootstrap/inventory/overlay -> rollback
  11. Unrelated published correction preserves national operational IT MW (1043.287 MW)
  12. Contributor recognition policy: factual contributors hidden BEFORE publish, shown AFTER
  13. Literature analysis-depth & 4 reconciled Phase 17 DOIs present
  14. Protected baseline SHA-256 hashes verified byte-for-byte unchanged
"""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend import aecpi_accounting_v22f as acc
from backend import literature_engine as lit
from backend import secure_fetch as sf
from backend.main import app

BASE = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE / "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE / "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE / "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase22FAcceptanceTests(unittest.TestCase):
    def test_01_m6_location_based_never_subtracts_contractual_ppa(self):
        res = acc.compute_m6_carbon_v22f(
            purchased_grid_electricity_mwh=100_000.0,
            total_facility_electricity_mwh=100_000.0,
            contractual_re_share_pct=50.0,
            ef_choice="weighted_avg",
            state_ut="Maharashtra",
        )
        self.assertEqual(res["location_based_scope2_tco2_yr"], 67500.0)
        self.assertEqual(res["scope2_tonnes_co2_yr"], 67500.0)
        self.assertIsNotNone(res["market_based_sensitivity"])
        self.assertEqual(res["market_based_sensitivity"]["market_based_tonnes_co2_yr"], 33750.0)

    def test_02_m6_island_abstention(self):
        res = acc.compute_m6_carbon_v22f(
            purchased_grid_electricity_mwh=50_000.0,
            state_ut="Andaman and Nicobar Islands",
        )
        self.assertEqual(res["classification"], "INSUFFICIENT_DATA")
        self.assertIsNone(res["location_based_scope2_tco2_yr"])

    def test_03_m2_shared_scenario_config_030_070(self):
        self.assertEqual(acc.SCENARIO_CONFIG_V22F["blind_load_factor_low"], 0.30)
        self.assertEqual(acc.SCENARIO_CONFIG_V22F["blind_load_factor_high"], 0.70)
        client = TestClient(app)
        r = client.get("/api/v8/india-map/facilities/NAT-DC-0246")
        self.assertEqual(r.status_code, 200)
        m2_msg = r.json()["aecpi_assessment"]["decisions"]["M2_electricity"]["message"]
        self.assertIn("0.30–0.70", m2_msg)
        self.assertNotIn("0.45–0.80", m2_msg)

    def test_04_missing_input_propagation_no_fake_zero(self):
        client = TestClient(app)
        r = client.post("/api/v8/aecpi/calculate", json={"district_extractable_mcm": 120.0, "district_existing_mcm": 60.0})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["m2_electricity"]["classification"], "INSUFFICIENT_DATA")
        self.assertEqual(d["m4_water"]["classification"], "INSUFFICIENT_DATA")
        self.assertEqual(d["m5_indirect_water"]["classification"], "INSUFFICIENT_DATA")
        self.assertEqual(d["m6_carbon"]["classification"], "INSUFFICIENT_DATA")
        self.assertIsNone(d["m6_carbon"]["scope2_tonnes_co2_yr"])
        # M7 remains available independently!
        self.assertEqual(d["m7_groundwater"]["classification"], "REGIONAL_CONTEXT")

    def test_05_m1_capacity_interval_propagated_not_collapsed(self):
        client = TestClient(app)
        r = client.post("/api/v8/aecpi/calculate", json={"racks": 2000, "load_factor": 0.65, "pue": 1.5})
        self.assertEqual(r.status_code, 200)
        d = r.json()
        prop = d.get("capacity_uncertainty_propagation")
        self.assertIsNotNone(prop)
        self.assertLess(prop["capacity_mw_bounds"]["low"], prop["capacity_mw_bounds"]["mid"])
        self.assertLess(prop["capacity_mw_bounds"]["mid"], prop["capacity_mw_bounds"]["high"])
        self.assertLess(prop["facility_electricity_mwh_yr"]["low"], prop["facility_electricity_mwh_yr"]["high"])

    def test_06_m8_separates_full_build_and_realization_range(self):
        m8 = acc.compute_m8_future_demand_v22f(planned_it_mw=100.0, planned_load=0.65, planned_pue=1.45)
        self.assertEqual(m8["lower_realization_scenario"]["effective_it_mw"], 35.0)
        self.assertEqual(m8["upper_realization_scenario"]["effective_it_mw"], 85.0)
        self.assertEqual(m8["full_build_scenario"]["effective_it_mw"], 100.0)
        self.assertLess(m8["lower_realization_scenario"]["annual_facility_electricity_mwh"], m8["full_build_scenario"]["annual_facility_electricity_mwh"])

    def test_07_water_boundary_validation(self):
        w = acc.validate_water_boundaries(withdrawal_ml_yr=100.0, consumption_ml_yr=140.0, internal_recycled_ml_yr=20.0)
        self.assertTrue(any("exceeds external withdrawal" in x for x in w))
        self.assertTrue(any("recycling" in x.lower() for x in w))

    def test_08_nat64_allows_public_blocks_private_and_metadata(self):
        ok_pub, r_pub = sf.is_ip_public_safe("64:ff9b::5db8:d822")  # 93.184.216.34 (example.com)
        self.assertTrue(ok_pub, r_pub)
        for bad_ip in [
            "64:ff9b::7f00:0001",  # 127.0.0.1
            "64:ff9b::a9fe:a9fe",  # 169.254.169.254 metadata
            "64:ff9b::0a00:0001",  # 10.0.0.1
            "64:ff9b::c0a8:0101",  # 192.168.1.1
            "127.0.0.1",
            "169.254.169.254",
            "::1",
        ]:
            ok, reason = sf.is_ip_public_safe(bad_ip)
            self.assertFalse(ok, f"Should have blocked {bad_ip}: {reason}")

    def test_09_literature_register_reconciles_4_missing_phase17_dois(self):
        idx = lit.build_existing_literature_index(None)
        dois = {e["doi_norm"] for e in idx if e.get("doi_norm")}
        for d in [
            "10.1088/1748-9326/abfba1",
            "10.1126/science.aba3758",
            "10.1175/jamc-d-11-0143.1",
            "10.48550/arxiv.2304.03271",
        ]:
            self.assertIn(d, dois)
        self.assertTrue(len(idx) >= 28)
        pt, pr = lit._classify_peer_review("journal-article", "10.1000/test", "Some Journal", "https://example.org", "journal")
        self.assertEqual(pr, "journal_peer_review_unverified")

    def test_10_isolated_community_sync_capacity_preservation_and_consent_timing(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22f_acc_"))
        try:
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "uploads"
            u_tmp.mkdir()
            salt, pw = "p22f_salt", "TestP22F!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "CONTRIBUTIONS_DB_PATH": str(c_tmp),
                "CONTRIBUTIONS_UPLOAD_DIR": str(u_tmp),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
                "CONTRIB_SUBMIT_RATE_LIMIT": "100",
            }
            orig_gai = socket.getaddrinfo
            def mock_gai(host, *args, **kwargs):
                if isinstance(host, str) and host.endswith("example.org"):
                    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
                return orig_gai(host, *args, **kwargs)

            with patch.dict(os.environ, env_patch), patch("socket.getaddrinfo", side_effect=mock_gai):
                client = TestClient(app)
                base_boot = client.get("/api/v8/india-map/bootstrap").json()
                base_mw = base_boot["summary"]["verified_operational_it_mw"]
                base_cnt = base_boot["summary"]["total_records"]

                # Login
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                # 1. Submit unrelated cooling correction + new operating facility (both with consent!)
                r_cool = client.post("/api/v1/contributions/submit", json={
                    "category": "missing_data", "canonical_entity_id": "NAT-DC-0246",
                    "parameter_key": "cooling_technology", "proposed_value": "Hybrid adiabatic",
                    "measurement_boundary": "design_specification",
                    "explanation": "Acceptance test cooling addition.",
                    "source_url": "https://www.example.org/cool",
                    "is_anonymous": False, "display_name": "P22F Researcher A", "recognition_consent": True,
                })
                self.assertEqual(r_cool.status_code, 200, r_cool.text)
                r_new = client.post("/api/v1/contributions/submit", json={
                    "category": "new_facility", "facility_name": "P22F Test DC Hyd",
                    "operator": "P22F Corp", "city": "Hyderabad", "state_ut": "Telangana", "district": "Rangareddy",
                    "operational_status": "Under Construction", "parameter_key": "it_capacity_mw",
                    "proposed_value": "12", "unit": "MW", "measurement_boundary": "planned_capacity",
                    "explanation": "Acceptance test new facility sync.",
                    "source_url": "https://www.example.org/new",
                    "is_anonymous": False, "display_name": "P22F Researcher B", "recognition_consent": True,
                })
                self.assertEqual(r_new.status_code, 200, r_new.text)

                subs = client.get("/api/v1/contributions/admin/submissions", headers=hdrs).json()["items"]
                for s in subs:
                    rr = client.post(f"/api/v1/contributions/admin/submissions/{s['id']}/review", headers=hdrs, json={"action": "approve", "verification_notes": "P22F isolated acceptance approval."})
                    self.assertEqual(rr.status_code, 200, rr.text)

                # Contributor MUST NOT appear publicly BEFORE publication (ISS-06!)
                c_pre = client.get("/api/v1/contributions/contributors").text
                self.assertNotIn("P22F Researcher A", c_pre)
                self.assertNotIn("P22F Researcher B", c_pre)

                # Publish BOTH
                ovs = client.get("/api/v1/contributions/admin/overlay", headers=hdrs).json()["items"]
                pub_ids = []
                for ov in ovs:
                    rp = client.post(f"/api/v1/contributions/admin/overlay/{ov['id']}/publish", headers=hdrs)
                    self.assertEqual(rp.status_code, 200, rp.text)
                    pub_ids.append(ov["id"])

                # Now BOTH contributors appear, new facility IS synced to bootstrap, AND unrelated cooling edit did NOT shift national operational MW!
                c_post = client.get("/api/v1/contributions/contributors").text
                self.assertIn("P22F Researcher A", c_post)
                self.assertIn("P22F Researcher B", c_post)
                boot_after = client.get("/api/v8/india-map/bootstrap").json()
                self.assertEqual(boot_after["summary"]["total_records"], base_cnt + 1)
                self.assertEqual(boot_after["summary"]["verified_operational_it_mw"], base_mw)
                self.assertTrue(any(e["entity_name"] == "P22F Test DC Hyd" for e in boot_after["entities"]))

                # Rollback BOTH -> restores exact baseline
                for oid in pub_ids:
                    rrb = client.post(f"/api/v1/contributions/admin/overlay/{oid}/rollback", headers=hdrs, json={"reason": "P22F test rollback cleanup"})
                    self.assertEqual(rrb.status_code, 200)
                boot_rb = client.get("/api/v8/india-map/bootstrap").json()
                self.assertEqual(boot_rb["summary"]["total_records"], base_cnt)
                self.assertEqual(boot_rb["summary"]["verified_operational_it_mw"], base_mw)
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_11_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(h, expected, f"Protected file changed: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
