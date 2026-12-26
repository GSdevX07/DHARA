"""
Read-only SQLite data-access and governance service layer for Phase 13C.3 V1.1.

Security & Integrity Controls:
  - Strictly read-only connections: SQLite URI `?mode=ro` + `PRAGMA query_only = ON`.
  - Parameterized SQL placeholders (`?`) exclusively; zero dynamic SQL values.
  - Strict allowlists for all sort columns, sort directions, and domain filters.
  - API-01: Physical `country` filters strictly use `f.country = ?` (never `hq_country`).
  - API-02: Zero-facility jurisdictions require `f.facility_id IS NOT NULL` in counts.
  - API-03: Metric-specific EBITDA/CapEx/Debt/Env classifications preserve CALCULATED/ADJUSTED/NPI/PBILDT.
  - API-04: Domain-incompatible query parameters raise HTTP 400 explicitly.
  - API-05: Structured response dicts align cleanly with Pydantic v2 OpenAPI models.
"""

from __future__ import annotations

import math
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from fastapi import HTTPException

DEFAULT_DB_PATH = Path(__file__).resolve().parent.parent / "data" / "sustainability_platform.db"
_DB_PATH_RESOLVER: Callable[[], Path] = lambda: DEFAULT_DB_PATH

US_SCOPE_NOTICE = (
    "US research covers ONLY six selected states (Iowa, Oregon, Arizona, Georgia, Oklahoma, Virginia) "
    "and must NEVER be interpreted or labelled as nationwide US coverage."
)

NO_PARENT_ALLOCATION_NOTICE = (
    "Parent-company financials, debt, expenditure, or corporate-fleet energy/water metrics are NEVER "
    "allocated equally or synthetically divided across individual data-center facilities."
)

NO_HARDWARE_CONVERSION_NOTICE = (
    "Hardware GPU/TPU counts, rack densities (kW), and TDP specifications are strictly inventory "
    "records and must NEVER be converted into estimated actual electricity consumption (kWh/MWh)."
)

EBITDA_CLASSIFICATION_MAP: Dict[str, Tuple[str, str]] = {
    "REPORTED_EBITDA": ("REPORTED", "REPORTED_EBITDA"),
    "CALCULATED_EBITDA": ("CALCULATED", "CALCULATED_EBITDA"),
    "ADJUSTED_EBITDA": ("ADJUSTED", "ADJUSTED_EBITDA"),
    "NPI_NET_PROPERTY_INCOME": ("REPORTED_NON_GAAP_NPI", "NPI_NET_PROPERTY_INCOME"),
    "PBILDT_RATING_AGENCY": ("REPORTED_RATING_AGENCY_PBILDT", "PBILDT_RATING_AGENCY"),
}


def configure_db_path_resolver(resolver: Callable[[], Path]) -> None:
    """Allow main.py (and isolated test runners patching main.DB_PATH) to supply DB path."""
    global _DB_PATH_RESOLVER
    _DB_PATH_RESOLVER = resolver


def get_readonly_conn() -> sqlite3.Connection:
    db_path = Path(_DB_PATH_RESOLVER()).resolve()
    if not db_path.exists():
        raise HTTPException(status_code=503, detail=f"SQLite database not found at {db_path}")
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON;")
    return conn


def _rows_to_dicts(rows: Iterable[sqlite3.Row]) -> List[Dict[str, Any]]:
    return [dict(r) for r in rows]


def _validate_sort(
    sort_by: Optional[str], sort_order: str, allowlist: Dict[str, str], default_key: str
) -> Tuple[str, str, str]:
    key = sort_by or default_key
    if key not in allowlist:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sort_by '{key}'. Allowed values: {sorted(allowlist.keys())}",
        )
    order = sort_order.upper()
    if order not in ("ASC", "DESC"):
        raise HTTPException(status_code=400, detail="Invalid sort_order. Allowed values: ASC, DESC")
    return key, allowlist[key], order


def _paginate_meta(
    page: int, page_size: int, total_items: int, sort_by: Optional[str] = None, sort_order: Optional[str] = None
) -> Dict[str, Any]:
    total_pages = math.ceil(total_items / page_size) if total_items > 0 else 0
    return {
        "page": page,
        "page_size": page_size,
        "total_items": total_items,
        "total_pages": total_pages,
        "sort_by": sort_by,
        "sort_order": sort_order,
    }


def _geo_allocation_status(facility_id: Optional[str], boundary_hint: Optional[str] = None) -> str:
    if facility_id is not None:
        return "ALLOCATED_TO_FACILITY_GEOGRAPHY"
    if boundary_hint and "CORPORATE_FLEET" in boundary_hint.upper():
        return "GLOBAL_CORPORATE_FLEET_UNALLOCATED"
    return "UNMAPPED_GLOBAL_OR_PROGRAMME"


def _classify_ebitda(metric_type: Optional[str], val: Optional[float]) -> Tuple[str, str]:
    if val is None or not metric_type or metric_type == "UNAVAILABLE":
        return "UNAVAILABLE", "UNAVAILABLE"
    if metric_type in EBITDA_CLASSIFICATION_MAP:
        return EBITDA_CLASSIFICATION_MAP[metric_type]
    return "REPORTED", metric_type


def _derive_financial_reporting_geography(
    entity_name: Optional[str],
    raw_boundary: Optional[str],
    entity_boundary_note: Optional[str] = None,
) -> Optional[str]:
    """
    Determine verified financial/debt reporting geography STRICTLY from
    disclosed entity/boundary evidence in the DB (NEVER falls back to hq_country).
    Returns None (JSON null) when actual reporting geography is unavailable.
    """
    parts = [p for p in (entity_name, raw_boundary, entity_boundary_note) if p]
    if not parts:
        return None
    blob = " | ".join(parts).lower()

    india_markers = (
        "india",
        "railtel",
        "bsnl",
        "ctrls",
        "sify infinit",
        "nxtra",
        "yotta",
        "esds",
        "mpsedc",
        "state data centre",
        "c-dac",
        "puducherry",
        "uttarakhand",
    )
    if any(tok in blob for tok in india_markers):
        # Special case: CapitaLand India Trust is listed in SG but reports India portfolio
        return "India"

    if any(tok in blob for tok in ("global dc", "global switch", "global sol.")):
        return "Global (Consolidated)"

    if "apac/singapore" in blob:
        return "APAC / Singapore"

    if "singapore green loan" in blob or "sin1" in blob:
        return "Singapore"

    return None


def _metric_contract(
    *,
    observation_id: str,
    domain: str,
    metric_name: str,
    metric_type: Optional[str] = None,
    value: Optional[float],
    unit: Optional[str],
    currency: Optional[str],
    unit_scale: Optional[str] = None,
    availability_status: str,
    classification: str,
    accounting_definition: Optional[str] = None,
    assurance_level: Optional[str] = None,
    reporting_period: Optional[str],
    reporting_geography: Optional[str] = None,
    reporting_boundary: Optional[str],
    legal_reporting_entity: Optional[str],
    evidence_grade: Optional[str],
    source_id: Optional[str],
    source_url: Optional[str],
    limitations: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "observation_id": observation_id,
        "domain": domain,
        "metric_name": metric_name,
        "metric_type": metric_type or metric_name,
        "value": value,
        "unit": unit,
        "currency": currency,
        "unit_scale": unit_scale,
        "availability_status": availability_status,
        "classification": classification,
        "accounting_definition": accounting_definition,
        "assurance_level": assurance_level,
        "reporting_period": reporting_period,
        "reporting_geography": reporting_geography,
        "reporting_boundary": reporting_boundary,
        "legal_reporting_entity": legal_reporting_entity,
        "evidence_grade": evidence_grade,
        "source_id": source_id,
        "source_url": source_url,
        "limitations": limitations or [],
    }


def _source_dict(row: sqlite3.Row) -> Dict[str, Any]:
    return {
        "global_source_id": row["global_source_id"],
        "source_url": row["normalized_url"],
        "publisher_or_authority": row["publisher_or_authority"],
        "source_title": row["source_title"],
        "evidence_grade": row["evidence_grade"],
        "publication_date": row["publication_date"],
        "verified_as_of_date": row["verified_as_of_date"],
    }


# ---------------------------------------------------------------------------
# A. GLOBAL RESEARCH OVERVIEW
# ---------------------------------------------------------------------------

def get_overview() -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        tracked = conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0]
        seg_rows = conn.execute(
            "SELECT master_segment, COUNT(*) AS cnt FROM facilities GROUP BY master_segment ORDER BY master_segment"
        ).fetchall()
        seg_map = {r["master_segment"]: r["cnt"] for r in seg_rows}
        verified_op = seg_map.get("Verified_Operating_Physical", 0)
        non_op = tracked - verified_op

        comp_cnt = conn.execute("SELECT COUNT(*) FROM canonical_companies").fetchone()[0]
        jur_cnt = conn.execute("SELECT COUNT(*) FROM jurisdictions").fetchone()[0]
        jur_by_c = {
            r["country"]: r["cnt"]
            for r in conn.execute(
                "SELECT country, COUNT(*) AS cnt FROM jurisdictions GROUP BY country ORDER BY country"
            ).fetchall()
        }
        us_states = [
            r["jurisdiction_name"]
            for r in conn.execute(
                "SELECT jurisdiction_name FROM jurisdictions WHERE country='United States' ORDER BY jurisdiction_name"
            ).fetchall()
        ]
        in_zero = [
            f"{r['jurisdiction_name']} ({r['jurisdiction_id']})"
            for r in conn.execute(
                "SELECT jurisdiction_id, jurisdiction_name FROM jurisdictions WHERE country='India' AND total_tracked_entities=0 ORDER BY jurisdiction_name"
            ).fetchall()
        ]

        coord_num = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE latitude IS NOT NULL AND longitude IS NOT NULL"
        ).fetchone()[0]
        coord_null = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE latitude IS NULL OR longitude IS NULL"
        ).fetchone()[0]
        rooftops = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE facility_rooftop_verified=1"
        ).fetchone()[0]

        elec_cov = _rows_to_dicts(
            conn.execute(
                "SELECT entity_scope_class, unique_disclosure_entities, total_observations FROM v_electricity_unique_entity_coverage ORDER BY entity_scope_class"
            ).fetchall()
        )
        elec_rows_total = conn.execute("SELECT COUNT(*) FROM electricity_observations").fetchone()[0]

        debt_status = {
            r["debt_availability_code"]: r["cnt"]
            for r in conn.execute(
                "SELECT debt_availability_code, COUNT(*) AS cnt FROM company_debt_summary GROUP BY debt_availability_code ORDER BY debt_availability_code"
            ).fetchall()
        }
        debt_inst_total = conn.execute("SELECT COUNT(*) FROM debt_instruments").fetchone()[0]
        debt_inst_ops = conn.execute("SELECT COUNT(DISTINCT canonical_company_id) FROM debt_instruments").fetchone()[0]
        budgets_total = conn.execute("SELECT COUNT(*) FROM unique_government_budgets").fetchone()[0]
        src_total = conn.execute("SELECT COUNT(*) FROM global_sources").fetchone()[0]
        cit_total = conn.execute("SELECT COUNT(*) FROM phase_source_citations").fetchone()[0]

        country_cov = _rows_to_dicts(
            conn.execute(
                """
                SELECT
                    f.country,
                    COUNT(*) AS tracked_entities,
                    SUM(CASE WHEN f.master_segment = 'Verified_Operating_Physical' THEN 1 ELSE 0 END) AS verified_operating_entities,
                    SUM(CASE WHEN f.master_segment != 'Verified_Operating_Physical' THEN 1 ELSE 0 END) AS non_operating_or_context_entities,
                    SUM(CASE WHEN f.latitude IS NOT NULL AND f.longitude IS NOT NULL THEN 1 ELSE 0 END) AS numeric_coordinate_pairs,
                    SUM(CASE WHEN f.latitude IS NULL OR f.longitude IS NULL THEN 1 ELSE 0 END) AS null_coordinate_pairs,
                    SUM(CASE WHEN f.facility_rooftop_verified = 1 THEN 1 ELSE 0 END) AS verified_rooftop_coordinates
                FROM facilities f
                GROUP BY f.country
                ORDER BY f.country
                """
            ).fetchall()
        )
        for row in country_cov:
            if row["country"] == "United States":
                row["denominator_scope"] = "Selected 6 US states only (IA, OR, AZ, GA, OK, VA) — NOT nationwide US."
            elif row["country"] == "India":
                row["denominator_scope"] = "National (All 28 States + 8 UTs = 36 jurisdictions, including zero-facility Lakshadweep)."
            else:
                row["denominator_scope"] = "National city-state inventory."

        return {
            "tracked_entities_total": tracked,
            "verified_operating_entities": verified_op,
            "non_operating_or_context_entities": non_op,
            "segment_breakdown": seg_map,
            "canonical_operators_total": comp_cnt,
            "jurisdictions_total": jur_cnt,
            "jurisdictions_by_country": jur_by_c,
            "us_covered_states_only": us_states,
            "india_zero_facility_jurisdictions": in_zero,
            "coordinates_summary": {
                "numeric_coordinate_pairs": coord_num,
                "null_coordinate_pairs": coord_null,
                "verified_rooftop_coordinates": rooftops,
                "approximate_centroid_numeric_coordinates": coord_num - rooftops,
            },
            "electricity_unique_entity_coverage": elec_cov,
            "electricity_observation_rows_total": elec_rows_total,
            "debt_company_status_counts": debt_status,
            "debt_instruments_total": debt_inst_total,
            "debt_instrument_operators_count": debt_inst_ops,
            "unique_government_budgets_count": budgets_total,
            "global_sources_total": src_total,
            "phase_source_citations_total": cit_total,
            "country_coverage": country_cov,
            "governance_notices": [
                US_SCOPE_NOTICE,
                "All 36 Indian States and UTs are preserved in denominators including genuine zero-facility jurisdictions (Lakshadweep).",
                "Electricity disclosures track 8 unique SINGLE_CAMPUS + 6 OWNED_METRO_CLUSTER entities separately from 51 observation rows; all facility electricity is Operator_Reported (never independently utility-metered).",
                NO_PARENT_ALLOCATION_NOTICE,
                NO_HARDWARE_CONVERSION_NOTICE,
            ],
        }


