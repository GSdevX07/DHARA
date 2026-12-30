"""
Phase 16A — Read-Only Candidate National Research API Adapter (/api/v2/national/*)

Connects strictly read-only (`?mode=ro` + `PRAGMA query_only = ON`) to the isolated
Phase 15C V1.1 production candidate SQLite database (`CANDIDATE_DB_PATH`).

Governance guarantees:
  - Never mutates the live application DB or the authoritative candidate DB.
  - Preserves all existing `/api/*` and `/api/research/*` routes unchanged.
  - Enforces `candidate_public_field_allowlist` and `v_candidate_public_spatial_safe`.
  - Never exposes restricted archival coordinates or fabricates missing geometry.
  - Keeps `actual_production_eligibility` strictly NULL (read from DB).
  - Keeps CGWB district-year (794), statewide-year (77), retrieval-denominators (16),
    assessment-unit (8), classifications (72), boundaries (59), and water-quality (22)
    strictly separated per NAT-I34.
  - Rejects unknown query parameters (HTTP 400) and invalid sort keys/directions (HTTP 400).
"""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

BASE_DIR = Path(__file__).resolve().parent.parent
_DEFAULT_RC_CANDIDATE = BASE_DIR / "data" / "candidate_rc" / "dc_sustainability_production_candidate_v1_0_rc.db"
_DEFAULT_DEV_CANDIDATE = BASE_DIR / "data" / "candidate_dev" / "dc_sustainability_production_candidate_v1_0_dev.db"
DEFAULT_CANDIDATE_DB = _DEFAULT_RC_CANDIDATE if _DEFAULT_RC_CANDIDATE.exists() else _DEFAULT_DEV_CANDIDATE

_TRUSTED_DATA_DIR = (BASE_DIR / "data").resolve()
_custom_resolver_override = False

_DEFAULT_RESOLVER: Callable[[], Path] = lambda: Path(
    os.getenv("CANDIDATE_DB_PATH", str(DEFAULT_CANDIDATE_DB))
)
_candidate_db_resolver: Callable[[], Path] = _DEFAULT_RESOLVER


def configure_candidate_db_resolver(resolver: Callable[[], Path]) -> None:
    """Allow isolated tests to point the adapter at a disposable candidate DB copy."""
    global _candidate_db_resolver, _custom_resolver_override
    _candidate_db_resolver = resolver
    _custom_resolver_override = resolver is not _DEFAULT_RESOLVER


