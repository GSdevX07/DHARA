import React, { useEffect, useRef, useState } from "react";
import { researchApi } from "./researchApi";
import {
  LoadingState,
  ErrorRetryBox,
  StaleDataWarning,
  EmptyState,
  GovernanceBanner,
  PaginationControls,
  StatusBadge,
  MetricContractCell,
  SourceLink,
  formatNullableNumber,
} from "./ResearchCommon";

export default function WaterCoolingResearchSection({ onSelectFacility, onSelectCompany }) {
  const [filters, setFilters] = useState({
    country: "",
    hq_country: "",
    water_flow_or_ratio_type: "",
    measurement_boundary: "",
    page: 1,
    page_size: 25,
  });

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);
    const params = {
      country: filters.country || undefined,
      hq_country: filters.hq_country || undefined,
      water_flow_or_ratio_type: filters.water_flow_or_ratio_type || undefined,
      measurement_boundary: filters.measurement_boundary || undefined,
      page: filters.page,
      page_size: filters.page_size,
    };
    researchApi
      .listWater(params, { signal: ctrl.signal })
      .then((res) => {
        if (mySeq !== reqSeq.current) return;
        setData(res);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === reqSeq.current) {
          setError(err);
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [filters, reloadKey]);

  const cohort = data?.filtered_cohort_summary || {};

  return (
    <div>
      <GovernanceBanner
        title="Water Boundary, Singapore Non-Potable Context & WUE Rules"
        notices={
          data?.governance_notices || [
            "Withdrawal, consumption, discharge, recycled STP/ZLD, operational WUE, design WUE, and indirect grid-water factors remain strictly segregated.",
            "Regulatory water ceilings or allocation permits are NEVER treated as measured operational consumption; withdrawal-based WUE is never ranked against consumption-based WUE.",
            "Singapore NEWater (reclaimed) and seawater cooling context remain distinct from potable freshwater consumption; tariffs are never multiplied by volume to fabricate expenditure.",
          ]
        }
      />

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Water &amp; Cooling Boundaries (Separate Physical Country vs HQ Country)</h3>
        <div className="grid-4" style={{ marginBottom: 12 }}>
          <div className="subcard">
            <div className="muted-meta">Matching Water Observations</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.total_matching_rows ?? data?.pagination?.total_items, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">{cohort.scope || "Filtered research group"}</div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Facility-Allocated Rows</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.facility_allocated_rows, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">
              Distinct facilities:{" "}
              {formatNullableNumber(cohort.distinct_physical_facilities, { decimals: 0, verifiedZero: true })}
            </div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Corporate / Regional Rows</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.unallocated_global_or_fleet_rows, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">Kept outside country physical sums</div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Physical Countries in Cohort</div>
            <div className="val-lg">
              {formatNullableNumber(
                Array.isArray(cohort.physical_countries_in_cohort) ? cohort.physical_countries_in_cohort.length : null,
                { decimals: 0, verifiedZero: true }
              )}
            </div>
            <div className="muted-footnote">
              {Array.isArray(cohort.physical_countries_in_cohort) && cohort.physical_countries_in_cohort.length
                ? cohort.physical_countries_in_cohort.join(", ")
                : "Fleet / Unallocated"}
            </div>
          </div>
        </div>

        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="water-country">Physical Facility Country</label>
            <select
              id="water-country"
              className="select"
              value={filters.country}
              onChange={(e) => setFilters((p) => ({ ...p, country: e.target.value, page: 1 }))}
            >
              <option value="">All (Incl. Corporate Fleet)</option>
              <option value="India">India (Physical)</option>
              <option value="Singapore">Singapore (Physical)</option>
              <option value="United States">United States (6 States Physical)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="water-hq">Corporate HQ Country (Separate)</label>
            <select
              id="water-hq"
              className="select"
              value={filters.hq_country}
              onChange={(e) => setFilters((p) => ({ ...p, hq_country: e.target.value, page: 1 }))}
            >
              <option value="">Any HQ</option>
              <option value="India">India HQ</option>
              <option value="Singapore">Singapore HQ</option>
              <option value="United States">United States HQ</option>
              <option value="United Kingdom">United Kingdom HQ</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="water-flow">Flow or Ratio Type (Never Mixed)</label>
            <select
              id="water-flow"
              className="select"
              value={filters.water_flow_or_ratio_type}
              onChange={(e) => setFilters((p) => ({ ...p, water_flow_or_ratio_type: e.target.value, page: 1 }))}
            >
              <option value="">All Segregated Types</option>
              <option value="WITHDRAWAL">Withdrawal</option>
              <option value="CONSUMPTION">Consumption</option>
              <option value="RECYCLED_STP_ZLD">Recycled / STP / ZLD</option>
              <option value="OPERATIONAL_WUE">Operational WUE (L/kWh)</option>
              <option value="DESIGN_WUE">Design WUE Spec (Not Operational)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="water-boundary">Measurement Boundary</label>
            <select
              id="water-boundary"
              className="select"
              value={filters.measurement_boundary}
              onChange={(e) => setFilters((p) => ({ ...p, measurement_boundary: e.target.value, page: 1 }))}
            >
              <option value="">All Boundaries</option>
              <option value="SITE_OR_CAMPUS">Single Site or Campus</option>
              <option value="COUNTY_OR_METRO_CLUSTER">County or Metro Cluster</option>
              <option value="CORPORATE_FLEET">Corporate Fleet</option>
            </select>
          </div>
        </div>
      </div>

      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel="Water Request Failed" onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning visible={Boolean(data)} onRetry={() => setReloadKey((k) => k + 1)} />
        </>
      )}

      <div className="card">
        {loading && !data ? (
          <LoadingState label="Loading segregated water & cooling observations..." />
        ) : !data?.items?.length ? (
          <EmptyState suggestion="Try clearing the flow-type or boundary filters." />
        ) : (
          <>
            {loading && <div className="muted-meta" style={{ marginBottom: 6 }}>Refreshing filtered results...</div>}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Obs ID</th>
                    <th>Facility / Legal Entity</th>
                    <th>Physical vs HQ Geography</th>
                    <th>Flow / Ratio &amp; Boundary</th>
                    <th>Standardized Observation</th>
                    <th>Provenance</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((w) => (
                    <tr key={w.water_obs_id}>
                      <td>
                        <code>{w.water_obs_id}</code>
                        <div className="muted-footnote">{w.reporting_year}</div>
                      </td>
                      <td>
                        {w.facility_id && onSelectFacility ? (
                          <button
                            type="button"
                            className="btn-link"
                            onClick={() => onSelectFacility(w.facility_id)}
                          >
                            {w.facility_name || w.facility_id}
                          </button>
                        ) : (
                          <span>Corporate / Regional Scope</span>
                        )}
                        <div>
                          {w.canonical_company_id && onSelectCompany ? (
                            <button
                              type="button"
                              className="btn-link muted-footnote"
                              onClick={() => onSelectCompany(w.canonical_company_id)}
                            >
                              {w.canonical_company_name}
                            </button>
                          ) : (
                            <span className="muted-footnote">{w.canonical_company_name}</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div>Physical: <strong>{w.physical_country || "Unallocated"}</strong></div>
                        <div className="muted-footnote">HQ: {w.hq_country || "N/A"}</div>
                        <StatusBadge status={w.geographic_allocation_status} />
                      </td>
                      <td>
                        <div><strong>{w.water_flow_or_ratio_type}</strong></div>
                        <div className="muted-footnote">{w.measurement_boundary}</div>
                      </td>
                      <td>
                        <MetricContractCell metric={w.standardized_metric} />
                      </td>
                      <td>
                        <div className="muted-footnote">{w.water_metric_class}</div>
                        <SourceLink
                          sourceId={w.global_source_id}
                          sourceUrl={w.source_url}
                          evidenceGrade={w.source_evidence_grade}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <PaginationControls
              pagination={data.pagination}
              onPageChange={(newPage) => setFilters((p) => ({ ...p, page: newPage }))}
            />
          </>
        )}
      </div>
    </div>
  );
}