def list_jurisdictions(
    *,
    country: Optional[str] = None,
    jurisdiction_type: Optional[str] = None,
    operating_coverage_status: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "jurisdiction_id": "jurisdiction_id",
        "country": "country",
        "jurisdiction_name": "jurisdiction_name",
        "total_tracked_entities": "total_tracked_entities",
        "verified_operating_count": "verified_operating_count",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "jurisdiction_id")

    where: List[str] = []
    params: List[Any] = []
    if country is not None:
        where.append("country = ?")
        params.append(country)
    if jurisdiction_type is not None:
        where.append("jurisdiction_type = ?")
        params.append(jurisdiction_type)
    if operating_coverage_status is not None:
        where.append("operating_coverage_status = ?")
        params.append(operating_coverage_status)

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM jurisdictions {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"SELECT * FROM jurisdictions {wsql} ORDER BY {s_col} {s_ord}, jurisdiction_id ASC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "country": country,
                "jurisdiction_type": jurisdiction_type,
                "operating_coverage_status": operating_coverage_status,
            },
            "items": rows,
            "governance_notices": [
                US_SCOPE_NOTICE,
                "Zero-facility Indian UTs (Lakshadweep, JUR-IN-35) are explicitly preserved to keep India's 36-jurisdiction denominator accurate.",
            ],
        }


def list_data_availability(
    *,
    entity_level: Optional[str] = None,
    availability_status: Optional[str] = None,
    facility_id: Optional[str] = None,
    canonical_company_id: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    if entity_level is not None and entity_level not in ("FACILITY", "COMPANY"):
        raise HTTPException(status_code=400, detail="Invalid entity_level. Allowed values: FACILITY, COMPANY")

    allow = {
        "audit_row_id": "audit_row_id",
        "entity_level": "entity_level",
        "availability_status": "availability_status",
        "facility_id": "facility_id",
        "canonical_company_id": "canonical_company_id",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "audit_row_id")

    where: List[str] = []
    params: List[Any] = []
    if entity_level is not None:
        where.append("entity_level = ?")
        params.append(entity_level)
    if availability_status is not None:
        where.append("availability_status = ?")
        params.append(availability_status)
    if facility_id is not None:
        where.append("facility_id = ?")
        params.append(facility_id)
    if canonical_company_id is not None:
        where.append("canonical_company_id = ?")
        params.append(canonical_company_id)

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM data_availability_and_reconciliation {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"SELECT * FROM data_availability_and_reconciliation {wsql} ORDER BY {s_col} {s_ord}, audit_row_id ASC LIMIT ? OFFSET ?",
                [*params, page_size, offset],
            ).fetchall()
        )
        summary_rows = _rows_to_dicts(
            conn.execute(
                f"SELECT entity_level, availability_status, COUNT(*) AS count FROM data_availability_and_reconciliation {wsql} GROUP BY entity_level, availability_status ORDER BY entity_level, availability_status",
                params,
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "entity_level": entity_level,
                "availability_status": availability_status,
                "facility_id": facility_id,
                "canonical_company_id": canonical_company_id,
            },
            "items": rows,
            "status_breakdown_by_level": summary_rows,
            "governance_notices": [
                "Availability statuses explicitly distinguish REPORTED, VERIFIED_ZERO, PARTIAL, HISTORICAL, and UNAVAILABLE without coercing missing disclosures to zero."
            ],
        }


# ---------------------------------------------------------------------------
# B. FACILITY INVENTORY & PROFILES
# ---------------------------------------------------------------------------