def _get_ro_conn() -> sqlite3.Connection:
    raw_path = Path(_candidate_db_resolver())
    # APP-R07: Reject path traversal or non-.db targets when driven by env configuration
    if not _custom_resolver_override:
        if ".." in raw_path.parts or raw_path.suffix.lower() not in (".db", ".sqlite", ".sqlite3"):
            raise HTTPException(
                status_code=503,
                detail="Candidate national research database configuration rejected by path guard.",
            )
    db_path = raw_path.resolve()
    if not _custom_resolver_override:
        try:
            db_path.relative_to(_TRUSTED_DATA_DIR)
        except ValueError:
            raise HTTPException(
                status_code=503,
                detail="Candidate national research database path must reside under the trusted data directory.",
            )
    if not db_path.exists():
        raise HTTPException(
            status_code=503,
            detail="Candidate national research database is unavailable in this environment.",
        )
    uri = f"file:{db_path.as_posix()}?mode=ro"
    try:
        conn = sqlite3.connect(uri, uri=True, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON;")
        conn.execute("PRAGMA foreign_keys = ON;")
        return conn
    except sqlite3.Error:
        raise HTTPException(
            status_code=503,
            detail="Failed to open candidate national research database in read-only mode.",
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


def _validate_sort(
    sort_by: Optional[str],
    sort_order: str,
    allowed_map: Dict[str, str],
    default_key: str,
) -> tuple[str, str, str]:
    order = (sort_order or "ASC").strip().upper()
    if order not in ("ASC", "DESC"):
        raise HTTPException(status_code=400, detail=f"Invalid sort_order '{sort_order}'. Must be ASC or DESC.")
    key = (sort_by or default_key).strip()
    if key not in allowed_map:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid sort_by '{sort_by}'. Allowed: {sorted(allowed_map.keys())}",
        )
    return key, allowed_map[key], order


def _rows(cur: sqlite3.Cursor) -> List[Dict[str, Any]]:
    return [dict(r) for r in cur.fetchall()]


router = APIRouter(prefix="/api/v2/national", tags=["Phase 16A Candidate National V2 (Read-Only)"])


# ---------------------------------------------------------------------------
# Response models
# ---------------------------------------------------------------------------

class PaginationMeta(BaseModel):
    page: int
    page_size: int
    total_items: int
    total_pages: int


class GovernanceResponse(BaseModel):
    api_version: str = "v2-candidate-preview"
    read_only_mode: bool = True
    database_metadata: Dict[str, Any]
    operating_eligibility_summary: Dict[str, Any]
    spatial_coverage_registry: Dict[str, Any]
    public_field_allowlist_counts: Dict[str, int]
    population_reconciliation: Dict[str, int]
    governance_notices: List[str]


class ListEnvelope(BaseModel):
    api_version: str = "v2-candidate-preview"
    actual_production_eligibility: Optional[str] = None
    dataset: str
    pagination: PaginationMeta
    applied_filters: Dict[str, Any]
    items: List[Dict[str, Any]]
    notice: Optional[str] = None


# ---------------------------------------------------------------------------
# 1. Governance & Population Reconciliation
# ---------------------------------------------------------------------------

@router.get("/governance", response_model=GovernanceResponse, dependencies=[Depends(_allow_params())])
def national_governance():
    conn = _get_ro_conn()
    try:
        meta = dict(conn.execute("SELECT * FROM v_candidate_governance_status LIMIT 1").fetchone())
        meta_full = dict(conn.execute("SELECT candidate_version, phase_id, frozen_baseline_sha256, research_derivative_v1_3_sha256, h697_sha256, h721_sha256, h729_sha256, h733_sha256 FROM candidate_migration_metadata LIMIT 1").fetchone())
        meta.update(meta_full)

        elig = dict(conn.execute("SELECT * FROM v_candidate_operating_proposed_summary LIMIT 1").fetchone())
        spatial = dict(conn.execute("SELECT * FROM candidate_spatial_coverage_registry LIMIT 1").fetchone())
        allow_counts = {
            r["exposure_class"]: r["cnt"]
            for r in conn.execute(
                "SELECT exposure_class, COUNT(*) AS cnt FROM candidate_public_field_allowlist GROUP BY exposure_class"
            ).fetchall()
        }

        pop = {
            "frozen_phase13b_entities": conn.execute("SELECT COUNT(*) FROM facilities").fetchone()[0],
            "global_historical_facilities_919": conn.execute("SELECT COUNT(*) FROM historical_facilities_919").fetchone()[0],
            "india_canonical_entities_654": conn.execute("SELECT COUNT(*) FROM canonical_entities_654").fetchone()[0],
            "india_academic_hpc_subset_in_canonical": conn.execute(
                "SELECT COUNT(*) FROM canonical_entities_654 WHERE is_academic_hpc_subset = 1"
            ).fetchone()[0],
            "academic_hpc_hosts_table": conn.execute("SELECT COUNT(*) FROM academic_hpc_hosts").fetchone()[0],
            "atomic_organizations_retained": conn.execute("SELECT COUNT(*) FROM atomic_organizations_677").fetchone()[0],
            "retired_duplicate_organizations": conn.execute("SELECT COUNT(*) FROM retired_duplicate_organizations").fetchone()[0],
            "administrative_district_records_total": conn.execute("SELECT COUNT(*) FROM administrative_districts_complete_v1_3").fetchone()[0],
            "legally_effective_revenue_districts": conn.execute(
                "SELECT COUNT(*) FROM administrative_districts_complete_v1_3 WHERE administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'"
            ).fetchone()[0],
            "canonical_documents": conn.execute("SELECT COUNT(*) FROM canonical_documents").fetchone()[0],
            "source_observations": conn.execute("SELECT COUNT(*) FROM source_observations").fetchone()[0],
            "disclosure_matrix_rows": conn.execute("SELECT COUNT(*) FROM disclosure_matrix_13832").fetchone()[0],
            "typed_capacity_observations": conn.execute("SELECT COUNT(*) FROM typed_capacity_observations").fetchone()[0],
            "electricity_tariff_observations": conn.execute("SELECT COUNT(*) FROM electricity_tariff_observations").fetchone()[0],
            "generation_emissions_observations": conn.execute("SELECT COUNT(*) FROM generation_emissions_observations").fetchone()[0],
            "water_wastewater_observations": conn.execute("SELECT COUNT(*) FROM water_wastewater_observations").fetchone()[0],
            "atomic_hardware_observations": conn.execute("SELECT COUNT(*) FROM atomic_hardware_observations").fetchone()[0],
            "immutable_controls_733": conn.execute("SELECT COUNT(*) FROM immutable_controls_733").fetchone()[0],
            "candidate_tables_total": conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchone()[0],
            "candidate_views_total": conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type='view'"
            ).fetchone()[0],
        }

        return GovernanceResponse(
            database_metadata=meta,
            operating_eligibility_summary=elig,
            spatial_coverage_registry=spatial,
            public_field_allowlist_counts=allow_counts,
            population_reconciliation=pop,
            governance_notices=[
                "actual_production_eligibility is strictly NULL until authorized production cutover.",
                "Proposed operating counts (184 India + 188 Non-India = 372 Global) are research-reconciled proposals only, NOT live production approvals.",
                "Nearest-DC distance service for India national inventory is LIMITED_COVERAGE_UNAVAILABLE (only 1/184 proposed operating India DCs has exact public coordinates: IN-MH-039).",
                "Restricted archival coordinates are not exposed by this API.",
            ],
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 2. Jurisdictions (43 total: 36 India + 1 SG + 6 US selected states)
# ---------------------------------------------------------------------------

@router.get(
    "/jurisdictions",
    response_model=ListEnvelope,
    dependencies=[Depends(_allow_params("country", "sort_by", "sort_order", "page", "page_size"))],
)
def national_jurisdictions(
    country: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    allowed_sorts = {
        "jurisdiction_id": "j.jurisdiction_id",
        "jurisdiction_name": "j.jurisdiction_name",
        "country": "j.country",
        "canonical_entity_count": "canonical_entity_count",
        "proposed_operating_count": "proposed_operating_count",
        "legally_effective_districts": "legally_effective_districts",
    }
    sk, col_sql, order_sql = _validate_sort(sort_by, sort_order, allowed_sorts, "jurisdiction_id")

    where_clauses: List[str] = []
    params: List[Any] = []
    if country:
        where_clauses.append("j.country = ?")
        params.append(country.strip())
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    conn = _get_ro_conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM nat_jurisdictions_43 j {where_sql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        sql = f"""
            SELECT
                j.jurisdiction_id,
                j.country,
                j.jurisdiction_name,
                j.jurisdiction_type,
                j.iso_code,
                j.phase_code,
                COALESCE(e.canonical_entity_count, 0) AS canonical_entity_count,
                COALESCE(e.proposed_operating_count, 0) AS proposed_operating_count,
                COALESCE(e.academic_hpc_count, 0) AS academic_hpc_count,
                COALESCE(d.legally_effective_districts, 0) AS legally_effective_districts
            FROM nat_jurisdictions_43 j
            LEFT JOIN (
                SELECT
                    jurisdiction_id,
                    COUNT(*) AS canonical_entity_count,
                    SUM(CASE WHEN proposed_additive_operating_flag = 1 THEN 1 ELSE 0 END) AS proposed_operating_count,
                    SUM(CASE WHEN is_academic_hpc_subset = 1 THEN 1 ELSE 0 END) AS academic_hpc_count
                FROM canonical_entities_654
                GROUP BY jurisdiction_id
            ) e ON e.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (
                SELECT jurisdiction_id, COUNT(*) AS legally_effective_districts
                FROM administrative_districts_complete_v1_3
                WHERE administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'
                GROUP BY jurisdiction_id
            ) d ON d.jurisdiction_id = j.jurisdiction_id
            {where_sql}
            ORDER BY {col_sql} {order_sql}, j.jurisdiction_id ASC
            LIMIT ? OFFSET ?
        """
        items = _rows(conn.execute(sql, params + [page_size, offset]))
        return ListEnvelope(
            dataset="nat_jurisdictions_43",
            pagination=PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ),
            applied_filters={"country": country, "sort_by": sk, "sort_order": order_sql},
            items=items,
            notice="US coverage covers only 6 selected states (Iowa, Oregon, Arizona, Georgia, Oklahoma, Virginia), not nationwide US.",
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 3. Canonical India Entities (654) + Safe Spatial Flags
# ---------------------------------------------------------------------------

@router.get(
    "/entities",
    response_model=ListEnvelope,
    dependencies=[
        Depends(
            _allow_params(
                "jurisdiction_id", "primary_lifecycle_class", "proposed_operating_only",
                "in_frozen_db", "academic_only", "exact_distance_only", "q",
                "sort_by", "sort_order", "page", "page_size"
            )
        )
    ],
)
def national_entities(
    jurisdiction_id: Optional[str] = Query(None),
    primary_lifecycle_class: Optional[str] = Query(None),
    proposed_operating_only: Optional[bool] = Query(None),
    in_frozen_db: Optional[int] = Query(None, ge=0, le=1),
    academic_only: Optional[bool] = Query(None),
    exact_distance_only: Optional[bool] = Query(None),
    q: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(25, ge=1, le=200),
):
    allowed_sorts = {
        "canonical_entity_id": "c.canonical_entity_id",
        "historical_facility_id": "c.historical_facility_id",
        "entity_name": "c.entity_name",
        "jurisdiction_id": "c.jurisdiction_id",
        "primary_lifecycle_class": "c.primary_lifecycle_class",
    }
    sk, col_sql, order_sql = _validate_sort(sort_by, sort_order, allowed_sorts, "canonical_entity_id")

    where_clauses: List[str] = []
    params: List[Any] = []
    if jurisdiction_id:
        where_clauses.append("c.jurisdiction_id = ?")
        params.append(jurisdiction_id.strip())
    if primary_lifecycle_class:
        where_clauses.append("c.primary_lifecycle_class = ?")
        params.append(primary_lifecycle_class.strip())
    if proposed_operating_only is True:
        where_clauses.append("c.proposed_additive_operating_flag = 1")
    elif proposed_operating_only is False:
        where_clauses.append("c.proposed_additive_operating_flag = 0")
    if in_frozen_db is not None:
        where_clauses.append("c.in_frozen_db = ?")
        params.append(in_frozen_db)
    if academic_only is True:
        where_clauses.append("c.is_academic_hpc_subset = 1")
    elif academic_only is False:
        where_clauses.append("c.is_academic_hpc_subset = 0")
    if exact_distance_only is True:
        where_clauses.append("s.exact_distance_calculation_eligibility = 1")
    if q:
        like = f"%{q.strip()}%"
        where_clauses.append("(c.entity_name LIKE ? OR c.canonical_entity_id LIKE ? OR c.historical_facility_id LIKE ? OR COALESCE(c.district,'') LIKE ?)")
        params.extend([like, like, like, like])

    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    conn = _get_ro_conn()
    try:
        total = conn.execute(
            f"""
            SELECT COUNT(*)
            FROM canonical_entities_654 c
            LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
            {where_sql}
            """,
            params,
        ).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(
            conn.execute(
                f"""
                SELECT
                    c.canonical_entity_id,
                    c.historical_facility_id,
                    c.in_frozen_db,
                    c.jurisdiction_id,
                    j.jurisdiction_name,
                    c.entity_name,
                    c.facility_type,
                    c.operator_raw,
                    c.district,
                    c.primary_lifecycle_class,
                    c.proposed_additive_operating_flag,
                    c.is_academic_hpc_subset,
                    c.proposed_staging_eligibility,
                    c.actual_production_eligibility,
                    s.public_map_marker_eligibility,
                    s.generalized_geography_flag,
                    s.exact_distance_calculation_eligibility,
                    s.coordinate_status
                FROM canonical_entities_654 c
                LEFT JOIN nat_jurisdictions_43 j ON j.jurisdiction_id = c.jurisdiction_id
                LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
                {where_sql}
                ORDER BY {col_sql} {order_sql}, c.canonical_entity_id ASC
                LIMIT ? OFFSET ?
                """,
                params + [page_size, offset],
            )
        )
        return ListEnvelope(
            dataset="canonical_entities_654",
            pagination=PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ),
            applied_filters={
                "jurisdiction_id": jurisdiction_id,
                "primary_lifecycle_class": primary_lifecycle_class,
                "proposed_operating_only": proposed_operating_only,
                "in_frozen_db": in_frozen_db,
                "academic_only": academic_only,
                "exact_distance_only": exact_distance_only,
                "q": q,
                "sort_by": sk,
                "sort_order": order_sql,
            },
            items=items,
            notice="actual_production_eligibility is strictly NULL. Raw coordinates are withheld unless public_map_marker_eligibility=1.",
        )
    finally:
        conn.close()


@router.get("/entities/{entity_id}", dependencies=[Depends(_allow_params())])
def national_entity_detail(entity_id: str):
    eid = entity_id.strip()
    conn = _get_ro_conn()
    try:
        row = conn.execute(
            """
            SELECT
                c.*,
                j.jurisdiction_name,
                j.country,
                s.public_research_inventory_eligibility,
                s.public_map_marker_eligibility,
                s.generalized_geography_flag,
                s.exact_distance_calculation_eligibility,
                s.coordinate_status
            FROM canonical_entities_654 c
            LEFT JOIN nat_jurisdictions_43 j ON j.jurisdiction_id = c.jurisdiction_id
            LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
            WHERE c.canonical_entity_id = ? OR c.historical_facility_id = ?
            LIMIT 1
            """,
            (eid, eid),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Canonical or historical entity '{eid}' not found.")
        entity = dict(row)
        cid = entity["canonical_entity_id"]
        capacities = _rows(
            conn.execute(
                "SELECT capacity_obs_id, raw_text, unit_class, numeric_quantity FROM typed_capacity_observations WHERE canonical_entity_id = ? ORDER BY capacity_obs_id",
                (cid,),
            )
        )
        academic = _rows(
            conn.execute(
                "SELECT hpc_record_id, host_name, institution_operator FROM academic_hpc_hosts WHERE canonical_entity_id = ?",
                (cid,),
            )
        )
        transitions = _rows(
            conn.execute(
                """
                SELECT original_phase15a_classification, original_additive_operating_flag,
                       v1_1_classification, v1_1_additive_operating_flag,
                       corrected_classification, corrected_additive_operating_flag,
                       review_status, transition_reason, evidence_date, source_id
                FROM operating_eligibility_transitions
                WHERE canonical_entity_id = ?
                """,
                (cid,),
            )
        )
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "entity": entity,
            "typed_capacities": capacities,
            "academic_hpc_links": academic,
            "eligibility_transitions": transitions,
            "spatial_notice": (
                "Exact building distance allowed."
                if entity.get("exact_distance_calculation_eligibility") == 1
                else "LIMITED_COVERAGE_UNAVAILABLE: Generalized or withheld geometry; exact distance calculations prohibited."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 4. Public-Safe Spatial Registry & Nearest-DC Refusal Guard
# ---------------------------------------------------------------------------

@router.get(
    "/spatial",
    dependencies=[Depends(_allow_params("exact_only", "jurisdiction_id", "page", "page_size"))],
)
def national_spatial(
    exact_only: Optional[bool] = Query(None),
    jurisdiction_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=200),
):
    conn = _get_ro_conn()
    try:
        reg = dict(conn.execute("SELECT * FROM candidate_spatial_coverage_registry LIMIT 1").fetchone())
        where_clauses: List[str] = []
        params: List[Any] = []
        if exact_only is True:
            where_clauses.append("exact_distance_calculation_eligibility = 1")
        if jurisdiction_id:
            where_clauses.append("jurisdiction_id = ?")
            params.append(jurisdiction_id.strip())
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        total = conn.execute(f"SELECT COUNT(*) FROM v_candidate_public_spatial_safe {where_sql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        markers = _rows(
            conn.execute(
                f"""
                SELECT canonical_entity_id, jurisdiction_id, entity_name, coordinate_status,
                       public_map_marker_eligibility, generalized_geography_flag,
                       exact_distance_calculation_eligibility
                FROM v_candidate_public_spatial_safe
                {where_sql}
                ORDER BY exact_distance_calculation_eligibility DESC, canonical_entity_id ASC
                LIMIT ? OFFSET ?
                """,
                params + [page_size, offset],
            )
        )
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "coverage_registry": reg,
            "nearest_dc_service_status": reg["nearest_dc_service_status"],
            "pagination": PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ).model_dump(),
            "public_safe_markers": markers,
            "restricted_coordinates_exposed": False,
        }
    finally:
        conn.close()


@router.get("/nearest-check/{entity_id}", dependencies=[Depends(_allow_params())])
def national_nearest_check(entity_id: str):
    eid = entity_id.strip()
    conn = _get_ro_conn()
    try:
        row = conn.execute(
            """
            SELECT canonical_entity_id, historical_facility_id, entity_name, coordinate_status,
                   public_map_marker_eligibility, generalized_geography_flag,
                   exact_distance_calculation_eligibility
            FROM spatial_eligibility_audit_654
            WHERE canonical_entity_id = ? OR historical_facility_id = ?
            LIMIT 1
            """,
            (eid, eid),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail=f"Entity '{eid}' not found in spatial audit.")
        r = dict(row)
        exact_ok = r["exact_distance_calculation_eligibility"] == 1
        return {
            "api_version": "v2-candidate-preview",
            "entity": r,
            "exact_distance_allowed": exact_ok,
            "nearest_dc_service_status": "ELIGIBLE_SINGLE_ENTITY_ONLY" if exact_ok else "LIMITED_COVERAGE_UNAVAILABLE",
            "distance_computed": False,
            "reason": (
                "Single verified exact public building marker (IN-MH-039 / NAT-DC-0271); national nearest-DC coverage remains 0.5435% (1/184) so national ranking is unavailable."
                if exact_ok
                else "Entity has generalized or withheld/null geometry; computing exact horizontal distances from approximate centroids is prohibited."
            ),
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 5. Granular CGWB Groundwater (NAT-I34 Strictly Separated Populations)
# ---------------------------------------------------------------------------

_GW_DATASETS = {
    "district_year": ("cgwb_district_year_observations", "dist_gw_id", "assessment_year"),
    "statewide_year": ("cgwb_statewide_year_observations", "sw_obs_id", "assessment_year"),
    "retrieval_denominators": ("cgwb_retrieval_denominators", "denom_id", "assessment_year"),
    "assessment_units": ("cgwb_assessment_unit_observations", "unit_obs_id", "assessment_year"),
    "unit_classifications": ("cgwb_assessment_unit_classifications", "class_obs_id", "assessment_year"),
    "historical_boundaries": ("cgwb_historical_boundaries", "boundary_id", "assessment_year"),
    "water_quality": ("water_quality_sampling_observations", "wq_obs_id", "assessment_year"),
}


@router.get(
    "/groundwater",
    dependencies=[Depends(_allow_params("dataset", "jurisdiction_id", "assessment_year", "q", "page", "page_size"))],
)
def national_groundwater(
    dataset: str = Query("summary"),
    jurisdiction_id: Optional[str] = Query(None),
    assessment_year: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    ds = dataset.strip().lower()
    conn = _get_ro_conn()
    try:
        summary_rows = _rows(conn.execute("SELECT table_name, row_count FROM v_candidate_cgwb_cleaned_summary"))
        if ds == "summary":
            return {
                "api_version": "v2-candidate-preview",
                "actual_production_eligibility": None,
                "dataset": "v_candidate_cgwb_cleaned_summary",
                "populations_strictly_separated": True,
                "governance_control": "NAT-I34",
                "summary": summary_rows,
                "notice": "District-year (794), statewide-year (77), retrieval-denominators (16), assessment units (8), classifications (72), boundaries (59), and water-quality (22) must never be summed into one undifferentiated total.",
            }
        if ds not in _GW_DATASETS:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid dataset '{dataset}'. Allowed: ['summary'] + {sorted(_GW_DATASETS.keys())}",
            )
        tbl, pk, yr_col = _GW_DATASETS[ds]
        where_clauses: List[str] = []
        params: List[Any] = []
        if jurisdiction_id:
            where_clauses.append("jurisdiction_id = ?")
            params.append(jurisdiction_id.strip())
        if assessment_year:
            where_clauses.append(f"{yr_col} = ?")
            params.append(assessment_year.strip())
        if q:
            like = f"%{q.strip()}%"
            if ds == "district_year":
                where_clauses.append("district_name LIKE ?")
                params.append(like)
            elif ds == "statewide_year":
                where_clauses.append("metric_or_scope LIKE ?")
                params.append(like)
            elif ds == "retrieval_denominators":
                where_clauses.append("scope_label LIKE ?")
                params.append(like)
            elif ds == "assessment_units":
                where_clauses.append("(district_name LIKE ? OR assessment_unit_name LIKE ?)")
                params.extend([like, like])
            elif ds == "unit_classifications":
                where_clauses.append("scope_or_district LIKE ?")
                params.append(like)
            elif ds == "historical_boundaries":
                where_clauses.append("boundary_entity LIKE ?")
                params.append(like)
            elif ds == "water_quality":
                where_clauses.append("(location_or_unit LIKE ? OR parameter LIKE ?)")
                params.extend([like, like])
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        total = conn.execute(f'SELECT COUNT(*) FROM "{tbl}" {where_sql}', params).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(conn.execute(f'SELECT * FROM "{tbl}" {where_sql} ORDER BY "{pk}" ASC LIMIT ? OFFSET ?', params + [page_size, offset]))
        return ListEnvelope(
            dataset=tbl,
            pagination=PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ),
            applied_filters={"dataset": ds, "jurisdiction_id": jurisdiction_id, "assessment_year": assessment_year, "q": q},
            items=items,
            notice="Separated groundwater population per NAT-I34. Spatial proximity does not imply causal depletion.",
        )
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 6. Tariffs, Emissions (NAT-I33), Water, Capacities, Hardware
# ---------------------------------------------------------------------------

def _generic_paginated_table(
    table: str,
    pk: str,
    allowed_filters: Dict[str, tuple[str, str]],
    notice: str,
    page: int,
    page_size: int,
    q_cols: Optional[List[str]] = None,
    q_val: Optional[str] = None,
) -> ListEnvelope:
    where_clauses: List[str] = []
    params: List[Any] = []
    applied: Dict[str, Any] = {}
    for key, (col_sql, val) in allowed_filters.items():
        applied[key] = val
        if val is not None and val != "":
            where_clauses.append(f"{col_sql} = ?")
            params.append(val)
    if q_val and q_cols:
        applied["q"] = q_val
        like = f"%{q_val.strip()}%"
        where_clauses.append("(" + " OR ".join(f"COALESCE({c},'') LIKE ?" for c in q_cols) + ")")
        params.extend([like] * len(q_cols))
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    conn = _get_ro_conn()
    try:
        total = conn.execute(f'SELECT COUNT(*) FROM "{table}" {where_sql}', params).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(conn.execute(f'SELECT * FROM "{table}" {where_sql} ORDER BY "{pk}" ASC LIMIT ? OFFSET ?', params + [page_size, offset]))
        return ListEnvelope(
            dataset=table,
            pagination=PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ),
            applied_filters=applied,
            items=items,
            notice=notice,
        )
    finally:
        conn.close()


