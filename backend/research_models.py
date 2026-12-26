"""
Complete Nested Typed Pydantic v2 Response Contracts (Phase 13C.3 V1.2)
-----------------------------------------------------------------------
Audited across ALL 30 `/api/research/*` endpoints so BOTH outer responses AND
all nested research records declare strongly typed OpenAPI schemas (`$ref`),
with zero untyped `Dict[str, Any]` wrappers on fixed-schema research records.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Union
from pydantic import BaseModel, Field


class PaginationMeta(BaseModel):
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=1, le=200)
    total_items: int = Field(..., ge=0)
    total_pages: int = Field(..., ge=0)
    sort_by: Optional[str] = None
    sort_order: Optional[str] = None


class SourceReference(BaseModel):
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_title: Optional[str] = None
    evidence_grade: Optional[str] = None
    publication_date: Optional[str] = None
    verified_as_of_date: Optional[str] = None


class StandardizedMetricObservation(BaseModel):
    """Task 4 & R-01/R-03 standardized numerical disclosure contract."""

    observation_id: str
    domain: str
    metric_name: str
    metric_type: Optional[str] = None
    value: Optional[float] = None
    unit: Optional[str] = None
    currency: Optional[str] = None
    unit_scale: Optional[str] = None
    availability_status: str
    classification: str
    accounting_definition: Optional[str] = None
    assurance_level: Optional[str] = None
    reporting_period: Optional[str] = None
    reporting_geography: Optional[str] = None
    reporting_boundary: Optional[str] = None
    legal_reporting_entity: Optional[str] = None
    evidence_grade: Optional[str] = None
    source_id: Optional[str] = None
    source_url: Optional[str] = None
    limitations: List[str] = Field(default_factory=list)


class FilteredCohortSummary(BaseModel):
    total_matching_rows: int
    facility_allocated_rows: int
    unallocated_global_or_fleet_rows: int
    distinct_physical_facilities: int
    physical_countries_in_cohort: List[str]
    scope: Optional[str] = None


# ---------------------------------------------------------------------------
# Group A: Overview, Jurisdictions & Data Availability
# ---------------------------------------------------------------------------

class CountryCoverageSummary(BaseModel):
    country: str
    tracked_entities: int
    verified_operating_entities: int
    non_operating_or_context_entities: int
    numeric_coordinate_pairs: int
    null_coordinate_pairs: int
    verified_rooftop_coordinates: int
    denominator_scope: str


class ElectricityUniqueCoverageItem(BaseModel):
    entity_scope_class: str
    unique_disclosure_entities: int
    total_observations: int


class CoordinatesSummary(BaseModel):
    numeric_coordinate_pairs: int
    null_coordinate_pairs: int
    verified_rooftop_coordinates: int
    approximate_centroid_numeric_coordinates: int


class ResearchOverviewResponse(BaseModel):
    tracked_entities_total: int
    verified_operating_entities: int
    non_operating_or_context_entities: int
    segment_breakdown: Dict[str, int]
    canonical_operators_total: int
    jurisdictions_total: int
    jurisdictions_by_country: Dict[str, int]
    us_covered_states_only: List[str]
    india_zero_facility_jurisdictions: List[str]
    coordinates_summary: CoordinatesSummary
    electricity_unique_entity_coverage: List[ElectricityUniqueCoverageItem]
    electricity_observation_rows_total: int
    debt_company_status_counts: Dict[str, int]
    debt_instruments_total: int
    debt_instrument_operators_count: int
    unique_government_budgets_count: int
    global_sources_total: int
    phase_source_citations_total: int
    country_coverage: List[CountryCoverageSummary]
    governance_notices: List[str]


class JurisdictionRecord(BaseModel):
    jurisdiction_id: str
    country: str
    jurisdiction_name: str
    jurisdiction_type: Optional[str] = None
    iso_3166_2_code: Optional[str] = None
    coverage_scope: Optional[str] = None
    total_tracked_entities: int
    verified_operating_count: int
    pipeline_inactive_count: int
    grade_c_unverified_count: int
    govt_context_count: int
    operating_coverage_status: Optional[str] = None


class JurisdictionListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[JurisdictionRecord]
    governance_notices: List[str] = Field(default_factory=list)


class DataAvailabilityRecord(BaseModel):
    audit_row_id: str
    entity_level: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    domain_metric_group: str
    availability_status: str
    ui_display_badge: Optional[str] = None


class AvailabilityStatusBreakdownItem(BaseModel):
    entity_level: str
    availability_status: str
    count: int


class DataAvailabilityListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[DataAvailabilityRecord]
    status_breakdown_by_level: List[AvailabilityStatusBreakdownItem]
    governance_notices: List[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Group B: Facilities
# ---------------------------------------------------------------------------

class FacilityRecord(BaseModel):
    facility_id: str
    jurisdiction_id: Optional[str] = None
    source_phase: Optional[str] = None
    country: str
    city: Optional[str] = None
    facility_name: str
    master_segment: Optional[str] = None
    operational_status: Optional[str] = None
    evidence_grade: Optional[str] = None
    entity_boundary: Optional[str] = None
    sector: Optional[str] = None
    it_load_mw: Optional[float] = None
    commissioning_year: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    coordinate_value_status: Optional[str] = None
    coordinate_precision: Optional[str] = None
    facility_rooftop_verified: int = 0
    centroid_type: Optional[str] = None
    raw_nearest_dc_eligible: Optional[str] = None
    canonical_nearest_dc_tier: Optional[str] = None
    raw_gw_spatial_eligible: Optional[str] = None
    canonical_gw_spatial_tier: Optional[str] = None
    coordinate_source_file: Optional[str] = None
    coordinate_source_id: Optional[str] = None
    coordinate_accuracy_warning: Optional[str] = None
    primary_source_url: Optional[str] = None
    raw_centroid_type_v2: Optional[str] = None
    jurisdiction_name: Optional[str] = None
    jurisdiction_type: Optional[str] = None
    iso_3166_2_code: Optional[str] = None
    canonical_company_id: Optional[str] = None
    canonical_company_name: Optional[str] = None
    operator_mapping_confidence: Optional[str] = None


class FacilityDetailRecord(BaseModel):
    facility_id: str
    jurisdiction_id: Optional[str] = None
    source_phase: Optional[str] = None
    country: str
    city: Optional[str] = None
    facility_name: str
    master_segment: Optional[str] = None
    operational_status: Optional[str] = None
    evidence_grade: Optional[str] = None
    entity_boundary: Optional[str] = None
    sector: Optional[str] = None
    it_load_mw: Optional[float] = None
    commissioning_year: Optional[int] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    coordinate_value_status: Optional[str] = None
    coordinate_precision: Optional[str] = None
    facility_rooftop_verified: int = 0
    centroid_type: Optional[str] = None
    raw_nearest_dc_eligible: Optional[str] = None
    canonical_nearest_dc_tier: Optional[str] = None
    raw_gw_spatial_eligible: Optional[str] = None
    canonical_gw_spatial_tier: Optional[str] = None
    coordinate_source_file: Optional[str] = None
    coordinate_source_id: Optional[str] = None
    coordinate_accuracy_warning: Optional[str] = None
    primary_source_url: Optional[str] = None
    raw_centroid_type_v2: Optional[str] = None
    jurisdiction_name: Optional[str] = None
    jurisdiction_type: Optional[str] = None
    iso_3166_2_code: Optional[str] = None
    jurisdiction_coverage_scope: Optional[str] = None
    canonical_company_id: Optional[str] = None
    raw_baseline_operator_string: Optional[str] = None
    operator_mapping_confidence: Optional[str] = None
    canonical_company_name: Optional[str] = None
    operating_entity_legal_name: Optional[str] = None
    debt_reporting_entity_name: Optional[str] = None
    ultimate_parent_name: Optional[str] = None


class FacilityListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[Union[str, bool]]]
    items: List[FacilityRecord]
    governance_notices: List[str] = Field(default_factory=list)


class CoolingAndWaterSourceRecord(BaseModel):
    cooling_id: str
    facility_id: str
    cooling_technology_class: Optional[str] = None
    primary_water_source: Optional[str] = None
    recycled_or_zld_flag: Optional[int] = None
    groundwater_dependency_flag: Optional[int] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None


class FacilityDetailResponse(BaseModel):
    facility: FacilityDetailRecord
    cooling_and_water_source: Optional[CoolingAndWaterSourceRecord] = None
    data_availability: Optional[DataAvailabilityRecord] = None
    linked_observation_counts: Dict[str, int]
    governance_notices: List[str]


class ElectricityObservationItem(BaseModel):
    elec_obs_id: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    reporting_year: Optional[str] = None
    disclosure_boundary: Optional[str] = None
    entity_scope_class: Optional[str] = None
    is_latest_period_flag: Optional[int] = None
    electricity_mwh: Optional[float] = None
    measurement_governance: Optional[str] = None
    global_source_id: Optional[str] = None
    physical_country: Optional[str] = None
    hq_country: Optional[str] = None
    geographic_allocation_status: Optional[str] = None
    facility_name: Optional[str] = None
    canonical_company_name: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    source_title: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class PueCarbonObservationItem(BaseModel):
    pue_carb_id: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    metric_class: str
    measurement_basis: str
    metric_value: Optional[float] = None
    grid_emission_factor_version: Optional[str] = None
    reporting_year: Optional[str] = None
    global_source_id: Optional[str] = None
    physical_country: Optional[str] = None
    hq_country: Optional[str] = None
    geographic_allocation_status: Optional[str] = None
    facility_name: Optional[str] = None
    canonical_company_name: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    source_title: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class RenewableDisclosureItem(BaseModel):
    re_obs_id: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    disclosure_boundary: Optional[str] = None
    renewable_share_pct: Optional[float] = None
    procurement_mechanism: Optional[str] = None
    reporting_year: Optional[str] = None
    global_source_id: Optional[str] = None
    physical_country: Optional[str] = None
    hq_country: Optional[str] = None
    geographic_allocation_status: Optional[str] = None
    facility_name: Optional[str] = None
    canonical_company_name: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    source_title: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class FacilityEnergyResponse(BaseModel):
    facility_id: str
    facility_name: str
    physical_country: str
    canonical_company_id: Optional[str] = None
    canonical_company_name: Optional[str] = None
    electricity_observations: List[ElectricityObservationItem]
    pue_and_carbon_observations: List[PueCarbonObservationItem]
    renewable_energy_disclosures: List[RenewableDisclosureItem]
    governance_notices: List[str]


class WaterObservationItem(BaseModel):
    water_obs_id: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    water_metric_class: str
    water_flow_or_ratio_type: str
    measurement_boundary: str
    volume_m3: Optional[float] = None
    wue_l_per_kwh: Optional[float] = None
    reporting_year: Optional[str] = None
    global_source_id: Optional[str] = None
    physical_country: Optional[str] = None
    hq_country: Optional[str] = None
    geographic_allocation_status: Optional[str] = None
    facility_name: Optional[str] = None
    canonical_company_name: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class FacilityWaterResponse(BaseModel):
    facility_id: str
    facility_name: str
    physical_country: str
    cooling_and_water_source: Optional[CoolingAndWaterSourceRecord] = None
    water_observations: List[WaterObservationItem]
    governance_notices: List[str]


class HardwareObservationItem(BaseModel):
    hw_obs_id: str
    facility_id: Optional[str] = None
    canonical_company_id: Optional[str] = None
    hardware_record_type: str
    inventory_temporal_status: str
    accelerator_model: Optional[str] = None
    disclosed_unit_count: Optional[int] = None
    max_rack_density_kw: Optional[float] = None
    no_kwh_conversion_flag: int
    synthetic_electricity_prohibited_flag: int
    synthetic_electricity_estimate_kwh: Optional[float] = None
    global_source_id: Optional[str] = None
    physical_country: Optional[str] = None
    hq_country: Optional[str] = None
    geographic_allocation_status: Optional[str] = None
    facility_name: Optional[str] = None
    canonical_company_name: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class FacilityHardwareResponse(BaseModel):
    facility_id: str
    facility_name: str
    physical_country: str
    hardware_records: List[HardwareObservationItem]
    governance_notices: List[str]


class FacilitySourcesResponse(BaseModel):
    facility_id: str
    facility_name: str
    primary_source_url: Optional[str] = None
    coordinate_source_file: Optional[str] = None
    coordinate_source_id: Optional[str] = None
    registered_sources_count: int
    registered_sources: List[SourceReference]
    governance_notices: List[str]


# ---------------------------------------------------------------------------
# Group C: Companies & Financials (All Nested Models Strictly Typed)
# ---------------------------------------------------------------------------

class CanonicalCompanyRecord(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    operating_entity_id: Optional[str] = None
    operating_entity_legal_name: Optional[str] = None
    reporting_entity_id: Optional[str] = None
    debt_reporting_entity_name: Optional[str] = None
    ultimate_parent_name: Optional[str] = None
    operator_category: Optional[str] = None
    hq_country: Optional[str] = None
    verified_operating_facilities_count: Optional[int] = None
    entity_boundary_note: Optional[str] = None


class CorporateOwnershipRecord(BaseModel):
    ownership_id: str
    canonical_company_id: str
    immediate_parent_name: Optional[str] = None
    ultimate_parent_name: Optional[str] = None
    ownership_structure_type: Optional[str] = None
    public_listing_status: Optional[str] = None


class ListedIssuerTickerRecord(BaseModel):
    issuer_ticker_id: str
    canonical_company_id: str
    listed_entity_name: str
    exchange_code: Optional[str] = None
    ticker_symbol: Optional[str] = None
    relationship_to_operator: Optional[str] = None
    split_adjusted_note: Optional[str] = None


class FinancialSummaryHeader(BaseModel):
    fin_perf_id: str
    reporting_entity_name: Optional[str] = None
    financial_reporting_boundary: Optional[str] = None
    revenue_availability_status: str
    latest_fy_period: Optional[str] = None
    reporting_currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None


class DebtSummaryHeader(BaseModel):
    debt_sum_id: str
    legal_borrower_entity: Optional[str] = None
    debt_classification: Optional[str] = None
    debt_availability_code: str
    reporting_as_of_date: Optional[str] = None
    reporting_currency: Optional[str] = None
    debt_unit_scale: Optional[str] = None
    total_conventional_borrowings: Optional[float] = None


class EntityBoundarySeparation(BaseModel):
    operating_entity_id: Optional[str] = None
    operating_entity_legal_name: Optional[str] = None
    reporting_entity_id: Optional[str] = None
    debt_reporting_entity_name: Optional[str] = None
    ultimate_parent_name: Optional[str] = None
    entity_boundary_note: Optional[str] = None


class CompanySummaryItem(CanonicalCompanyRecord):
    public_listing_status: Optional[str] = None
    ownership_structure_type: Optional[str] = None
    revenue_availability_status: Optional[str] = None
    financial_reporting_currency: Optional[str] = None
    financial_unit_scale: Optional[str] = None
    debt_availability_code: Optional[str] = None
    debt_classification: Optional[str] = None
    debt_reporting_currency: Optional[str] = None
    debt_unit_scale: Optional[str] = None


class CompanyListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[CompanySummaryItem]
    governance_notices: List[str]


class CompanyDetailResponse(BaseModel):
    company: CanonicalCompanyRecord
    ownership: Optional[CorporateOwnershipRecord] = None
    listed_issuers_and_tickers: List[ListedIssuerTickerRecord]
    data_availability: Optional[DataAvailabilityRecord] = None
    financial_summary_header: Optional[FinancialSummaryHeader] = None
    debt_summary_header: Optional[DebtSummaryHeader] = None
    mapped_verified_operating_facilities_count: int
    governance_notices: List[str]


class CompanyFacilityItem(FacilityRecord):
    map_id: str
    raw_baseline_operator_string: Optional[str] = None
    mapping_confidence: Optional[str] = None


class CompanyFacilitiesResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    pagination: PaginationMeta
    items: List[CompanyFacilityItem]
    governance_notices: List[str]


class CompanyOwnershipResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    corporate_hq_country: Optional[str] = None
    entity_boundary_separation: EntityBoundarySeparation
    corporate_ownership: Optional[CorporateOwnershipRecord] = None
    listed_issuers_and_tickers: List[ListedIssuerTickerRecord]


class MultiCurrencyObservationItem(BaseModel):
    split_obs_id: str
    target_table: str
    canonical_company_id: str
    raw_combined_currency_text: Optional[str] = None
    observation_role: Optional[str] = None
    reporting_currency: str
    amount_unit_scale: str
    reported_amount_native: Optional[float] = None
    value_availability_status: str
    reporting_period: Optional[str] = None
    entity_or_instrument_scope: Optional[str] = None
    fx_governance_rule: Optional[str] = None


class CompanyFinancialPerformanceItem(BaseModel):
    fin_perf_id: str
    canonical_company_id: str
    reporting_entity_name: Optional[str] = None
    financial_reporting_boundary: Optional[str] = None
    revenue_availability_status: str
    latest_fy_period: Optional[str] = None
    reporting_currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    revenue_amount_native: Optional[float] = None
    ebitda_or_operating_profit: Optional[float] = None
    ebitda_metric_type: Optional[str] = None
    raw_ebitda_classification: Optional[str] = None
    net_income_native: Optional[float] = None
    private_reconciliation_flag: Optional[int] = None
    global_source_id: Optional[str] = None
    source_version: Optional[str] = None
    raw_reporting_boundary_v12b: Optional[str] = None
    raw_currency_unit_text_v12b: Optional[str] = None
    multi_currency_split_flag: Optional[int] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    verified_reporting_geography: Optional[str] = None
    standardized_metrics: List[StandardizedMetricObservation]


class CompanyFinancialsResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    corporate_hq_country: Optional[str] = None
    financial_performance_records: List[CompanyFinancialPerformanceItem]
    multi_currency_split_observations: List[MultiCurrencyObservationItem]
    governance_notices: List[str]


class FinancialHistoryItem(BaseModel):
    fin_hist_id: str
    canonical_company_id: str
    reporting_entity_name: Optional[str] = None
    reporting_boundary: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    fiscal_year: Optional[str] = None
    fy_start: Optional[str] = None
    fy_end: Optional[str] = None
    period_length: Optional[str] = None
    total_revenue_native: Optional[float] = None
    dc_segment_revenue_native: Optional[float] = None
    ebitda_or_npi_native: Optional[float] = None
    ebitda_metric_type: Optional[str] = None
    raw_ebitda_classification: Optional[str] = None
    ebit_operating_income_native: Optional[float] = None
    pat_net_income_native: Optional[float] = None
    evidence_grade: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    verified_reporting_geography: Optional[str] = None
    standardized_metrics: List[StandardizedMetricObservation]


class CompanyFinancialHistoryResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    corporate_hq_country: Optional[str] = None
    records_count: int
    financial_history_observations: List[FinancialHistoryItem]
    governance_notices: List[str]


class CompanyExpenditureItem(BaseModel):
    exp_obs_id: str
    canonical_company_id: str
    expenditure_domain: str
    accounting_category: str
    boundary_level: str
    fiscal_period: Optional[str] = None
    currency: Optional[str] = None
    amount_native: Optional[float] = None
    unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None
    verified_reporting_geography: Optional[str] = None
    standardized_metric: StandardizedMetricObservation


class CompanyCapexOpexResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    corporate_hq_country: Optional[str] = None
    records_count: int
    expenditure_observations: List[CompanyExpenditureItem]


class CompanyDebtSummaryItem(BaseModel):
    debt_sum_id: str
    canonical_company_id: str
    legal_borrower_entity: Optional[str] = None
    debt_classification: Optional[str] = None
    debt_availability_code: str
    instrument_itemization_status: Optional[str] = None
    reporting_as_of_date: Optional[str] = None
    reporting_currency: Optional[str] = None
    debt_unit_scale: Optional[str] = None
    total_conventional_borrowings: Optional[float] = None
    lease_liabilities_separate: Optional[float] = None
    five_year_history_status: Optional[str] = None
    verified_total_history_observations_count: Optional[int] = None
    verified_annual_debt_years_count: Optional[int] = None
    compatible_annual_history_status: Optional[str] = None
    global_source_id: Optional[str] = None
    source_version: Optional[str] = None
    raw_debt_classification_v1_3: Optional[str] = None
    raw_instrument_itemization_v1_3: Optional[str] = None
    raw_reporting_currency_v1_3: Optional[str] = None
    multi_currency_split_flag: Optional[int] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None


class CorporateDebtBalanceViewItem(BaseModel):
    debt_sum_id: str
    canonical_company_id: str
    canonical_company_name: str
    legal_borrower_entity: Optional[str] = None
    corporate_reporting_boundary: Optional[str] = None
    entity_boundary_note: Optional[str] = None
    debt_classification: Optional[str] = None
    debt_availability_code: str
    reporting_as_of_date: Optional[str] = None
    reporting_currency: Optional[str] = None
    debt_unit_scale: Optional[str] = None
    total_conventional_borrowings: Optional[float] = None
    lease_liabilities_separate: Optional[float] = None
    multi_currency_split_flag: Optional[int] = None
    cross_currency_aggregation_warning: Optional[str] = None


class DebtAuxiliaryScheduleItem(BaseModel):
    aux_debt_id: str
    canonical_company_id: str
    reporting_entity_name: Optional[str] = None
    schedule_type: str
    as_of_date_or_period: Optional[str] = None
    audit_assurance_level: Optional[str] = None
    metric_name: str
    metric_value_numeric: Optional[float] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    metric_value_text_or_num: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    source_evidence_grade: Optional[str] = None


class CompanyDebtResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    corporate_hq_country: Optional[str] = None
    entity_boundary_separation: EntityBoundarySeparation
    debt_summary: Optional[CompanyDebtSummaryItem] = None
    standardized_debt_metric: Optional[StandardizedMetricObservation] = None
    standardized_lease_liability_metric: Optional[StandardizedMetricObservation] = None
    authoritative_corporate_balance_view: Optional[CorporateDebtBalanceViewItem] = None
    debt_auxiliary_schedules: List[DebtAuxiliaryScheduleItem]
    multi_currency_split_observations: List[MultiCurrencyObservationItem]
    governance_notices: List[str]


class DebtInstrumentItem(BaseModel):
    instrument_id: str
    canonical_company_id: str
    instrument_class: str
    accounting_classification: str
    instrument_granularity: str
    principal_basis_class: str
    portfolio_overlap_flag: int
    legal_issuer_or_borrower: Optional[str] = None
    instrument_description: Optional[str] = None
    isin_or_cusip: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    original_issuance_amount: Optional[float] = None
    committed_facility_limit: Optional[float] = None
    drawn_outstanding_principal: Optional[float] = None
    carrying_value: Optional[float] = None
    undrawn_amount: Optional[float] = None
    unconverted_approximate_aggregate_note: Optional[str] = None
    principal_availability_status: str
    instrument_lifecycle_status: str
    reporting_date: Optional[str] = None
    balance_as_of_date: Optional[str] = None
    reporting_date_type: Optional[str] = None
    reporting_bucket: str
    interest_rate_or_spread: Optional[str] = None
    maturity_date_or_year: Optional[str] = None
    green_or_sustainability_linked: Optional[int] = None
    global_source_id: Optional[str] = None
    additivity_status: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_evidence_grade: Optional[str] = None


class DebtInstrumentComponentItem(BaseModel):
    component_id: str
    parent_instrument_id: str
    canonical_company_id: str
    legal_issuer_or_borrower: Optional[str] = None
    component_description: Optional[str] = None
    currency: str
    amount_unit_scale: str
    raw_currency_unit_text: Optional[str] = None
    original_issuance_amount: Optional[float] = None
    drawn_outstanding_principal: Optional[float] = None
    amount_basis: Optional[str] = None
    reporting_date: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None


class OutstandingDebtViewItem(BaseModel):
    instrument_id: str
    canonical_company_id: str
    canonical_company_name: str
    legal_issuer_or_borrower: Optional[str] = None
    instrument_class: str
    instrument_granularity: str
    principal_basis_class: str
    reporting_bucket: str
    instrument_description: Optional[str] = None
    currency: str
    amount_unit_scale: str
    drawn_outstanding_principal: float
    balance_as_of_date: Optional[str] = None
    reporting_date_type: Optional[str] = None
    principal_availability_status: str
    instrument_lifecycle_status: str
    additivity_rule: Optional[str] = None


class GroupedDebtViewItem(BaseModel):
    instrument_id: str
    canonical_company_id: str
    canonical_company_name: str
    legal_issuer_or_borrower: Optional[str] = None
    instrument_class: str
    instrument_granularity: str
    principal_basis_class: str
    reporting_bucket: str
    instrument_description: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    drawn_outstanding_principal: Optional[float] = None
    carrying_value: Optional[float] = None
    balance_as_of_date: Optional[str] = None
    raw_reporting_date: Optional[str] = None
    reporting_date_type: Optional[str] = None
    additivity_warning: Optional[str] = None


class CompanyDebtInstrumentsResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    instruments_count: int
    debt_instruments: List[DebtInstrumentItem]
    multi_currency_components: List[DebtInstrumentComponentItem]
    additive_outstanding_instruments_view: List[OutstandingDebtViewItem]
    grouped_and_cumulative_disclosures_view: List[GroupedDebtViewItem]
    governance_notices: List[str]


class DebtHistoryItem(BaseModel):
    debt_hist_id: str
    canonical_company_id: str
    fiscal_year_label: str
    fiscal_year_num: Optional[int] = None
    reporting_period_end_date: Optional[str] = None
    legal_reporting_entity: Optional[str] = None
    observation_period_type: str
    accounting_basis: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    debt_amount_native: Optional[float] = None
    debt_metric_basis: Optional[str] = None
    value_availability_status: str
    growth_comparison_eligible_flag: int
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    source_evidence_grade: Optional[str] = None


class CompatibleAnnualDebtGrowthItem(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    legal_reporting_entity: Optional[str] = None
    accounting_basis: Optional[str] = None
    prior_fiscal_year_num: int
    later_fiscal_year_num: int
    prior_fy_label: str
    later_fy_label: str
    prior_period_end_date: Optional[str] = None
    later_period_end_date: Optional[str] = None
    period_gap_days: int
    currency: str
    amount_unit_scale: str
    debt_metric_basis: str
    prior_debt_native: float
    later_debt_native: float
    yoy_pct_change: Optional[float] = None


class CompanyDebtHistoryResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    raw_history_count: int
    debt_history_observations: List[DebtHistoryItem]
    compatible_annual_growth_pairs: List[CompatibleAnnualDebtGrowthItem]
    governance_notices: List[str]


class UniqueGovernmentBudgetItem(BaseModel):
    unique_budget_id: str
    parent_budget_group: Optional[str] = None
    funding_authority: Optional[str] = None
    budget_category: Optional[str] = None
    fiscal_year_and_stage: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    budget_amount_native: Optional[float] = None
    actual_expenditure_status: Optional[str] = None
    evidence_grade: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    linked_entities_count: Optional[int] = None
    counting_flag_sum: Optional[int] = None


class GovtEntityBudgetLinkItem(BaseModel):
    govt_link_id: str
    canonical_company_id: str
    unique_budget_id: Optional[str] = None
    shared_budget_flag: int
    unique_budget_amount_counting_flag: int
    dc_specific_allocation_exists: Optional[int] = None


class CompanyGovernmentBudgetLinkItem(BaseModel):
    govt_link_id: str
    shared_budget_flag: int
    unique_budget_amount_counting_flag: int
    dc_specific_allocation_exists: Optional[int] = None
    link_unique_budget_id: Optional[str] = None
    unique_budget_id: Optional[str] = None
    parent_budget_group: Optional[str] = None
    funding_authority: Optional[str] = None
    budget_category: Optional[str] = None
    fiscal_year_and_stage: Optional[str] = None
    currency: Optional[str] = None
    amount_unit_scale: Optional[str] = None
    raw_currency_unit_text: Optional[str] = None
    budget_amount_native: Optional[float] = None
    actual_expenditure_status: Optional[str] = None
    evidence_grade: Optional[str] = None
    global_source_id: Optional[str] = None
    source_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None


class CompanyGovernmentFundingResponse(BaseModel):
    canonical_company_id: str
    canonical_company_name: str
    linked_budgets_count: int
    government_budget_links: List[CompanyGovernmentBudgetLinkItem]
    governance_notices: List[str]


class GovernmentBudgetsRegistryResponse(BaseModel):
    unique_budgets_count: int
    entity_budget_links_count: int
    unique_government_budgets: List[UniqueGovernmentBudgetItem]
    entity_budget_links: List[GovtEntityBudgetLinkItem]
    governance_notices: List[str]


# ---------------------------------------------------------------------------
# Group D: Environmental & Hardware Lists
# ---------------------------------------------------------------------------

class EnergyExtraMetadata(BaseModel):
    global_v_electricity_unique_entity_coverage: List[ElectricityUniqueCoverageItem]


class EnergyObservationListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[Union[str, bool]]]
    items: List[Union[ElectricityObservationItem, PueCarbonObservationItem, RenewableDisclosureItem]]
    filtered_cohort_summary: FilteredCohortSummary
    extra_metadata: EnergyExtraMetadata
    governance_notices: List[str]


class WaterObservationListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[WaterObservationItem]
    filtered_cohort_summary: FilteredCohortSummary
    governance_notices: List[str]


class HardwareObservationListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[HardwareObservationItem]
    filtered_cohort_summary: FilteredCohortSummary
    governance_notices: List[str]


# ---------------------------------------------------------------------------
# Group E: Map & Geography
# ---------------------------------------------------------------------------

class GeoJSONPointGeometry(BaseModel):
    type: str = "Point"
    coordinates: List[float] = Field(..., min_length=2, max_length=2)


class MapFacilityProperties(BaseModel):
    facility_id: str
    facility_name: str
    country: str
    city: Optional[str] = None
    jurisdiction_id: Optional[str] = None
    jurisdiction_name: Optional[str] = None
    master_segment: Optional[str] = None
    operational_status: Optional[str] = None
    evidence_grade: Optional[str] = None
    it_load_mw: Optional[float] = None
    coordinate_precision: Optional[str] = None
    facility_rooftop_verified: int
    centroid_type: Optional[str] = None
    canonical_nearest_dc_tier: Optional[str] = None
    canonical_gw_spatial_tier: Optional[str] = None
    coordinate_accuracy_warning: Optional[str] = None
    primary_source_url: Optional[str] = None
    canonical_company_id: Optional[str] = None
    canonical_company_name: Optional[str] = None


class GeoJSONFeature(BaseModel):
    type: str = "Feature"
    geometry: GeoJSONPointGeometry
    properties: MapFacilityProperties


class MapFacilitiesMetadata(BaseModel):
    total_inventory_facilities: int
    total_numeric_coordinate_pairs: int
    excluded_null_coordinate_pairs: int
    verified_rooftop_coordinates_total: int
    returned_features_count: int
    applied_filters: Dict[str, Optional[Union[str, bool]]]
    governance_notices: List[str]


class GeoJSONFeatureCollection(BaseModel):
    type: str = "FeatureCollection"
    metadata: MapFacilitiesMetadata
    features: List[GeoJSONFeature]


class JurisdictionMapItem(JurisdictionRecord):
    joined_facilities_count: int
    numeric_coordinates_count: int
    null_coordinates_count: int
    verified_rooftops_count: int


class JurisdictionTotalsReconciliation(BaseModel):
    total_tracked_entities: int
    joined_facilities_count: int
    numeric_coordinates_count: int
    null_coordinates_count: int
    verified_rooftops_count: int


class JurisdictionMapResponse(BaseModel):
    total_jurisdictions: int
    applied_filters: Dict[str, Optional[str]]
    jurisdictions: List[JurisdictionMapItem]
    totals_reconciliation: JurisdictionTotalsReconciliation
    governance_notices: List[str]


# ---------------------------------------------------------------------------
# Group F: Provenance, Limitations & Methodology
# ---------------------------------------------------------------------------

class SourceListItem(BaseModel):
    global_source_id: str
    normalized_url: Optional[str] = None
    publisher_or_authority: Optional[str] = None
    source_title: Optional[str] = None
    evidence_grade: Optional[str] = None
    publication_date: Optional[str] = None
    verified_as_of_date: Optional[str] = None
    citations_count: int


class SourceListResponse(BaseModel):
    pagination: PaginationMeta
    applied_filters: Dict[str, Optional[str]]
    items: List[SourceListItem]
    governance_notices: List[str]


class PhaseSourceCitationItem(BaseModel):
    citation_id: str
    global_source_id: str
    research_phase: str
    original_source_id: Optional[str] = None
    source_workbook_name: Optional[str] = None


class SourceDetailResponse(BaseModel):
    source: SourceReference
    phase_citations_count: int
    phase_citations: List[PhaseSourceCitationItem]
    table_reference_counts: Dict[str, int]


class GovernanceRuleItem(BaseModel):
    id: str
    topic: str
    rule: str


class LimitationsResponse(BaseModel):
    research_version: str
    total_governance_rules: int
    rules: List[GovernanceRuleItem]


class ResearchArchitectureInfo(BaseModel):
    total_user_tables: int
    legacy_and_environmental_tables: int
    integrated_research_tables: int
    governance_views: List[str]
    migration_phase: str
    source_baseline: str


class EndpointConventionsInfo(BaseModel):
    read_only_enforcement: str
    pagination: str
    null_semantics: str
    geography_separation: str
    frozen_v4_isolation: str


class MethodologyResponse(BaseModel):
    platform_database_architecture: ResearchArchitectureInfo
    endpoint_conventions: EndpointConventionsInfo