def list_facilities(
    *,
    country: Optional[str] = None,
    state_ut: Optional[str] = None,
    master_segment: Optional[str] = None,
    operational_status: Optional[str] = None,
    evidence_grade: Optional[str] = None,
    company_id: Optional[str] = None,
    coordinate_precision: Optional[str] = None,
    has_coordinates: Optional[bool] = None,
    rooftop_verified_only: Optional[bool] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "facility_id": "f.facility_id",
        "facility_name": "f.facility_name",
        "country": "f.country",
        "city": "f.city",
        "master_segment": "f.master_segment",
        "evidence_grade": "f.evidence_grade",
        "it_load_mw": "f.it_load_mw",
        "commissioning_year": "f.commissioning_year",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "facility_id")

    where: List[str] = []
    params: List[Any] = []
    if country is not None:
        where.append("f.country = ?")
        params.append(country)
    if state_ut is not None:
        where.append("(j.jurisdiction_name = ? OR j.jurisdiction_id = ?)")
        params.extend([state_ut, state_ut])
    if master_segment is not None:
        where.append("f.master_segment = ?")
        params.append(master_segment)
    if operational_status is not None:
        where.append("f.operational_status = ?")
        params.append(operational_status)
    if evidence_grade is not None:
        where.append("f.evidence_grade = ?")
        params.append(evidence_grade)
    if company_id is not None:
        where.append("fcm.canonical_company_id = ?")
        params.append(company_id)
    if coordinate_precision is not None:
        where.append("f.coordinate_precision = ?")
        params.append(coordinate_precision)
    if has_coordinates is True:
        where.append("f.latitude IS NOT NULL AND f.longitude IS NOT NULL")
    elif has_coordinates is False:
        where.append("(f.latitude IS NULL OR f.longitude IS NULL)")
    if rooftop_verified_only is True:
        where.append("f.facility_rooftop_verified = 1")
    elif rooftop_verified_only is False:
        where.append("f.facility_rooftop_verified = 0")
    if search:
        where.append("(f.facility_name LIKE ? OR f.city LIKE ? OR f.facility_id LIKE ?)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    base_from = """
        FROM facilities f
        LEFT JOIN jurisdictions j ON f.jurisdiction_id = j.jurisdiction_id
        LEFT JOIN facility_company_map fcm ON f.facility_id = fcm.facility_id
        LEFT JOIN canonical_companies cc ON fcm.canonical_company_id = cc.canonical_company_id
    """
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) {base_from} {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT
                    f.*,
                    j.jurisdiction_name,
                    j.jurisdiction_type,
                    j.iso_3166_2_code,
                    fcm.canonical_company_id,
                    cc.canonical_company_name,
                    fcm.mapping_confidence AS operator_mapping_confidence
                {base_from} {wsql}
                ORDER BY {s_col} {s_ord}, f.facility_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "country": country,
                "state_ut": state_ut,
                "master_segment": master_segment,
                "operational_status": operational_status,
                "evidence_grade": evidence_grade,
                "company_id": company_id,
                "coordinate_precision": coordinate_precision,
                "has_coordinates": has_coordinates,
                "rooftop_verified_only": rooftop_verified_only,
                "search": search,
            },
            "items": rows,
            "governance_notices": [
                US_SCOPE_NOTICE,
                "NULL latitude/longitude and NULL it_load_mw indicate unavailable public disclosures and are never coerced to zero.",
                "Only 3 facilities carry facility_rooftop_verified=1; all remaining numeric coordinates are campus, locality, or city centroids.",
            ],
        }


def _require_facility(conn: sqlite3.Connection, facility_id: str) -> sqlite3.Row:
    row = conn.execute(
        """
        SELECT
            f.*,
            j.jurisdiction_name,
            j.jurisdiction_type,
            j.iso_3166_2_code,
            j.coverage_scope AS jurisdiction_coverage_scope,
            fcm.canonical_company_id,
            fcm.raw_baseline_operator_string,
            fcm.mapping_confidence AS operator_mapping_confidence,
            cc.canonical_company_name,
            cc.operating_entity_legal_name,
            cc.debt_reporting_entity_name,
            cc.ultimate_parent_name
        FROM facilities f
        LEFT JOIN jurisdictions j ON f.jurisdiction_id = j.jurisdiction_id
        LEFT JOIN facility_company_map fcm ON f.facility_id = fcm.facility_id
        LEFT JOIN canonical_companies cc ON fcm.canonical_company_id = cc.canonical_company_id
        WHERE f.facility_id = ?
        """,
        (facility_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Research facility '{facility_id}' not found")
    return row


def get_facility_detail(facility_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        fac = dict(_require_facility(conn, facility_id))
        cooling = conn.execute(
            """
            SELECT fcw.*, gs.normalized_url AS source_url, gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
            FROM facility_cooling_and_water_sources fcw
            LEFT JOIN global_sources gs ON fcw.global_source_id = gs.global_source_id
            WHERE fcw.facility_id = ?
            """,
            (facility_id,),
        ).fetchone()
        avail = conn.execute(
            "SELECT * FROM data_availability_and_reconciliation WHERE facility_id = ? AND entity_level = 'FACILITY'",
            (facility_id,),
        ).fetchone()
        counts = {
            "electricity_observations": conn.execute("SELECT COUNT(*) FROM electricity_observations WHERE facility_id = ?", (facility_id,)).fetchone()[0],
            "pue_and_carbon_observations": conn.execute("SELECT COUNT(*) FROM pue_and_carbon_observations WHERE facility_id = ?", (facility_id,)).fetchone()[0],
            "renewable_energy_disclosures": conn.execute("SELECT COUNT(*) FROM renewable_energy_disclosures WHERE facility_id = ?", (facility_id,)).fetchone()[0],
            "water_observations": conn.execute("SELECT COUNT(*) FROM water_observations WHERE facility_id = ?", (facility_id,)).fetchone()[0],
            "hardware_gpu_tpu_racks": conn.execute("SELECT COUNT(*) FROM hardware_gpu_tpu_racks WHERE facility_id = ?", (facility_id,)).fetchone()[0],
        }
        return {
            "facility": fac,
            "cooling_and_water_source": dict(cooling) if cooling else None,
            "data_availability": dict(avail) if avail else None,
            "linked_observation_counts": counts,
            "governance_notices": [
                NO_PARENT_ALLOCATION_NOTICE,
                "Corporate-fleet energy/water observations without a direct facility_id are NOT attached to this facility.",
            ],
        }


def _shape_elec_row(d: Dict[str, Any]) -> Dict[str, Any]:
    d["geographic_allocation_status"] = _geo_allocation_status(d.get("facility_id"), d.get("entity_scope_class"))
    val = d.get("electricity_mwh")
    rep_geo = d.get("physical_country") or (
        "Global Corporate Fleet (Scope-Wide)" if d["geographic_allocation_status"] == "GLOBAL_CORPORATE_FLEET_UNALLOCATED" else None
    )
    d["standardized_metric"] = _metric_contract(
        observation_id=d["elec_obs_id"],
        domain="electricity",
        metric_name="electricity_consumption",
        metric_type=d.get("measurement_governance") or "electricity_consumption",
        value=val,
        unit="MWh",
        currency=None,
        unit_scale="MWh",
        availability_status="REPORTED" if val is not None else "UNAVAILABLE",
        classification=d.get("measurement_governance") or "UNAVAILABLE",
        accounting_definition=d.get("entity_scope_class"),
        reporting_period=d.get("reporting_year"),
        reporting_geography=rep_geo,
        reporting_boundary=f"{d.get('disclosure_boundary')} ({d.get('entity_scope_class')})",
        legal_reporting_entity=d.get("canonical_company_name"),
        evidence_grade=d.get("source_evidence_grade"),
        source_id=d.get("global_source_id"),
        source_url=d.get("source_url"),
        limitations=[
            "Operator-reported disclosure; NOT independently utility-metered building consumption.",
            "Do not sum multiple reporting years for the same facility; filter is_latest_period=true for latest snapshot.",
        ],
    )
    return d


def _shape_pue_row(d: Dict[str, Any]) -> Dict[str, Any]:
    d["geographic_allocation_status"] = _geo_allocation_status(d.get("facility_id"), d.get("measurement_basis"))
    unit = "ratio (PUE)" if "PUE" in d["metric_class"] else "tCO2e"
    val = d.get("metric_value")
    is_design = d["measurement_basis"] == "DESIGN_OR_TARGET"
    avail = "UNAVAILABLE" if val is None else ("DESIGN_SPECIFICATION" if is_design else "REPORTED")
    cls_label = "DESIGN_SPECIFICATION_NOT_OPERATIONAL" if is_design else d["measurement_basis"]
    rep_geo = d.get("physical_country") or (
        "Global Corporate Fleet (Scope-Wide)" if d["geographic_allocation_status"] == "GLOBAL_CORPORATE_FLEET_UNALLOCATED" else None
    )
    d["standardized_metric"] = _metric_contract(
        observation_id=d["pue_carb_id"],
        domain="pue_and_carbon",
        metric_name=d["metric_class"],
        metric_type=d["measurement_basis"],
        value=val,
        unit=unit,
        currency=None,
        unit_scale=unit,
        availability_status=avail,
        classification=cls_label,
        accounting_definition=d.get("grid_emission_factor_version") or d["measurement_basis"],
        reporting_period=d.get("reporting_year"),
        reporting_geography=rep_geo,
        reporting_boundary=d["measurement_basis"],
        legal_reporting_entity=d.get("canonical_company_name"),
        evidence_grade=d.get("source_evidence_grade"),
        source_id=d.get("global_source_id"),
        source_url=d.get("source_url"),
        limitations=[
            "Design PUE and Operational PUE are kept strictly separate.",
            "Scope 2 Location-based and Market-based tCO2e are never combined into a single total.",
        ],
    )
    return d


def _shape_ren_row(d: Dict[str, Any]) -> Dict[str, Any]:
    d["geographic_allocation_status"] = _geo_allocation_status(d.get("facility_id"), d.get("disclosure_boundary"))
    val = d.get("renewable_share_pct")
    rep_geo = d.get("physical_country") or (
        "Global Corporate Fleet (Scope-Wide)" if d["geographic_allocation_status"] == "GLOBAL_CORPORATE_FLEET_UNALLOCATED" else None
    )
    d["standardized_metric"] = _metric_contract(
        observation_id=d["re_obs_id"],
        domain="renewable_energy",
        metric_name="renewable_share_pct",
        metric_type=d.get("procurement_mechanism") or "renewable_share_pct",
        value=val,
        unit="percent",
        currency=None,
        unit_scale="PERCENT",
        availability_status="REPORTED" if val is not None else "UNAVAILABLE",
        classification=d.get("procurement_mechanism") or ("REPORTED" if val is not None else "UNAVAILABLE"),
        accounting_definition=d.get("procurement_mechanism"),
        reporting_period=d.get("reporting_year"),
        reporting_geography=rep_geo,
        reporting_boundary=d.get("disclosure_boundary"),
        legal_reporting_entity=d.get("canonical_company_name"),
        evidence_grade=d.get("source_evidence_grade"),
        source_id=d.get("global_source_id"),
        source_url=d.get("source_url"),
        limitations=["FACILITY_OR_CAMPUS renewables are separated from CORPORATE_FLEET disclosures."],
    )
    return d


def _shape_water_row(d: Dict[str, Any]) -> Dict[str, Any]:
    d["geographic_allocation_status"] = _geo_allocation_status(d.get("facility_id"), d.get("measurement_boundary"))
    is_wue = d.get("wue_l_per_kwh") is not None or "WUE" in d["water_flow_or_ratio_type"]
    val = d.get("wue_l_per_kwh") if is_wue else d.get("volume_m3")
    unit = "L/kWh" if is_wue else "m3"
    is_design = d["water_flow_or_ratio_type"] == "DESIGN_WUE"
    avail = "UNAVAILABLE" if val is None else ("DESIGN_SPECIFICATION" if is_design else "REPORTED")
    cls_label = "DESIGN_SPECIFICATION_NOT_OPERATIONAL" if is_design else d["water_flow_or_ratio_type"]
    rep_geo = d.get("physical_country") or (
        "Global Corporate Fleet (Scope-Wide)" if d["geographic_allocation_status"] == "GLOBAL_CORPORATE_FLEET_UNALLOCATED" else None
    )
    d["standardized_metric"] = _metric_contract(
        observation_id=d["water_obs_id"],
        domain="water",
        metric_name=d["water_metric_class"],
        metric_type=d["water_flow_or_ratio_type"],
        value=val,
        unit=unit,
        currency=None,
        unit_scale=unit,
        availability_status=avail,
        classification=cls_label,
        accounting_definition=d["water_flow_or_ratio_type"],
        reporting_period=d.get("reporting_year"),
        reporting_geography=rep_geo,
        reporting_boundary=d["measurement_boundary"],
        legal_reporting_entity=d.get("canonical_company_name"),
        evidence_grade=d.get("source_evidence_grade"),
        source_id=d.get("global_source_id"),
        source_url=d.get("source_url"),
        limitations=[
            "Withdrawal, consumption, discharge, recycled/ZLD, operational WUE, and design WUE are strictly separated.",
            "COUNTY_OR_METRO_CLUSTER disclosures represent regional portfolios rather than single metered buildings.",
        ],
    )
    return d


def _shape_hardware_row(d: Dict[str, Any]) -> Dict[str, Any]:
    d["geographic_allocation_status"] = _geo_allocation_status(d.get("facility_id"), None)
    d["synthetic_electricity_estimate_kwh"] = None
    has_units = d.get("disclosed_unit_count") is not None
    has_kw = d.get("max_rack_density_kw") is not None
    val = float(d["disclosed_unit_count"]) if has_units else d.get("max_rack_density_kw")
    unit = "units" if has_units else ("kW_per_rack" if has_kw else None)
    d["standardized_metric"] = _metric_contract(
        observation_id=d["hw_obs_id"],
        domain="hardware",
        metric_name=d["hardware_record_type"],
        metric_type=d["inventory_temporal_status"],
        value=val,
        unit=unit,
        currency=None,
        unit_scale=unit,
        availability_status=d["inventory_temporal_status"],
        classification="HARDWARE_SPECIFICATION_NO_KWH_CONVERSION",
        accounting_definition=d.get("accelerator_model"),
        reporting_period=d["inventory_temporal_status"],
        reporting_geography=d.get("physical_country"),
        reporting_boundary="FACILITY_HARDWARE_INVENTORY" if d.get("facility_id") else "UNMAPPED_HARDWARE_ANNOUNCEMENT",
        legal_reporting_entity=d.get("canonical_company_name"),
        evidence_grade=d.get("source_evidence_grade"),
        source_id=d.get("global_source_id"),
        source_url=d.get("source_url"),
        limitations=[NO_HARDWARE_CONVERSION_NOTICE],
    )
    return d


def get_facility_energy(facility_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        fac = _require_facility(conn, facility_id)
        elec = conn.execute(
            """
            SELECT e.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                   cc.canonical_company_name, gs.normalized_url AS source_url,
                   gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
            FROM electricity_observations e
            JOIN facilities f ON e.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON e.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON e.global_source_id = gs.global_source_id
            WHERE e.facility_id = ?
            ORDER BY e.reporting_year ASC, e.elec_obs_id ASC
            """,
            (facility_id,),
        ).fetchall()
        pue_c = conn.execute(
            """
            SELECT p.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                   cc.canonical_company_name, gs.normalized_url AS source_url,
                   gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
            FROM pue_and_carbon_observations p
            JOIN facilities f ON p.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON p.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON p.global_source_id = gs.global_source_id
            WHERE p.facility_id = ?
            ORDER BY p.metric_class ASC, p.reporting_year ASC, p.pue_carb_id ASC
            """,
            (facility_id,),
        ).fetchall()
        ren = conn.execute(
            """
            SELECT r.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                   cc.canonical_company_name, gs.normalized_url AS source_url,
                   gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
            FROM renewable_energy_disclosures r
            JOIN facilities f ON r.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON r.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON r.global_source_id = gs.global_source_id
            WHERE r.facility_id = ?
            ORDER BY r.reporting_year ASC, r.re_obs_id ASC
            """,
            (facility_id,),
        ).fetchall()

        return {
            "facility_id": facility_id,
            "facility_name": fac["facility_name"],
            "physical_country": fac["country"],
            "canonical_company_id": fac["canonical_company_id"],
            "canonical_company_name": fac["canonical_company_name"],
            "electricity_observations": [_shape_elec_row(dict(r)) for r in elec],
            "pue_and_carbon_observations": [_shape_pue_row(dict(r)) for r in pue_c],
            "renewable_energy_disclosures": [_shape_ren_row(dict(r)) for r in ren],
            "governance_notices": [
                "Facility-specific energy endpoint excludes unlinked Corporate_Fleet disclosures.",
                "Operator-reported electricity is never conflated with independent utility metering.",
            ],
        }


def get_facility_water(facility_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        fac = _require_facility(conn, facility_id)
        rows = conn.execute(
            """
            SELECT w.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                   cc.canonical_company_name, gs.normalized_url AS source_url,
                   gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
            FROM water_observations w
            JOIN facilities f ON w.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON w.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON w.global_source_id = gs.global_source_id
            WHERE w.facility_id = ?
            ORDER BY w.water_flow_or_ratio_type ASC, w.reporting_year ASC, w.water_obs_id ASC
            """,
            (facility_id,),
        ).fetchall()
        cooling = conn.execute(
            """
            SELECT fcw.*, gs.normalized_url AS source_url, gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
            FROM facility_cooling_and_water_sources fcw
            LEFT JOIN global_sources gs ON fcw.global_source_id = gs.global_source_id
            WHERE fcw.facility_id = ?
            """,
            (facility_id,),
        ).fetchone()

        return {
            "facility_id": facility_id,
            "facility_name": fac["facility_name"],
            "physical_country": fac["country"],
            "cooling_and_water_source": dict(cooling) if cooling else None,
            "water_observations": [_shape_water_row(dict(r)) for r in rows],
            "governance_notices": [
                "Withdrawal, consumption, discharge, recycled STP/ZLD, operational WUE, and design WUE are never merged."
            ],
        }


def get_facility_hardware(facility_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        fac = _require_facility(conn, facility_id)
        rows = conn.execute(
            """
            SELECT h.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                   cc.canonical_company_name, gs.normalized_url AS source_url,
                   gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
            FROM hardware_gpu_tpu_racks h
            JOIN facilities f ON h.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON h.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON h.global_source_id = gs.global_source_id
            WHERE h.facility_id = ?
            ORDER BY h.hw_obs_id ASC
            """,
            (facility_id,),
        ).fetchall()
        return {
            "facility_id": facility_id,
            "facility_name": fac["facility_name"],
            "physical_country": fac["country"],
            "hardware_records": [_shape_hardware_row(dict(r)) for r in rows],
            "governance_notices": [
                NO_HARDWARE_CONVERSION_NOTICE,
                "Historical/cumulative, current installed, announced/planned, and specification-only hardware rows are kept separate.",
            ],
        }


def get_facility_sources(facility_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        fac = _require_facility(conn, facility_id)
        source_ids = set()
        for tbl in (
            "electricity_observations",
            "pue_and_carbon_observations",
            "renewable_energy_disclosures",
            "water_observations",
            "facility_cooling_and_water_sources",
            "hardware_gpu_tpu_racks",
        ):
            for (sid,) in conn.execute(
                f'SELECT DISTINCT global_source_id FROM "{tbl}" WHERE facility_id = ? AND global_source_id IS NOT NULL',
                (facility_id,),
            ).fetchall():
                source_ids.add(sid)

        if fac["primary_source_url"]:
            for (sid,) in conn.execute(
                "SELECT global_source_id FROM global_sources WHERE normalized_url = ?",
                (fac["primary_source_url"],),
            ).fetchall():
                source_ids.add(sid)

        sources: List[Dict[str, Any]] = []
        if source_ids:
            ph = ",".join("?" for _ in source_ids)
            srows = conn.execute(
                f"SELECT * FROM global_sources WHERE global_source_id IN ({ph}) ORDER BY global_source_id ASC",
                sorted(source_ids),
            ).fetchall()
            sources = [_source_dict(r) for r in srows]

        return {
            "facility_id": facility_id,
            "facility_name": fac["facility_name"],
            "primary_source_url": fac["primary_source_url"],
            "coordinate_source_file": fac["coordinate_source_file"],
            "coordinate_source_id": fac["coordinate_source_id"],
            "registered_sources_count": len(sources),
            "registered_sources": sources,
            "governance_notices": ["Only verified database provenance rows are returned; missing citations are never fabricated."],
        }


# ---------------------------------------------------------------------------
# C. COMPANY PROFILES & FINANCIAL RESEARCH
# ---------------------------------------------------------------------------

def _require_company(conn: sqlite3.Connection, company_id: str) -> sqlite3.Row:
    row = conn.execute(
        "SELECT * FROM canonical_companies WHERE canonical_company_id = ?",
        (company_id,),
    ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"Canonical company '{company_id}' not found")
    return row


def list_companies(
    *,
    operator_category: Optional[str] = None,
    hq_country: Optional[str] = None,
    debt_availability_code: Optional[str] = None,
    revenue_availability_status: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "canonical_company_id": "cc.canonical_company_id",
        "canonical_company_name": "cc.canonical_company_name",
        "hq_country": "cc.hq_country",
        "operator_category": "cc.operator_category",
        "verified_operating_facilities_count": "cc.verified_operating_facilities_count",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "canonical_company_id")

    where: List[str] = []
    params: List[Any] = []
    if operator_category is not None:
        where.append("cc.operator_category = ?")
        params.append(operator_category)
    if hq_country is not None:
        where.append("cc.hq_country = ?")
        params.append(hq_country)
    if debt_availability_code is not None:
        where.append("cds.debt_availability_code = ?")
        params.append(debt_availability_code)
    if revenue_availability_status is not None:
        where.append("cfp.revenue_availability_status = ?")
        params.append(revenue_availability_status)
    if search:
        where.append("(cc.canonical_company_name LIKE ? OR cc.operating_entity_legal_name LIKE ? OR cc.canonical_company_id LIKE ?)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    base_from = """
        FROM canonical_companies cc
        LEFT JOIN corporate_ownership co ON cc.canonical_company_id = co.canonical_company_id
        LEFT JOIN company_financial_performance cfp ON cc.canonical_company_id = cfp.canonical_company_id
        LEFT JOIN company_debt_summary cds ON cc.canonical_company_id = cds.canonical_company_id
    """
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) {base_from} {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT
                    cc.*,
                    co.public_listing_status,
                    co.ownership_structure_type,
                    cfp.revenue_availability_status,
                    cfp.reporting_currency AS financial_reporting_currency,
                    cfp.amount_unit_scale AS financial_unit_scale,
                    cds.debt_availability_code,
                    cds.debt_classification,
                    cds.reporting_currency AS debt_reporting_currency,
                    cds.debt_unit_scale
                {base_from} {wsql}
                ORDER BY {s_col} {s_ord}, cc.canonical_company_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "operator_category": operator_category,
                "hq_country": hq_country,
                "debt_availability_code": debt_availability_code,
                "revenue_availability_status": revenue_availability_status,
                "search": search,
            },
            "items": rows,
            "governance_notices": [
                "Operating legal entities, debt-reporting entities, and ultimate parents are strictly separated.",
                NO_PARENT_ALLOCATION_NOTICE,
            ],
        }


def get_company_detail(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = dict(_require_company(conn, company_id))
        own = conn.execute(
            "SELECT * FROM corporate_ownership WHERE canonical_company_id = ?", (company_id,)
        ).fetchone()
        tickers = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM listed_issuers_and_tickers WHERE canonical_company_id = ? ORDER BY issuer_ticker_id ASC",
                (company_id,),
            ).fetchall()
        )
        avail = conn.execute(
            "SELECT * FROM data_availability_and_reconciliation WHERE canonical_company_id = ? AND entity_level = 'COMPANY'",
            (company_id,),
        ).fetchone()
        fin = conn.execute(
            "SELECT fin_perf_id, reporting_entity_name, financial_reporting_boundary, revenue_availability_status, latest_fy_period, reporting_currency, amount_unit_scale FROM company_financial_performance WHERE canonical_company_id = ?",
            (company_id,),
        ).fetchone()
        debt = conn.execute(
            "SELECT debt_sum_id, legal_borrower_entity, debt_classification, debt_availability_code, reporting_as_of_date, reporting_currency, debt_unit_scale, total_conventional_borrowings FROM company_debt_summary WHERE canonical_company_id = ?",
            (company_id,),
        ).fetchone()
        mapped_fac_count = conn.execute(
            "SELECT COUNT(*) FROM facility_company_map WHERE canonical_company_id = ?", (company_id,)
        ).fetchone()[0]
        return {
            "company": comp,
            "ownership": dict(own) if own else None,
            "listed_issuers_and_tickers": tickers,
            "data_availability": dict(avail) if avail else None,
            "financial_summary_header": dict(fin) if fin else None,
            "debt_summary_header": dict(debt) if debt else None,
            "mapped_verified_operating_facilities_count": mapped_fac_count,
            "governance_notices": [
                "Operating legal entity, debt-reporting entity, and ultimate parent are explicitly separated (e.g., Keppel DC Holdings vs Keppel DC REIT vs Keppel Ltd.).",
                NO_PARENT_ALLOCATION_NOTICE,
            ],
        }


def get_company_facilities(
    company_id: str,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "facility_id": "f.facility_id",
        "facility_name": "f.facility_name",
        "country": "f.country",
        "it_load_mw": "f.it_load_mw",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "facility_id")
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        total = conn.execute(
            "SELECT COUNT(*) FROM facility_company_map WHERE canonical_company_id = ?", (company_id,)
        ).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT
                    f.*,
                    j.jurisdiction_name,
                    j.iso_3166_2_code,
                    fcm.map_id,
                    fcm.raw_baseline_operator_string,
                    fcm.mapping_confidence
                FROM facility_company_map fcm
                JOIN facilities f ON fcm.facility_id = f.facility_id
                LEFT JOIN jurisdictions j ON f.jurisdiction_id = j.jurisdiction_id
                WHERE fcm.canonical_company_id = ?
                ORDER BY {s_col} {s_ord}, f.facility_id ASC
                LIMIT ? OFFSET ?
                """,
                (company_id, page_size, offset),
            ).fetchall()
        )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "items": rows,
            "governance_notices": [NO_PARENT_ALLOCATION_NOTICE],
        }