@router.get("/tariffs", response_model=ListEnvelope, dependencies=[Depends(_allow_params("jurisdiction_id", "schedule_status", "q", "page", "page_size"))])
def national_tariffs(
    jurisdiction_id: Optional[str] = Query(None),
    schedule_status: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "electricity_tariff_observations",
        "tariff_obs_id",
        {"jurisdiction_id": ("jurisdiction_id", jurisdiction_id), "schedule_status": ("schedule_status", schedule_status)},
        "Historical or category-specific SERC/JERC tariff orders; never substitute missing FY26-27 HT/EHT tariffs with assumed rates.",
        page, page_size, ["regulatory_order", "consumer_category", "charge_type"], q,
    )


@router.get("/emissions", response_model=ListEnvelope, dependencies=[Depends(_allow_params("jurisdiction_id", "reporting_period", "q", "page", "page_size"))])
def national_emissions(
    jurisdiction_id: Optional[str] = Query(None),
    reporting_period: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "generation_emissions_observations",
        "gen_obs_id",
        {"jurisdiction_id": ("jurisdiction_id", jurisdiction_id), "reporting_period": ("reporting_period", reporting_period)},
        "Grid vs island emission-factor boundaries strictly enforced per NAT-I33 (e.g., CEA CO2 v22.0 excludes A&N).",
        page, page_size, ["metric_or_source", "ef_methodology"], q,
    )


