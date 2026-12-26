import React, { useRef, useEffect, useState } from "react";
import {
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";
import { researchApi } from "./researchApi";
import {
  LoadingState,
  ErrorRetryBox,
  StaleDataWarning,
  EmptyState,
  GovernanceBanner,
  StatusBadge,
  formatNullableNumber,
} from "./ResearchCommon";

export default function ResearchOverviewSection({ onNavigateSection }) {
  const [overview, setOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);
    researchApi
      .getOverview({ signal: ctrl.signal })
      .then((data) => {
        if (mySeq !== reqSeq.current) return;
        setOverview(data);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === reqSeq.current) {
          setError(err);
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [reloadKey]);

  if (loading && !overview) return <LoadingState label="Loading live research overview..." />;
  if (error && !overview) return <ErrorRetryBox error={error} contextLabel="Overview Load Failed" onRetry={() => setReloadKey((k) => k + 1)} />;
  if (!overview) return <EmptyState message="Overview payload was empty." />;

  const coord = overview.coordinates_summary || {};
  const debtCounts = overview.debt_company_status_counts || {};
  const hasElecCov = Array.isArray(overview.electricity_unique_entity_coverage);
  const elecCovMap = hasElecCov
    ? Object.fromEntries(
        overview.electricity_unique_entity_coverage.map((row) => [row.entity_scope_class, row.unique_disclosure_entities])
      )
    : {};

  const singleCampusVal = hasElecCov ? elecCovMap.SINGLE_CAMPUS ?? null : null;
  const metroClusterVal = hasElecCov ? elecCovMap.OWNED_METRO_CLUSTER ?? null : null;
  const totalUniqueElecVal =
    typeof singleCampusVal === "number" && typeof metroClusterVal === "number"
      ? singleCampusVal + metroClusterVal
      : null;

  const segmentData = Object.entries(overview.segment_breakdown || {}).map(([name, count]) => ({
    segment: name.replaceAll("_", " "),
    count,
  }));

  const countryRows = Array.isArray(overview.country_coverage)
    ? overview.country_coverage
    : [];

  const countryData = countryRows.map((info) => ({
    country: info.country === "United States" ? "United States (6 States Only)" : info.country,
    tracked: info.tracked_entities ?? 0,
    operating: info.verified_operating_entities ?? 0,
    nonOperating:
      info.non_operating_or_context_entities ??
      Math.max(0, (info.tracked_entities ?? 0) - (info.verified_operating_entities ?? 0)),
  }));

  return (
    <div>
      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel="Overview Refresh Failed" onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning visible={true} onRetry={() => setReloadKey((k) => k + 1)} />
        </>
      )}

      <GovernanceBanner
        title="Mandatory Research Scope & Interpretation Boundaries"
        notices={overview.governance_notices || []}
      />

      <div className="grid-4" style={{ marginBottom: 16 }}>
        <div className="card">
          <div className="muted-meta">Tracked Entities (3-Country Research Scope)</div>
          <div className="val-lg">{formatNullableNumber(overview.tracked_entities_total, { decimals: 0 })}</div>
          <div className="muted-footnote">
            {formatNullableNumber(overview.verified_operating_entities, { decimals: 0 })} verified operating physical •{" "}
            {formatNullableNumber(overview.non_operating_or_context_entities, { decimals: 0 })} pipeline / inactive / context
          </div>
        </div>
        <div className="card">
          <div className="muted-meta">Canonical Operators &amp; Jurisdictions</div>
          <div className="val-lg">
            {formatNullableNumber(overview.canonical_operators_total, { decimals: 0 })} operators •{" "}
            {formatNullableNumber(overview.jurisdictions_total, { decimals: 0 })} jurisdictions
          </div>
          <div className="muted-footnote">
            US scope strictly{" "}
            {Array.isArray(overview.us_covered_states_only) ? overview.us_covered_states_only.length : "Unavailable"} states; India tracks all subnational States/UTs
          </div>
        </div>
        <div className="card">
          <div className="muted-meta">Coordinate Baseline (Never Fabricated)</div>
          <div className="val-lg">
            {formatNullableNumber(coord.numeric_coordinate_pairs, { decimals: 0, suffix: "numeric pairs" })}
          </div>
          <div className="muted-footnote">
            {formatNullableNumber(coord.null_coordinate_pairs, { decimals: 0 })} unavailable (NULL) •{" "}
            <strong>{formatNullableNumber(coord.verified_rooftop_coordinates, { decimals: 0 })} verified exact rooftops</strong>
          </div>
        </div>
        <div className="card">
          <div className="muted-meta">Evidence Corpus &amp; Disclosures</div>
          <div className="val-lg">
            {formatNullableNumber(overview.global_sources_total, { decimals: 0, suffix: "global sources" })}
          </div>
          <div className="muted-footnote">
            {formatNullableNumber(overview.phase_source_citations_total, { decimals: 0 })} phase citations •{" "}
            {formatNullableNumber(overview.electricity_observation_rows_total, { decimals: 0 })} electricity rows (
            {formatNullableNumber(totalUniqueElecVal, { decimals: 0 })} unique disclosed entities)
          </div>
        </div>
      </div>

      <div className="grid-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <h3>Country Cohort Breakdown (US = Six Selected States Only)</h3>
          <p className="muted-meta">
            US research covers only{" "}
            <strong>
              {Array.isArray(overview.us_covered_states_only) && overview.us_covered_states_only.length
                ? overview.us_covered_states_only.join(", ")
                : "Unavailable"}
            </strong>{" "}
            — never nationwide US coverage. India zero-operating-facility jurisdictions preserved:{" "}
            {Array.isArray(overview.india_zero_facility_jurisdictions)
              ? overview.india_zero_facility_jurisdictions.length
              : "Unavailable"}
            .
          </p>
          {countryData.length ? (
            <div style={{ width: "100%", height: 250 }}>
              <ResponsiveContainer>
                <BarChart data={countryData} margin={{ top: 10, right: 16, left: 0, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis dataKey="country" tick={{ fontSize: 11 }} />
                  <YAxis tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <Bar dataKey="operating" name="Verified Operating" fill="#1b365d" />
                  <Bar dataKey="nonOperating" name="Pipeline / Inactive / Grade C / Context" fill="#94a3b8" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState message="Country coverage breakdown unavailable." />
          )}
          <div className="table-scroll" style={{ marginTop: 10 }}>
            <table>
              <thead>
                <tr>
                  <th>Country Scope</th>
                  <th>Tracked</th>
                  <th>Operating</th>
                  <th>Jurisdictions</th>
                  <th>Disclosure Note</th>
                </tr>
              </thead>
              <tbody>
                {countryRows.map((info) => (
                  <tr key={info.country}>
                    <td>
                      <strong>{info.country}</strong>
                      {info.country === "United States" && (
                        <div className="muted-footnote">6 selected states only</div>
                      )}
                    </td>
                    <td>{formatNullableNumber(info.tracked_entities, { decimals: 0, verifiedZero: true })}</td>
                    <td>{formatNullableNumber(info.verified_operating_entities, { decimals: 0, verifiedZero: true })}</td>
                    <td>{formatNullableNumber((overview.jurisdictions_by_country || {})[info.country], { decimals: 0 })}</td>
                    <td className="muted-footnote">
                      {info.denominator_scope || info.coverage_note || "Full subnational tracking"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <h3>Entity Segment Breakdown &amp; Research Domain Summary</h3>
          {segmentData.length ? (
            <div style={{ width: "100%", height: 250 }}>
              <ResponsiveContainer>
                <BarChart data={segmentData} layout="vertical" margin={{ top: 10, right: 16, left: 24, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#e2e8f0" />
                  <XAxis type="number" tick={{ fontSize: 11 }} />
                  <YAxis type="category" dataKey="segment" width={155} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Bar dataKey="count" name="Tracked Entities" fill="#0ea5e9" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          ) : (
            <EmptyState message="Segment breakdown unavailable." />
          )}
          <div className="grid-2" style={{ marginTop: 10 }}>
            <div className="subcard">
              <div className="muted-meta">Electricity Unique Entity Coverage</div>
              <div style={{ fontSize: "0.86rem", marginTop: 6 }}>
                <div>
                  Single Campus: <strong>{formatNullableNumber(singleCampusVal, { decimals: 0 })}</strong>
                </div>
                <div>
                  Owned Metro Cluster: <strong>{formatNullableNumber(metroClusterVal, { decimals: 0 })}</strong>
                </div>
                <div>
                  Total Observation Rows:{" "}
                  <strong>{formatNullableNumber(overview.electricity_observation_rows_total, { decimals: 0 })}</strong>
                </div>
              </div>
            </div>
            <div className="subcard">
              <div className="muted-meta">Debt Disclosure Coverage</div>
              <div style={{ fontSize: "0.84rem", marginTop: 6 }}>
                {Object.keys(debtCounts).length ? (
                  Object.entries(debtCounts).map(([code, cnt]) => (
                    <div key={code} style={{ display: "flex", justifyContent: "space-between", marginBottom: 2 }}>
                      <StatusBadge status={code} />
                      <strong>{formatNullableNumber(cnt, { decimals: 0, verifiedZero: true })}</strong>
                    </div>
                  ))
                ) : (
                  <span className="text-unavail">Unavailable</span>
                )}
                <div className="muted-footnote" style={{ marginTop: 4 }}>
                  {formatNullableNumber(overview.debt_instruments_total, { decimals: 0 })} instruments across{" "}
                  {formatNullableNumber(overview.debt_instrument_operators_count, { decimals: 0 })} operators •{" "}
                  {formatNullableNumber(overview.unique_government_budgets_count, { decimals: 0 })} unique gov budgets
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <div className="card">
        <h3>Zero-Operating-Facility Indian Jurisdictions &amp; Research Section Quick Jump</h3>
        <p className="muted-meta">
          Preserved as genuine zero-facility jurisdictions:{" "}
          <strong>
            {Array.isArray(overview.india_zero_facility_jurisdictions)
              ? overview.india_zero_facility_jurisdictions.join(", ") || "None"
              : "Unavailable"}
          </strong>
        </p>
        {onNavigateSection && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginTop: 10 }}>
            <button type="button" className="btn" onClick={() => onNavigateSection("geography")}>
              Explore Tracked Entities &amp; Jurisdictions
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigateSection("energy")}>
              Electricity &amp; PUE Disclosures
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigateSection("water")}>
              Water &amp; Cooling Boundaries
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigateSection("debt")}>
              Debt &amp; Instruments
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigateSection("govt-funding")}>
              Government Funding (NIC / Uttarakhand / Puducherry)
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigateSection("availability")}>
              Data Availability &amp; Governance Rules
            </button>
          </div>
        )}
      </div>
    </div>
  );
}