def get_company_ownership(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        own = conn.execute(
            "SELECT * FROM corporate_ownership WHERE canonical_company_id = ?", (company_id,)
        ).fetchone()
        tickers = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM listed_issuers_and_tickers WHERE canonical_company_id = ? ORDER BY issuer_ticker_id ASC",
                (company_id,),
            ).fetchall()
        )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "corporate_hq_country": comp["hq_country"],
            "entity_boundary_separation": {
                "operating_entity_id": comp["operating_entity_id"],
                "operating_entity_legal_name": comp["operating_entity_legal_name"],
                "reporting_entity_id": comp["reporting_entity_id"],
                "debt_reporting_entity_name": comp["debt_reporting_entity_name"],
                "ultimate_parent_name": comp["ultimate_parent_name"],
                "entity_boundary_note": comp["entity_boundary_note"],
            },
            "corporate_ownership": dict(own) if own else None,
            "listed_issuers_and_tickers": tickers,
        }


def get_company_financials(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        rows = _rows_to_dicts(
            conn.execute(
                """
                SELECT cfp.*, gs.normalized_url AS source_url, gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
                FROM company_financial_performance cfp
                LEFT JOIN global_sources gs ON cfp.global_source_id = gs.global_source_id
                WHERE cfp.canonical_company_id = ?
                ORDER BY cfp.fin_perf_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        mc_splits = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM multi_currency_observations WHERE canonical_company_id = ? AND target_table = 'company_financial_performance' ORDER BY split_obs_id ASC",
                (company_id,),
            ).fetchall()
        )
        for r in rows:
            unit_lbl = f"{r['reporting_currency']} {r['amount_unit_scale']}" if r["reporting_currency"] and r["amount_unit_scale"] else r["amount_unit_scale"]
            ebitda_avail, ebitda_cls = _classify_ebitda(r.get("ebitda_metric_type"), r.get("ebitda_or_operating_profit"))
            pat_val = r.get("net_income_native")
            pat_avail = "REPORTED" if pat_val is not None else "UNAVAILABLE"
            if pat_val is not None and r["revenue_availability_status"] in ("HISTORICAL", "PARTIAL"):
                pat_avail = r["revenue_availability_status"]
            rep_geo = _derive_financial_reporting_geography(
                r.get("reporting_entity_name"),
                r.get("raw_reporting_boundary_v12b") or r.get("financial_reporting_boundary"),
                comp["entity_boundary_note"],
            )
            r["verified_reporting_geography"] = rep_geo

            r["standardized_metrics"] = [
                _metric_contract(
                    observation_id=f"{r['fin_perf_id']}:revenue",
                    domain="financial_performance",
                    metric_name="revenue_amount_native",
                    metric_type="REVENUE",
                    value=r["revenue_amount_native"],
                    unit=unit_lbl,
                    currency=r["reporting_currency"],
                    unit_scale=r["amount_unit_scale"],
                    availability_status=r["revenue_availability_status"],
                    classification=r["revenue_availability_status"],
                    accounting_definition=r["raw_reporting_boundary_v12b"] or r["financial_reporting_boundary"],
                    reporting_period=r["latest_fy_period"],
                    reporting_geography=rep_geo,
                    reporting_boundary=r["financial_reporting_boundary"],
                    legal_reporting_entity=r["reporting_entity_name"],
                    evidence_grade=r["source_evidence_grade"],
                    source_id=r["global_source_id"],
                    source_url=r["source_url"],
                    limitations=["Native currency & unit scale preserved; parent financials never allocated across facilities or attributed exclusively to HQ country."],
                ),
                _metric_contract(
                    observation_id=f"{r['fin_perf_id']}:ebitda",
                    domain="financial_performance",
                    metric_name="ebitda_or_operating_profit",
                    metric_type=r["ebitda_metric_type"] or "UNAVAILABLE",
                    value=r["ebitda_or_operating_profit"],
                    unit=unit_lbl,
                    currency=r["reporting_currency"],
                    unit_scale=r["amount_unit_scale"],
                    availability_status=ebitda_avail,
                    classification=ebitda_cls,
                    accounting_definition=r["raw_ebitda_classification"] or r["ebitda_metric_type"],
                    reporting_period=r["latest_fy_period"],
                    reporting_geography=rep_geo,
                    reporting_boundary=r["financial_reporting_boundary"],
                    legal_reporting_entity=r["reporting_entity_name"],
                    evidence_grade=r["source_evidence_grade"],
                    source_id=r["global_source_id"],
                    source_url=r["source_url"],
                    limitations=[
                        "Calculated EBITDA (EBIT+D&A), Adjusted EBITDA (Mgmt), NPI (Net Property Income), and PBILDT are preserved distinctly and NEVER labelled statutory REPORTED EBITDA."
                    ],
                ),
                _metric_contract(
                    observation_id=f"{r['fin_perf_id']}:net_income",
                    domain="financial_performance",
                    metric_name="net_income_native",
                    metric_type="NET_INCOME_PAT",
                    value=pat_val,
                    unit=unit_lbl,
                    currency=r["reporting_currency"],
                    unit_scale=r["amount_unit_scale"],
                    availability_status=pat_avail,
                    classification=pat_avail,
                    accounting_definition=r["financial_reporting_boundary"],
                    reporting_period=r["latest_fy_period"],
                    reporting_geography=rep_geo,
                    reporting_boundary=r["financial_reporting_boundary"],
                    legal_reporting_entity=r["reporting_entity_name"],
                    evidence_grade=r["source_evidence_grade"],
                    source_id=r["global_source_id"],
                    source_url=r["source_url"],
                    limitations=["Native currency & unit scale preserved cleanly for PAT / Net Income."],
                ),
            ]
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "corporate_hq_country": comp["hq_country"],
            "financial_performance_records": rows,
            "multi_currency_split_observations": mc_splits,
            "governance_notices": [
                "CALCULATED_EBITDA, ADJUSTED_EBITDA, NPI_NET_PROPERTY_INCOME, and PBILDT_RATING_AGENCY preserve their exact source classification rather than being overwritten as REPORTED.",
                "R-01: corporate_hq_country is separated from verified_reporting_geography; global parents are never attributed to HQ alone.",
                "Native currencies and unit scales are strictly preserved without unauthorized FX conversion.",
                NO_PARENT_ALLOCATION_NOTICE,
            ],
        }


def get_company_financial_history(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        rows = _rows_to_dicts(
            conn.execute(
                """
                SELECT fh.*, gs.normalized_url AS source_url, gs.publisher_or_authority
                FROM financial_history_observations fh
                LEFT JOIN global_sources gs ON fh.global_source_id = gs.global_source_id
                WHERE fh.canonical_company_id = ?
                ORDER BY fh.fy_end ASC, fh.fiscal_year ASC, fh.fin_hist_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        for r in rows:
            unit_lbl = f"{r['currency']} {r['amount_unit_scale']}" if r.get("currency") and r.get("amount_unit_scale") else r.get("amount_unit_scale")
            ebitda_avail, ebitda_cls = _classify_ebitda(r.get("ebitda_metric_type"), r.get("ebitda_or_npi_native"))
            rep_geo = _derive_financial_reporting_geography(
                r.get("reporting_entity_name"),
                r.get("reporting_boundary"),
                comp["entity_boundary_note"],
            )
            r["verified_reporting_geography"] = rep_geo
            r["standardized_metrics"] = [
                _metric_contract(
                    observation_id=f"{r['fin_hist_id']}:total_revenue",
                    domain="financial_history",
                    metric_name="total_revenue_native",
                    metric_type="TOTAL_REVENUE",
                    value=r.get("total_revenue_native"),
                    unit=unit_lbl,
                    currency=r.get("currency"),
                    unit_scale=r.get("amount_unit_scale"),
                    availability_status="REPORTED" if r.get("total_revenue_native") is not None else "UNAVAILABLE",
                    classification="REPORTED" if r.get("total_revenue_native") is not None else "UNAVAILABLE",
                    reporting_period=r.get("fiscal_year"),
                    reporting_geography=rep_geo,
                    reporting_boundary=r.get("reporting_boundary"),
                    legal_reporting_entity=r.get("reporting_entity_name"),
                    evidence_grade=r.get("evidence_grade"),
                    source_id=r.get("global_source_id"),
                    source_url=r.get("source_url"),
                    limitations=[f"Fiscal period length: {r.get('period_length')} ({r.get('fy_start')} to {r.get('fy_end')})."],
                ),
                _metric_contract(
                    observation_id=f"{r['fin_hist_id']}:dc_segment_revenue",
                    domain="financial_history",
                    metric_name="dc_segment_revenue_native",
                    metric_type="DC_SEGMENT_REVENUE",
                    value=r.get("dc_segment_revenue_native"),
                    unit=unit_lbl,
                    currency=r.get("currency"),
                    unit_scale=r.get("amount_unit_scale"),
                    availability_status="REPORTED" if r.get("dc_segment_revenue_native") is not None else "UNAVAILABLE",
                    classification="REPORTED" if r.get("dc_segment_revenue_native") is not None else "UNAVAILABLE",
                    reporting_period=r.get("fiscal_year"),
                    reporting_geography=rep_geo,
                    reporting_boundary=r.get("reporting_boundary"),
                    legal_reporting_entity=r.get("reporting_entity_name"),
                    evidence_grade=r.get("evidence_grade"),
                    source_id=r.get("global_source_id"),
                    source_url=r.get("source_url"),
                    limitations=["Data-center segment revenue preserved separately from consolidated total revenue."],
                ),
                _metric_contract(
                    observation_id=f"{r['fin_hist_id']}:ebitda_or_npi",
                    domain="financial_history",
                    metric_name="ebitda_or_npi_native",
                    metric_type=r.get("ebitda_metric_type") or "UNAVAILABLE",
                    value=r.get("ebitda_or_npi_native"),
                    unit=unit_lbl,
                    currency=r.get("currency"),
                    unit_scale=r.get("amount_unit_scale"),
                    availability_status=ebitda_avail,
                    classification=ebitda_cls,
                    accounting_definition=r.get("raw_ebitda_classification"),
                    reporting_period=r.get("fiscal_year"),
                    reporting_geography=rep_geo,
                    reporting_boundary=r.get("reporting_boundary"),
                    legal_reporting_entity=r.get("reporting_entity_name"),
                    evidence_grade=r.get("evidence_grade"),
                    source_id=r.get("global_source_id"),
                    source_url=r.get("source_url"),
                    limitations=["Exact EBITDA/NPI/PBILDT metric basis preserved without reclassification."],
                ),
            ]
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "corporate_hq_country": comp["hq_country"],
            "records_count": len(rows),
            "financial_history_observations": rows,
            "governance_notices": [
                "Preserve fiscal_year boundaries, period_length (e.g. 12M vs partial), reporting_boundary, and native currency across historical rows."
            ],
        }


def get_company_capex_opex(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        cfp_hdr = conn.execute(
            "SELECT reporting_entity_name, raw_reporting_boundary_v12b FROM company_financial_performance WHERE canonical_company_id = ? LIMIT 1",
            (company_id,),
        ).fetchone()
        rows = _rows_to_dicts(
            conn.execute(
                """
                SELECT ceo.*, gs.normalized_url AS source_url, gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
                FROM company_capex_opex_utility ceo
                LEFT JOIN global_sources gs ON ceo.global_source_id = gs.global_source_id
                WHERE ceo.canonical_company_id = ?
                ORDER BY ceo.expenditure_domain ASC, ceo.fiscal_period ASC, ceo.exp_obs_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        fin_ent = cfp_hdr["reporting_entity_name"] if cfp_hdr else comp["canonical_company_name"]
        fin_bnd = cfp_hdr["raw_reporting_boundary_v12b"] if cfp_hdr else None
        for r in rows:
            is_qual = r.get("accounting_category") == "Qualitative_or_Delta_Disclosure"
            if is_qual:
                avail = "QUALITATIVE_OR_DELTA_DISCLOSURE"
                cls_lbl = "QUALITATIVE_OR_DELTA_DISCLOSURE"
            elif r.get("amount_native") is not None:
                avail = "REPORTED"
                cls_lbl = f"REPORTED_{r['expenditure_domain']}"
            else:
                avail = "UNAVAILABLE"
                cls_lbl = "UNAVAILABLE"
            rep_geo = _derive_financial_reporting_geography(fin_ent, r.get("boundary_level") or fin_bnd, comp["entity_boundary_note"])
            r["verified_reporting_geography"] = rep_geo
            r["standardized_metric"] = _metric_contract(
                observation_id=r["exp_obs_id"],
                domain="capex_opex_utility",
                metric_name=f"{r['expenditure_domain']}:{r['accounting_category']}",
                metric_type=r["expenditure_domain"],
                value=r["amount_native"],
                unit=f"{r['currency']} {r['unit_scale']}" if r["currency"] and r["unit_scale"] else r["unit_scale"],
                currency=r["currency"],
                unit_scale=r["unit_scale"],
                availability_status=avail,
                classification=cls_lbl,
                accounting_definition=r["accounting_category"],
                reporting_period=r["fiscal_period"],
                reporting_geography=rep_geo,
                reporting_boundary=r["boundary_level"],
                legal_reporting_entity=fin_ent,
                evidence_grade=r["source_evidence_grade"],
                source_id=r["global_source_id"],
                source_url=r["source_url"],
                limitations=["Native currency and unit scale preserved; boundary_level separates Consolidated_Parent vs DC_Segment vs Site_Project."],
            )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "corporate_hq_country": comp["hq_country"],
            "records_count": len(rows),
            "expenditure_observations": rows,
        }


def get_company_debt(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        summary = conn.execute(
            """
            SELECT cds.*, gs.normalized_url AS source_url, gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
            FROM company_debt_summary cds
            LEFT JOIN global_sources gs ON cds.global_source_id = gs.global_source_id
            WHERE cds.canonical_company_id = ?
            """,
            (company_id,),
        ).fetchone()
        auth_view = conn.execute(
            "SELECT * FROM v_corporate_debt_balances_authoritative WHERE canonical_company_id = ?",
            (company_id,),
        ).fetchone()
        aux = _rows_to_dicts(
            conn.execute(
                """
                SELECT das.*, gs.normalized_url AS source_url, gs.evidence_grade AS source_evidence_grade
                FROM debt_auxiliary_schedules das
                LEFT JOIN global_sources gs ON das.global_source_id = gs.global_source_id
                WHERE das.canonical_company_id = ?
                ORDER BY das.as_of_date_or_period ASC, das.aux_debt_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        mc_splits = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM multi_currency_observations WHERE canonical_company_id = ? AND target_table != 'company_financial_performance' ORDER BY split_obs_id ASC",
                (company_id,),
            ).fetchall()
        )
        s_dict = dict(summary) if summary else None
        standardized = None
        standardized_lease = None
        if s_dict:
            unit_lbl = (
                f"{s_dict['reporting_currency']} {s_dict['debt_unit_scale']}"
                if s_dict["reporting_currency"] and s_dict["debt_unit_scale"]
                else s_dict["debt_unit_scale"]
            )
            rep_geo = _derive_financial_reporting_geography(
                s_dict.get("legal_borrower_entity"),
                s_dict.get("raw_debt_classification_v1_3") or s_dict.get("debt_classification"),
                comp["entity_boundary_note"],
            )
            standardized = _metric_contract(
                observation_id=s_dict["debt_sum_id"],
                domain="corporate_debt",
                metric_name="total_conventional_borrowings",
                metric_type="CONVENTIONAL_BORROWINGS",
                value=s_dict["total_conventional_borrowings"],
                unit=unit_lbl,
                currency=s_dict["reporting_currency"],
                unit_scale=s_dict["debt_unit_scale"],
                availability_status=s_dict["debt_availability_code"],
                classification=s_dict["debt_classification"],
                accounting_definition=s_dict["raw_debt_classification_v1_3"] or s_dict["debt_classification"],
                reporting_period=s_dict["reporting_as_of_date"],
                reporting_geography=rep_geo,
                reporting_boundary=comp["entity_boundary_note"],
                legal_reporting_entity=s_dict["legal_borrower_entity"],
                evidence_grade=s_dict["source_evidence_grade"],
                source_id=s_dict["global_source_id"],
                source_url=s_dict["source_url"],
                limitations=[
                    "Never sum corporate debt balances with underlying debt_instruments.",
                    "Lease liabilities are tracked separately in standardized_lease_liability_metric.",
                    "VERIFIED_ZERO (0.0, e.g. RailTel) is strictly distinct from UNAVAILABLE (NULL).",
                ],
            )
            lease_val = s_dict.get("lease_liabilities_separate")
            standardized_lease = _metric_contract(
                observation_id=f"{s_dict['debt_sum_id']}:lease_liabilities",
                domain="corporate_debt",
                metric_name="lease_liabilities_separate",
                metric_type="LEASE_LIABILITIES",
                value=lease_val,
                unit=unit_lbl,
                currency=s_dict["reporting_currency"],
                unit_scale=s_dict["debt_unit_scale"],
                availability_status="REPORTED" if lease_val is not None else "UNAVAILABLE",
                classification="SEPARATE_IFRS16_OR_ASC842_LEASE_LIABILITY" if lease_val is not None else "UNAVAILABLE",
                accounting_definition="Lease liabilities reported separately from conventional debt borrowings",
                reporting_period=s_dict["reporting_as_of_date"],
                reporting_geography=rep_geo,
                reporting_boundary=comp["entity_boundary_note"],
                legal_reporting_entity=s_dict["legal_borrower_entity"],
                evidence_grade=s_dict["source_evidence_grade"],
                source_id=s_dict["global_source_id"],
                source_url=s_dict["source_url"],
                limitations=["Never combine lease_liabilities_separate with conventional borrowings."],
            )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "corporate_hq_country": comp["hq_country"],
            "entity_boundary_separation": {
                "operating_entity_id": comp["operating_entity_id"],
                "operating_entity_legal_name": comp["operating_entity_legal_name"],
                "reporting_entity_id": comp["reporting_entity_id"],
                "debt_reporting_entity_name": comp["debt_reporting_entity_name"],
                "ultimate_parent_name": comp["ultimate_parent_name"],
                "entity_boundary_note": comp["entity_boundary_note"],
            },
            "debt_summary": s_dict,
            "standardized_debt_metric": standardized,
            "standardized_lease_liability_metric": standardized_lease,
            "authoritative_corporate_balance_view": dict(auth_view) if auth_view else None,
            "debt_auxiliary_schedules": aux,
            "multi_currency_split_observations": mc_splits,
            "governance_notices": [
                "Do NOT sum corporate debt balances with individual debt_instruments or across different currencies/as-of dates.",
                "Keppel Data Centres Holding Pte. Ltd. (operating), Keppel DC REIT (debt reporting), and Keppel Ltd. (parent), plus FY2025 vs Sep 2026 auxiliary snapshots, are preserved distinctly.",
            ],
        }


def get_company_debt_instruments(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        insts = _rows_to_dicts(
            conn.execute(
                """
                SELECT
                    di.*,
                    vc.additivity_status,
                    gs.normalized_url AS source_url,
                    gs.publisher_or_authority,
                    gs.evidence_grade AS source_evidence_grade
                FROM debt_instruments di
                LEFT JOIN v_debt_instrument_reporting_classification vc ON di.instrument_id = vc.instrument_id
                LEFT JOIN global_sources gs ON di.global_source_id = gs.global_source_id
                WHERE di.canonical_company_id = ?
                ORDER BY di.instrument_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        comps = _rows_to_dicts(
            conn.execute(
                """
                SELECT dic.*, gs.normalized_url AS source_url
                FROM debt_instrument_components dic
                LEFT JOIN global_sources gs ON dic.global_source_id = gs.global_source_id
                WHERE dic.canonical_company_id = ?
                ORDER BY dic.component_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        add_out = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM v_outstanding_conventional_debt_instruments WHERE canonical_company_id = ? ORDER BY instrument_id ASC",
                (company_id,),
            ).fetchall()
        )
        grouped = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM v_grouped_and_cumulative_debt_disclosures WHERE canonical_company_id = ? ORDER BY instrument_id ASC",
                (company_id,),
            ).fetchall()
        )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "instruments_count": len(insts),
            "debt_instruments": insts,
            "multi_currency_components": comps,
            "additive_outstanding_instruments_view": add_out,
            "grouped_and_cumulative_disclosures_view": grouped,
            "governance_notices": [
                "Committed credit limits, issuance-only amounts, undrawn commitments, carrying values, and equity-hybrid perpetuals are NEVER counted as outstanding conventional debt.",
                "Multi-currency parent instruments (e.g. DEBT-BD-013) keep NULL principal on the parent and list native-currency tranches in multi_currency_components.",
            ],
        }