@router.get("/water", response_model=ListEnvelope, dependencies=[Depends(_allow_params("jurisdiction_id", "metric_domain", "q", "page", "page_size"))])
def national_water(
    jurisdiction_id: Optional[str] = Query(None),
    metric_domain: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "water_wastewater_observations",
        "ww_obs_id",
        {"jurisdiction_id": ("jurisdiction_id", jurisdiction_id), "metric_domain": ("metric_domain", metric_domain)},
        "Withdrawal, consumption, discharge, wastewater, and regional water supply observations preserved separately.",
        page, page_size, ["location_or_entity", "metric_domain"], q,
    )


@router.get("/capacities", response_model=ListEnvelope, dependencies=[Depends(_allow_params("jurisdiction_id", "unit_class", "canonical_entity_id", "page", "page_size"))])
def national_capacities(
    jurisdiction_id: Optional[str] = Query(None),
    unit_class: Optional[str] = Query(None),
    canonical_entity_id: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "typed_capacity_observations",
        "capacity_obs_id",
        {
            "jurisdiction_id": ("jurisdiction_id", jurisdiction_id),
            "unit_class": ("unit_class", unit_class),
            "canonical_entity_id": ("canonical_entity_id", canonical_entity_id),
        },
        "Incompatible capacity classes (MW, kW, Racks, SqFt, FLOPS_HPC, Non_Numeric_Text_Note) are never converted across units.",
        page, page_size,
    )


