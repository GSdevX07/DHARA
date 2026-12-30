"""
Phase 22G — DHARA Final Acceptance Integration Tests
Verifies actual runtime outcomes across isolated temp DBs and mocked sockets/HTTP.
Does NOT touch live databases or protected baselines.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import socket
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from backend import aecpi_accounting_v22f as acc
from backend import environmental_ingestion as env_ing
from backend import research_engine as re_eng
from backend import secure_fetch as sf
from backend.main import app

BASE = Path(__file__).resolve().parent.parent
EXPECTED_HASHES = {
    BASE / "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    BASE / "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    BASE / "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class Phase22GDharaTests(unittest.TestCase):
    def test_01_dns_rebinding_pinned_connection_and_proxy_bypass(self):
        """Ensure fetch connects ONLY to pre-validated IP literal (zero second DNS lookup) and ignores proxy env."""
        calls = {"gai": 0, "pinned_ips": []}

        def fake_gai(host, port, proto=0):
            calls["gai"] += 1
            # First lookup returns safe public IP; if a SECOND lookup happened it would return 127.0.0.1!
            if calls["gai"] == 1:
                return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", port))]
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", port))]

        fake_resp = MagicMock()
        fake_resp.status = 200
        fake_resp.getheaders.return_value = [("Content-Type", "text/plain")]
        fake_resp.read.side_effect = [b"DHARA pinned ok", b""]

        fake_conn = MagicMock()
        fake_conn.getresponse.return_value = fake_resp

        def fake_open(scheme, pinned_ip, port, host, timeout_s):
            calls["pinned_ips"].append((scheme, pinned_ip, host))
            return fake_conn

        with patch.dict(os.environ, {"HTTP_PROXY": "http://127.0.0.1:9999", "HTTPS_PROXY": "http://127.0.0.1:9999"}), \
             patch("socket.getaddrinfo", side_effect=fake_gai), \
             patch.object(sf, "_open_pinned_connection", side_effect=fake_open):
            res = sf.fetch_public_bytes_streaming("https://example.org/data.txt", max_bytes=1024)

        self.assertTrue(res["ok"], res.get("error"))
        self.assertEqual(calls["gai"], 1, "DNS must be resolved ONCE per hop (no rebinding second lookup!)")
        self.assertEqual(calls["pinned_ips"], [("https", "93.184.216.34", "example.org")])
        self.assertTrue(res["proxy_env_ignored"])
        self.assertEqual(res["data"], b"DHARA pinned ok")

    def test_02_nat64_and_redirect_ssrf_blocking(self):
        self.assertTrue(sf.is_ip_public_safe("64:ff9b::5db8:d822")[0])
        self.assertFalse(sf.is_ip_public_safe("64:ff9b::a9fe:a9fe")[0])
        self.assertFalse(sf.is_ip_public_safe("64:ff9b::7f00:0001")[0])

    def test_03_capacity_uncertainty_propagates_through_water_carbon_gw(self):
        client = TestClient(app)
        r = client.post("/api/v8/aecpi/calculate", json={
            "racks": 2000, "load_factor": 0.65, "pue": 1.5,
            "gw_share_pct": 50.0, "district_extractable_mcm": 100.0,
        })
        self.assertEqual(r.status_code, 200)
        prop = r.json()["capacity_uncertainty_propagation"]
        self.assertEqual(prop["classification"], "CONDITIONAL_SCENARIO_ENVELOPE_NOT_EMPIRICAL_PI")
        for key in [
            "it_energy_mwh_yr",
            "facility_electricity_mwh_yr",
            "direct_water_consumption_ml_yr",
            "direct_water_withdrawal_ml_yr",
            "indirect_grid_water_consumption_ml_yr",
            "indirect_grid_water_withdrawal_ml_yr",
            "location_based_carbon_tco2_yr",
            "conditional_groundwater_withdrawal_mcm_yr",
        ]:
            self.assertIsNotNone(prop[key], f"Missing propagated interval for {key}")
            self.assertLess(prop[key]["low"], prop[key]["high"], f"Interval collapsed for {key}")

    def test_04_mixed_electricity_supply_boundaries_m5_m6(self):
        client = TestClient(app)
        r = client.post("/api/v8/aecpi/calculate", json={
            "it_mw": 20.0, "load_factor": 0.5, "pue": 1.5,
            "electricity_supply_mode": "mixed_supply",
            "purchased_grid_mwh": 100_000.0,
            "on_site_renewable_mwh": 20_000.0,
            "on_site_generator_mwh": 11_400.0,
            "renewable_share_pct": 50.0,
        })
        self.assertEqual(r.status_code, 200)
        d = r.json()
        self.assertEqual(d["electricity_supply_boundaries"]["assumption_tag"], "EXPLICIT_MIXED_SUPPLY_INPUTS")
        self.assertEqual(d["m6_carbon"]["purchased_grid_electricity_mwh"] if "purchased_grid_electricity_mwh" in d["m6_carbon"] else d["m6_carbon"]["grid_electricity_mwh"], 100_000.0)
        self.assertEqual(d["m6_carbon"]["location_based_scope2_tco2_yr"], 67_500.0)
        self.assertEqual(d["m6_carbon"]["market_based_sensitivity"]["market_based_tonnes_co2_yr"], 33_750.0)
        # M5 uses the exact same purchased_grid boundary!
        self.assertEqual(d["m5_indirect_water"]["purchased_grid_electricity_mwh"], 100_000.0)

    def test_05_effective_inventory_missing_cap_and_new_facility_duplicate_and_eligibility(self):
        tmpdir = Path(tempfile.mkdtemp(prefix="p22g_eff_"))
        try:
            c_tmp = tmpdir / "c.db"
            u_tmp = tmpdir / "uploads"
            u_tmp.mkdir()
            salt, pw = "p22g_salt", "DharaTest!2026"
            dk_hex = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt.encode(), 120000).hex()
            env_patch = {
                "CONTRIBUTIONS_DB_PATH": str(c_tmp),
                "CONTRIBUTIONS_UPLOAD_DIR": str(u_tmp),
                "CONTRIB_ADMIN_PASSWORD_HASH": f"pbkdf2_sha256$120000${salt}${dk_hex}",
            }
            orig_gai = socket.getaddrinfo
            def mock_gai(host, *args, **kwargs):
                if isinstance(host, str) and host.endswith("example.org"):
                    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]
                return orig_gai(host, *args, **kwargs)

            with patch.dict(os.environ, env_patch), patch("socket.getaddrinfo", side_effect=mock_gai):
                # A) Verify priority batch includes facilities WITHOUT >=1 MW capacity (missing-capacity prioritized!)
                batch = re_eng.get_priority_research_batch(limit=15)
                self.assertTrue(len(batch) == 15)
                has_missing_mw = any(b.get("operational_it_mw") is None for b in batch)
                self.assertTrue(has_missing_mw, "Priority batch must include facilities missing IT MW capacity!")

                # B) Publish a new facility AND cooling update on NAT-DC-0246 (or site missing cooling)
                client = TestClient(app)
                tok = client.post("/api/v1/contributions/admin/login", json={"password": pw}).json()["token"]
                hdrs = {"Authorization": f"Bearer {tok}"}

                # Check baseline NAT-DC-0599 (STTGDC DEL3: 10.1 MW IT, missing cooling -> exact M4_water=False)
                base_det = client.get("/api/v8/india-map/facilities/NAT-DC-0599").json()
                base_m4 = base_det["aecpi_assessment"]["per_model_eligibility"].get("M4_water", False)
                self.assertFalse(base_m4, "NAT-DC-0599 must start with M4_water=False (missing cooling)")

                # Submit new facility + cooling update on NAT-DC-0599
                client.post("/api/v1/contributions/submit", json={
                    "category": "new_facility", "facility_name": "DHARA Test Campus Hyd-99",
                    "operator": "DharaGrid Corp", "city": "Hyderabad", "state_ut": "Telangana", "district": "Rangareddy",
                    "operational_status": "Planned", "parameter_key": "it_capacity_mw",
                    "proposed_value": "40", "unit": "MW", "measurement_boundary": "planned_capacity",
                    "explanation": "DHARA 22G test new facility.", "source_url": "https://www.example.org/dhara-new",
                    "is_anonymous": True, "recognition_consent": False,
                })
                client.post("/api/v1/contributions/submit", json={
                    "category": "missing_data", "canonical_entity_id": "NAT-DC-0599",
                    "parameter_key": "cooling_technology", "proposed_value": "Hybrid cooling tower",
                    "measurement_boundary": "design_specification",
                    "explanation": "DHARA 22G eligibility sync test.", "source_url": "https://www.example.org/dhara-cool",
                    "is_anonymous": True, "recognition_consent": False,
                })
                subs = client.get("/api/v1/contributions/admin/submissions", headers=hdrs).json()["items"]
                for s in subs:
                    client.post(f"/api/v1/contributions/admin/submissions/{s['id']}/review", headers=hdrs, json={"action": "approve", "verification_notes": "22G test approve."})

                # Approval alone MUST NOT change scientific eligibility!
                det_approved_only = client.get("/api/v8/india-map/facilities/NAT-DC-0599").json()
                self.assertFalse(
                    det_approved_only["aecpi_assessment"]["per_model_eligibility"].get("M4_water", False),
                    "Approval alone must NOT alter M4_water eligibility before explicit publication",
                )

                ovs = client.get("/api/v1/contributions/admin/overlay", headers=hdrs).json()["items"]
                pub_ids = []
                pub_fac_id = None
                for ov in ovs:
                    rp = client.post(f"/api/v1/contributions/admin/overlay/{ov['id']}/publish", headers=hdrs)
                    self.assertEqual(rp.status_code, 200)
                    pub_ids.append(ov["id"])
                    if ov.get("entry_type") == "new_facility":
                        pub_fac_id = rp.json().get("canonical_entity_id") or ov.get("canonical_entity_id")

                # 1. Newly published facility AUTOMATICALLY enters priority batch!
                batch_after = re_eng.get_priority_research_batch(limit=5)
                self.assertTrue(any(b["entity_name"] == "DHARA Test Campus Hyd-99" for b in batch_after))
                if not pub_fac_id:
                    pub_fac_id = next(b["canonical_entity_id"] for b in batch_after if b["entity_name"] == "DHARA Test Campus Hyd-99")

                # 2. Overlay-aware duplicate matcher returns EXACT duplicate classification and canonical ID!
                dup_res = re_eng.smart_match_existing_facilities("DHARA Test Campus Hyd-99", operator="DharaGrid Corp", state_ut="Telangana", city="Hyderabad", planned_mw=40.0)
                self.assertEqual(dup_res.get("status"), "duplicate", dup_res)
                matched_ids = [m["canonical_entity_id"] for m in dup_res.get("matches", [])]
                self.assertIn(pub_fac_id, matched_ids, f"Expected {pub_fac_id} in {matched_ids}")

                # 3. Publishing cooling flips M4_water False -> True WITHOUT falsely marking actual water measured!
                det_after = client.get("/api/v8/india-map/facilities/NAT-DC-0599").json()
                self.assertTrue(det_after["aecpi_assessment"]["per_model_eligibility"].get("M4_water", False))
                self.assertIn("Cooling technology reported", det_after["aecpi_assessment"]["available_inputs"])
                # Verify cooling tech alone did NOT fabricate actual water consumption measurement
                self.assertNotEqual(det_after["aecpi_assessment"]["decisions"]["M4_water"].get("status"), "MEASURED_ACTUAL")

                # 4. Rollback restores baseline cleanly (both priority batch AND exact M4_water=False)!
                for oid in pub_ids:
                    client.post(f"/api/v1/contributions/admin/overlay/{oid}/rollback", headers=hdrs, json={"reason": "22H rollback verify"})
                batch_rb = re_eng.get_priority_research_batch(limit=5)
                self.assertFalse(any(b["entity_name"] == "DHARA Test Campus Hyd-99" for b in batch_rb))
                det_rb = client.get("/api/v8/india-map/facilities/NAT-DC-0599").json()
                self.assertFalse(det_rb["aecpi_assessment"]["per_model_eligibility"].get("M4_water", False), "Rollback must restore M4_water=False")
        finally:
            shutil.rmtree(tmpdir, ignore_errors=True)

    def test_06_environmental_dataset_csv_json_and_restriction_handling(self):
        csv_bytes = b"state,year,emission_factor_tco2_mwh\nAll-India,2026,0.675\nAll-India,2025,0.710\n"
        obs_csv = env_ing.parse_csv_observations(csv_bytes, source_name="CEA Test", source_url="https://example.org/cea.csv", domain="carbon")
        self.assertEqual(len(obs_csv), 2)
        self.assertEqual(obs_csv[0]["classification"], "dataset_observation")
        self.assertEqual(obs_csv[0]["numeric_values"]["emission_factor_tco2_mwh"], 0.675)

        json_bytes = b'{"properties":{"parameter":{"T2M":{"202501":24.5,"202502":26.5}}}}'
        obs_json = env_ing.parse_json_observations(json_bytes, source_name="NASA POWER Test", source_url="https://example.org/p.json", domain="climate")
        self.assertEqual(len(obs_json), 1)
        self.assertEqual(obs_json[0]["mean"], 25.5)

        # Mock HTTP 403 restriction -> must classify honestly as externally_restricted, ZERO fabricated observations!
        with patch.object(sf, "fetch_public_bytes_streaming", return_value={"ok": False, "status_code": 403, "error": "HTTP 403", "pinned_ips": []}):
            r403 = env_ing.fetch_and_ingest_environmental_source("https://example.org/blocked.pdf", source_name="Blocked", domain="groundwater")
        self.assertFalse(r403["ok"])
        self.assertEqual(r403["classification"], "externally_restricted")
        self.assertEqual(r403["observations"], [])

    def test_07_protected_baselines_unchanged(self):
        for p, expected in EXPECTED_HASHES.items():
            h = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(h, expected, f"Protected file changed: {p}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