def get_company_debt_history(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        raw_hist = _rows_to_dicts(
            conn.execute(
                """
                SELECT dho.*, gs.normalized_url AS source_url, gs.evidence_grade AS source_evidence_grade
                FROM debt_history_observations dho
                LEFT JOIN global_sources gs ON dho.global_source_id = gs.global_source_id
                WHERE dho.canonical_company_id = ?
                ORDER BY dho.reporting_period_end_date ASC, dho.debt_hist_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        compat_growth = _rows_to_dicts(
            conn.execute(
                """
                SELECT * FROM v_compatible_annual_debt_growth_series
                WHERE canonical_company_id = ?
                ORDER BY prior_fiscal_year_num ASC, later_fiscal_year_num ASC
                """,
                (company_id,),
            ).fetchall()
        )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "raw_history_count": len(raw_hist),
            "debt_history_observations": raw_hist,
            "compatible_annual_growth_pairs": compat_growth,
            "governance_notices": [
                "Compatible annual growth pairs come strictly from v_compatible_annual_debt_growth_series (same legal_reporting_entity, currency, unit scale, debt_metric_basis, and consecutive 350-380 day annual periods).",
                "Interim/quarter-end observations are preserved separately with growth_comparison_eligible_flag=0 and never mixed into annual YoY growth.",
            ],
        }


def get_company_government_funding(company_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        comp = _require_company(conn, company_id)
        links = _rows_to_dicts(
            conn.execute(
                """
                SELECT
                    l.govt_link_id,
                    l.shared_budget_flag,
                    l.unique_budget_amount_counting_flag,
                    l.dc_specific_allocation_exists,
                    l.unique_budget_id AS link_unique_budget_id,
                    b.*,
                    gs.normalized_url AS source_url,
                    gs.publisher_or_authority
                FROM govt_entity_budget_links l
                LEFT JOIN unique_government_budgets b ON l.unique_budget_id = b.unique_budget_id
                LEFT JOIN global_sources gs ON b.global_source_id = gs.global_source_id
                WHERE l.canonical_company_id = ?
                ORDER BY l.govt_link_id ASC
                """,
                (company_id,),
            ).fetchall()
        )
        return {
            "canonical_company_id": company_id,
            "canonical_company_name": comp["canonical_company_name"],
            "linked_budgets_count": len(links),
            "government_budget_links": links,
            "governance_notices": [
                "Shared budgets (e.g., BUDGET-NIC-001 INR 1,595 Cr) carry unique_budget_amount_counting_flag=1 only once across linked entities to prevent double counting.",
                "Uttarakhand separates INR 40 Cr direct SDC capital outlay (BUDGET-UK-001A) from INR 25 Cr broader ITDA grant (BUDGET-UK-001B).",
                "Puducherry (BUDGET-PY-001, INR 29.69 Cr) is a historical 5-year approved sanction with actual_expenditure_status='UNAVAILABLE'.",
            ],
        }


def list_government_budgets() -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        budgets = _rows_to_dicts(
            conn.execute(
                """
                SELECT b.*, gs.normalized_url AS source_url, gs.publisher_or_authority,
                       (SELECT COUNT(*) FROM govt_entity_budget_links l WHERE l.unique_budget_id = b.unique_budget_id) AS linked_entities_count,
                       (SELECT COALESCE(SUM(l.unique_budget_amount_counting_flag), 0) FROM govt_entity_budget_links l WHERE l.unique_budget_id = b.unique_budget_id) AS counting_flag_sum
                FROM unique_government_budgets b
                LEFT JOIN global_sources gs ON b.global_source_id = gs.global_source_id
                ORDER BY b.unique_budget_id ASC
                """
            ).fetchall()
        )
        links = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM govt_entity_budget_links ORDER BY govt_link_id ASC"
            ).fetchall()
        )
        return {
            "unique_budgets_count": len(budgets),
            "entity_budget_links_count": len(links),
            "unique_government_budgets": budgets,
            "entity_budget_links": links,
            "governance_notices": [
                "BUDGET-NIC-001 (INR 1,595 Cr) links to 3 entities (COMP-052, COMP-058, COMP-072) with counting_flag_sum=1 so it is never triple-counted.",
                "BUDGET-UK-001A (INR 40.0 Cr direct SDC capital outlay) is separated from BUDGET-UK-001B (INR 25.0 Cr ITDA grant).",
                "BUDGET-PY-001 (INR 29.69 Cr historical approved sanction) carries actual_expenditure_status='UNAVAILABLE'.",
            ],
        }


# ---------------------------------------------------------------------------
# D. ENVIRONMENTAL & HARDWARE RESEARCH (API-01, API-04, API-05 FIXED)
# ---------------------------------------------------------------------------

def _cohort_summary_from_query(conn: sqlite3.Connection, sql: str, params: List[Any], extra: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    r = conn.execute(sql, params).fetchone()
    out = {
        "total_matching_rows": r["total_rows"] or 0,
        "facility_allocated_rows": r["facility_allocated"] or 0,
        "unallocated_global_or_fleet_rows": r["unallocated_rows"] or 0,
        "distinct_physical_facilities": r["distinct_facs"] or 0,
        "physical_countries_in_cohort": sorted(x for x in (r["countries_csv"] or "").split("|") if x),
    }
    if extra:
        out.update(extra)
    return out


def list_energy_research(
    *,
    domain: str = "electricity",
    country: Optional[str] = None,
    hq_country: Optional[str] = None,
    entity_scope_class: Optional[str] = None,
    disclosure_boundary: Optional[str] = None,
    measurement_basis: Optional[str] = None,
    reporting_year: Optional[str] = None,
    facility_id: Optional[str] = None,
    company_id: Optional[str] = None,
    is_latest_period: Optional[bool] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    if domain not in ("electricity", "pue_carbon", "renewables"):
        raise HTTPException(status_code=400, detail="Invalid domain. Allowed values: electricity, pue_carbon, renewables")

    # API-04: Strictly reject parameters inapplicable to the selected domain instead of ignoring them
    if domain == "electricity" and measurement_basis is not None:
        raise HTTPException(
            status_code=400,
            detail="Parameter 'measurement_basis' is only supported when domain='pue_carbon' (not applicable to domain='electricity').",
        )
    if domain == "pue_carbon":
        if entity_scope_class is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'entity_scope_class' is only supported when domain='electricity'.",
            )
        if disclosure_boundary is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'disclosure_boundary' is not applicable when domain='pue_carbon' (use 'measurement_basis').",
            )
        if is_latest_period is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'is_latest_period' is only supported when domain='electricity'.",
            )
    if domain == "renewables":
        if entity_scope_class is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'entity_scope_class' is only supported when domain='electricity' (use 'disclosure_boundary' for domain='renewables').",
            )
        if measurement_basis is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'measurement_basis' is only supported when domain='pue_carbon'.",
            )
        if is_latest_period is not None:
            raise HTTPException(
                status_code=400,
                detail="Parameter 'is_latest_period' is only supported when domain='electricity'.",
            )

    with closing(get_readonly_conn()) as conn:
        cov_view = _rows_to_dicts(
            conn.execute(
                "SELECT entity_scope_class, unique_disclosure_entities, total_observations FROM v_electricity_unique_entity_coverage ORDER BY entity_scope_class"
            ).fetchall()
        )
        where: List[str] = []
        params: List[Any] = []

        if domain == "electricity":
            allow = {
                "elec_obs_id": "e.elec_obs_id",
                "reporting_year": "e.reporting_year",
                "electricity_mwh": "e.electricity_mwh",
                "entity_scope_class": "e.entity_scope_class",
            }
            s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "elec_obs_id")
            if country is not None:
                where.append("f.country = ?")
                params.append(country)
            if hq_country is not None:
                where.append("cc.hq_country = ?")
                params.append(hq_country)
            if entity_scope_class is not None:
                where.append("e.entity_scope_class = ?")
                params.append(entity_scope_class)
            if disclosure_boundary is not None:
                where.append("e.disclosure_boundary = ?")
                params.append(disclosure_boundary)
            if reporting_year is not None:
                where.append("e.reporting_year = ?")
                params.append(reporting_year)
            if facility_id is not None:
                where.append("e.facility_id = ?")
                params.append(facility_id)
            if company_id is not None:
                where.append("e.canonical_company_id = ?")
                params.append(company_id)
            if is_latest_period is True:
                where.append("e.is_latest_period_flag = 1")
            elif is_latest_period is False:
                where.append("e.is_latest_period_flag = 0")

            wsql = ("WHERE " + " AND ".join(where)) if where else ""
            base = """
                FROM electricity_observations e
                LEFT JOIN facilities f ON e.facility_id = f.facility_id
                LEFT JOIN canonical_companies cc ON e.canonical_company_id = cc.canonical_company_id
                LEFT JOIN global_sources gs ON e.global_source_id = gs.global_source_id
            """
            total = conn.execute(f"SELECT COUNT(*) {base} {wsql}", params).fetchone()[0]
            offset = (page - 1) * page_size
            rows = _rows_to_dicts(
                conn.execute(
                    f"""
                    SELECT e.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                           cc.canonical_company_name, gs.normalized_url AS source_url,
                           gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
                    {base} {wsql}
                    ORDER BY {s_col} {s_ord}, e.elec_obs_id ASC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, page_size, offset],
                ).fetchall()
            )
            shaped = [_shape_elec_row(r) for r in rows]
            cohort = _cohort_summary_from_query(
                conn,
                f"""
                SELECT COUNT(*) AS total_rows,
                       SUM(CASE WHEN e.facility_id IS NOT NULL THEN 1 ELSE 0 END) AS facility_allocated,
                       SUM(CASE WHEN e.facility_id IS NULL THEN 1 ELSE 0 END) AS unallocated_rows,
                       COUNT(DISTINCT e.facility_id) AS distinct_facs,
                       GROUP_CONCAT(DISTINCT f.country) AS countries_csv
                {base} {wsql}
                """,
                params,
            )
            # Clean pipe-split fallback because SQLite GROUP_CONCAT uses comma by default
            c_list = sorted(
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT f.country {base} {wsql}" + (" AND f.country IS NOT NULL" if wsql else " WHERE f.country IS NOT NULL"),
                    params,
                ).fetchall()
            )
            cohort["physical_countries_in_cohort"] = c_list
            cohort["scope"] = f"Filtered physical country={country}" if country else (f"Filtered HQ country={hq_country}" if hq_country else "Global dataset across all boundaries")
            return {
                "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
                "applied_filters": {
                    "domain": domain,
                    "country": country,
                    "hq_country": hq_country,
                    "entity_scope_class": entity_scope_class,
                    "disclosure_boundary": disclosure_boundary,
                    "reporting_year": reporting_year,
                    "facility_id": facility_id,
                    "company_id": company_id,
                    "is_latest_period": is_latest_period,
                },
                "items": shaped,
                "filtered_cohort_summary": cohort,
                "extra_metadata": {"global_v_electricity_unique_entity_coverage": cov_view},
                "governance_notices": [
                    "API-01: 'country' filters strictly by physical facility geography (f.country); unallocated CORPORATE_FLEET disclosures (facility_id IS NULL) are excluded unless querying without 'country' or using 'hq_country'.",
                    "global_v_electricity_unique_entity_coverage reflects the 8 SINGLE_CAMPUS + 6 OWNED_METRO_CLUSTER = 14 unique facility-mapped global entities separately from the 51 observation rows.",
                ],
            }

        if domain == "pue_carbon":
            allow = {
                "pue_carb_id": "p.pue_carb_id",
                "reporting_year": "p.reporting_year",
                "metric_class": "p.metric_class",
                "measurement_basis": "p.measurement_basis",
                "metric_value": "p.metric_value",
            }
            s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "pue_carb_id")
            if country is not None:
                where.append("f.country = ?")
                params.append(country)
            if hq_country is not None:
                where.append("cc.hq_country = ?")
                params.append(hq_country)
            if measurement_basis is not None:
                where.append("p.measurement_basis = ?")
                params.append(measurement_basis)
            if reporting_year is not None:
                where.append("p.reporting_year = ?")
                params.append(reporting_year)
            if facility_id is not None:
                where.append("p.facility_id = ?")
                params.append(facility_id)
            if company_id is not None:
                where.append("p.canonical_company_id = ?")
                params.append(company_id)

            wsql = ("WHERE " + " AND ".join(where)) if where else ""
            base = """
                FROM pue_and_carbon_observations p
                LEFT JOIN facilities f ON p.facility_id = f.facility_id
                LEFT JOIN canonical_companies cc ON p.canonical_company_id = cc.canonical_company_id
                LEFT JOIN global_sources gs ON p.global_source_id = gs.global_source_id
            """
            total = conn.execute(f"SELECT COUNT(*) {base} {wsql}", params).fetchone()[0]
            offset = (page - 1) * page_size
            rows = _rows_to_dicts(
                conn.execute(
                    f"""
                    SELECT p.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                           cc.canonical_company_name, gs.normalized_url AS source_url,
                           gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
                    {base} {wsql}
                    ORDER BY {s_col} {s_ord}, p.pue_carb_id ASC
                    LIMIT ? OFFSET ?
                    """,
                    [*params, page_size, offset],
                ).fetchall()
            )
            shaped = [_shape_pue_row(r) for r in rows]
            cohort = _cohort_summary_from_query(
                conn,
                f"""
                SELECT COUNT(*) AS total_rows,
                       SUM(CASE WHEN p.facility_id IS NOT NULL THEN 1 ELSE 0 END) AS facility_allocated,
                       SUM(CASE WHEN p.facility_id IS NULL THEN 1 ELSE 0 END) AS unallocated_rows,
                       COUNT(DISTINCT p.facility_id) AS distinct_facs,
                       '' AS countries_csv
                {base} {wsql}
                """,
                params,
            )
            cohort["physical_countries_in_cohort"] = sorted(
                r[0]
                for r in conn.execute(
                    f"SELECT DISTINCT f.country {base} {wsql}" + (" AND f.country IS NOT NULL" if wsql else " WHERE f.country IS NOT NULL"),
                    params,
                ).fetchall()
            )
            return {
                "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
                "applied_filters": {
                    "domain": domain,
                    "country": country,
                    "hq_country": hq_country,
                    "measurement_basis": measurement_basis,
                    "reporting_year": reporting_year,
                    "facility_id": facility_id,
                    "company_id": company_id,
                },
                "items": shaped,
                "filtered_cohort_summary": cohort,
                "extra_metadata": {"global_v_electricity_unique_entity_coverage": cov_view},
                "governance_notices": [
                    "OPERATIONAL_ACTUAL PUE, DESIGN_OR_TARGET PUE, CORPORATE_FLEET PUE, SCOPE2_LOCATION_BASED, and SCOPE2_MARKET_BASED are strictly segregated.",
                    "API-01: 'country' filters strictly by physical facility geography (f.country).",
                ],
            }

        # renewables
        allow = {
            "re_obs_id": "r.re_obs_id",
            "reporting_year": "r.reporting_year",
            "renewable_share_pct": "r.renewable_share_pct",
            "disclosure_boundary": "r.disclosure_boundary",
        }
        s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "re_obs_id")
        if country is not None:
            where.append("f.country = ?")
            params.append(country)
        if hq_country is not None:
            where.append("cc.hq_country = ?")
            params.append(hq_country)
        if disclosure_boundary is not None:
            where.append("r.disclosure_boundary = ?")
            params.append(disclosure_boundary)
        if reporting_year is not None:
            where.append("r.reporting_year = ?")
            params.append(reporting_year)
        if facility_id is not None:
            where.append("r.facility_id = ?")
            params.append(facility_id)
        if company_id is not None:
            where.append("r.canonical_company_id = ?")
            params.append(company_id)

        wsql = ("WHERE " + " AND ".join(where)) if where else ""
        base = """
            FROM renewable_energy_disclosures r
            LEFT JOIN facilities f ON r.facility_id = f.facility_id
            LEFT JOIN canonical_companies cc ON r.canonical_company_id = cc.canonical_company_id
            LEFT JOIN global_sources gs ON r.global_source_id = gs.global_source_id
        """
        total = conn.execute(f"SELECT COUNT(*) {base} {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT r.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                       cc.canonical_company_name, gs.normalized_url AS source_url,
                       gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade, gs.source_title
                {base} {wsql}
                ORDER BY {s_col} {s_ord}, r.re_obs_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        shaped = [_shape_ren_row(r) for r in rows]
        cohort = _cohort_summary_from_query(
            conn,
            f"""
            SELECT COUNT(*) AS total_rows,
                   SUM(CASE WHEN r.facility_id IS NOT NULL THEN 1 ELSE 0 END) AS facility_allocated,
                   SUM(CASE WHEN r.facility_id IS NULL THEN 1 ELSE 0 END) AS unallocated_rows,
                   COUNT(DISTINCT r.facility_id) AS distinct_facs,
                   '' AS countries_csv
            {base} {wsql}
            """,
            params,
        )
        cohort["physical_countries_in_cohort"] = sorted(
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT f.country {base} {wsql}" + (" AND f.country IS NOT NULL" if wsql else " WHERE f.country IS NOT NULL"),
                params,
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "domain": domain,
                "country": country,
                "hq_country": hq_country,
                "disclosure_boundary": disclosure_boundary,
                "reporting_year": reporting_year,
                "facility_id": facility_id,
                "company_id": company_id,
            },
            "items": shaped,
            "filtered_cohort_summary": cohort,
            "extra_metadata": {"global_v_electricity_unique_entity_coverage": cov_view},
            "governance_notices": [
                "FACILITY_OR_CAMPUS renewables are separated from CORPORATE_FLEET disclosures (which have facility_id=NULL).",
                "API-01: 'country' filters strictly by physical facility geography (f.country).",
            ],
        }