@router.get("/hardware", response_model=ListEnvelope, dependencies=[Depends(_allow_params("jurisdiction_id", "q", "page", "page_size"))])
def national_hardware(
    jurisdiction_id: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "atomic_hardware_observations",
        "hw_obs_id",
        {"jurisdiction_id": ("jurisdiction_id", jurisdiction_id)},
        "Hardware TDP, accelerator counts, and rack specs are never converted into estimated actual electricity consumption.",
        page, page_size, ["system_or_model", "accelerator_or_cpu"], q,
    )


# ---------------------------------------------------------------------------
# 7. Disclosure Matrix (13,832), Documents (2,410 / NAT-I36), Decimal Audit (16)
# ---------------------------------------------------------------------------

@router.get(
    "/disclosure-matrix",
    response_model=ListEnvelope,
    dependencies=[Depends(_allow_params("scope_code", "metric_id", "availability_status", "page", "page_size"))],
)
def national_disclosure_matrix(
    scope_code: Optional[str] = Query(None),
    metric_id: Optional[str] = Query(None),
    availability_status: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return _generic_paginated_table(
        "disclosure_matrix_13832",
        "row_id",
        {
            "scope_code": ("scope_code", scope_code),
            "metric_id": ("metric_id", metric_id),
            "availability_status": ("availability_status", availability_status),
        },
        "Preserves cohort denominators (eligible_denominator) and distinguishes DISCLOSED_GRANULAR, NOT_DISCLOSED_PUBLICLY, and NO_COHORT_ENTITIES.",
        page, page_size,
    )


@router.get(
    "/documents",
    dependencies=[Depends(_allow_params("document_class", "q", "page", "page_size"))],
)
def national_documents(
    document_class: Optional[str] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    conn = _get_ro_conn()
    try:
        disp_summary = {
            r["disposition"]: r["cnt"]
            for r in conn.execute(
                "SELECT disposition, COUNT(*) AS cnt FROM document_verification_status GROUP BY disposition"
            ).fetchall()
        }
        where_clauses: List[str] = []
        params: List[Any] = []
        if document_class:
            where_clauses.append("d.document_class = ?")
            params.append(document_class.strip())
        if q:
            like = f"%{q.strip()}%"
            where_clauses.append("(d.document_title LIKE ? OR d.document_id LIKE ? OR COALESCE(u.normalized_url,'') LIKE ?)")
            params.extend([like, like, like])
        where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""
        total = conn.execute(
            f"SELECT COUNT(*) FROM canonical_documents d LEFT JOIN normalized_urls u ON u.url_id = d.primary_url_id {where_sql}",
            params,
        ).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(
            conn.execute(
                f"""
                SELECT d.document_id, d.document_title, d.document_class, d.primary_url_id, u.normalized_url
                FROM canonical_documents d
                LEFT JOIN normalized_urls u ON u.url_id = d.primary_url_id
                {where_sql}
                ORDER BY d.document_id ASC
                LIMIT ? OFFSET ?
                """,
                params + [page_size, offset],
            )
        )
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "dataset": "canonical_documents",
            "governance_control": "NAT-I36",
            "verification_disposition_summary": disp_summary,
            "pagination": PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ).model_dump(),
            "items": items,
            "notice": "Preserves 2,404 online + 6 offline verified canonical documents separately from 42 non-URL references needing linkage, 3 internal refs, and 21 quarantined items.",
        }
    finally:
        conn.close()


@router.get("/decimal-audit", dependencies=[Depends(_allow_params())])
def national_decimal_audit():
    conn = _get_ro_conn()
    try:
        items = _rows(conn.execute("SELECT * FROM decimal_arithmetic_audit_16 ORDER BY calc_id ASC"))
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "dataset": "decimal_arithmetic_audit_16",
            "count": len(items),
            "items": items,
            "notice": "Independent 10-decimal-place arithmetic audit records carried verbatim from Phase 15C V1.1.",
        }
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# 8. Public-Safe National India GeoJSON Layer (654 features: 65 markers + 589 null)
# ---------------------------------------------------------------------------

_INDIA_PUBLIC_GEOJSON_PATH = BASE_DIR / "data" / "geojson" / "india_national_public_inventory_v1_2.geojson"


