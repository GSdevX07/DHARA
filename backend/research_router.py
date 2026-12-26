"""
Read-only FastAPI router for Phase 13C.3 V1.2 Research APIs (/api/research/*).

Enforces:
  - Explicit typed Pydantic v2 `response_model` contracts across all 30 routes
    including typed nested research records (`R-03`).
  - Strict unknown-query-parameter rejection (`HTTP 400`) on every route (`R-02`).
  - Unconditional `sort_by` and `sort_order` validation even when `sort_by` is omitted.
  - Strict physical `country` vs. `hq_country` separation (`API-01`).
"""

from __future__ import annotations

from typing import Callable, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, Request

from . import research_models as rm
from . import research_service as rs

router = APIRouter(prefix="/api/research", tags=["Research V1.4 Read-Only"])


def _allow_query_params(*allowed_names: str) -> Callable[[Request], None]:
    allowed = frozenset(allowed_names)

    def _check(request: Request) -> None:
        unknown = sorted(set(request.query_params.keys()) - allowed)
        if unknown:
            raise HTTPException(
                status_code=400,
                detail=f"Unsupported query parameter(s): {unknown}. Allowed parameters: {sorted(allowed)}",
            )

    return _check


# ---------------------------------------------------------------------------
# A. Global Research Overview
# ---------------------------------------------------------------------------

@router.get("/overview", response_model=rm.ResearchOverviewResponse, dependencies=[Depends(_allow_query_params())])
def research_overview():
    return rs.get_overview()