def list_water_research(
    *,
    country: Optional[str] = None,
    hq_country: Optional[str] = None,
    water_flow_or_ratio_type: Optional[str] = None,
    measurement_boundary: Optional[str] = None,
    reporting_year: Optional[str] = None,
    facility_id: Optional[str] = None,
    company_id: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "water_obs_id": "w.water_obs_id",
        "water_flow_or_ratio_type": "w.water_flow_or_ratio_type",
        "measurement_boundary": "w.measurement_boundary",
        "volume_m3": "w.volume_m3",
        "wue_l_per_kwh": "w.wue_l_per_kwh",
        "reporting_year": "w.reporting_year",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "water_obs_id")

    where: List[str] = []
    params: List[Any] = []
    if country is not None:
        where.append("f.country = ?")
        params.append(country)
    if hq_country is not None:
        where.append("cc.hq_country = ?")
        params.append(hq_country)
    if water_flow_or_ratio_type is not None:
        where.append("w.water_flow_or_ratio_type = ?")
        params.append(water_flow_or_ratio_type)
    if measurement_boundary is not None:
        where.append("w.measurement_boundary = ?")
        params.append(measurement_boundary)
    if reporting_year is not None:
        where.append("w.reporting_year = ?")
        params.append(reporting_year)
    if facility_id is not None:
        where.append("w.facility_id = ?")
        params.append(facility_id)
    if company_id is not None:
        where.append("w.canonical_company_id = ?")
        params.append(company_id)

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    base = """
        FROM water_observations w
        LEFT JOIN facilities f ON w.facility_id = f.facility_id
        LEFT JOIN canonical_companies cc ON w.canonical_company_id = cc.canonical_company_id
        LEFT JOIN global_sources gs ON w.global_source_id = gs.global_source_id
    """
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) {base} {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT w.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                       cc.canonical_company_name, gs.normalized_url AS source_url,
                       gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
                {base} {wsql}
                ORDER BY {s_col} {s_ord}, w.water_obs_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        shaped = [_shape_water_row(r) for r in rows]
        cohort = _cohort_summary_from_query(
            conn,
            f"""
            SELECT COUNT(*) AS total_rows,
                   SUM(CASE WHEN w.facility_id IS NOT NULL THEN 1 ELSE 0 END) AS facility_allocated,
                   SUM(CASE WHEN w.facility_id IS NULL THEN 1 ELSE 0 END) AS unallocated_rows,
                   COUNT(DISTINCT w.facility_id) AS distinct_facs,
                   '' AS countries_csv
            {base} {wsql}
            """,
            params,
        )
        cohort["physical_countries_in_cohort"] = sorted(
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT f.country {base} {wsql}" + (" AND f.country IS NOT NULL" if wsql else " WHERE f.country IS NOT NULL"),
                params,
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "country": country,
                "hq_country": hq_country,
                "water_flow_or_ratio_type": water_flow_or_ratio_type,
                "measurement_boundary": measurement_boundary,
                "reporting_year": reporting_year,
                "facility_id": facility_id,
                "company_id": company_id,
            },
            "items": shaped,
            "filtered_cohort_summary": cohort,
            "governance_notices": [
                "Withdrawal, consumption, discharge, recycled STP/ZLD, operational WUE, design WUE, and indirect grid-water factors remain strictly segregated.",
                "API-01: 'country' filters strictly by physical facility/cluster geography (f.country); unallocated CORPORATE_FLEET observations are excluded when 'country' is specified.",
            ],
        }