@router.get(
    "/map/geojson",
    dependencies=[
        Depends(
            _allow_params(
                "jurisdiction_id", "proposed_operating_only", "markers_only", "exact_only", "q"
            )
        )
    ],
)
def national_india_map_geojson(
    jurisdiction_id: Optional[str] = Query(None),
    proposed_operating_only: Optional[bool] = Query(None),
    markers_only: bool = Query(False),
    exact_only: bool = Query(False),
    q: Optional[str] = Query(None),
):
    import json as _json

    if not _INDIA_PUBLIC_GEOJSON_PATH.exists():
        raise HTTPException(
            status_code=503,
            detail="Public-safe India national GeoJSON layer is unavailable in this environment.",
        )
    raw = _json.loads(_INDIA_PUBLIC_GEOJSON_PATH.read_text(encoding="utf-8"))
    all_features = raw.get("features") or []

    conn = _get_ro_conn()
    try:
        # Join authoritative candidate DB metadata (actual_production_eligibility stays NULL)
        meta_rows = {
            r["canonical_entity_id"]: dict(r)
            for r in conn.execute(
                """
                SELECT
                    c.canonical_entity_id,
                    c.historical_facility_id,
                    c.jurisdiction_id,
                    j.jurisdiction_name,
                    c.entity_name,
                    c.district,
                    c.primary_lifecycle_class,
                    c.proposed_additive_operating_flag,
                    c.is_academic_hpc_subset,
                    c.in_frozen_db,
                    c.actual_production_eligibility,
                    s.public_map_marker_eligibility,
                    s.generalized_geography_flag,
                    s.exact_distance_calculation_eligibility,
                    s.coordinate_status
                FROM canonical_entities_654 c
                LEFT JOIN nat_jurisdictions_43 j ON j.jurisdiction_id = c.jurisdiction_id
                LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
                """
            ).fetchall()
        }
        state_summary = _rows(
            conn.execute(
                """
                SELECT
                    j.jurisdiction_id,
                    j.jurisdiction_name,
                    j.iso_code,
                    COALESCE(e.total_canonical, 0) AS canonical_entity_count,
                    COALESCE(e.proposed_operating, 0) AS proposed_operating_count,
                    COALESCE(e.academic_hpc, 0) AS academic_hpc_count,
                    COALESCE(e.pub_markers, 0) AS public_markers_count,
                    COALESCE(e.null_geom, 0) AS null_geometry_count,
                    COALESCE(e.exact_markers, 0) AS exact_markers_count,
                    COALESCE(d.revenue_districts, 0) AS legally_effective_districts
                FROM nat_jurisdictions_43 j
                LEFT JOIN (
                    SELECT
                        c.jurisdiction_id,
                        COUNT(*) AS total_canonical,
                        SUM(CASE WHEN c.proposed_additive_operating_flag = 1 THEN 1 ELSE 0 END) AS proposed_operating,
                        SUM(CASE WHEN c.is_academic_hpc_subset = 1 THEN 1 ELSE 0 END) AS academic_hpc,
                        SUM(CASE WHEN s.public_map_marker_eligibility = 1 THEN 1 ELSE 0 END) AS pub_markers,
                        SUM(CASE WHEN s.public_map_marker_eligibility = 0 THEN 1 ELSE 0 END) AS null_geom,
                        SUM(CASE WHEN s.exact_distance_calculation_eligibility = 1 THEN 1 ELSE 0 END) AS exact_markers
                    FROM canonical_entities_654 c
                    LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
                    GROUP BY c.jurisdiction_id
                ) e ON e.jurisdiction_id = j.jurisdiction_id
                LEFT JOIN (
                    SELECT jurisdiction_id, COUNT(*) AS revenue_districts
                    FROM administrative_districts_complete_v1_3
                    WHERE administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'
                    GROUP BY jurisdiction_id
                ) d ON d.jurisdiction_id = j.jurisdiction_id
                WHERE j.country = 'India'
                ORDER BY j.jurisdiction_id ASC
                """
            )
        )
        reg = dict(conn.execute("SELECT * FROM candidate_spatial_coverage_registry LIMIT 1").fetchone())
    finally:
        conn.close()

    q_low = q.strip().lower() if q else ""
    filtered: List[Dict[str, Any]] = []
    markers_cnt = 0
    null_cnt = 0
    exact_cnt = 0

    for feat in all_features:
        props = feat.get("properties") or {}
        cid = props.get("canonical_entity_id")
        db_row = meta_rows.get(cid, {})
        # Strictly strip geometry unless DB authorizes public_map_marker_eligibility == 1
        geom = feat.get("geometry") if db_row.get("public_map_marker_eligibility") == 1 else None
        merged_props = {
            **db_row,
            "is_public_marker": geom is not None,
        }
        if jurisdiction_id and merged_props.get("jurisdiction_id") != jurisdiction_id.strip():
            continue
        if proposed_operating_only is True and merged_props.get("proposed_additive_operating_flag") != 1:
            continue
        if proposed_operating_only is False and merged_props.get("proposed_additive_operating_flag") != 0:
            continue
        if markers_only and geom is None:
            continue
        if exact_only and merged_props.get("exact_distance_calculation_eligibility") != 1:
            continue
        if q_low:
            hay = " ".join(
                str(merged_props.get(k) or "")
                for k in ("canonical_entity_id", "historical_facility_id", "entity_name", "district", "jurisdiction_name")
            ).lower()
            if q_low not in hay:
                continue

        if geom is not None:
            markers_cnt += 1
            if merged_props.get("exact_distance_calculation_eligibility") == 1:
                exact_cnt += 1
        else:
            null_cnt += 1

        filtered.append({"type": "Feature", "geometry": geom, "properties": merged_props})

    return {
        "type": "FeatureCollection",
        "api_version": "v2-candidate-preview",
        "actual_production_eligibility": None,
        "nearest_dc_service_status": reg["nearest_dc_service_status"],
        "coverage_registry": reg,
        "restricted_coordinates_exposed": False,
        "summary": {
            "total_matching_features": len(filtered),
            "public_safe_markers": markers_cnt,
            "exact_markers": exact_cnt,
            "generalized_markers": markers_cnt - exact_cnt,
            "null_geometry_features": null_cnt,
            "india_jurisdictions_total": len(state_summary),
        },
        "all_36_india_jurisdictions": state_summary,
        "features": filtered,
        "notice": "Public-safe coordinates only (65 markers = 1 exact IN-MH-039 + 64 generalized park/locality markers; 589 withheld/NULL geometries). Never infer aquifer causality or compute exact distances on generalized markers.",
    }


# ---------------------------------------------------------------------------
# 9. Complete India States (36), Districts (792), Choropleth Boundaries,
#    State Resource Profiles, and Spatial Reconciliation Register (654)
# ---------------------------------------------------------------------------

_INDIA_STATES_BOUNDARY_PATH = BASE_DIR / "data" / "geojson" / "india_states_36_geoboundaries_wgs84.geojson"


