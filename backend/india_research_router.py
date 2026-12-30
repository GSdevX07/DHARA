"""
Phase 16C — Private Loopback-Only India Research Map API (/api/v2/research/india/*)

Connects strictly read-only (`?mode=ro&immutable=1` + `PRAGMA query_only = ON`)
to the verified local sidecar database `data/private_research/India_Data_Center_Map_v1.db`.

Governance & Security Guarantees:
  - Enforces loopback-only access (rejects remote IPs, non-loopback Host headers,
    and untrusted Origin headers with HTTP 403).
  - Can be globally disabled via ENABLE_PRIVATE_INDIA_RESEARCH=false.
  - Verifies expected SHA-256 of India_Data_Center_Map_v1.db before serving;
    fails visibly with HTTP 503 if missing or tampered.
  - Preserves GET /api/v2/national/map/geojson and all legacy /api/* contracts unchanged.
  - Never exposes raw_state_json, absolute filesystem paths, or restricted archival fields.
  - Never fabricates coordinates, converts NULLs to zero, or modifies production eligibility (NULL).
  - Preserves Chandigarh physical transfers (IN-HR-005, IN-HR-014) under JUR-IN-30 only.
  - Strictly separates baseline counts (234 display / 155 distinct / 420 index-only) from
    Phase 16C recovered park/locality enrichments (+7 -> 241 display / 161 distinct / 413 index-only).
"""

from __future__ import annotations

import csv
import hashlib
import io
import json
import os
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

BASE_DIR = Path(__file__).resolve().parent.parent
PRIVATE_DIR = BASE_DIR / "data" / "private_research"
DEFAULT_RESEARCH_DB = PRIVATE_DIR / "India_Data_Center_Map_v1.db"
EXPECTED_RESEARCH_DB_SHA256 = "245b6054da3dbdc8e3da60d494c299aa2e03f0b46f80a40cf9f1d49125447ab0"

PUBLIC_GJ_PATH = PRIVATE_DIR / "India_Public_Data_Center_Map.geojson"
CONTEXT_GJ_PATH = PRIVATE_DIR / "India_Research_Location_Context.geojson"
REGION_LABELS_PATH = PRIVATE_DIR / "India_36_Region_Labels.geojson"
STATE_BOUNDARIES_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"
ENRICHMENT_PATH = PRIVATE_DIR / "phase16c_location_enrichment_v1.json"
FLAG_RECON_PATH = PRIVATE_DIR / "phase16c_flag_reconciliation_v1.json"
MISSING_LOC_PATH = PRIVATE_DIR / "phase16c_missing_location_classification_v1.json"

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
_ALLOWED_ORIGIN_HOSTS = frozenset({"127.0.0.1", "localhost", "[::1]"})

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("INDIA_RESEARCH_DB_PATH", str(DEFAULT_RESEARCH_DB))
)
_research_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER
_verified_hash_cache: Dict[str, Tuple[int, int, str]] = {}


def configure_research_db_resolver(resolver: Callable[[], Path]) -> None:
    """Allow isolated tests to override sidecar DB path."""
    global _research_db_resolver
    _research_db_resolver = resolver
    _verified_hash_cache.clear()


def _is_loopback_host(host: str) -> bool:
    h = (host or "").strip().lower()
    if h.startswith("[") and "]" in h:
        h = h[1 : h.index("]")]
    elif ":" in h and h.count(":") == 1:
        h = h.split(":", 1)[0]
    return h in _LOOPBACK_HOSTS


def _require_local_research_access(request: Request) -> None:
    """Backend-enforced loopback-only & trusted-origin guard."""
    if os.getenv("ENABLE_PRIVATE_INDIA_RESEARCH", "true").strip().lower() not in ("1", "true", "yes"):
        raise HTTPException(
            status_code=403,
            detail="Private local India research routes are disabled in this environment.",
        )

    client_host = (request.client.host if request.client else "") or ""
    # Allow Starlette TestClient ONLY when request host is loopback/testserver
    if client_host not in _LOOPBACK_HOSTS and client_host != "testclient":
        raise HTTPException(
            status_code=403,
            detail="Private local India research routes accept loopback connections only.",
        )

    host_header = (request.headers.get("host") or "").strip()
    if host_header:
        h_only = host_header.split(":", 1)[0].lower() if not host_header.startswith("[") else host_header[1 : host_header.index("]")].lower()
        if h_only not in _LOOPBACK_HOSTS and h_only != "testserver":
            raise HTTPException(
                status_code=403,
                detail="Untrusted Host header rejected by local research guard.",
            )

    origin = (request.headers.get("origin") or "").strip()
    if origin:
        parsed = urlparse(origin)
        if (parsed.hostname or "").lower() not in _ALLOWED_ORIGIN_HOSTS:
            raise HTTPException(
                status_code=403,
                detail="Untrusted Origin rejected by local research guard.",
            )

    referer = (request.headers.get("referer") or "").strip()
    if referer and not origin:
        parsed = urlparse(referer)
        if (parsed.hostname or "").lower() not in _ALLOWED_ORIGIN_HOSTS:
            raise HTTPException(
                status_code=403,
                detail="Untrusted Referer rejected by local research guard.",
            )


def _allow_params(*allowed_names: str) -> Callable[[Request], None]:
    allowed = frozenset(allowed_names)

    def _check(request: Request) -> None:
        unknown = sorted(set(request.query_params.keys()) - allowed)
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported query parameter(s): {unknown}. Allowed: {sorted(allowed)}",
            )

    return _check