def list_hardware_research(
    *,
    country: Optional[str] = None,
    hq_country: Optional[str] = None,
    inventory_temporal_status: Optional[str] = None,
    hardware_record_type: Optional[str] = None,
    accelerator_model: Optional[str] = None,
    facility_id: Optional[str] = None,
    company_id: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "hw_obs_id": "h.hw_obs_id",
        "inventory_temporal_status": "h.inventory_temporal_status",
        "hardware_record_type": "h.hardware_record_type",
        "accelerator_model": "h.accelerator_model",
        "disclosed_unit_count": "h.disclosed_unit_count",
        "max_rack_density_kw": "h.max_rack_density_kw",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "hw_obs_id")

    where: List[str] = []
    params: List[Any] = []
    if country is not None:
        where.append("f.country = ?")
        params.append(country)
    if hq_country is not None:
        where.append("cc.hq_country = ?")
        params.append(hq_country)
    if inventory_temporal_status is not None:
        where.append("h.inventory_temporal_status = ?")
        params.append(inventory_temporal_status)
    if hardware_record_type is not None:
        where.append("h.hardware_record_type = ?")
        params.append(hardware_record_type)
    if accelerator_model is not None:
        where.append("h.accelerator_model LIKE ?")
        params.append(f"%{accelerator_model.strip()}%")
    if facility_id is not None:
        where.append("h.facility_id = ?")
        params.append(facility_id)
    if company_id is not None:
        where.append("h.canonical_company_id = ?")
        params.append(company_id)

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    base = """
        FROM hardware_gpu_tpu_racks h
        LEFT JOIN facilities f ON h.facility_id = f.facility_id
        LEFT JOIN canonical_companies cc ON h.canonical_company_id = cc.canonical_company_id
        LEFT JOIN global_sources gs ON h.global_source_id = gs.global_source_id
    """
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) {base} {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT h.*, f.country AS physical_country, cc.hq_country, f.facility_name,
                       cc.canonical_company_name, gs.normalized_url AS source_url,
                       gs.publisher_or_authority, gs.evidence_grade AS source_evidence_grade
                {base} {wsql}
                ORDER BY {s_col} {s_ord}, h.hw_obs_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        shaped = [_shape_hardware_row(r) for r in rows]
        cohort = _cohort_summary_from_query(
            conn,
            f"""
            SELECT COUNT(*) AS total_rows,
                   SUM(CASE WHEN h.facility_id IS NOT NULL THEN 1 ELSE 0 END) AS facility_allocated,
                   SUM(CASE WHEN h.facility_id IS NULL THEN 1 ELSE 0 END) AS unallocated_rows,
                   COUNT(DISTINCT h.facility_id) AS distinct_facs,
                   '' AS countries_csv
            {base} {wsql}
            """,
            params,
        )
        cohort["physical_countries_in_cohort"] = sorted(
            r[0]
            for r in conn.execute(
                f"SELECT DISTINCT f.country {base} {wsql}" + (" AND f.country IS NOT NULL" if wsql else " WHERE f.country IS NOT NULL"),
                params,
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "country": country,
                "hq_country": hq_country,
                "inventory_temporal_status": inventory_temporal_status,
                "hardware_record_type": hardware_record_type,
                "accelerator_model": accelerator_model,
                "facility_id": facility_id,
                "company_id": company_id,
            },
            "items": shaped,
            "filtered_cohort_summary": cohort,
            "governance_notices": [
                NO_HARDWARE_CONVERSION_NOTICE,
                "CURRENT_INSTALLED, HISTORICAL_OR_CUMULATIVE, ANNOUNCED_OR_PLANNED, and SPECIFICATION_ONLY records remain separated.",
                "API-01: 'country' filters strictly by physical facility geography (f.country) so US-HQ operators do NOT pull India/Singapore facilities or unmapped rows.",
            ],
        }


# ---------------------------------------------------------------------------
# E. GEOGRAPHIC & MAP INTEGRATION (API-02 FIXED)
# ---------------------------------------------------------------------------

def get_map_facilities(
    *,
    country: Optional[str] = None,
    master_segment: Optional[str] = None,
    rooftop_verified_only: Optional[bool] = None,
    company_id: Optional[str] = None,
    centroid_type: Optional[str] = None,
) -> Dict[str, Any]:
    where: List[str] = ["f.latitude IS NOT NULL", "f.longitude IS NOT NULL"]
    params: List[Any] = []
    if country is not None:
        where.append("f.country = ?")
        params.append(country)
    if master_segment is not None:
        where.append("f.master_segment = ?")
        params.append(master_segment)
    if rooftop_verified_only is True:
        where.append("f.facility_rooftop_verified = 1")
    elif rooftop_verified_only is False:
        where.append("f.facility_rooftop_verified = 0")
    if company_id is not None:
        where.append("fcm.canonical_company_id = ?")
        params.append(company_id)
    if centroid_type is not None:
        where.append("f.centroid_type = ?")
        params.append(centroid_type)

    wsql = "WHERE " + " AND ".join(where)
    with closing(get_readonly_conn()) as conn:
        total_inventory = conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0]
        total_numeric = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE latitude IS NOT NULL AND longitude IS NOT NULL"
        ).fetchone()[0]
        total_null = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE latitude IS NULL OR longitude IS NULL"
        ).fetchone()[0]
        total_rooftops = conn.execute(
            "SELECT COUNT(*) FROM facilities WHERE facility_rooftop_verified = 1"
        ).fetchone()[0]

        rows = conn.execute(
            f"""
            SELECT
                f.facility_id, f.facility_name, f.country, f.city, f.jurisdiction_id,
                j.jurisdiction_name, f.master_segment, f.operational_status, f.evidence_grade,
                f.it_load_mw, f.latitude, f.longitude, f.coordinate_precision,
                f.facility_rooftop_verified, f.centroid_type,
                f.canonical_nearest_dc_tier, f.canonical_gw_spatial_tier,
                f.coordinate_accuracy_warning, f.primary_source_url,
                fcm.canonical_company_id, cc.canonical_company_name
            FROM facilities f
            LEFT JOIN jurisdictions j ON f.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN facility_company_map fcm ON f.facility_id = fcm.facility_id
            LEFT JOIN canonical_companies cc ON fcm.canonical_company_id = cc.canonical_company_id
            {wsql}
            ORDER BY f.facility_id ASC
            """,
            params,
        ).fetchall()

        features = []
        for r in rows:
            d = dict(r)
            lat = d.pop("latitude")
            lon = d.pop("longitude")
            features.append(
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [lon, lat]},
                    "properties": d,
                }
            )

        return {
            "type": "FeatureCollection",
            "metadata": {
                "total_inventory_facilities": total_inventory,
                "total_numeric_coordinate_pairs": total_numeric,
                "excluded_null_coordinate_pairs": total_null,
                "verified_rooftop_coordinates_total": total_rooftops,
                "returned_features_count": len(features),
                "applied_filters": {
                    "country": country,
                    "master_segment": master_segment,
                    "rooftop_verified_only": rooftop_verified_only,
                    "company_id": company_id,
                    "centroid_type": centroid_type,
                },
                "governance_notices": [
                    US_SCOPE_NOTICE,
                    "Features exclude all 203 NULL-coordinate records while preserving them in inventory totals.",
                    "Only 3 features are verified rooftop locations; all other pins carry approximate campus, locality, or city centroid flags and warnings.",
                ],
            },
            "features": features,
        }