def _query_india_states_metrics(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = _rows(
        conn.execute(
            """
            SELECT
                j.jurisdiction_id,
                j.jurisdiction_name,
                j.jurisdiction_type,
                j.iso_code,
                COALESCE(e.total_canonical, 0) AS canonical_entity_count,
                COALESCE(e.dedup_tracked, 0) AS deduplicated_tracked_count,
                COALESCE(e.proposed_operating, 0) AS proposed_operating_count,
                COALESCE(e.conditional_cnt, 0) AS conditional_count,
                COALESCE(e.construction_cnt, 0) AS construction_count,
                COALESCE(e.procurement_cnt, 0) AS procurement_count,
                COALESCE(e.proposal_cnt, 0) AS proposal_count,
                COALESCE(e.academic_cnt, 0) AS academic_hpc_count,
                COALESCE(e.grade_c_cnt, 0) AS grade_c_count,
                COALESCE(e.non_additive_cnt, 0) AS non_additive_count,
                COALESCE(e.excluded_cnt, 0) AS excluded_count,
                COALESCE(e.pub_markers, 0) AS public_markers_count,
                COALESCE(e.gen_markers, 0) AS generalized_markers_count,
                COALESCE(e.exact_markers, 0) AS exact_markers_count,
                COALESCE(e.null_geom, 0) AS null_geometry_count,
                COALESCE(d.revenue_districts, 0) AS revenue_districts_count,
                COALESCE(gwd.cnt, 0) AS gw_district_year_count,
                COALESCE(gws.cnt, 0) AS gw_statewide_year_count,
                COALESCE(tar.cnt, 0) AS tariffs_count,
                COALESCE(emi.cnt, 0) AS emissions_count,
                COALESCE(wat.cnt, 0) AS water_count,
                COALESCE(pol.cnt, 0) AS policies_count
            FROM nat_jurisdictions_43 j
            LEFT JOIN (
                SELECT
                    c.jurisdiction_id,
                    COUNT(*) AS total_canonical,
                    SUM(CASE WHEN c.primary_lifecycle_class != 'Excluded_or_External_Hosted' THEN 1 ELSE 0 END) AS dedup_tracked,
                    SUM(CASE WHEN c.proposed_additive_operating_flag = 1 THEN 1 ELSE 0 END) AS proposed_operating,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Conditional_Physical_Candidate' THEN 1 ELSE 0 END) AS conditional_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Verified_Construction_Pipeline' THEN 1 ELSE 0 END) AS construction_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Procurement_Stage_Project' THEN 1 ELSE 0 END) AS procurement_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Pre_Construction_or_Uncommitted_Proposal' THEN 1 ELSE 0 END) AS proposal_cnt,
                    SUM(CASE WHEN c.is_academic_hpc_subset = 1 THEN 1 ELSE 0 END) AS academic_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class LIKE 'Grade_C%' THEN 1 ELSE 0 END) AS grade_c_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Non_Additive_Utility_or_Telecom_Context' THEN 1 ELSE 0 END) AS non_additive_cnt,
                    SUM(CASE WHEN c.primary_lifecycle_class = 'Excluded_or_External_Hosted' THEN 1 ELSE 0 END) AS excluded_cnt,
                    SUM(CASE WHEN s.public_map_marker_eligibility = 1 THEN 1 ELSE 0 END) AS pub_markers,
                    SUM(CASE WHEN s.public_map_marker_eligibility = 1 AND s.generalized_geography_flag = 1 THEN 1 ELSE 0 END) AS gen_markers,
                    SUM(CASE WHEN s.exact_distance_calculation_eligibility = 1 THEN 1 ELSE 0 END) AS exact_markers,
                    SUM(CASE WHEN s.public_map_marker_eligibility = 0 THEN 1 ELSE 0 END) AS null_geom
                FROM canonical_entities_654 c
                LEFT JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
                GROUP BY c.jurisdiction_id
            ) e ON e.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (
                SELECT jurisdiction_id, COUNT(*) AS revenue_districts
                FROM administrative_districts_complete_v1_3
                WHERE administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'
                GROUP BY jurisdiction_id
            ) d ON d.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM cgwb_district_year_observations GROUP BY jurisdiction_id) gwd ON gwd.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM cgwb_statewide_year_observations GROUP BY jurisdiction_id) gws ON gws.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM electricity_tariff_observations GROUP BY jurisdiction_id) tar ON tar.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM generation_emissions_observations GROUP BY jurisdiction_id) emi ON emi.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM water_wastewater_observations GROUP BY jurisdiction_id) wat ON wat.jurisdiction_id = j.jurisdiction_id
            LEFT JOIN (SELECT jurisdiction_id, COUNT(*) AS cnt FROM policy_regulatory_observations GROUP BY jurisdiction_id) pol ON pol.jurisdiction_id = j.jurisdiction_id
            WHERE j.country = 'India'
            ORDER BY j.jurisdiction_id ASC
            """
        )
    )
    for r in rows:
        if r["proposed_operating_count"] > 0:
            r["coverage_category"] = "VERIFIED_OPERATING_IDENTIFIED"
        elif r["canonical_entity_count"] > 0:
            r["coverage_category"] = "OTHER_TRACKED_ONLY"
        else:
            r["coverage_category"] = "NO_VERIFIED_FACILITY_IDENTIFIED"
        r["state_boundary_available"] = True
        r["district_polygon_status"] = "UNAVAILABLE"
    return rows


@router.get("/states", dependencies=[Depends(_allow_params("q"))])
def national_india_states(q: Optional[str] = Query(None)):
    conn = _get_ro_conn()
    try:
        items = _query_india_states_metrics(conn)
        if q:
            ql = q.strip().lower()
            items = [x for x in items if ql in x["jurisdiction_name"].lower() or ql in x["jurisdiction_id"].lower()]
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "india_jurisdictions_total": len(items),
            "items": items,
            "notice": "All 28 states and 8 Union Territories included. No verified facility identified does not prove absence of infrastructure.",
        }
    finally:
        conn.close()


@router.get(
    "/districts",
    dependencies=[Depends(_allow_params("jurisdiction_id", "include_historical", "q", "page", "page_size"))],
)
def national_india_districts(
    jurisdiction_id: Optional[str] = Query(None),
    include_historical: bool = Query(False),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=1000),
):
    where_clauses: List[str] = []
    params: List[Any] = []
    if not include_historical:
        where_clauses.append("administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'")
    if jurisdiction_id:
        where_clauses.append("jurisdiction_id = ?")
        params.append(jurisdiction_id.strip())
    if q:
        like = f"%{q.strip()}%"
        where_clauses.append("(district_name LIKE ? OR jurisdiction_name LIKE ? OR district_id LIKE ?)")
        params.extend([like, like, like])
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    conn = _get_ro_conn()
    try:
        total = conn.execute(f"SELECT COUNT(*) FROM administrative_districts_complete_v1_3 {where_sql}", params).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(
            conn.execute(
                f"""
                SELECT district_obs_id, district_id, jurisdiction_id, jurisdiction_name,
                       district_name, administrative_record_class, effective_date,
                       official_source_ref, origin_status
                FROM administrative_districts_complete_v1_3
                {where_sql}
                ORDER BY jurisdiction_id ASC, district_name ASC
                LIMIT ? OFFSET ?
                """,
                params + [page_size, offset],
            )
        )
        for it in items:
            it["boundary_geometry_status"] = "UNAVAILABLE"
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "pagination": PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ).model_dump(),
            "items": items,
            "notice": "Legally effective revenue districts (792) strictly separated from historical/non-revenue markers (4). District ADM2 polygons are UNAVAILABLE (not fabricated).",
        }
    finally:
        conn.close()