def _verify_and_get_ro_conn() -> sqlite3.Connection:
    raw = Path(_research_db_resolver())
    if ".." in raw.parts or raw.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
        raise HTTPException(status_code=503, detail="Research sidecar database path rejected.")
    db_path = raw.resolve()
    if not db_path.exists():
        raise HTTPException(
            status_code=503,
            detail="Private India research sidecar database is unavailable.",
        )
    if _research_db_resolver is _DEFAULT_RESOLVER:
        try:
            db_path.relative_to(PRIVATE_DIR.resolve())
        except ValueError:
            raise HTTPException(
                status_code=503,
                detail="Research sidecar database must reside inside the private research directory.",
            )
        st = db_path.stat()
        key = str(db_path)
        cached = _verified_hash_cache.get(key)
        if cached and cached[0] == st.st_size and cached[1] == st.st_mtime_ns:
            digest = cached[2]
        else:
            h = hashlib.sha256()
            with open(db_path, "rb") as fh:
                for chunk in iter(lambda: fh.read(65536), b""):
                    h.update(chunk)
            digest = h.hexdigest()
            _verified_hash_cache[key] = (st.st_size, st.st_mtime_ns, digest)
        expected = os.getenv("INDIA_RESEARCH_DB_SHA256", EXPECTED_RESEARCH_DB_SHA256).strip().lower()
        if digest != expected:
            raise HTTPException(
                status_code=503,
                detail="Private India research sidecar database SHA-256 verification failed.",
            )

    try:
        conn = sqlite3.connect(f"file:{db_path.as_posix()}?mode=ro&immutable=1", uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(
            status_code=503,
            detail="Failed to open private India research database in read-only mode.",
        )


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


def _load_json_safe(path: Path, default: Any) -> Any:
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def _load_enrichment_map() -> Dict[str, Dict[str, Any]]:
    data = _load_json_safe(ENRICHMENT_PATH, {"records": []})
    return {r["canonical_entity_id"]: r for r in data.get("records", []) if r.get("canonical_entity_id")}


def _load_flag_recon_map() -> Tuple[Dict[str, Any], Dict[str, Dict[str, Any]]]:
    data = _load_json_safe(FLAG_RECON_PATH, {"total_discrepancies": 0, "resolved_count": 0, "open_count": 0, "records": []})
    by_cid = {r["canonical_entity_id"]: r for r in data.get("records", []) if r.get("canonical_entity_id")}
    return data, by_cid


def _load_public_and_context_overrides() -> Tuple[Dict[str, Tuple[float, float]], Dict[str, Tuple[float, float]]]:
    pub = _load_json_safe(PUBLIC_GJ_PATH, {"features": []})
    ctx = _load_json_safe(CONTEXT_GJ_PATH, {"features": []})
    pub_coords: Dict[str, Tuple[float, float]] = {}
    for f in pub.get("features", []):
        g = f.get("geometry")
        if g and isinstance(g.get("coordinates"), list) and len(g["coordinates"]) == 2:
            cid = f["properties"]["canonical_entity_id"]
            pub_coords[cid] = (float(g["coordinates"][1]), float(g["coordinates"][0]))
    ctx_coords: Dict[str, Tuple[float, float]] = {}
    for f in ctx.get("features", []):
        g = f.get("geometry")
        if g and isinstance(g.get("coordinates"), list) and len(g["coordinates"]) == 2:
            cid = f["properties"]["canonical_entity_id"]
            ctx_coords[cid] = (float(g["coordinates"][1]), float(g["coordinates"][0]))
    return pub_coords, ctx_coords


def _safe_csv_cell(val: Any) -> str:
    if val is None:
        return ""
    s = str(val)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def _derive_marker_group(row: Dict[str, Any]) -> str:
    """Derive visual legend group without fabricating status."""
    lc = str(row.get("national_lifecycle") or "")
    prec = str(row.get("precision_class") or "None")
    acad = int(row.get("academic_subset") or 0)
    if acad == 1 or lc == "Academic_Scientific_HPC_Host":
        return "ACADEMIC_HPC"
    if prec == "Building":
        return "EXACT_BUILDING"
    if lc in ("Verified_Construction_Pipeline", "Procurement_Stage_Project", "Pre_Construction_or_Uncommitted_Proposal"):
        return "PIPELINE_OR_PROJECT"
    if lc in ("Conditional_Physical_Candidate", "Grade_C_Unverified_Claim", "Grade_C_Unverified", "Unresolved_Eligibility", "Unresolved_or_Inactive"):
        return "CONFLICT_OR_UNVERIFIED"
    if lc in ("Non_Additive_Utility_or_Telecom_Context", "Excluded_or_External_Hosted"):
        return "REGIONAL_CONTEXT"
    if prec in ("Generalized", "Town or mandal", "City or district"):
        return "GENERALIZED_COMMERCIAL"
    return "REGIONAL_CONTEXT"


def _derive_evidence_grade(row: Dict[str, Any]) -> str:
    lc = str(row.get("national_lifecycle") or "")
    if row.get("precision_class") == "Building":
        return "A"
    if lc in ("Commercial_Operating_Physical", "Government_Operating_Physical", "Verified_Construction_Pipeline"):
        return "B" if row.get("web_url") or row.get("public_marker") else "B-"
    if lc in ("Procurement_Stage_Project", "Pre_Construction_or_Uncommitted_Proposal", "Conditional_Physical_Candidate"):
        return "B-"
    if lc.startswith("Grade_C"):
        return "C"
    if lc == "Academic_Scientific_HPC_Host":
        return "CTX"
    return "U"


def _derive_facility_category(row: Dict[str, Any]) -> str:
    lc = str(row.get("national_lifecycle") or "")
    name_low = str(row.get("entity_name") or "").lower()
    if int(row.get("academic_subset") or 0) == 1 or lc == "Academic_Scientific_HPC_Host":
        return "Academic HPC"
    if lc == "Government_Operating_Physical":
        return "Government DC"
    if lc == "Non_Additive_Utility_or_Telecom_Context":
        return "Utility / Telecom"
    if lc == "Excluded_or_External_Hosted":
        return "Excluded / External"
    if "hyperscale" in name_low or "cloud region" in name_low:
        return "Hyperscale"
    if any(k in name_low for k in ("captive", "bank", "steel", "enterprise", "hospital", "iccc", "smart city")):
        return "Captive / Enterprise"
    if lc == "Commercial_Operating_Physical":
        return "Commercial Colocation"
    if lc in ("Verified_Construction_Pipeline", "Procurement_Stage_Project"):
        return "Construction Pipeline"
    if lc == "Pre_Construction_or_Uncommitted_Proposal":
        return "Announced Project"
    if lc == "Conditional_Physical_Candidate":
        return "Conditional"
    if lc.startswith("Grade_C"):
        return "Unverified Claim"
    return "Unresolved / Context"


router = APIRouter(
    prefix="/api/v2/research/india",
    tags=["Phase 16C Private Local India Research (Loopback-Only Read-Only)"],
    dependencies=[Depends(_require_local_research_access)],
)


def _fetch_enriched_entities(conn: sqlite3.Connection, include_enrichment: bool = True) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Build single canonical list of 654 allowlisted entities with explicit baseline vs enriched tracking."""
    base_rows = _rows(
        conn.execute(
            """
            SELECT
                m.canonical_entity_id,
                m.historical_facility_id,
                m.jurisdiction_id,
                m.state_ut,
                m.iso_code,
                m.district_key,
                m.district,
                m.source_district,
                m.entity_name,
                m.operator_label,
                m.national_lifecycle,
                m.national_proposed_operating,
                m.state_operating_flag,
                m.state_segment,
                m.state_status,
                m.academic_subset,
                m.state_current_flag,
                m.public_marker,
                m.map_layer,
                m.precision_class,
                m.display_lat,
                m.display_lon,
                m.location_basis,
                m.web_place,
                m.web_url,
                m.area_url,
                m.review_note,
                m.source_id,
                m.sheet,
                m.source_row,
                m.source_url,
                m.actual_production_eligibility,
                a.coordinate_status,
                a.exact_distance_calculation_eligibility,
                a.public_map_marker_eligibility,
                a.generalized_geography_flag,
                c.facility_type,
                c.operator_raw,
                c.in_frozen_db,
                p.source_precision,
                p.source_locality
            FROM map_entities m
            LEFT JOIN spatial_eligibility_audit_654 a ON a.canonical_entity_id = m.canonical_entity_id
            LEFT JOIN canonical_entities_654 c ON c.canonical_entity_id = m.canonical_entity_id
            LEFT JOIN map_private_state_details p ON p.canonical_entity_id = m.canonical_entity_id
            ORDER BY m.jurisdiction_id ASC, m.historical_facility_id ASC
            """
        )
    )
    enrich_map = _load_enrichment_map()
    pub_coords, ctx_coords = _load_public_and_context_overrides()
    flag_meta, flag_by_cid = _load_flag_recon_map()
    alt_ids = sorted(set(pub_coords) & set(ctx_coords))

    results: List[Dict[str, Any]] = []
    enriched_applied = 0
    for r in base_rows:
        cid = r["canonical_entity_id"]
        enr = enrich_map.get(cid)
        is_alt = cid in alt_ids
        is_flag_diff = cid in flag_by_cid
        base_lat = r["display_lat"]
        base_lon = r["display_lon"]
        has_base = base_lat is not None and base_lon is not None

        final_lat = base_lat
        final_lon = base_lon
        precision = r["precision_class"] or "None"
        location_source = "BASE_MAP_ENTITIES"
        if is_alt:
            location_source = "LOCAL_CONTEXT_ALTERNATE_OVERRIDE"
        elif has_base and int(r["public_marker"] or 0) == 1:
            location_source = "PUBLIC_VERIFIED_LAYER"
        elif has_base:
            location_source = "LOCAL_RESEARCH_CONTEXT_ADDED"
        elif include_enrichment and enr:
            final_lat = enr["lat"]
            final_lon = enr["lon"]
            precision = enr["precision_class"]
            location_source = "PHASE16C_RECOVERED_LOCALITY"
            enriched_applied += 1

        exact_dist = 1 if (has_base and int(r.get("exact_distance_calculation_eligibility") or 0) == 1 and not is_alt) else 0
        # Enforce strict prohibition on sensitive/academic coords
        if int(r["academic_subset"] or 0) == 1 or str(r.get("coordinate_status") or "").startswith("SENSITIVE"):
            final_lat = None
            final_lon = None
            precision = "None"
            exact_dist = 0

        item = {
            **r,
            "baseline_display_lat": base_lat,
            "baseline_display_lon": base_lon,
            "display_lat": final_lat,
            "display_lon": final_lon,
            "precision_class": precision,
            "has_display_location": final_lat is not None and final_lon is not None,
            "location_source": location_source,
            "is_public_marker": int(r["public_marker"] or 0) == 1,
            "is_alternate_override": is_alt,
            "public_coords_lonlat": [pub_coords[cid][1], pub_coords[cid][0]] if cid in pub_coords else None,
            "local_override_coords_lonlat": [ctx_coords[cid][1], ctx_coords[cid][0]] if is_alt else None,
            "exact_distance_calculation_eligibility": exact_dist,
            "is_phase16c_enriched": bool(include_enrichment and enr and not has_base),
            "enrichment_locality": enr["locality"] if enr else None,
            "enrichment_source_url": enr["source_url"] if enr else None,
            "enrichment_confidence": enr["confidence"] if enr else None,
            "is_flag_disagreement": is_flag_diff,
            "flag_review_status": flag_by_cid[cid]["review_status"] if is_flag_diff else None,
            "recommended_corrected_flag": flag_by_cid[cid]["recommended_corrected_flag"] if is_flag_diff else None,
            "marker_group": _derive_marker_group({**r, "precision_class": precision}),
            "evidence_grade": _derive_evidence_grade({**r, "precision_class": precision}),
            "facility_category": _derive_facility_category(r),
            "district_resolved": bool(r.get("district_key")),
            "actual_production_eligibility": None,
        }
        results.append(item)

    meta = {
        "alternate_override_ids": alt_ids,
        "enrichment_available": len(enrich_map),
        "enrichment_applied": enriched_applied,
        "flag_reconciliation_total": flag_meta.get("total_discrepancies", 0),
        "flag_reconciliation_resolved": flag_meta.get("resolved_count", 0),
        "flag_reconciliation_open": flag_meta.get("open_count", 0),
    }
    return results, meta


# ---------------------------------------------------------------------------
# 1. Coverage Summary & Reconciliation
# ---------------------------------------------------------------------------

@router.get("/coverage", dependencies=[Depends(_allow_params("include_enrichment"))])
def india_research_coverage(include_enrichment: bool = Query(True)):
    conn = _verify_and_get_ro_conn()
    try:
        rows, meta = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY jurisdiction_id"))
        admin_classes = {
            r[0]: r[1]
            for r in conn.execute(
                "SELECT administrative_record_class, COUNT(*) FROM administrative_districts_complete_v1_3 GROUP BY 1"
            ).fetchall()
        }
        rev_districts = conn.execute("SELECT COUNT(*) FROM map_districts").fetchone()[0]
        excluded_15 = [
            {"canonical_entity_id": r["canonical_entity_id"], "historical_facility_id": r["historical_facility_id"], "entity_name": r["entity_name"]}
            for r in rows
            if r["national_lifecycle"] == "Excluded_or_External_Hosted"
        ]
        chandigarh_transfers = [
            {
                "canonical_entity_id": r["canonical_entity_id"],
                "historical_facility_id": r["historical_facility_id"],
                "jurisdiction_id": r["jurisdiction_id"],
                "state_ut": r["state_ut"],
                "entity_name": r["entity_name"],
            }
            for r in rows
            if r["historical_facility_id"] in ("IN-HR-005", "IN-HR-014")
        ]

        base_disp = [r for r in rows if r["baseline_display_lat"] is not None]
        cur_disp = [r for r in rows if r["has_display_location"]]
        base_coords = {(r["baseline_display_lat"], r["baseline_display_lon"]) for r in base_disp}
        cur_coords = {(r["display_lat"], r["display_lon"]) for r in cur_disp}

        return {
            "api_version": "v2-research-india-16c",
            "access_scope": "LOCAL_LOOPBACK_ONLY_READ_ONLY",
            "actual_production_eligibility": None,
            "nearest_dc_service_status": "LIMITED_COVERAGE_UNAVAILABLE",
            "include_enrichment": include_enrichment,
            "jurisdictions_total": len(states),
            "states_count": sum(1 for s in states if s["jurisdiction_type"] == "STATE"),
            "union_territories_count": sum(1 for s in states if s["jurisdiction_type"] == "UNION_TERRITORY"),
            "revenue_districts": rev_districts,
            "total_admin_district_records": sum(admin_classes.values()),
            "admin_record_classes": admin_classes,
            "canonical_india_records": len(rows),
            "deduplicated_tracked_entities_reconciled": len(rows) - len(excluded_15),
            "deduplication_reconciliation_note": (
                "654 canonical India records minus 15 Excluded_or_External_Hosted lifecycle records = 639 tracked entities. "
                "Separately, historical_to_canonical_bridge has 656 rows -> 654 canonical IDs because IN-HR-005 and IN-HR-014 "
                "have dual historical bridge entries (Haryana corrected_tracked_flag=0, Chandigarh corrected_tracked_flag=1)."
            ),
            "excluded_or_external_hosted_15": excluded_15,
            "chandigarh_transfers": chandigarh_transfers,
            "national_proposed_operating": sum(1 for r in rows if int(r["national_proposed_operating"] or 0) == 1),
            "commercial_operating_physical": sum(1 for r in rows if r["national_lifecycle"] == "Commercial_Operating_Physical"),
            "government_operating_physical": sum(1 for r in rows if r["national_lifecycle"] == "Government_Operating_Physical"),
            "verified_construction_pipeline": sum(1 for r in rows if r["national_lifecycle"] == "Verified_Construction_Pipeline"),
            "procurement_stage_projects": sum(1 for r in rows if r["national_lifecycle"] == "Procurement_Stage_Project"),
            "announced_proposals": sum(1 for r in rows if r["national_lifecycle"] == "Pre_Construction_or_Uncommitted_Proposal"),
            "conditional_candidates": sum(1 for r in rows if r["national_lifecycle"] == "Conditional_Physical_Candidate"),
            "grade_c_unverified": sum(1 for r in rows if str(r["national_lifecycle"] or "").startswith("Grade_C")),
            "academic_hpc_subset": sum(1 for r in rows if int(r["academic_subset"] or 0) == 1),
            "public_location_records": sum(1 for r in rows if r["is_public_marker"]),
            "additional_research_references": 169,
            "alternate_coordinate_overrides": len(meta["alternate_override_ids"]),
            "alternate_override_ids": meta["alternate_override_ids"],
            "baseline_display_locations": len(base_disp),
            "baseline_distinct_coordinates": len(base_coords),
            "baseline_index_only_records": len(rows) - len(base_disp),
            "phase16c_enrichment_available": meta["enrichment_available"],
            "phase16c_enrichment_applied": meta["enrichment_applied"],
            "display_locations_total": len(cur_disp),
            "distinct_coordinates_total": len(cur_coords),
            "index_only_records_total": len(rows) - len(cur_disp),
            "exact_location_records": sum(1 for r in rows if r["exact_distance_calculation_eligibility"] == 1),
            "approximate_location_records": sum(1 for r in cur_disp if r["exact_distance_calculation_eligibility"] == 0),
            "web_evidence_linked_records": sum(1 for r in rows if r.get("web_url")),
            "reconciled_district_assignments": sum(1 for r in rows if r["district_resolved"]),
            "unresolved_or_multi_district": sum(1 for r in rows if not r["district_resolved"]),
            "flag_disagreements_original": meta["flag_reconciliation_total"],
            "flag_disagreements_resolved": meta["flag_reconciliation_resolved"],
            "flag_disagreements_open": meta["flag_reconciliation_open"],
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Full Local Research Map FeatureCollection (654 records + 36 badges)
# ---------------------------------------------------------------------------

@router.get("/map", dependencies=[Depends(_allow_params("include_enrichment"))])
def india_research_map(include_enrichment: bool = Query(True)):
    conn = _verify_and_get_ro_conn()
    try:
        rows, meta = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY iso_code ASC"))
        labels_gj = _load_json_safe(REGION_LABELS_PATH, {"type": "FeatureCollection", "features": []})
        # Strictly verify labels are never flagged as facility points
        region_labels = []
        for f in labels_gj.get("features", []):
            p = dict(f.get("properties") or {})
            p["facility_point"] = False
            region_labels.append({"type": "Feature", "geometry": f.get("geometry"), "properties": p})

        enr_by_jid: Dict[str, int] = {}
        for r in rows:
            if r["is_phase16c_enriched"]:
                enr_by_jid[r["jurisdiction_id"]] = enr_by_jid.get(r["jurisdiction_id"], 0) + 1
        for st in states:
            st["phase16c_enriched_added"] = enr_by_jid.get(st["jurisdiction_id"], 0)
            st["total_display_locations"] = st["public_points"] + st["additional_context"] + st["phase16c_enriched_added"]

        features = []
        for r in rows:
            geom = None
            if r["display_lat"] is not None and r["display_lon"] is not None:
                geom = {"type": "Point", "coordinates": [r["display_lon"], r["display_lat"]]}
            features.append({"type": "Feature", "geometry": geom, "properties": r})

        alt_overrides = [
            {
                "canonical_entity_id": r["canonical_entity_id"],
                "historical_facility_id": r["historical_facility_id"],
                "entity_name": r["entity_name"],
                "jurisdiction_id": r["jurisdiction_id"],
                "state_ut": r["state_ut"],
                "public_coords_lonlat": r["public_coords_lonlat"],
                "local_override_coords_lonlat": r["local_override_coords_lonlat"],
                "location_basis": r["location_basis"],
            }
            for r in rows
            if r["is_alternate_override"]
        ]

        return {
            "type": "FeatureCollection",
            "api_version": "v2-research-india-16c",
            "access_scope": "LOCAL_LOOPBACK_ONLY_READ_ONLY",
            "actual_production_eligibility": None,
            "nearest_dc_service_status": "LIMITED_COVERAGE_UNAVAILABLE",
            "include_enrichment": include_enrichment,
            "metadata": {
                "canonical_total": len(features),
                "baseline_display_total": sum(1 for r in rows if r["baseline_display_lat"] is not None),
                "display_total": sum(1 for f in features if f["geometry"] is not None),
                "distinct_coordinates": len({tuple(f["geometry"]["coordinates"]) for f in features if f["geometry"] is not None}),
                "index_only_total": sum(1 for f in features if f["geometry"] is None),
                "enrichment_applied": meta["enrichment_applied"],
                "alternate_override_count": len(alt_overrides),
                "governance_notice": "Local research overlay only. Public endpoint /api/v2/national/map/geojson remains unchanged (65 pins / 589 NULL). Never use approximate display coords for exact well distance.",
            },
            "alternate_overrides": alt_overrides,
            "states_summary": states,
            "region_labels": {"type": "FeatureCollection", "features": region_labels},
            "features": features,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. States (36) & Boundaries
# ---------------------------------------------------------------------------

@router.get("/states", dependencies=[Depends(_allow_params("include_enrichment", "q"))])
def india_research_states(include_enrichment: bool = Query(True), q: Optional[str] = Query(None)):
    conn = _verify_and_get_ro_conn()
    try:
        rows, _ = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        states = _rows(conn.execute("SELECT * FROM map_states ORDER BY iso_code ASC"))
        by_jid: Dict[str, List[Dict[str, Any]]] = {}
        for r in rows:
            by_jid.setdefault(r["jurisdiction_id"], []).append(r)

        out = []
        ql = (q or "").strip().lower()
        for st in states:
            if ql and ql not in st["state_ut"].lower() and ql not in st["iso_code"].lower() and ql not in st["jurisdiction_id"].lower():
                continue
            srows = by_jid.get(st["jurisdiction_id"], [])
            enr_added = sum(1 for r in srows if r["is_phase16c_enriched"])
            out.append({
                **st,
                "commercial_operating": sum(1 for r in srows if r["national_lifecycle"] == "Commercial_Operating_Physical"),
                "government_operating": sum(1 for r in srows if r["national_lifecycle"] == "Government_Operating_Physical"),
                "construction_pipeline": sum(1 for r in srows if r["national_lifecycle"] == "Verified_Construction_Pipeline"),
                "procurement_stage": sum(1 for r in srows if r["national_lifecycle"] == "Procurement_Stage_Project"),
                "announced_proposals": sum(1 for r in srows if r["national_lifecycle"] == "Pre_Construction_or_Uncommitted_Proposal"),
                "conditional_candidates": sum(1 for r in srows if r["national_lifecycle"] == "Conditional_Physical_Candidate"),
                "grade_c_unverified": sum(1 for r in srows if str(r["national_lifecycle"] or "").startswith("Grade_C")),
                "baseline_display_locations": st["public_points"] + st["additional_context"],
                "phase16c_enriched_added": enr_added,
                "display_locations_total": st["public_points"] + st["additional_context"] + enr_added,
                "index_only_current": st["index_only"] - enr_added,
                "coverage_category": (
                    "VERIFIED_OPERATING_IDENTIFIED"
                    if st["proposed_operating"] > 0
                    else ("OTHER_TRACKED_ONLY" if st["records"] > 0 else "NO_VERIFIED_FACILITY")
                ),
            })
        return {
            "api_version": "v2-research-india-16c",
            "actual_production_eligibility": None,
            "total_items": len(out),
            "items": out,
        }
    finally:
        conn.close()


@router.get("/boundaries", dependencies=[Depends(_allow_params("include_enrichment"))])
def india_research_boundaries(include_enrichment: bool = Query(True)):
    if not STATE_BOUNDARIES_PATH.exists():
        raise HTTPException(status_code=503, detail="India 36-state boundary GeoJSON is unavailable.")
    gj = json.loads(STATE_BOUNDARIES_PATH.read_text(encoding="utf-8"))
    st_data = india_research_states(include_enrichment=include_enrichment, q=None)
    st_map = {s["jurisdiction_id"]: s for s in st_data["items"]}
    enriched = []
    for f in gj.get("features") or []:
        p = dict(f.get("properties") or {})
        m = st_map.get(p.get("jurisdiction_id"), {})
        p.update(m)
        enriched.append({"type": "Feature", "geometry": f.get("geometry"), "properties": p})
    return {
        "type": "FeatureCollection",
        "metadata": gj.get("metadata", {}),
        "actual_production_eligibility": None,
        "features": enriched,
    }


# ---------------------------------------------------------------------------
# 4. Districts (792 revenue districts keyed by district_key + unresolved bucket)
# ---------------------------------------------------------------------------

@router.get("/districts", dependencies=[Depends(_allow_params("jurisdiction_id", "q", "include_unresolved"))])
def india_research_districts(
    jurisdiction_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    include_unresolved: bool = Query(True),
):
    conn = _verify_and_get_ro_conn()
    try:
        where_clauses: List[str] = []
        params: List[Any] = []
        if jurisdiction_id and jurisdiction_id != "ALL":
            where_clauses.append("jurisdiction_id = ?")
            params.append(jurisdiction_id.strip())
        if q:
            like = f"%{q.strip()}%"
            where_clauses.append("(district LIKE ? OR state_ut LIKE ? OR district_key LIKE ?)")
            params.extend([like, like, like])
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        items = _rows(
            conn.execute(
                f"SELECT * FROM map_districts {where_sql} ORDER BY state_ut ASC, district ASC",
                params,
            )
        )
        for it in items:
            it["boundary_geometry_status"] = "UNAVAILABLE"

        unresolved_count = 0
        if include_unresolved:
            u_params: List[Any] = []
            u_where = "WHERE (district_key IS NULL OR district_key = '')"
            if jurisdiction_id and jurisdiction_id != "ALL":
                u_where += " AND jurisdiction_id = ?"
                u_params.append(jurisdiction_id.strip())
            unresolved_count = conn.execute(f"SELECT COUNT(*) FROM map_entities {u_where}", u_params).fetchone()[0]

        return {
            "api_version": "v2-research-india-16c",
            "actual_production_eligibility": None,
            "total_items": len(items),
            "reconciled_records_sum": sum(int(i["records"] or 0) for i in items),
            "unresolved_or_multi_area_records": unresolved_count,
            "district_polygon_status": "UNAVAILABLE",
            "items": items,
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Facilities List (Full filter set + bounded pagination)
# ---------------------------------------------------------------------------

@router.get(
    "/facilities",
    dependencies=[
        Depends(
            _allow_params(
                "jurisdiction_id",
                "district_key",
                "operator",
                "facility_category",
                "lifecycle",
                "precision_class",
                "evidence_grade",
                "has_location",
                "has_web_evidence",
                "flag_disagreement",
                "academic_subset",
                "include_enrichment",
                "q",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def india_research_facilities(
    jurisdiction_id: Optional[str] = Query(None),
    district_key: Optional[str] = Query(None),
    operator: Optional[str] = Query(None),
    facility_category: Optional[str] = Query(None),
    lifecycle: Optional[str] = Query(None),
    precision_class: Optional[str] = Query(None),
    evidence_grade: Optional[str] = Query(None),
    has_location: Optional[bool] = Query(None),
    has_web_evidence: Optional[bool] = Query(None),
    flag_disagreement: Optional[bool] = Query(None),
    academic_subset: Optional[bool] = Query(None),
    include_enrichment: bool = Query(True),
    q: Optional[str] = Query(None),
    sort_by: str = Query("historical_facility_id"),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=700),
):
    allowed_sorts = {
        "historical_facility_id",
        "canonical_entity_id",
        "entity_name",
        "state_ut",
        "district",
        "operator_label",
        "national_lifecycle",
        "precision_class",
        "evidence_grade",
    }
    if sort_by not in allowed_sorts:
        raise HTTPException(status_code=400, detail=f"Invalid sort_by '{sort_by}'. Allowed: {sorted(allowed_sorts)}")
    if sort_order.upper() not in ("ASC", "DESC"):
        raise HTTPException(status_code=400, detail="sort_order must be ASC or DESC.")

    conn = _verify_and_get_ro_conn()
    try:
        rows, _ = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        filtered = _apply_facility_filters(
            rows,
            jurisdiction_id=jurisdiction_id,
            district_key=district_key,
            operator=operator,
            facility_category=facility_category,
            lifecycle=lifecycle,
            precision_class=precision_class,
            evidence_grade=evidence_grade,
            has_location=has_location,
            has_web_evidence=has_web_evidence,
            flag_disagreement=flag_disagreement,
            academic_subset=academic_subset,
            q=q,
        )
        reverse = sort_order.upper() == "DESC"
        filtered.sort(key=lambda r: str(r.get(sort_by) or "").lower(), reverse=reverse)
        total = len(filtered)
        offset = (page - 1) * page_size
        page_items = filtered[offset : offset + page_size]

        return {
            "api_version": "v2-research-india-16c",
            "actual_production_eligibility": None,
            "pagination": {
                "page": page,
                "page_size": page_size,
                "total_items": total,
                "total_pages": max(1, (total + page_size - 1) // page_size),
            },
            "items": page_items,
        }
    finally:
        conn.close()


def _apply_facility_filters(
    rows: List[Dict[str, Any]],
    *,
    jurisdiction_id: Optional[str] = None,
    district_key: Optional[str] = None,
    operator: Optional[str] = None,
    facility_category: Optional[str] = None,
    lifecycle: Optional[str] = None,
    precision_class: Optional[str] = None,
    evidence_grade: Optional[str] = None,
    has_location: Optional[bool] = None,
    has_web_evidence: Optional[bool] = None,
    flag_disagreement: Optional[bool] = None,
    academic_subset: Optional[bool] = None,
    q: Optional[str] = None,
) -> List[Dict[str, Any]]:
    ql = (q or "").strip().lower()
    out = []
    for r in rows:
        if jurisdiction_id and jurisdiction_id != "ALL" and r["jurisdiction_id"] != jurisdiction_id.strip():
            continue
        if district_key and district_key != "ALL":
            if district_key == "__UNRESOLVED__":
                if r["district_key"]:
                    continue
            elif r["district_key"] != district_key.strip():
                continue
        if operator and operator != "ALL" and (r.get("operator_label") or "") != operator:
            continue
        if facility_category and facility_category != "ALL" and r.get("facility_category") != facility_category:
            continue
        if lifecycle and lifecycle != "ALL" and r.get("national_lifecycle") != lifecycle:
            continue
        if precision_class and precision_class != "ALL" and r.get("precision_class") != precision_class:
            continue
        if evidence_grade and evidence_grade != "ALL" and r.get("evidence_grade") != evidence_grade:
            continue
        if has_location is True and not r["has_display_location"]:
            continue
        if has_location is False and r["has_display_location"]:
            continue
        if has_web_evidence is True and not r.get("web_url"):
            continue
        if has_web_evidence is False and r.get("web_url"):
            continue
        if flag_disagreement is True and not r["is_flag_disagreement"]:
            continue
        if flag_disagreement is False and r["is_flag_disagreement"]:
            continue
        if academic_subset is True and int(r["academic_subset"] or 0) != 1:
            continue
        if academic_subset is False and int(r["academic_subset"] or 0) == 1:
            continue
        if ql:
            hay = " ".join(
                str(r.get(k) or "")
                for k in (
                    "canonical_entity_id",
                    "historical_facility_id",
                    "entity_name",
                    "operator_label",
                    "state_ut",
                    "district",
                    "source_district",
                    "web_place",
                    "enrichment_locality",
                )
            ).lower()
            if ql not in hay:
                continue
        out.append(r)
    return out


# ---------------------------------------------------------------------------
# 6. Facility Detail Drawer (Sections A-F, strictly allowlisted — NO raw_state_json!)
# ---------------------------------------------------------------------------

@router.get("/facilities/{entity_id}", dependencies=[Depends(_allow_params("include_enrichment"))])
def india_research_facility_detail(entity_id: str, include_enrichment: bool = Query(True)):
    eid = entity_id.strip()
    conn = _verify_and_get_ro_conn()
    try:
        rows, _ = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        ent = next(
            (r for r in rows if r["canonical_entity_id"] == eid or r["historical_facility_id"] == eid),
            None,
        )
        if not ent:
            raise HTTPException(status_code=404, detail=f"India research entity '{eid}' not found.")

        cid = ent["canonical_entity_id"]
        fid = ent["historical_facility_id"]
        jid = ent["jurisdiction_id"]
        dist_name = ent.get("district")

        # B. Technical capacity (exact raw units; never summed)
        capacities = _rows(
            conn.execute(
                "SELECT capacity_obs_id, unit_class, numeric_quantity, raw_text FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id ASC",
                (cid,),
            )
        )
        hardware = _rows(
            conn.execute(
                "SELECT hw_obs_id, origin_layer, system_or_model, accelerator_or_cpu, compute_capacity, rack_or_node_count, source_artifact FROM atomic_hardware_observations WHERE host_or_facility_id IN (?, ?) ORDER BY hw_obs_id ASC",
                (cid, fid),
            )
        )
        hpc_hosts = _rows(
            conn.execute(
                "SELECT hpc_record_id, host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ? ORDER BY hpc_record_id ASC",
                (cid,),
            )
        )

        # C. Electricity & sustainability (strictly jurisdiction-scoped!)
        tariffs = _rows(
            conn.execute(
                "SELECT tariff_obs_id, regulatory_order, consumer_category, charge_type, tariff_value, billing_unit, effective_period, schedule_status FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC",
                (jid,),
            )
        )
        emissions = _rows(
            conn.execute(
                "SELECT gen_obs_id, reporting_period, metric_or_source, capacity_or_value, unit, ef_methodology FROM generation_emissions_observations WHERE jurisdiction_id = ? ORDER BY gen_obs_id ASC",
                (jid,),
            )
        )

        # D. Water, groundwater & climate (exact district match where resolved, statewide separated!)
        water_state = _rows(
            conn.execute(
                "SELECT ww_obs_id, metric_domain, location_or_entity, measured_value, unit, reporting_period FROM water_wastewater_observations WHERE jurisdiction_id = ? ORDER BY ww_obs_id ASC",
                (jid,),
            )
        )
        gw_district = []
        if dist_name:
            gw_district = _rows(
                conn.execute(
                    "SELECT dist_gw_id, district_name, assessment_year, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct, category, source_page_table FROM cgwb_district_year_observations WHERE jurisdiction_id = ? AND lower(district_name) = lower(?) ORDER BY assessment_year ASC",
                    (jid, dist_name),
                )
            )
        gw_statewide = _rows(
            conn.execute(
                "SELECT sw_obs_id, assessment_year, metric_or_scope, extractable_resource, total_extraction, unit, published_stage_pct, calculated_stage_pct FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ? ORDER BY assessment_year ASC",
                (jid,),
            )
        )
        climate = _rows(
            conn.execute(
                "SELECT clim_obs_id, station_or_scope, normal_period, month_or_metric, measured_value, unit, published_annual_value FROM imd_climate_station_observations WHERE jurisdiction_id = ? ORDER BY clim_obs_id ASC",
                (jid,),
            )
        )
        env_regs = _rows(
            conn.execute(
                "SELECT env_obs_id, authority_or_regime, title_or_rule, effective_year, status_or_summary FROM environmental_regulatory_observations WHERE jurisdiction_id = ? ORDER BY env_obs_id ASC",
                (jid,),
            )
        )

        # E. Financial, corporate & policy (jurisdiction-scoped — never misallocated to facility!)
        budgets = _rows(
            conn.execute(
                "SELECT budget_obs_id, fiscal_year, demand_or_scheme, amount_reported, unit FROM budget_demand_observations WHERE jurisdiction_id = ? ORDER BY budget_obs_id ASC",
                (jid,),
            )
        )
        financing = _rows(
            conn.execute(
                "SELECT fin_obs_id, entity_or_project, instrument_or_type, amount_reported, reporting_year FROM financing_debt_observations WHERE jurisdiction_id = ? ORDER BY fin_obs_id ASC",
                (jid,),
            )
        )
        policies = _rows(
            conn.execute(
                "SELECT pol_obs_id, policy_title, issuing_authority, effective_year, incentive_or_status FROM policy_regulatory_observations WHERE jurisdiction_id = ? ORDER BY pol_obs_id ASC",
                (jid,),
            )
        )

        # F. Research verification & allowlisted metadata (NEVER expose raw_state_json!)
        src_row = conn.execute("SELECT source_id, filename, drive_url, sha256 FROM map_sources WHERE source_id = ?", (ent.get("source_id"),)).fetchone()
        _, flag_by_cid = _load_flag_recon_map()
        flag_entry = flag_by_cid.get(cid)
        enr_entry = _load_enrichment_map().get(cid)

        missing_fields = []
        if not ent["has_display_location"]:
            missing_fields.append("Display coordinates (unavailable or withheld)")
        if not ent["district_resolved"]:
            missing_fields.append("Reconciled single revenue district")
        if not capacities:
            missing_fields.append("Facility-level typed IT/power capacity")
        if not hardware:
            missing_fields.append("Facility-level server/GPU/rack hardware disclosures")
        if not gw_district:
            missing_fields.append("Exact district-year CGWB groundwater record")

        return {
            "api_version": "v2-research-india-16c",
            "actual_production_eligibility": None,
            "identity": {
                "canonical_entity_id": cid,
                "historical_facility_id": fid,
                "entity_name": ent["entity_name"],
                "operator_label": ent["operator_label"],
                "operator_raw": ent["operator_raw"],
                "facility_type": ent["facility_type"],
                "facility_category": ent["facility_category"],
                "jurisdiction_id": jid,
                "state_ut": ent["state_ut"],
                "iso_code": ent["iso_code"],
                "district_key": ent["district_key"],
                "district": ent["district"],
                "source_district": ent["source_district"],
                "source_locality": ent["source_locality"] or ent["enrichment_locality"],
                "coordinate_precision": ent["precision_class"],
                "coordinate_status": ent["coordinate_status"],
                "location_source": ent["location_source"],
                "display_lat": ent["display_lat"],
                "display_lon": ent["display_lon"],
                "exact_distance_calculation_eligibility": ent["exact_distance_calculation_eligibility"],
                "is_alternate_override": ent["is_alternate_override"],
                "public_coords_lonlat": ent["public_coords_lonlat"],
                "local_override_coords_lonlat": ent["local_override_coords_lonlat"],
                "evidence_grade": ent["evidence_grade"],
                "national_lifecycle": ent["national_lifecycle"],
                "national_proposed_operating": ent["national_proposed_operating"],
                "state_operating_flag": ent["state_operating_flag"],
                "state_segment": ent["state_segment"],
                "state_status": ent["state_status"],
                "academic_subset": ent["academic_subset"],
                "in_frozen_db": ent["in_frozen_db"],
            },
            "technical_capacity": {
                "scope_note": "Facility-level observations preserved in original units; never summed across conflicting bases or inferred from racks.",
                "typed_capacity_observations": capacities,
                "atomic_hardware_observations": hardware,
                "academic_hpc_hosts": hpc_hosts,
            },
            "electricity_and_sustainability": {
                "scope_note": "State/regulatory-level context ONLY — not metered facility electricity consumption or facility carbon footprint.",
                "tariff_count": len(tariffs),
                "tariffs": tariffs,
                "emissions_count": len(emissions),
                "emissions": emissions,
            },
            "water_and_groundwater": {
                "scope_note": "Exact-key district matching where available; statewide observations separated (NAT-I34). Approximate display pins are NEVER used for well-distance calculations.",
                "nearest_well_distance_status": "LIMITED_COVERAGE_UNAVAILABLE" if ent["exact_distance_calculation_eligibility"] == 0 else "EXACT_POINT_ELIGIBLE_REQUIRES_AQUIFER_CHECK",
                "cgwb_district_year_count": len(gw_district),
                "cgwb_district_year": gw_district,
                "cgwb_statewide_year_count": len(gw_statewide),
                "cgwb_statewide_year": gw_statewide,
                "water_wastewater_count": len(water_state),
                "water_wastewater": water_state,
                "climate_count": len(climate),
                "climate": climate,
                "environmental_regulations": env_regs,
            },
            "financial_and_corporate": {
                "scope_note": "State-level budget and corporate financing disclosures ONLY — never attributed to an individual building without explicit allocation evidence.",
                "budgets_count": len(budgets),
                "budgets": budgets,
                "financing_count": len(financing),
                "financing": financing,
                "policies": policies,
            },
            "research_verification": {
                "source_metadata": dict(src_row) if src_row else None,
                "sheet": ent["sheet"],
                "source_row": ent["source_row"],
                "source_url": ent["source_url"],
                "web_place": ent["web_place"],
                "web_url": ent["web_url"],
                "area_url": ent["area_url"],
                "review_note": ent["review_note"],
                "location_basis": ent["location_basis"],
                "phase16c_enrichment": enr_entry,
                "flag_reconciliation": flag_entry,
                "missing_data_items": missing_fields,
                "governance_notice": "Raw private workbook JSON is strictly withheld from API responses. Missing values remain NULL.",
            },
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 7. State Complete Resources (Zero Silent Truncation!)
# ---------------------------------------------------------------------------

@router.get("/state-resources/{jurisdiction_id}", dependencies=[Depends(_allow_params("assessment_year"))])
def india_research_state_resources(jurisdiction_id: str, assessment_year: Optional[str] = Query(None)):
    jid = jurisdiction_id.strip()
    conn = _verify_and_get_ro_conn()
    try:
        st = conn.execute("SELECT * FROM map_states WHERE jurisdiction_id = ?", (jid,)).fetchone()
        if not st:
            raise HTTPException(status_code=404, detail=f"Jurisdiction '{jid}' not found.")

        gw_years = [
            r[0]
            for r in conn.execute(
                """
                SELECT DISTINCT assessment_year FROM cgwb_district_year_observations WHERE jurisdiction_id = ?
                UNION
                SELECT DISTINCT assessment_year FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ?
                ORDER BY 1
                """,
                (jid, jid),
            ).fetchall()
            if r[0]
        ]
        yr_sql = " AND assessment_year = ?" if assessment_year else ""
        yr_params: Tuple[Any, ...] = (jid, assessment_year.strip()) if assessment_year else (jid,)

        # Complete bounded retrieval — NO silent LIMIT 120 / 50 / 30 truncation!
        gw_dist = _rows(conn.execute(f"SELECT * FROM cgwb_district_year_observations WHERE jurisdiction_id = ?{yr_sql} ORDER BY district_name ASC, assessment_year ASC", yr_params))
        gw_sw = _rows(conn.execute(f"SELECT * FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ?{yr_sql} ORDER BY assessment_year ASC", yr_params))
        tariffs = _rows(conn.execute("SELECT * FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC", (jid,)))
        emissions = _rows(conn.execute("SELECT * FROM generation_emissions_observations WHERE jurisdiction_id = ? ORDER BY gen_obs_id ASC", (jid,)))
        water = _rows(conn.execute("SELECT * FROM water_wastewater_observations WHERE jurisdiction_id = ? ORDER BY ww_obs_id ASC", (jid,)))
        climate = _rows(conn.execute("SELECT * FROM imd_climate_station_observations WHERE jurisdiction_id = ? ORDER BY clim_obs_id ASC", (jid,)))
        policies = _rows(conn.execute("SELECT * FROM policy_regulatory_observations WHERE jurisdiction_id = ? ORDER BY pol_obs_id ASC", (jid,)))
        env_reg = _rows(conn.execute("SELECT * FROM environmental_regulatory_observations WHERE jurisdiction_id = ? ORDER BY env_obs_id ASC", (jid,)))
        budgets = _rows(conn.execute("SELECT * FROM budget_demand_observations WHERE jurisdiction_id = ? ORDER BY budget_obs_id ASC", (jid,)))

        return {
            "api_version": "v2-research-india-16c",
            "actual_production_eligibility": None,
            "truncation_policy": "COMPLETE_BOUNDED_RETRIEVAL_NO_SILENT_LIMIT",
            "state": dict(st),
            "district_polygon_status": "UNAVAILABLE",
            "available_gw_assessment_years": gw_years,
            "applied_assessment_year": assessment_year,
            "section_totals": {
                "groundwater_district_year": len(gw_dist),
                "groundwater_statewide_year": len(gw_sw),
                "tariffs": len(tariffs),
                "emissions": len(emissions),
                "water_wastewater": len(water),
                "climate": len(climate),
                "policies": len(policies),
                "environmental_regulations": len(env_reg),
                "budgets": len(budgets),
            },
            "groundwater_district_year": gw_dist,
            "groundwater_statewide_year": gw_sw,
            "tariffs": tariffs,
            "emissions": emissions,
            "water_wastewater": water,
            "climate": climate,
            "policies": policies,
            "environmental_regulations": env_reg,
            "budgets": budgets,
            "boundary_notice": "Statewide observations are strictly separated from district observations (NAT-I34). Mainland emission factors are never substituted for isolated islands (NAT-I33).",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 8. Location Audit & Flag Discrepancy Reconciliation Registers
# ---------------------------------------------------------------------------

@router.get("/location-audit", dependencies=[Depends(_allow_params("classification", "jurisdiction_id"))])
def india_research_location_audit(classification: Optional[str] = Query(None), jurisdiction_id: Optional[str] = Query(None)):
    miss = _load_json_safe(MISSING_LOC_PATH, {"total_missing_display_locations": 0, "classification_counts": {}, "records": []})
    enr = _load_json_safe(ENRICHMENT_PATH, {"recovered_count": 0, "records": []})
    pub_coords, ctx_coords = _load_public_and_context_overrides()
    alt_ids = sorted(set(pub_coords) & set(ctx_coords))

    records = miss.get("records", [])
    if classification and classification != "ALL":
        records = [r for r in records if r.get("classification") == classification]
    if jurisdiction_id and jurisdiction_id != "ALL":
        records = [r for r in records if r.get("jurisdiction_id") == jurisdiction_id]

    return {
        "api_version": "v2-research-india-16c",
        "actual_production_eligibility": None,
        "baseline_missing_total": miss.get("total_missing_display_locations", 0),
        "classification_counts": miss.get("classification_counts", {}),
        "alternate_override_ids": alt_ids,
        "phase16c_recovered_count": enr.get("recovered_count", 0),
        "phase16c_recovered_records": enr.get("records", []),
        "filtered_missing_count": len(records),
        "records": records,
    }


@router.get("/flag-reconciliation", dependencies=[Depends(_allow_params("review_status", "jurisdiction_id"))])
def india_research_flag_reconciliation(review_status: Optional[str] = Query(None), jurisdiction_id: Optional[str] = Query(None)):
    data, _ = _load_flag_recon_map()
    records = data.get("records", [])
    if review_status and review_status != "ALL":
        records = [r for r in records if r.get("review_status") == review_status]
    if jurisdiction_id and jurisdiction_id != "ALL":
        records = [r for r in records if r.get("jurisdiction_id") == jurisdiction_id]
    return {
        "api_version": "v2-research-india-16c",
        "actual_production_eligibility": None,
        "total_discrepancies": data.get("total_discrepancies", 0),
        "resolved_count": data.get("resolved_count", 0),
        "open_count": data.get("open_count", 0),
        "category_counts": data.get("category_counts", {}),
        "review_status_counts": data.get("review_status_counts", {}),
        "policy": data.get("policy"),
        "filtered_count": len(records),
        "records": records,
    }


# ---------------------------------------------------------------------------
# 9. Permitted CSV Export (Formula-injection safe, no private raw JSON)
# ---------------------------------------------------------------------------

@router.get(
    "/export-csv",
    dependencies=[
        Depends(
            _allow_params(
                "jurisdiction_id",
                "district_key",
                "operator",
                "facility_category",
                "lifecycle",
                "precision_class",
                "evidence_grade",
                "has_location",
                "has_web_evidence",
                "flag_disagreement",
                "academic_subset",
                "include_enrichment",
                "q",
            )
        )
    ],
)
def india_research_export_csv(
    jurisdiction_id: Optional[str] = Query(None),
    district_key: Optional[str] = Query(None),
    operator: Optional[str] = Query(None),
    facility_category: Optional[str] = Query(None),
    lifecycle: Optional[str] = Query(None),
    precision_class: Optional[str] = Query(None),
    evidence_grade: Optional[str] = Query(None),
    has_location: Optional[bool] = Query(None),
    has_web_evidence: Optional[bool] = Query(None),
    flag_disagreement: Optional[bool] = Query(None),
    academic_subset: Optional[bool] = Query(None),
    include_enrichment: bool = Query(True),
    q: Optional[str] = Query(None),
):
    conn = _verify_and_get_ro_conn()
    try:
        rows, _ = _fetch_enriched_entities(conn, include_enrichment=include_enrichment)
        filtered = _apply_facility_filters(
            rows,
            jurisdiction_id=jurisdiction_id,
            district_key=district_key,
            operator=operator,
            facility_category=facility_category,
            lifecycle=lifecycle,
            precision_class=precision_class,
            evidence_grade=evidence_grade,
            has_location=has_location,
            has_web_evidence=has_web_evidence,
            flag_disagreement=flag_disagreement,
            academic_subset=academic_subset,
            q=q,
        )
        cols = [
            "canonical_entity_id",
            "historical_facility_id",
            "entity_name",
            "operator_label",
            "facility_category",
            "jurisdiction_id",
            "state_ut",
            "district_key",
            "district",
            "national_lifecycle",
            "national_proposed_operating",
            "state_operating_flag",
            "state_status",
            "academic_subset",
            "precision_class",
            "location_source",
            "display_lat",
            "display_lon",
            "exact_distance_calculation_eligibility",
            "evidence_grade",
            "is_flag_disagreement",
            "flag_review_status",
            "web_url",
            "source_url",
        ]
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(cols)
        for r in filtered:
            writer.writerow([_safe_csv_cell(r.get(c)) for c in cols])
        buf.seek(0)
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="india_research_inventory_phase16c.csv"'},
        )
    finally:
        conn.close()
