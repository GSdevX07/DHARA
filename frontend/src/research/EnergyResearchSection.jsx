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

export default function EnergyResearchSection({ onSelectFacility, onSelectCompany }) {
  const [domain, setDomain] = useState("electricity");
  const [filters, setFilters] = useState({
    country: "",
    hq_country: "",
    entity_scope_class: "",
    is_latest_period: "",
    measurement_basis: "",
    disclosure_boundary: "",
    page: 1,
    page_size: 25,
  });

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  const handleDomainSwitch = (nextDomain) => {
    setDomain(nextDomain);
    setFilters((prev) => ({
      ...prev,
      entity_scope_class: "",
      is_latest_period: "",
      measurement_basis: "",
      disclosure_boundary: "",
      page: 1,
    }));
  };

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);

    const params = {
      domain,
      country: filters.country || undefined,
      hq_country: filters.hq_country || undefined,
      page: filters.page,
      page_size: filters.page_size,
    };
    if (domain === "electricity") {
      if (filters.entity_scope_class) params.entity_scope_class = filters.entity_scope_class;
      if (filters.is_latest_period !== "") params.is_latest_period = filters.is_latest_period;
      if (filters.disclosure_boundary) params.disclosure_boundary = filters.disclosure_boundary;
    } else if (domain === "pue_carbon") {
      if (filters.measurement_basis) params.measurement_basis = filters.measurement_basis;
    } else if (domain === "renewables") {
      if (filters.disclosure_boundary) params.disclosure_boundary = filters.disclosure_boundary;
    }

    researchApi
      .listEnergy(params, { signal: ctrl.signal })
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
  }, [domain, filters, reloadKey]);

  const cohort = data?.filtered_cohort_summary || {};
  const extra = data?.extra_metadata || {};
  const rawUniqueCov = extra.global_v_electricity_unique_entity_coverage || extra.unique_entity_coverage;
  const hasUniqueCov = Array.isArray(rawUniqueCov);
  const uniqueCov = hasUniqueCov
    ? Object.fromEntries(rawUniqueCov.map((r) => [r.entity_scope_class, r.unique_disclosure_entities]))
    : {};
  const totalUniquePhysical =
    typeof uniqueCov.SINGLE_CAMPUS === "number" && typeof uniqueCov.OWNED_METRO_CLUSTER === "number"
      ? uniqueCov.SINGLE_CAMPUS + uniqueCov.OWNED_METRO_CLUSTER
      : null;

  return (
    <div>
      <GovernanceBanner
        title="Electricity, PUE & Renewable Accounting Boundaries"
        notices={
          data?.governance_notices || [
            "Electricity observation rows may cover multiple years or boundaries and must never be conflated with unique physical facility counts.",
            "Physical Facility Country filters use physical_country ONLY; HQ Country filters use hq_country separately.",
            "Operational PUE/carbon disclosures are kept strictly separate from design/target PUE values.",
          ]
        }
      />

      <div className="card" style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
          {[
            ["electricity", "1. Electricity MWh"],
            ["pue_carbon", "2. PUE & Carbon Intensity"],
            ["renewables", "3. Renewable Energy Disclosures"],
          ].map(([k, lbl]) => (
            <button
              key={k}
              type="button"
              className={domain === k ? "btn" : "btn-secondary"}
              onClick={() => handleDomainSwitch(k)}
            >
              {lbl}
            </button>
          ))}
        </div>

        <div className="grid-4" style={{ marginBottom: 12 }}>
          <div className="subcard">
            <div className="muted-meta">Matching Observation Rows</div>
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
              Distinct physical facilities:{" "}
              {formatNullableNumber(cohort.distinct_physical_facilities, { decimals: 0, verifiedZero: true })}
            </div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Unallocated Corporate / Regional</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.unallocated_global_or_fleet_rows, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">Never auto-attributed to HQ country</div>
          </div>
          <div className="subcard">
            <div className="muted-meta">
              {domain === "electricity" ? "Unique Mapped Physical Entities (Global)" : "Physical Countries in Cohort"}
            </div>
            <div className="val-lg">
              {domain === "electricity"
                ? formatNullableNumber(totalUniquePhysical, { decimals: 0 })
                : formatNullableNumber(
                    Array.isArray(cohort.physical_countries_in_cohort) ? cohort.physical_countries_in_cohort.length : null,
                    { decimals: 0, verifiedZero: true }
                  )}
            </div>
            <div className="muted-footnote">
              {domain === "electricity"
                ? hasUniqueCov
                  ? `${uniqueCov.SINGLE_CAMPUS ?? "Unavailable"} single campus + ${uniqueCov.OWNED_METRO_CLUSTER ?? "Unavailable"} metro cluster`
                  : "Unavailable"
                : Array.isArray(cohort.physical_countries_in_cohort) && cohort.physical_countries_in_cohort.length
                ? cohort.physical_countries_in_cohort.join(", ")
                : "Corporate / Unallocated only"}
            </div>
          </div>
        </div>

        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="energy-country">Physical Facility Country</label>
            <select
              id="energy-country"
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
            <label className="filter-label" htmlFor="energy-hq">Corporate HQ Country (Separate)</label>
            <select
              id="energy-hq"
              className="select"
              value={filters.hq_country}
              onChange={(e) => setFilters((p) => ({ ...p, hq_country: e.target.value, page: 1 }))}
            >
              <option value="">Any HQ Country</option>
              <option value="India">India HQ</option>
              <option value="Singapore">Singapore HQ</option>
              <option value="United States">United States HQ</option>
              <option value="United Kingdom">United Kingdom HQ</option>
              <option value="Japan">Japan HQ</option>
            </select>
          </div>

          {domain === "electricity" && (
            <>
              <div>
                <label className="filter-label" htmlFor="energy-scope">Entity Scope Class</label>
                <select
                  id="energy-scope"
                  className="select"
                  value={filters.entity_scope_class}
                  onChange={(e) => setFilters((p) => ({ ...p, entity_scope_class: e.target.value, page: 1 }))}
                >
                  <option value="">All Scopes</option>
                  <option value="SINGLE_CAMPUS">Single Campus</option>
                  <option value="OWNED_METRO_CLUSTER">Owned Metro Cluster</option>
                  <option value="CORPORATE_FLEET_OR_REGIONAL">Corporate Fleet / Regional</option>
                </select>
              </div>
              <div>
                <label className="filter-label" htmlFor="energy-latest">Latest Period Only</label>
                <select
                  id="energy-latest"
                  className="select"
                  value={filters.is_latest_period}
                  onChange={(e) => setFilters((p) => ({ ...p, is_latest_period: e.target.value, page: 1 }))}
                >
                  <option value="">All Periods</option>
                  <option value="true">Latest Period Flag = True</option>
                  <option value="false">Historical Rows = False</option>
                </select>
              </div>
            </>
          )}

          {domain === "pue_carbon" && (
            <div>
              <label className="filter-label" htmlFor="energy-basis">Measurement Basis (Operational vs Design)</label>
              <select
                id="energy-basis"
                className="select"
                value={filters.measurement_basis}
                onChange={(e) => setFilters((p) => ({ ...p, measurement_basis: e.target.value, page: 1 }))}
              >
                <option value="">All Bases</option>
                <option value="OPERATIONAL_ACTUAL">Operational Actual</option>
                <option value="DESIGN_OR_TARGET">Design / Target (Not Operational)</option>
                <option value="CORPORATE_FLEET">Corporate Fleet</option>
                <option value="SCOPE2_LOCATION_BASED">Scope 2 Location-Based</option>
                <option value="SCOPE2_MARKET_BASED">Scope 2 Market-Based</option>
              </select>
            </div>
          )}

          {(domain === "electricity" || domain === "renewables") && (
            <div>
              <label className="filter-label" htmlFor="energy-boundary">Disclosure Boundary</label>
              <input
                id="energy-boundary"
                className="input"
                placeholder="e.g. Facility, Corporate"
                value={filters.disclosure_boundary}
                onChange={(e) => setFilters((p) => ({ ...p, disclosure_boundary: e.target.value, page: 1 }))}
              />
            </div>
          )}
        </div>
      </div>

      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel="Energy Request Failed" onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning visible={Boolean(data)} onRetry={() => setReloadKey((k) => k + 1)} />
        </>
      )}

      <div className="card">
        {loading && !data ? (
          <LoadingState label={`Loading ${domain} records...`} />
        ) : !data?.items?.length ? (
          <EmptyState suggestion="Try clearing physical country or measurement filters." />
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
                    <th>Boundary / Basis</th>
                    <th>Standardized Observation</th>
                    <th>Source &amp; Governance</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((row) => {
                    const rowId = row.elec_obs_id || row.pue_carb_id || row.re_obs_id;
                    return (
                      <tr key={rowId}>
                        <td>
                          <code>{rowId}</code>
                          <div className="muted-footnote">{row.reporting_year}</div>
                        </td>
                        <td>
                          {row.facility_id && onSelectFacility ? (
                            <button
                              type="button"
                              className="btn-link"
                              onClick={() => onSelectFacility(row.facility_id)}
                            >
                              {row.facility_name || row.facility_id}
                            </button>
                          ) : (
                            <span>Corporate / Fleet Scope</span>
                          )}
                          <div>
                            {row.canonical_company_id && onSelectCompany ? (
                              <button
                                type="button"
                                className="btn-link muted-footnote"
                                onClick={() => onSelectCompany(row.canonical_company_id)}
                              >
                                {row.canonical_company_name}
                              </button>
                            ) : (
                              <span className="muted-footnote">{row.canonical_company_name}</span>
                            )}
                          </div>
                        </td>
                        <td>
                          <div>Physical: <strong>{row.physical_country || "Unallocated"}</strong></div>
                          <div className="muted-footnote">HQ: {row.hq_country || "N/A"}</div>
                          <StatusBadge status={row.geographic_allocation_status} />
                        </td>
                        <td>
                          {domain === "electricity" && (
                            <>
                              <StatusBadge status={row.entity_scope_class} />
                              <div className="muted-footnote">{row.disclosure_boundary}</div>
                            </>
                          )}
                          {domain === "pue_carbon" && (
                            <>
                              <div><strong>{row.metric_class}</strong></div>
                              <StatusBadge status={row.measurement_basis} />
                            </>
                          )}
                          {domain === "renewables" && (
                            <>
                              <div><strong>{row.disclosure_boundary}</strong></div>
                              <div className="muted-footnote">{row.procurement_mechanism || "Mechanism N/A"}</div>
                            </>
                          )}
                        </td>
                        <td>
                          <MetricContractCell metric={row.standardized_metric} />
                        </td>
                        <td>
                          <div className="muted-footnote">
                            {row.measurement_governance || row.grid_emission_factor_version || row.procurement_mechanism || ""}
                          </div>
                          <SourceLink
                            sourceId={row.global_source_id}
                            sourceUrl={row.source_url}
                            evidenceGrade={row.source_evidence_grade}
                          />
                        </td>
                      </tr>
                    );
                  })}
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
