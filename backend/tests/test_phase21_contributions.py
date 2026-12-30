"""
Phase 21 — Complete 20-Scenario Community Contributions, Security & Publication Test Suite.

Uses a temporary SQLite DB and temporary upload directory so the normal
public-facing community_contributions_v1.db remains spotless after tests run.
"""

from __future__ import annotations

import hashlib
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))

from backend.main import app  # noqa: E402
from backend import contributions_router as cr  # noqa: E402

PROTECTED_HASHES = {
    "data/private_research/India_Data_Center_Map_v8.db": "962e1b5633d68281a6d936eef9cbd6d5367f01a6e12d7ee52d59e6608cb88d11",
    "data/sustainability_platform.db": "f8f5f7138f2f6d64abddaddda56b7d33dbe3886b61fb0fbe6126f2ff36bd1513",
    "backend/calculation_engine_v4.py": "4e9af5d62bf15dae72f6a60edf5afae60c59ad256b28d095ca301e4c82b4a228",
    "backend/aec_pi_engine.py": "5f097eb791239956a42a0bc31f5ca76bd90fcb071aa4d24dc77c88f5a194c41b",
}


class TestPhase21CommunityContributions(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmpdir = Path(tempfile.mkdtemp(prefix="phase21_test_"))
        cls.test_db = cls.tmpdir / "test_contributions.db"
        cls.test_uploads = cls.tmpdir / "uploads"
        cls.admin_pass = "UnitTestStrongPass!942"
        cls.admin_hash = cr.hash_admin_password(cls.admin_pass, iterations=50000)
        cls.env_patch = patch.dict(
            os.environ,
            {
                "CONTRIBUTIONS_DB_PATH": str(cls.test_db),
                "CONTRIBUTIONS_UPLOAD_DIR": str(cls.test_uploads),
                "CONTRIB_ADMIN_PASSWORD_HASH": cls.admin_hash,
                "CONTRIB_SUBMIT_RATE_LIMIT": "200",
                "CONTRIB_LOGIN_RATE_LIMIT": "50",
            },
            clear=False,
        )
        cls.env_patch.start()
        cr._submit_hits.clear()
        cr._login_hits.clear()
        cls.client = TestClient(app)

        # Pick one real canonical facility ID from V8 DB
        sr = cls.client.get("/api/v1/contributions/facilities/search?q=CtrlS&limit=1")
        assert sr.status_code == 200 and sr.json()["items"], "Need at least one V8 facility for tests"
        cls.fac = sr.json()["items"][0]
        cls.fac_id = cls.fac["canonical_entity_id"]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.env_patch.stop()
        shutil.rmtree(cls.tmpdir, ignore_errors=True)

    def _admin_headers(self) -> dict:
        r = self.client.post("/api/v1/contributions/admin/login", json={"password": self.admin_pass})
        self.assertEqual(r.status_code, 200)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def test_01_to_10_valid_submissions_and_duplicate_check(self) -> None:
        # 1. Existing facility capacity correction
        r1 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "it_capacity_mw",
            "proposed_value": "12.5",
            "unit": "MW",
            "reporting_period": "FY 2025-26",
            "measurement_boundary": "design_specification",
            "explanation": "Updated capacity from operator datasheet.",
            "source_url": "https://example.org/datasheet.pdf",
            "display_name": "Alice Test",
            "organization": "Example Lab",
            "contact_email": "alice@example.org",
            "recognition_consent": True,
        })
        self.assertEqual(r1.status_code, 200)
        self.assertEqual(r1.json()["status"], "submitted")
        ref1, tok1 = r1.json()["reference_code"], r1.json()["tracking_token"]

        # Verify pending submission is NOT visible in public overlay or contributors!
        ov = self.client.get(f"/api/v1/contributions/overlay/facility/{self.fac_id}").json()
        self.assertEqual(len(ov["items"]), 0)
        pub_c = self.client.get("/api/v1/contributions/contributors").json()
        self.assertEqual(pub_c["count"], 0)

        # 2. Missing water consumption
        r2 = self.client.post("/api/v1/contributions/submit", json={
            "category": "missing_data",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "water_consumption_ml",
            "proposed_value": "85.2",
            "unit": "ML/year",
            "reporting_period": "FY 2024-25",
            "measurement_boundary": "actual_measurement",
            "explanation": "Statutory environmental statement water consumption disclosure.",
            "source_url": "https://example.org/form-v.pdf",
            "is_anonymous": True,
        })
        self.assertEqual(r2.status_code, 200)

        # 3. Missing PUE
        r3 = self.client.post("/api/v1/contributions/submit", json={
            "category": "missing_data",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "pue",
            "proposed_value": "1.42",
            "unit": "ratio",
            "reporting_period": "FY 2024-25",
            "measurement_boundary": "actual_measurement",
            "explanation": "Annual average measured PUE disclosed in sustainability report.",
            "source_url": "https://example.org/sustainability.pdf",
        })
        self.assertEqual(r3.status_code, 200)

        # 4. New data center suggestion
        r4 = self.client.post("/api/v1/contributions/submit", json={
            "category": "new_facility",
            "facility_name": "Unique Horizon Test DC Campus",
            "operator": "Horizon Cloud Infra",
            "state_ut": "Karnataka",
            "district": "Bengaluru Rural",
            "explanation": "Newly announced hyperscale campus in Devanahalli area.",
            "source_url": "https://example.org/horizon-announcement",
        })
        self.assertEqual(r4.status_code, 200)

        # 5. Duplicate facility detection check
        dup = self.client.post("/api/v1/contributions/duplicate-check", json={
            "facility_name": self.fac["entity_name"],
            "operator": self.fac.get("operator_label") or "",
            "state_ut": self.fac["state_ut"],
        })
        self.assertEqual(dup.status_code, 200)
        self.assertGreaterEqual(dup.json()["count"], 1)

        # 6. Feature suggestion (no scientific URL required!)
        r6 = self.client.post("/api/v1/contributions/submit", json={
            "category": "feature",
            "feature_category": "Accessibility",
            "feature_title": "Keyboard shortcut for search",
            "explanation": "Pressing slash could focus the search field immediately.",
        })
        self.assertEqual(r6.status_code, 200)

        # 7. Mathematical error report
        r7 = self.client.post("/api/v1/contributions/submit", json={
            "category": "problem",
            "problem_category": "Incorrect mathematical results",
            "explanation": "Checking rounding precision on 50 MW scenario.",
            "calc_inputs": {"it_mw": 50, "load_factor": 0.65, "pue": 1.5},
            "expected_behavior": "427,050 MWh/year",
            "actual_behavior": "Example test report",
        })
        self.assertEqual(r7.status_code, 200)

        # 8. Incorrect AI answer report
        r8 = self.client.post("/api/v1/contributions/submit", json={
            "category": "problem",
            "problem_category": "Incorrect AI responses",
            "explanation": "Testing explicit AI report submission.",
            "ai_question_text": "Sample question",
            "ai_answer_text": "Sample answer",
        })
        self.assertEqual(r8.status_code, 200)

        # 9. Tracking works with token, fails with wrong token
        tr_ok = self.client.post("/api/v1/contributions/track", json={"reference_code": ref1, "tracking_token": tok1})
        self.assertEqual(tr_ok.status_code, 200)
        self.assertNotIn("contact_email", tr_ok.text)
        tr_bad = self.client.post("/api/v1/contributions/track", json={"reference_code": ref1, "tracking_token": "wrongtoken"})
        self.assertEqual(tr_bad.status_code, 404)

    def test_11_to_15_validation_security_and_unauthorized_admin(self) -> None:
        # 11. Invalid source URL (private IP & javascript:)
        bad1 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "pue",
            "proposed_value": "1.5",
            "unit": "ratio",
            "explanation": "Trying SSRF URL.",
            "source_url": "http://127.0.0.1:8000/api/health",
        })
        self.assertEqual(bad1.status_code, 400)

        bad2 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "pue",
            "proposed_value": "1.5",
            "unit": "ratio",
            "explanation": "Trying javascript URL.",
            "source_url": "javascript:alert(1)",
        })
        self.assertEqual(bad2.status_code, 400)

        # 12. Missing required evidence for factual submission
        bad3 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "it_capacity_mw",
            "proposed_value": "99",
            "unit": "MW",
            "explanation": "No supporting URL provided here.",
        })
        self.assertEqual(bad3.status_code, 400)

        # Missing unit on numeric parameter
        bad_unit = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "it_capacity_mw",
            "proposed_value": "99",
            "explanation": "Numeric value missing required unit.",
            "source_url": "https://example.org/doc.pdf",
        })
        self.assertEqual(bad_unit.status_code, 400)

        # 13. Malicious script input sanitized
        xss = self.client.post("/api/v1/contributions/submit", json={
            "category": "feature",
            "feature_title": "<script>alert(1)</script>Dark Map",
            "explanation": "Clean <b>bold</b> explanation without script execution.",
        })
        self.assertEqual(xss.status_code, 200)

        # 14. Unsafe attachment rejected (.exe and fake .pdf magic bytes)
        ref, tok = xss.json()["reference_code"], xss.json()["tracking_token"]
        bad_exe = self.client.post(
            f"/api/v1/contributions/{ref}/attachment",
            data={"tracking_token": tok},
            files={"file": ("malware.exe", b"MZ\x90\x00", "application/octet-stream")},
        )
        self.assertEqual(bad_exe.status_code, 400)
        bad_pdf = self.client.post(
            f"/api/v1/contributions/{ref}/attachment",
            data={"tracking_token": tok},
            files={"file": ("fake.pdf", b"not a real pdf", "application/pdf")},
        )
        self.assertEqual(bad_pdf.status_code, 400)
        # Valid PDF succeeds
        good_pdf = self.client.post(
            f"/api/v1/contributions/{ref}/attachment",
            data={"tracking_token": tok},
            files={"file": ("evidence.pdf", b"%PDF-1.4\n%test", "application/pdf")},
        )
        self.assertEqual(good_pdf.status_code, 200)

        # 15. Unauthorized admin access rejected
        self.assertEqual(self.client.get("/api/v1/contributions/admin/submissions").status_code, 401)
        self.assertEqual(self.client.get("/api/v1/contributions/admin/overlay").status_code, 401)
        self.assertEqual(self.client.post("/api/v1/contributions/admin/login", json={"password": "wrong"}).status_code, 401)

    def test_16_to_20_approve_publish_rollback_reject_and_consent_withdraw(self) -> None:
        hdr = self._admin_headers()

        # Submit one correction for approve -> publish -> rollback + consent withdrawal
        s1 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "pue",
            "proposed_value": "1.39",
            "unit": "ratio",
            "reporting_period": "FY 2025-26",
            "measurement_boundary": "actual_measurement",
            "explanation": "Verified annual meter report for lifecycle test.",
            "source_url": "https://example.org/verified-pue.pdf",
            "display_name": "Consented Reviewer",
            "contact_email": "private-never-show@example.org",
            "recognition_consent": True,
        }).json()

        # Submit one to reject
        s2 = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "it_capacity_mw",
            "proposed_value": "999",
            "unit": "MW",
            "explanation": "Unsupported rumor to be rejected.",
            "source_url": "https://example.org/rumor",
            "display_name": "Rejected User",
            "recognition_consent": True,
        }).json()

        subs = self.client.get("/api/v1/contributions/admin/submissions", headers=hdr).json()["items"]
        id1 = next(x["id"] for x in subs if x["reference_code"] == s1["reference_code"])
        id2 = next(x["id"] for x in subs if x["reference_code"] == s2["reference_code"])

        # 16. Approve s1 -> MUST NOT publish yet!
        ap = self.client.post(
            f"/api/v1/contributions/admin/submissions/{id1}/review",
            headers=hdr,
            json={"action": "approve", "verification_notes": "Source PDF verified on page 5."},
        )
        self.assertEqual(ap.status_code, 200)
        ov_id = ap.json()["overlay_id"]
        self.assertEqual(ap.json()["overlay_status"], "approved")
        # Not yet published!
        self.assertEqual(len(self.client.get(f"/api/v1/contributions/overlay/facility/{self.fac_id}").json()["items"]), 0)

        # 17. Reject s2
        rj = self.client.post(
            f"/api/v1/contributions/admin/submissions/{id2}/review",
            headers=hdr,
            json={"action": "reject", "verification_notes": "Insufficient primary evidence."},
        )
        self.assertEqual(rj.status_code, 200)
        self.assertEqual(rj.json()["status"], "rejected")

        # 18. Explicitly publish s1 overlay -> now visible in overlay AND Research Updates AND Contributors (without email!)
        pub = self.client.post(f"/api/v1/contributions/admin/overlay/{ov_id}/publish", headers=hdr)
        self.assertEqual(pub.status_code, 200)
        fac_ov = self.client.get(f"/api/v1/contributions/overlay/facility/{self.fac_id}").json()["items"]
        self.assertEqual(len(fac_ov), 1)
        self.assertEqual(fac_ov[0]["new_value"], "1.39")
        updates = self.client.get("/api/v1/contributions/updates").json()["research_updates"]
        self.assertGreaterEqual(len(updates), 1)
        contribs_json = self.client.get("/api/v1/contributions/contributors").json()
        names = [c["display_name"] for c in contribs_json["contributors"]]
        self.assertIn("Consented Reviewer", names)
        self.assertNotIn("Rejected User", names)
        self.assertNotIn("private-never-show@example.org", str(contribs_json))

        # 19. Rollback published correction -> disappears from active overlay!
        rb = self.client.post(
            f"/api/v1/contributions/admin/overlay/{ov_id}/rollback",
            headers=hdr,
            json={"reason": "Superseded by audited statutory filing."},
        )
        self.assertEqual(rb.status_code, 200)
        self.assertEqual(len(self.client.get(f"/api/v1/contributions/overlay/facility/{self.fac_id}").json()["items"]), 0)

        # 20. Withdraw consent -> contributor removed from public Contributors list!
        wd = self.client.post(
            "/api/v1/contributions/consent/withdraw",
            json={"reference_code": s1["reference_code"], "tracking_token": s1["tracking_token"]},
        )
        self.assertEqual(wd.status_code, 200)
        names_after = [c["display_name"] for c in self.client.get("/api/v1/contributions/contributors").json()["contributors"]]
        self.assertNotIn("Consented Reviewer", names_after)

        # Verify admin integration event hook stays locked without webhook secret
        self.assertEqual(self.client.get("/api/v1/contributions/integration/events").status_code, 503)

    def test_22_centralized_overlay_propagation_and_rollback(self) -> None:
        from backend import evidence_overlay, gemini_chat_router as gcr, india_map_v8_router as v8

        hdr = self._admin_headers()
        # Capture baseline original values across ALL services
        base_boot = v8.v8_bootstrap()
        base_ent = next(e for e in base_boot["entities"] if e["canonical_entity_id"] == self.fac_id)
        orig_mw = base_ent.get("operational_it_mw")
        new_mw = 77.5 if orig_mw != 77.5 else 88.5

        sub = self.client.post("/api/v1/contributions/submit", json={
            "category": "correction",
            "canonical_entity_id": self.fac_id,
            "parameter_key": "it_capacity_mw",
            "proposed_value": str(new_mw),
            "unit": "MW",
            "reporting_period": "FY 2025-26",
            "measurement_boundary": "actual_measurement",
            "explanation": "Testing centralized overlay propagation across all backend services.",
            "source_url": "https://example.org/propagation-proof.pdf",
        }).json()

        subs = self.client.get("/api/v1/contributions/admin/submissions", headers=hdr).json()["items"]
        sid = next(x["id"] for x in subs if x["reference_code"] == sub["reference_code"])

        # Step 1: Approve ONLY -> MUST NOT change bootstrap, detail, compare, or Gemini!
        ap = self.client.post(
            f"/api/v1/contributions/admin/submissions/{sid}/review",
            headers=hdr,
            json={"action": "approve", "verification_notes": "Approved for staging check."},
        ).json()
        ov_id = ap["overlay_id"]
        self.assertEqual(len(evidence_overlay.get_published_for_facility(self.fac_id)), 0)
        stg_det = v8.v8_facility_detail(self.fac_id)
        self.assertEqual(len(stg_det["published_community_updates"]), 0)

        # Step 2: Explicitly Publish -> ALL services immediately reflect new_mw!
        pub = self.client.post(f"/api/v1/contributions/admin/overlay/{ov_id}/publish", headers=hdr)
        self.assertEqual(pub.status_code, 200)

        pub_boot = v8.v8_bootstrap()
        pub_ent = next(e for e in pub_boot["entities"] if e["canonical_entity_id"] == self.fac_id)
        self.assertEqual(pub_ent["operational_it_mw"], new_mw)
        self.assertTrue(pub_ent["has_community_update"])

        pub_det = v8.v8_facility_detail(self.fac_id)
        self.assertEqual(pub_det["infrastructure"]["frozen_it_load_mw"], new_mw)
        self.assertGreaterEqual(len(pub_det["published_community_updates"]), 1)

        # Compare picks up the published update too
        other_id = next(e["canonical_entity_id"] for e in pub_boot["entities"] if e["canonical_entity_id"] != self.fac_id)
        pub_comp = v8.v8_compare(f"{self.fac_id},{other_id}")
        cmp_fac = next(f for f in pub_comp["facilities"] if f["info"]["canonical_entity_id"] == self.fac_id)
        self.assertEqual(cmp_fac["info"]["operational_it_mw"], new_mw)

        # Gemini tool picks up the published update too
        ai_det = gcr.tool_get_facility_details({"entity_id": self.fac_id}, gcr.ToolContext())
        self.assertGreaterEqual(len(ai_det["published_community_updates"]), 1)

        # Step 3: Rollback -> ALL services immediately restore exact original V8 value!
        rb = self.client.post(
            f"/api/v1/contributions/admin/overlay/{ov_id}/rollback",
            headers=hdr,
            json={"reason": "Reverting propagation test back to baseline."},
        )
        self.assertEqual(rb.status_code, 200)
        rest_boot = v8.v8_bootstrap()
        rest_ent = next(e for e in rest_boot["entities"] if e["canonical_entity_id"] == self.fac_id)
        self.assertEqual(rest_ent.get("operational_it_mw"), orig_mw)
        self.assertFalse(rest_ent.get("has_community_update", False))
        rest_det = v8.v8_facility_detail(self.fac_id)
        self.assertEqual(len(rest_det["published_community_updates"]), 0)

    def test_21_original_databases_and_engines_untouched(self) -> None:
        for rel, expected in PROTECTED_HASHES.items():
            p = ROOT / rel
            actual = hashlib.sha256(p.read_bytes()).hexdigest()
            self.assertEqual(actual, expected, f"Protected file modified: {rel}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