def get_map_jurisdictions(
    country: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
) -> Dict[str, Any]:
    allow = {
        "jurisdiction_id": "j.jurisdiction_id",
        "country": "j.country",
        "jurisdiction_name": "j.jurisdiction_name",
        "total_tracked_entities": "j.total_tracked_entities",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "country")
    if sort_by is None:
        order_clause = f"j.country {s_ord}, j.jurisdiction_name {s_ord}, j.jurisdiction_id ASC"
    else:
        order_clause = f"{s_col} {s_ord}, j.jurisdiction_id ASC"

    where = "WHERE j.country = ?" if country is not None else ""
    params = [country] if country is not None else []
    with closing(get_readonly_conn()) as conn:
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT
                    j.*,
                    COUNT(f.facility_id) AS joined_facilities_count,
                    SUM(CASE WHEN f.facility_id IS NOT NULL AND f.latitude IS NOT NULL AND f.longitude IS NOT NULL THEN 1 ELSE 0 END) AS numeric_coordinates_count,
                    SUM(CASE WHEN f.facility_id IS NOT NULL AND (f.latitude IS NULL OR f.longitude IS NULL) THEN 1 ELSE 0 END) AS null_coordinates_count,
                    SUM(CASE WHEN f.facility_id IS NOT NULL AND f.facility_rooftop_verified = 1 THEN 1 ELSE 0 END) AS verified_rooftops_count
                FROM jurisdictions j
                LEFT JOIN facilities f ON j.jurisdiction_id = f.jurisdiction_id
                {where}
                GROUP BY j.jurisdiction_id
                ORDER BY {order_clause}
                """,
                params,
            ).fetchall()
        )
        totals = {
            "total_tracked_entities": sum(r["total_tracked_entities"] for r in rows),
            "joined_facilities_count": sum(r["joined_facilities_count"] for r in rows),
            "numeric_coordinates_count": sum(r["numeric_coordinates_count"] for r in rows),
            "null_coordinates_count": sum(r["null_coordinates_count"] for r in rows),
            "verified_rooftops_count": sum(r["verified_rooftops_count"] for r in rows),
        }
        return {
            "total_jurisdictions": len(rows),
            "applied_filters": {"country": country, "sort_by": s_key, "sort_order": s_ord},
            "jurisdictions": rows,
            "totals_reconciliation": totals,
            "governance_notices": [
                US_SCOPE_NOTICE,
                "All 36 Indian States and UTs are retained including genuine zero-facility Lakshadweep (JUR-IN-35: tracked=0, numeric=0, null=0, rooftops=0).",
            ],
        }


# ---------------------------------------------------------------------------
# F. PROVENANCE, LIMITATIONS & METHODOLOGY
# ---------------------------------------------------------------------------

def list_sources(
    *,
    evidence_grade: Optional[str] = None,
    publisher: Optional[str] = None,
    research_phase: Optional[str] = None,
    search: Optional[str] = None,
    sort_by: Optional[str] = None,
    sort_order: str = "ASC",
    page: int = 1,
    page_size: int = 50,
) -> Dict[str, Any]:
    allow = {
        "global_source_id": "gs.global_source_id",
        "evidence_grade": "gs.evidence_grade",
        "publisher_or_authority": "gs.publisher_or_authority",
        "publication_date": "gs.publication_date",
    }
    s_key, s_col, s_ord = _validate_sort(sort_by, sort_order, allow, "global_source_id")

    where: List[str] = []
    params: List[Any] = []
    if evidence_grade is not None:
        where.append("gs.evidence_grade = ?")
        params.append(evidence_grade)
    if publisher is not None:
        where.append("gs.publisher_or_authority LIKE ?")
        params.append(f"%{publisher.strip()}%")
    if research_phase is not None:
        where.append(
            "EXISTS (SELECT 1 FROM phase_source_citations psc WHERE psc.global_source_id = gs.global_source_id AND psc.research_phase = ?)"
        )
        params.append(research_phase)
    if search:
        where.append("(gs.source_title LIKE ? OR gs.normalized_url LIKE ? OR gs.global_source_id LIKE ?)")
        pat = f"%{search.strip()}%"
        params.extend([pat, pat, pat])

    wsql = ("WHERE " + " AND ".join(where)) if where else ""
    with closing(get_readonly_conn()) as conn:
        total = conn.execute(f"SELECT COUNT(*) FROM global_sources gs {wsql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        rows = _rows_to_dicts(
            conn.execute(
                f"""
                SELECT gs.*,
                       (SELECT COUNT(*) FROM phase_source_citations p WHERE p.global_source_id = gs.global_source_id) AS citations_count
                FROM global_sources gs
                {wsql}
                ORDER BY {s_col} {s_ord}, gs.global_source_id ASC
                LIMIT ? OFFSET ?
                """,
                [*params, page_size, offset],
            ).fetchall()
        )
        return {
            "pagination": _paginate_meta(page, page_size, total, s_key, s_ord),
            "applied_filters": {
                "evidence_grade": evidence_grade,
                "publisher": publisher,
                "research_phase": research_phase,
                "search": search,
            },
            "items": rows,
            "governance_notices": ["No source records are fabricated; only registered global_sources rows are returned."],
        }


def get_source_detail(source_id: str) -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        src = conn.execute("SELECT * FROM global_sources WHERE global_source_id = ?", (source_id,)).fetchone()
        if src is None:
            raise HTTPException(status_code=404, detail=f"Global source '{source_id}' not found")
        citations = _rows_to_dicts(
            conn.execute(
                "SELECT * FROM phase_source_citations WHERE global_source_id = ? ORDER BY citation_id ASC",
                (source_id,),
            ).fetchall()
        )
        ref_tables = [
            "electricity_observations",
            "pue_and_carbon_observations",
            "renewable_energy_disclosures",
            "water_observations",
            "facility_cooling_and_water_sources",
            "hardware_gpu_tpu_racks",
            "company_financial_performance",
            "company_capex_opex_utility",
            "unique_government_budgets",
            "company_debt_summary",
            "debt_instruments",
            "debt_instrument_components",
            "debt_auxiliary_schedules",
            "financial_history_observations",
            "debt_history_observations",
        ]
        usage = {
            tbl: conn.execute(f'SELECT COUNT(*) FROM "{tbl}" WHERE global_source_id = ?', (source_id,)).fetchone()[0]
            for tbl in ref_tables
        }
        usage_nonzero = {k: v for k, v in usage.items() if v > 0}
        return {
            "source": _source_dict(src),
            "phase_citations_count": len(citations),
            "phase_citations": citations,
            "table_reference_counts": usage_nonzero,
        }


def get_limitations() -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        rooftops = conn.execute("SELECT COUNT(*) FROM facilities WHERE facility_rooftop_verified=1").fetchone()[0]
        null_coords = conn.execute("SELECT COUNT(*) FROM facilities WHERE latitude IS NULL OR longitude IS NULL").fetchone()[0]
        hw_cnt = conn.execute("SELECT COUNT(*) FROM hardware_gpu_tpu_racks WHERE synthetic_electricity_prohibited_flag=1").fetchone()[0]
        perps = conn.execute("SELECT COUNT(*) FROM debt_instruments WHERE accounting_classification='EQUITY_HYBRID_PERPETUAL'").fetchone()[0]
        unav_debt = conn.execute("SELECT COUNT(*) FROM company_debt_summary WHERE debt_availability_code='UNAVAILABLE'").fetchone()[0]
        return {
            "research_version": "Phase_13B_V1_4_via_13C_3_V1_1_Governed_API",
            "total_governance_rules": 20,
            "rules": [
                {"id": "GOV-01", "topic": "US Geographic Scope", "rule": US_SCOPE_NOTICE},
                {"id": "GOV-02", "topic": "India National Completeness", "rule": "All 36 Indian States and UTs preserved including zero-facility Lakshadweep (JUR-IN-35)."},
                {"id": "GOV-03", "topic": "Null vs Zero Semantics", "rule": "Unavailable values remain JSON null / UNAVAILABLE; VERIFIED_ZERO (0.0) is never merged with NULL."},
                {"id": "GOV-04", "topic": "Electricity Governance", "rule": "All facility/cluster electricity records are Operator_Reported, never independently utility-metered."},
                {"id": "GOV-05", "topic": "Electricity Entity Count", "rule": "8 SINGLE_CAMPUS + 6 OWNED_METRO_CLUSTER = 14 unique facility-mapped disclosures kept distinct from 51 observation rows."},
                {"id": "GOV-06", "topic": "Water Boundaries", "rule": "Withdrawal, consumption, discharge, recycled STP/ZLD, operational WUE, design WUE, and indirect grid water remain segregated."},
                {"id": "GOV-07", "topic": "PUE & WUE Basis", "rule": "Operational PUE/WUE disclosures remain separated from design specifications (DESIGN_OR_TARGET / DESIGN_WUE)."},
                {"id": "GOV-08", "topic": "No Synthetic Electricity", "rule": f"All {hw_cnt} hardware rows enforce synthetic_electricity_prohibited_flag=1; TDP/rack kW is never converted to MWh."},
                {"id": "GOV-09", "topic": "Hardware Temporal Status", "rule": "Historical/cumulative, current installed, announced/planned, and specification-only hardware rows remain distinct."},
                {"id": "GOV-10", "topic": "Entity Financial Separation", "rule": "Parent-company, standalone subsidiary, and data-center segment financials are separated and never allocated per facility."},
                {"id": "GOV-11", "topic": "Keppel Boundary & Snapshots", "rule": "Keppel Data Centres Holding Pte. Ltd. (operating), Keppel DC REIT (debt), Keppel Ltd. (parent), and FY2025 vs Sep 2026 debt snapshots remain separate."},
                {"id": "GOV-12", "topic": "NIC Budget Deduplication", "rule": "BUDGET-NIC-001 (INR 1,595 Cr) carries unique_budget_amount_counting_flag=1 only once across linked entities."},
                {"id": "GOV-13", "topic": "Uttarakhand Split", "rule": "INR 40 Cr direct SDC allocation (BUDGET-UK-001A) is separated from INR 25 Cr broader ITDA grant (BUDGET-UK-001B)."},
                {"id": "GOV-14", "topic": "Puducherry Sanction", "rule": "BUDGET-PY-001 (INR 29.69 Cr) is a historical 5-year sanction with actual_expenditure_status='UNAVAILABLE'."},
                {"id": "GOV-15", "topic": "RailTel Zero Debt", "rule": "RailTel (COMP-034) is VERIFIED_ZERO conventional debt (0.0), separate from lease liabilities and the 28 UNAVAILABLE debt operators."},
                {"id": "GOV-16", "topic": "Non-Debt Exclusions", "rule": f"Committed credit limits, issuance-only amounts, undrawn facilities, and {perps} equity-hybrid perpetuals are excluded from outstanding debt."},
                {"id": "GOV-17", "topic": "Native Currencies", "rule": "Native currencies and unit scales are strictly separated with zero unauthorized FX conversion."},
                {"id": "GOV-18", "topic": "Compatible Debt Growth", "rule": "Annual debt growth uses v_compatible_annual_debt_growth_series (never mixing interim/annual or gross/net debt bases)."},
                {"id": "GOV-19", "topic": "No Debt Double-Counting", "rule": f"Corporate debt balances (v_corporate_debt_balances_authoritative) must never be summed with individual debt_instruments ({unav_debt} operators UNAVAILABLE)."},
                {"id": "GOV-20", "topic": "Spatial Precision Warnings", "rule": f"{null_coords} NULL coordinate rows are excluded from GeoJSON map pins; only {rooftops} facilities are verified rooftops while others are centroids."},
            ],
        }


def get_methodology() -> Dict[str, Any]:
    with closing(get_readonly_conn()) as conn:
        views = _rows_to_dicts(
            conn.execute(
                "SELECT name FROM sqlite_master WHERE type='view' ORDER BY name"
            ).fetchall()
        )
        return {
            "platform_database_architecture": {
                "total_user_tables": 37,
                "legacy_and_environmental_tables": 11,
                "integrated_research_tables": 26,
                "governance_views": [v["name"] for v in views],
                "migration_phase": "Phase_13C_2_Hardened_Additive_Integration",
                "source_baseline": "Phase_13B_V1_4 (sustainability_platform_migrated_v1_4.db)",
            },
            "endpoint_conventions": {
                "read_only_enforcement": "SQLite URI ?mode=ro + PRAGMA query_only = ON",
                "pagination": "page (1-indexed, default 1), page_size (1..200, default 50)",
                "null_semantics": "Unavailable numbers return JSON null; verified zeros return 0.0 with explicit VERIFIED_ZERO status.",
                "geography_separation": "Physical facility country ('country') never falls back to corporate headquarters ('hq_country').",
                "frozen_v4_isolation": "Existing /api/entities, /api/cgwb/*, /api/compare/pair, /api/simulate, /api/environmental/* remain untouched and isolated on the 11 original tables.",
            },
        }