@router.get(
    "/jurisdictions",
    response_model=rm.JurisdictionListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "country", "jurisdiction_type", "operating_coverage_status", "sort_by", "sort_order", "page", "page_size"
            )
        )
    ],
)
def research_jurisdictions(
    country: Optional[str] = Query(None),
    jurisdiction_type: Optional[str] = Query(None),
    operating_coverage_status: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_jurisdictions(
        country=country,
        jurisdiction_type=jurisdiction_type,
        operating_coverage_status=operating_coverage_status,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/data-availability",
    response_model=rm.DataAvailabilityListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "entity_level", "availability_status", "facility_id", "canonical_company_id", "sort_by", "sort_order", "page", "page_size"
            )
        )
    ],
)
def research_data_availability(
    entity_level: Optional[str] = Query(None),
    availability_status: Optional[str] = Query(None),
    facility_id: Optional[str] = Query(None),
    canonical_company_id: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_data_availability(
        entity_level=entity_level,
        availability_status=availability_status,
        facility_id=facility_id,
        canonical_company_id=canonical_company_id,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# B. Facility Inventory and Profiles
# ---------------------------------------------------------------------------

@router.get(
    "/facilities",
    response_model=rm.FacilityListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "country",
                "state_ut",
                "master_segment",
                "operational_status",
                "evidence_grade",
                "company_id",
                "coordinate_precision",
                "has_coordinates",
                "rooftop_verified_only",
                "search",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def research_facilities(
    country: Optional[str] = Query(None),
    state_ut: Optional[str] = Query(None),
    master_segment: Optional[str] = Query(None),
    operational_status: Optional[str] = Query(None),
    evidence_grade: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    coordinate_precision: Optional[str] = Query(None),
    has_coordinates: Optional[bool] = Query(None),
    rooftop_verified_only: Optional[bool] = Query(None),
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_facilities(
        country=country,
        state_ut=state_ut,
        master_segment=master_segment,
        operational_status=operational_status,
        evidence_grade=evidence_grade,
        company_id=company_id,
        coordinate_precision=coordinate_precision,
        has_coordinates=has_coordinates,
        rooftop_verified_only=rooftop_verified_only,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get("/facilities/{facility_id}", response_model=rm.FacilityDetailResponse, dependencies=[Depends(_allow_query_params())])
def research_facility_detail(facility_id: str):
    return rs.get_facility_detail(facility_id)


@router.get("/facilities/{facility_id}/energy", response_model=rm.FacilityEnergyResponse, dependencies=[Depends(_allow_query_params())])
def research_facility_energy(facility_id: str):
    return rs.get_facility_energy(facility_id)


@router.get("/facilities/{facility_id}/water", response_model=rm.FacilityWaterResponse, dependencies=[Depends(_allow_query_params())])
def research_facility_water(facility_id: str):
    return rs.get_facility_water(facility_id)


@router.get("/facilities/{facility_id}/hardware", response_model=rm.FacilityHardwareResponse, dependencies=[Depends(_allow_query_params())])
def research_facility_hardware(facility_id: str):
    return rs.get_facility_hardware(facility_id)


@router.get("/facilities/{facility_id}/sources", response_model=rm.FacilitySourcesResponse, dependencies=[Depends(_allow_query_params())])
def research_facility_sources(facility_id: str):
    return rs.get_facility_sources(facility_id)


# ---------------------------------------------------------------------------
# C. Company Profiles and Financial Research
# ---------------------------------------------------------------------------

@router.get(
    "/companies",
    response_model=rm.CompanyListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "operator_category",
                "hq_country",
                "debt_availability_code",
                "revenue_availability_status",
                "search",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def research_companies(
    operator_category: Optional[str] = Query(None),
    hq_country: Optional[str] = Query(None),
    debt_availability_code: Optional[str] = Query(None),
    revenue_availability_status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_companies(
        operator_category=operator_category,
        hq_country=hq_country,
        debt_availability_code=debt_availability_code,
        revenue_availability_status=revenue_availability_status,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get("/companies/{company_id}", response_model=rm.CompanyDetailResponse, dependencies=[Depends(_allow_query_params())])
def research_company_detail(company_id: str):
    return rs.get_company_detail(company_id)


@router.get(
    "/companies/{company_id}/facilities",
    response_model=rm.CompanyFacilitiesResponse,
    dependencies=[Depends(_allow_query_params("sort_by", "sort_order", "page", "page_size"))],
)
def research_company_facilities(
    company_id: str,
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.get_company_facilities(
        company_id, sort_by=sort_by, sort_order=sort_order, page=page, page_size=page_size
    )


@router.get("/companies/{company_id}/ownership", response_model=rm.CompanyOwnershipResponse, dependencies=[Depends(_allow_query_params())])
def research_company_ownership(company_id: str):
    return rs.get_company_ownership(company_id)


@router.get("/companies/{company_id}/financials", response_model=rm.CompanyFinancialsResponse, dependencies=[Depends(_allow_query_params())])
def research_company_financials(company_id: str):
    return rs.get_company_financials(company_id)


@router.get("/companies/{company_id}/financial-history", response_model=rm.CompanyFinancialHistoryResponse, dependencies=[Depends(_allow_query_params())])
def research_company_financial_history(company_id: str):
    return rs.get_company_financial_history(company_id)


@router.get("/companies/{company_id}/capex-opex", response_model=rm.CompanyCapexOpexResponse, dependencies=[Depends(_allow_query_params())])
def research_company_capex_opex(company_id: str):
    return rs.get_company_capex_opex(company_id)


@router.get("/companies/{company_id}/debt", response_model=rm.CompanyDebtResponse, dependencies=[Depends(_allow_query_params())])
def research_company_debt(company_id: str):
    return rs.get_company_debt(company_id)


@router.get("/companies/{company_id}/debt-instruments", response_model=rm.CompanyDebtInstrumentsResponse, dependencies=[Depends(_allow_query_params())])
def research_company_debt_instruments(company_id: str):
    return rs.get_company_debt_instruments(company_id)


@router.get("/companies/{company_id}/debt-history", response_model=rm.CompanyDebtHistoryResponse, dependencies=[Depends(_allow_query_params())])
def research_company_debt_history(company_id: str):
    return rs.get_company_debt_history(company_id)


@router.get("/companies/{company_id}/government-funding", response_model=rm.CompanyGovernmentFundingResponse, dependencies=[Depends(_allow_query_params())])
def research_company_government_funding(company_id: str):
    return rs.get_company_government_funding(company_id)


@router.get("/government-budgets", response_model=rm.GovernmentBudgetsRegistryResponse, dependencies=[Depends(_allow_query_params())])
def research_government_budgets():
    return rs.list_government_budgets()


# ---------------------------------------------------------------------------
# D. Environmental and Hardware Research
# ---------------------------------------------------------------------------

@router.get(
    "/energy",
    response_model=rm.EnergyObservationListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "domain",
                "country",
                "hq_country",
                "entity_scope_class",
                "disclosure_boundary",
                "measurement_basis",
                "reporting_year",
                "facility_id",
                "company_id",
                "is_latest_period",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def research_energy(
    domain: str = Query("electricity"),
    country: Optional[str] = Query(None, description="Physical facility geography ONLY (f.country). Never matches corporate HQ country."),
    hq_country: Optional[str] = Query(None, description="Corporate headquarters geography (canonical_companies.hq_country)."),
    entity_scope_class: Optional[str] = Query(None, description="Only valid when domain='electricity'."),
    disclosure_boundary: Optional[str] = Query(None, description="Valid when domain='electricity' or domain='renewables'."),
    measurement_basis: Optional[str] = Query(None, description="Only valid when domain='pue_carbon'."),
    reporting_year: Optional[str] = Query(None),
    facility_id: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    is_latest_period: Optional[bool] = Query(None, description="Only valid when domain='electricity'."),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_energy_research(
        domain=domain,
        country=country,
        hq_country=hq_country,
        entity_scope_class=entity_scope_class,
        disclosure_boundary=disclosure_boundary,
        measurement_basis=measurement_basis,
        reporting_year=reporting_year,
        facility_id=facility_id,
        company_id=company_id,
        is_latest_period=is_latest_period,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/water",
    response_model=rm.WaterObservationListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "country",
                "hq_country",
                "water_flow_or_ratio_type",
                "measurement_boundary",
                "reporting_year",
                "facility_id",
                "company_id",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def research_water(
    country: Optional[str] = Query(None, description="Physical facility/cluster geography ONLY (f.country). Excludes unallocated CORPORATE_FLEET rows."),
    hq_country: Optional[str] = Query(None, description="Corporate headquarters geography (canonical_companies.hq_country)."),
    water_flow_or_ratio_type: Optional[str] = Query(None),
    measurement_boundary: Optional[str] = Query(None),
    reporting_year: Optional[str] = Query(None),
    facility_id: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_water_research(
        country=country,
        hq_country=hq_country,
        water_flow_or_ratio_type=water_flow_or_ratio_type,
        measurement_boundary=measurement_boundary,
        reporting_year=reporting_year,
        facility_id=facility_id,
        company_id=company_id,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get(
    "/hardware",
    response_model=rm.HardwareObservationListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "country",
                "hq_country",
                "inventory_temporal_status",
                "hardware_record_type",
                "accelerator_model",
                "facility_id",
                "company_id",
                "sort_by",
                "sort_order",
                "page",
                "page_size",
            )
        )
    ],
)
def research_hardware(
    country: Optional[str] = Query(None, description="Physical facility geography ONLY (f.country). Never conflates US-HQ operators with non-US sites."),
    hq_country: Optional[str] = Query(None, description="Corporate headquarters geography (canonical_companies.hq_country)."),
    inventory_temporal_status: Optional[str] = Query(None),
    hardware_record_type: Optional[str] = Query(None),
    accelerator_model: Optional[str] = Query(None),
    facility_id: Optional[str] = Query(None),
    company_id: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_hardware_research(
        country=country,
        hq_country=hq_country,
        inventory_temporal_status=inventory_temporal_status,
        hardware_record_type=hardware_record_type,
        accelerator_model=accelerator_model,
        facility_id=facility_id,
        company_id=company_id,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


# ---------------------------------------------------------------------------
# E. Geographic and Map Integration
# ---------------------------------------------------------------------------

@router.get(
    "/map/facilities",
    response_model=rm.GeoJSONFeatureCollection,
    dependencies=[
        Depends(
            _allow_query_params("country", "master_segment", "rooftop_verified_only", "company_id", "centroid_type")
        )
    ],
)
def research_map_facilities(
    country: Optional[str] = Query(None),
    master_segment: Optional[str] = Query(None),
    rooftop_verified_only: Optional[bool] = Query(None),
    company_id: Optional[str] = Query(None),
    centroid_type: Optional[str] = Query(None),
):
    return rs.get_map_facilities(
        country=country,
        master_segment=master_segment,
        rooftop_verified_only=rooftop_verified_only,
        company_id=company_id,
        centroid_type=centroid_type,
    )


@router.get(
    "/map/jurisdictions",
    response_model=rm.JurisdictionMapResponse,
    dependencies=[Depends(_allow_query_params("country", "sort_by", "sort_order"))],
)
def research_map_jurisdictions(
    country: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
):
    return rs.get_map_jurisdictions(country=country, sort_by=sort_by, sort_order=sort_order)


# ---------------------------------------------------------------------------
# F. Provenance and Limitations
# ---------------------------------------------------------------------------

@router.get(
    "/sources",
    response_model=rm.SourceListResponse,
    dependencies=[
        Depends(
            _allow_query_params(
                "evidence_grade", "publisher", "research_phase", "search", "sort_by", "sort_order", "page", "page_size"
            )
        )
    ],
)
def research_sources(
    evidence_grade: Optional[str] = Query(None),
    publisher: Optional[str] = Query(None),
    research_phase: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    sort_order: str = Query("ASC"),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
):
    return rs.list_sources(
        evidence_grade=evidence_grade,
        publisher=publisher,
        research_phase=research_phase,
        search=search,
        sort_by=sort_by,
        sort_order=sort_order,
        page=page,
        page_size=page_size,
    )


@router.get("/sources/{source_id}", response_model=rm.SourceDetailResponse, dependencies=[Depends(_allow_query_params())])
def research_source_detail(source_id: str):
    return rs.get_source_detail(source_id)


@router.get("/limitations", response_model=rm.LimitationsResponse, dependencies=[Depends(_allow_query_params())])
def research_limitations():
    return rs.get_limitations()


@router.get("/methodology", response_model=rm.MethodologyResponse, dependencies=[Depends(_allow_query_params())])
def research_methodology():
    return rs.get_methodology()