@router.get("/boundaries/india-states", dependencies=[Depends(_allow_params())])
def national_india_state_boundaries():
    import json as _json

    if not _INDIA_STATES_BOUNDARY_PATH.exists():
        raise HTTPException(status_code=503, detail="India state boundary GeoJSON is unavailable.")
    gj = _json.loads(_INDIA_STATES_BOUNDARY_PATH.read_text(encoding="utf-8"))
    conn = _get_ro_conn()
    try:
        metrics = {r["jurisdiction_id"]: r for r in _query_india_states_metrics(conn)}
    finally:
        conn.close()

    enriched = []
    for f in gj.get("features") or []:
        p = dict(f.get("properties") or {})
        m = metrics.get(p.get("jurisdiction_id"), {})
        p.update(m)
        enriched.append({"type": "Feature", "geometry": f.get("geometry"), "properties": p})

    return {
        "type": "FeatureCollection",
        "metadata": gj.get("metadata", {}),
        "actual_production_eligibility": None,
        "features": enriched,
    }


@router.get(
    "/state-detail/{jurisdiction_id}",
    dependencies=[Depends(_allow_params("assessment_year"))],
)
def national_india_state_detail(jurisdiction_id: str, assessment_year: Optional[str] = Query(None)):
    jid = jurisdiction_id.strip()
    conn = _get_ro_conn()
    try:
        all_states = _query_india_states_metrics(conn)
        st = next((x for x in all_states if x["jurisdiction_id"] == jid), None)
        if not st:
            raise HTTPException(status_code=404, detail=f"Indian jurisdiction '{jid}' not found.")

        districts = _rows(
            conn.execute(
                """
                SELECT district_obs_id, district_id, district_name, administrative_record_class, official_source_ref
                FROM administrative_districts_complete_v1_3
                WHERE jurisdiction_id = ? AND administrative_record_class = 'LEGALLY_EFFECTIVE_REVENUE_DISTRICT'
                ORDER BY district_name ASC
                """,
                (jid,),
            )
        )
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
        yr_params: tuple[Any, ...] = (jid, assessment_year.strip()) if assessment_year else (jid,)

        gw_dist = _rows(conn.execute(f"SELECT * FROM cgwb_district_year_observations WHERE jurisdiction_id = ?{yr_sql} ORDER BY district_name ASC, assessment_year ASC", yr_params))
        gw_sw = _rows(conn.execute(f"SELECT * FROM cgwb_statewide_year_observations WHERE jurisdiction_id = ?{yr_sql} ORDER BY assessment_year ASC", yr_params))
        tariffs = _rows(conn.execute("SELECT * FROM electricity_tariff_observations WHERE jurisdiction_id = ? ORDER BY tariff_obs_id ASC", (jid,)))
        emissions = _rows(conn.execute("SELECT * FROM generation_emissions_observations WHERE jurisdiction_id = ? ORDER BY gen_obs_id ASC", (jid,)))
        water = _rows(conn.execute("SELECT * FROM water_wastewater_observations WHERE jurisdiction_id = ? ORDER BY ww_obs_id ASC", (jid,)))
        climate = _rows(conn.execute("SELECT * FROM imd_climate_station_observations WHERE jurisdiction_id = ? ORDER BY clim_obs_id ASC", (jid,)))
        policies = _rows(conn.execute("SELECT * FROM policy_regulatory_observations WHERE jurisdiction_id = ? ORDER BY pol_obs_id ASC", (jid,)))
        env_reg = _rows(conn.execute("SELECT * FROM environmental_regulatory_observations WHERE jurisdiction_id = ? ORDER BY env_obs_id ASC", (jid,)))

        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "state": st,
            "districts": districts,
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
            },
            "groundwater_district_year": gw_dist,
            "groundwater_statewide_year": gw_sw,
            "tariffs": tariffs,
            "emissions": emissions,
            "water_wastewater": water,
            "climate": climate,
            "policies": policies,
            "environmental_regulations": env_reg,
            "boundary_notice": "Statewide observations are strictly separated from district observations (NAT-I34). Mainland emission factors are not substituted for isolated islands (NAT-I33).",
        }
    finally:
        conn.close()


@router.get(
    "/spatial-reconciliation",
    dependencies=[Depends(_allow_params("jurisdiction_id", "public_marker_only", "q", "page", "page_size"))],
)
def national_spatial_reconciliation(
    jurisdiction_id: Optional[str] = Query(None),
    public_marker_only: Optional[bool] = Query(None),
    q: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    where_clauses: List[str] = []
    params: List[Any] = []
    if jurisdiction_id:
        where_clauses.append("c.jurisdiction_id = ?")
        params.append(jurisdiction_id.strip())
    if public_marker_only is True:
        where_clauses.append("s.public_map_marker_eligibility = 1")
    elif public_marker_only is False:
        where_clauses.append("s.public_map_marker_eligibility = 0")
    if q:
        like = f"%{q.strip()}%"
        where_clauses.append("(c.entity_name LIKE ? OR c.canonical_entity_id LIKE ? OR c.historical_facility_id LIKE ?)")
        params.extend([like, like, like])
    where_sql = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    conn = _get_ro_conn()
    try:
        total = conn.execute(
            f"SELECT COUNT(*) FROM canonical_entities_654 c JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id {where_sql}",
            params,
        ).fetchone()[0]
        offset = (page - 1) * page_size
        items = _rows(
            conn.execute(
                f"""
                SELECT
                    c.historical_facility_id,
                    c.canonical_entity_id,
                    c.jurisdiction_id,
                    c.district,
                    c.entity_name,
                    c.primary_lifecycle_class,
                    c.proposed_additive_operating_flag,
                    s.public_research_inventory_eligibility,
                    s.public_map_marker_eligibility,
                    s.generalized_geography_flag,
                    s.exact_distance_calculation_eligibility,
                    s.coordinate_status,
                    CASE
                        WHEN s.public_map_marker_eligibility = 1 AND s.exact_distance_calculation_eligibility = 1 THEN 'PUBLISHED_EXACT_COMMERCIAL'
                        WHEN s.public_map_marker_eligibility = 1 THEN 'PUBLISHED_GENERALIZED_COMMERCIAL'
                        WHEN s.coordinate_status LIKE 'SENSITIVE_%' THEN 'WITHHELD_SENSITIVE_GOVT_ACADEMIC_UTILITY'
                        WHEN s.coordinate_status LIKE 'INELIGIBLE_CITY_%' THEN 'WITHHELD_INELIGIBLE_CITY_CENTROID_OR_NON_OPERATING'
                        ELSE 'UNAVAILABLE_IN_SOURCE_ARCHIVES'
                    END AS withholding_reason
                FROM canonical_entities_654 c
                JOIN spatial_eligibility_audit_654 s ON s.canonical_entity_id = c.canonical_entity_id
                {where_sql}
                ORDER BY c.jurisdiction_id ASC, c.canonical_entity_id ASC
                LIMIT ? OFFSET ?
                """,
                params + [page_size, offset],
            )
        )
        return {
            "api_version": "v2-candidate-preview",
            "actual_production_eligibility": None,
            "pagination": PaginationMeta(
                page=page,
                page_size=page_size,
                total_items=total,
                total_pages=max(1, (total + page_size - 1) // page_size),
            ).model_dump(),
            "items": items,
        }
    finally:
        conn.close()

