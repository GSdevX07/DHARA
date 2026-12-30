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
  classifyNumericDisplay,
  formatMonetaryUnit,
} from "./ResearchCommon";

const FEATURED_COMPANIES = [
  ["COMP-014", "COMP-014: Keppel Data Centres (3 Legal Entities & Dual Dates)"],
  ["COMP-003", "COMP-003: Digital Realty (Calculated EBITDA & Utility Expense)"],
  ["COMP-032", "COMP-032: Global Switch (Power Pass-Through Revenue)"],
  ["COMP-034", "COMP-034: RailTel (Verified Zero Conventional Debt)"],
  ["COMP-012", "COMP-012: Amazon Web Services (Multi-Currency DEBT-BD-013)"],
  ["COMP-047", "COMP-047: ESDS (2 Tickers NSE+BSE / 1 Issuer)"],
  ["COMP-002", "COMP-002: STT GDC India (SG HQ vs India Reporting)"],
  ["COMP-052", "COMP-052: Govt of Tripura / NIC (Shared BUDGET-NIC-001)"],
  ["COMP-023", "COMP-023: Yotta Data Services"],
];

export default function CorporateExplorerSection({
  activeSection,
  selectedCompanyId,
  onSelectCompany,
  onSelectFacility,
  onNavigateSection,
}) {
  const companyId = selectedCompanyId || "COMP-014";

  // Directory filters + sorting
  const [dirFilters, setDirFilters] = useState({
    operator_category: "",
    hq_country: "",
    debt_availability_code: "",
    revenue_availability_status: "",
    search: "",
    sort_by: "canonical_company_id",
    sort_order: "asc",
    page: 1,
    page_size: 15,
  });
  const [dirResp, setDirResp] = useState(null);
  const [dirLoading, setDirLoading] = useState(true);
  const [dirError, setDirError] = useState(null);
  const [dirReloadKey, setDirReloadKey] = useState(0);
  const dirSeq = useRef(0);

  // Global overview & deduplicated government budgets (with explicit error & retry)
  const [globalBudgets, setGlobalBudgets] = useState(null);
  const [overview, setOverview] = useState(null);
  const [globalLoading, setGlobalLoading] = useState(true);
  const [globalError, setGlobalError] = useState(null);
  const [globalReloadKey, setGlobalReloadKey] = useState(0);
  const globalSeq = useRef(0);

  // Selected company bundle
  const [detailBundle, setDetailBundle] = useState(null);
  const [bundleCompanyId, setBundleCompanyId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const detailSeq = useRef(0);

  // 1. Company Directory
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++dirSeq.current;
    setDirLoading(true);
    setDirError(null);
    researchApi
      .listCompanies(
        {
          operator_category: dirFilters.operator_category || undefined,
          hq_country: dirFilters.hq_country || undefined,
          debt_availability_code: dirFilters.debt_availability_code || undefined,
          revenue_availability_status: dirFilters.revenue_availability_status || undefined,
          search: dirFilters.search.trim() || undefined,
          sort_by: dirFilters.sort_by,
          sort_order: dirFilters.sort_order,
          page: dirFilters.page,
          page_size: dirFilters.page_size,
        },
        { signal: ctrl.signal }
      )
      .then((res) => {
        if (mySeq !== dirSeq.current) return;
        setDirResp(res);
        setDirLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === dirSeq.current) {
          setDirError(err);
          setDirLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [dirFilters, dirReloadKey]);

  // 2. Global overview & system-wide deduplicated government budgets
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++globalSeq.current;
    setGlobalLoading(true);
    setGlobalError(null);
    Promise.all([
      researchApi.getOverview({ signal: ctrl.signal }),
      researchApi.getGovernmentBudgets({ signal: ctrl.signal }),
    ])
      .then(([ov, gb]) => {
        if (mySeq !== globalSeq.current) return;
        setOverview(ov);
        setGlobalBudgets(gb);
        setGlobalLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === globalSeq.current) {
          setGlobalError(err);
          setGlobalLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [globalReloadKey]);

  // 3. Company profile bundle (all company endpoints)
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++detailSeq.current;
    setLoading(true);
    setError(null);
    Promise.all([
      researchApi.getCompanyDetail(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyFacilities(companyId, { page_size: 50 }, { signal: ctrl.signal }),
      researchApi.getCompanyOwnership(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyFinancials(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyFinancialHistory(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyCapexOpex(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyDebt(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyDebtInstruments(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyDebtHistory(companyId, { signal: ctrl.signal }),
      researchApi.getCompanyGovernmentFunding(companyId, { signal: ctrl.signal }),
    ])
      .then(
        ([
          detail,
          facilities,
          ownership,
          financials,
          financialHistory,
          capexOpex,
          debt,
          debtInstruments,
          debtHistory,
          govtFunding,
        ]) => {
          if (mySeq !== detailSeq.current) return;
          setDetailBundle({
            detail,
            facilities,
            ownership,
            financials,
            financialHistory,
            capexOpex,
            debt,
            debtInstruments,
            debtHistory,
            govtFunding,
          });
          setBundleCompanyId(companyId);
          setLoading(false);
        }
      )
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === detailSeq.current) {
          setError(err);
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [companyId, reloadKey]);

  const comp = detailBundle?.detail?.company;
  const own = detailBundle?.ownership;
  const fin = detailBundle?.financials;
  const fhist = detailBundle?.financialHistory;
  const capex = detailBundle?.capexOpex;
  const debt = detailBundle?.debt;
  const inst = detailBundle?.debtInstruments;
  const dhist = detailBundle?.debtHistory;
  const cgov = detailBundle?.govtFunding;

  const dirTotal = dirResp?.pagination?.total_items;

  return (
    <div>
      {/* Searchable Canonical Operator Directory Bar + Quick Selector */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 10,
            alignItems: "center",
            marginBottom: 10,
          }}
        >
          <div>
            <h3 style={{ margin: 0 }}>
              Canonical Operator Directory (
              {dirTotal !== undefined ? `${dirTotal.toLocaleString("en-US")} matching operators` : "Loading count..."})
            </h3>
            <div className="muted-meta">
              Currently inspecting:{" "}
              <strong>{comp?.canonical_company_name || (loading ? "Loading..." : companyId)}</strong> (
              <code>{companyId}</code>) • HQ Country: <strong>{comp?.hq_country || "Unavailable"}</strong>
            </div>
          </div>

          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", alignItems: "center" }}>
            <label className="muted-meta" htmlFor="featured-company-select">Key Research Cases:</label>
            <select
              id="featured-company-select"
              className="select"
              style={{ maxWidth: 340 }}
              value={companyId}
              onChange={(e) => onSelectCompany && onSelectCompany(e.target.value)}
            >
              {!FEATURED_COMPANIES.some(([id]) => id === companyId) && (
                <option value={companyId}>{companyId}: {comp?.canonical_company_name || "Selected"}</option>
              )}
              {FEATURED_COMPANIES.map(([id, lbl]) => (
                <option key={id} value={id}>{lbl}</option>
              ))}
            </select>
          </div>
        </div>

        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="corp-search">Search Operator / Parent</label>
            <input
              id="corp-search"
              className="input"
              placeholder="e.g. Keppel, RailTel, Digital Realty, ESDS"
              value={dirFilters.search}
              onChange={(e) => setDirFilters((p) => ({ ...p, search: e.target.value, page: 1 }))}
            />
          </div>
          <div>
            <label className="filter-label" htmlFor="corp-cat">Operator Category</label>
            <select
              id="corp-cat"
              className="select"
              value={dirFilters.operator_category}
              onChange={(e) => setDirFilters((p) => ({ ...p, operator_category: e.target.value, page: 1 }))}
            >
              <option value="">All Categories</option>
              <option value="Public_Listed">Public Listed</option>
              <option value="REIT">REIT</option>
              <option value="Private_Commercial">Private Commercial</option>
              <option value="Government_PSU_Academic">Government / PSU / Academic</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="corp-hq">HQ Country (Corporate HQ Only)</label>
            <input
              id="corp-hq"
              className="input"
              placeholder="e.g. India, Singapore, United States"
              value={dirFilters.hq_country}
              onChange={(e) => setDirFilters((p) => ({ ...p, hq_country: e.target.value, page: 1 }))}
            />
          </div>
          <div>
            <label className="filter-label" htmlFor="corp-debt-status">Debt Disclosure Status</label>
            <select
              id="corp-debt-status"
              className="select"
              value={dirFilters.debt_availability_code}
              onChange={(e) => setDirFilters((p) => ({ ...p, debt_availability_code: e.target.value, page: 1 }))}
            >
              <option value="">All Debt Statuses</option>
              <option value="REPORTED">Reported</option>
              <option value="VERIFIED_ZERO">Verified Zero (RailTel)</option>
              <option value="PARTIAL">Partial</option>
              <option value="UNAVAILABLE">Unavailable</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="corp-sort-by">Sort Directory By</label>
            <select
              id="corp-sort-by"
              className="select"
              value={dirFilters.sort_by}
              onChange={(e) => setDirFilters((p) => ({ ...p, sort_by: e.target.value, page: 1 }))}
            >
              <option value="canonical_company_id">Company ID</option>
              <option value="canonical_company_name">Company Name</option>
              <option value="hq_country">HQ Country</option>
              <option value="operator_category">Operator Category</option>
              <option value="verified_operating_facilities_count">Operating Facilities Count</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="corp-sort-order">Sort Direction</label>
            <select
              id="corp-sort-order"
              className="select"
              value={dirFilters.sort_order}
              onChange={(e) => setDirFilters((p) => ({ ...p, sort_order: e.target.value, page: 1 }))}
            >
              <option value="asc">Ascending (ASC)</option>
              <option value="desc">Descending (DESC)</option>
            </select>
          </div>
        </div>

        {dirError && (
          <div style={{ marginTop: 10 }}>
            <ErrorRetryBox
              error={dirError}
              contextLabel="Operator Directory Request Failed"
              onRetry={() => setDirReloadKey((k) => k + 1)}
            />
            <StaleDataWarning
              visible={Boolean(dirResp)}
              onRetry={() => setDirReloadKey((k) => k + 1)}
              message="Showing previous operator list because the latest directory request failed."
            />
          </div>
        )}

        {dirLoading && !dirResp ? (
          <LoadingState label="Loading operator directory..." />
        ) : dirResp?.items?.length ? (
          <>
            {dirLoading && <div className="muted-meta" style={{ marginTop: 8 }}>Updating operator list...</div>}
            <div className="table-scroll" style={{ maxHeight: 220, marginTop: 10 }}>
              <table>
                <thead>
                  <tr>
                    <th>ID</th>
                    <th>Canonical Operator &amp; Category</th>
                    <th>HQ</th>
                    <th>Operating Sites</th>
                    <th>Revenue Status</th>
                    <th>Debt Status</th>
                    <th>Inspect</th>
                  </tr>
                </thead>
                <tbody>
                  {dirResp.items.map((c) => (
                    <tr key={c.canonical_company_id} style={c.canonical_company_id === companyId ? { background: "#eff6ff" } : undefined}>
                      <td><code>{c.canonical_company_id}</code></td>
                      <td>
                        <strong>{c.canonical_company_name}</strong>
                        <div className="muted-footnote">{c.operator_category} • {c.ownership_structure_type || "N/A"}</div>
                      </td>
                      <td>{c.hq_country}</td>
                      <td>{formatNullableNumber(c.verified_operating_facilities_count, { decimals: 0, verifiedZero: true })}</td>
                      <td><StatusBadge status={c.revenue_availability_status} /></td>
                      <td><StatusBadge status={c.debt_availability_code} /></td>
                      <td>
                        <button
                          type="button"
                          className={c.canonical_company_id === companyId ? "btn" : "btn-secondary"}
                          onClick={() => onSelectCompany && onSelectCompany(c.canonical_company_id)}
                        >
                          {c.canonical_company_id === companyId ? "Selected" : "Select"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <PaginationControls
              pagination={dirResp.pagination}
              onPageChange={(newPage) => setDirFilters((p) => ({ ...p, page: newPage }))}
            />
          </>
        ) : (
          <EmptyState suggestion="Clear operator search or category filters." />
        )}

        {onNavigateSection && (
          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 12, paddingTop: 10, borderTop: "1px solid var(--border)" }}>
            {[
              ["ownership", "Ownership & Facilities"],
              ["financials", "Financial Performance"],
              ["capex-opex", "CapEx, OpEx & Utility"],
              ["debt", "Debt & Instruments"],
              ["govt-funding", "Government Funding (Deduplicated)"],
            ].map(([sec, lbl]) => (
              <button
                key={sec}
                type="button"
                className={activeSection === sec ? "btn" : "btn-secondary"}
                onClick={() => onNavigateSection(sec)}
              >
                {lbl}
              </button>
            ))}
          </div>
        )}
      </div>

      {globalError && (
        <>
          <ErrorRetryBox
            error={globalError}
            contextLabel="Global Debt & Budget Context Failed"
            onRetry={() => setGlobalReloadKey((k) => k + 1)}
          />
          <StaleDataWarning
            visible={Boolean(overview || globalBudgets)}
            onRetry={() => setGlobalReloadKey((k) => k + 1)}
            message="Showing stale cohort debt/budget summaries because the latest request failed."
          />
        </>
      )}

      {error && (
        <>
          <ErrorRetryBox
            error={error}
            contextLabel={`Operator Detail Request Failed (${companyId})`}
            onRetry={() => setReloadKey((k) => k + 1)}
          />
          <StaleDataWarning
            visible={Boolean(detailBundle)}
            onRetry={() => setReloadKey((k) => k + 1)}
            message={`Displaying previous company profile (${bundleCompanyId}) because loading ${companyId} failed.`}
          />
        </>
      )}

      {loading && !detailBundle && (
        <LoadingState label={`Loading financial, ownership & debt boundaries for ${companyId}...`} />
      )}

      {/* SECTION 1: CORPORATE OWNERSHIP & LINKED FACILITIES */}
      {detailBundle && comp && activeSection === "ownership" && (
        <div>
          <GovernanceBanner
            title="Legal Entity Separation & Exchange Listing Rules"
            notices={[
              ...(detailBundle.detail.governance_notices || []),
              "Keppel maintains 3 distinct legal entities (Keppel Data Centres Holding Pte. Ltd., Keppel Ltd., and Keppel DC REIT), NEVER conflated into a single borrower.",
              "Exchange-specific tickers are tracked individually without double-counting market capitalization across dual-listed issuers (e.g. ESDS NSE + BSE).",
            ]}
          />

          <div className="grid-2" style={{ marginBottom: 16 }}>
            <div className="card">
              <h3>Legal Entity &amp; Parent Boundary Separation</h3>
              <table>
                <tbody>
                  <tr><th>Canonical Operator ID</th><td><code>{comp.canonical_company_id}</code> ({comp.canonical_company_name})</td></tr>
                  <tr><th>Operating Legal Entity</th><td>{own.entity_boundary_separation?.operating_entity_legal_name || "Same / Unavailable"} (<code>{own.entity_boundary_separation?.operating_entity_id || "N/A"}</code>)</td></tr>
                  <tr><th>Debt Reporting Entity</th><td>{own.entity_boundary_separation?.debt_reporting_entity_name || "Unavailable"} (<code>{own.entity_boundary_separation?.reporting_entity_id || "N/A"}</code>)</td></tr>
                  <tr><th>Immediate / Ultimate Parent</th><td>{own.corporate_ownership?.immediate_parent_name || "N/A"} / <strong>{own.corporate_ownership?.ultimate_parent_name || "N/A"}</strong></td></tr>
                  <tr><th>Ownership &amp; Listing</th><td>{own.corporate_ownership?.ownership_structure_type || "N/A"} • {own.corporate_ownership?.public_listing_status || "N/A"}</td></tr>
                  <tr><th>Corporate HQ Country (Not Reporting Geo)</th><td><strong>{own.corporate_hq_country}</strong></td></tr>
                  <tr><th>Entity Boundary Note</th><td className="muted-footnote">{own.entity_boundary_separation?.entity_boundary_note || "Standard"}</td></tr>
                </tbody>
              </table>
            </div>

            <div className="card">
              <h3>Listed Issuers &amp; Exchange Tickers ({own.listed_issuers_and_tickers?.length ?? 0})</h3>
              {own.listed_issuers_and_tickers?.length ? (
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Listed Entity</th><th>Exchange : Ticker</th><th>Relationship &amp; Split Note</th></tr></thead>
                    <tbody>
                      {own.listed_issuers_and_tickers.map((t) => (
                        <tr key={t.issuer_ticker_id}>
                          <td><strong>{t.listed_entity_name}</strong></td>
                          <td><code>{t.exchange_code} : {t.ticker_symbol}</code></td>
                          <td className="muted-footnote">{t.relationship_to_operator} {t.split_adjusted_note ? `• ${t.split_adjusted_note}` : ""}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="No listed equity ticker directly mapped for this operator." />
              )}
            </div>
          </div>

          <div className="card">
            <h3>
              Linked Operating &amp; Tracked Facilities (
              {formatNullableNumber(detailBundle.facilities?.pagination?.total_items, { decimals: 0, verifiedZero: true })})
            </h3>
            {detailBundle.facilities?.pagination?.total_items > (detailBundle.facilities?.items?.length || 0) && (
              <div className="banner-warn" role="status">
                Showing {detailBundle.facilities?.items?.length || 0} of{" "}
                {detailBundle.facilities?.pagination?.total_items} linked facilities (50-record view limit per operator). Open Geography &amp; Facilities and filter by operator <code>{companyId}</code> to inspect all records.
              </div>
            )}
            {detailBundle.facilities?.items?.length ? (
              <>
                <p className="muted-footnote" style={{ marginTop: 0 }}>
                  Displaying {detailBundle.facilities.items.length} of{" "}
                  {detailBundle.facilities.pagination?.total_items ?? detailBundle.facilities.items.length} mapped facilities (fetch cap: 50/page).
                </p>
                <div className="table-scroll">
                <table>
                  <thead><tr><th>Facility ID</th><th>Facility Name</th><th>Country &amp; Jurisdiction</th><th>Segment</th><th>Precision</th><th>Profile</th></tr></thead>
                  <tbody>
                    {detailBundle.facilities.items.map((f) => (
                      <tr key={f.facility_id}>
                        <td><code>{f.facility_id}</code></td>
                        <td><strong>{f.facility_name}</strong></td>
                        <td>{f.country} • {f.jurisdiction_name}</td>
                        <td><StatusBadge status={f.master_segment} /></td>
                        <td>{f.latitude !== null ? f.coordinate_precision : <span className="text-unavail">Unavailable (NULL)</span>}</td>
                        <td>
                          {onSelectFacility && (
                            <button type="button" className="btn-secondary" onClick={() => onSelectFacility(f.facility_id)}>
                              Facility Profile
                            </button>
                          )}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              </>
            ) : (
              <EmptyState message="No physical facilities mapped to this company." />
            )}
          </div>
        </div>
      )}

      {/* SECTION 2: FINANCIAL PERFORMANCE & HISTORY */}
      {detailBundle && comp && activeSection === "financials" && (
        <div>
          <GovernanceBanner
            title="Financial Metric Classification, Native Currencies & Geography Separation"
            notices={[
              ...(fin.governance_notices || []),
              ...(fhist.governance_notices || []),
              "Calculated EBITDA, Adjusted EBITDA, Net Property Income (NPI), and PBILDT retain exact accounting labels and are NEVER shown as ordinary statutory Reported EBITDA.",
              "HQ Country is strictly separated from verified_reporting_geography; native ISO currencies and unit scales are preserved without unauthorized FX conversion.",
            ]}
          />

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Latest Financial Performance Records ({fin.financial_performance_records?.length ?? 0})</h3>
            {fin.financial_performance_records?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Legal Reporting Entity &amp; Period</th>
                      <th>Currency / Scale &amp; Geography</th>
                      <th>Revenue</th>
                      <th>EBITDA / Operating Profit (Typed)</th>
                      <th>Net Income (PAT)</th>
                      <th>Provenance</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fin.financial_performance_records.map((r) => (
                      <tr key={r.fin_perf_id}>
                        <td>
                          <strong>{r.reporting_entity_name}</strong>
                          <div className="muted-footnote">{r.financial_reporting_boundary} • FY: {r.latest_fy_period || "N/A"}</div>
                        </td>
                        <td>
                          <code>{r.reporting_currency || "N/A"}</code> ({r.amount_unit_scale || "N/A"})
                          <div className="muted-footnote">
                            Verified Reporting Geo: <strong>{r.verified_reporting_geography || "NULL / Unallocated"}</strong>
                            <br />Corporate HQ: {fin.corporate_hq_country}
                          </div>
                        </td>
                        <td>
                          {formatNullableNumber(r.revenue_amount_native, {
                            suffix: formatMonetaryUnit(r.reporting_currency, r.amount_unit_scale),
                            availabilityStatus: r.revenue_availability_status,
                          })}
                          <div><StatusBadge status={r.revenue_availability_status} /></div>
                        </td>
                        <td>
                          {formatNullableNumber(r.ebitda_or_operating_profit, {
                            suffix: formatMonetaryUnit(r.reporting_currency, r.amount_unit_scale),
                            availabilityStatus: r.ebitda_metric_type,
                          })}
                          <div><StatusBadge status={r.ebitda_metric_type || "UNAVAILABLE"} /></div>
                          <div className="muted-footnote">{r.raw_ebitda_classification}</div>
                        </td>
                        <td>
                          {formatNullableNumber(r.net_income_native, {
                            suffix: formatMonetaryUnit(r.reporting_currency, r.amount_unit_scale),
                          })}
                        </td>
                        <td><SourceLink sourceId={r.global_source_id} sourceUrl={r.source_url} evidenceGrade={r.source_evidence_grade} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState message="No summary financial performance records available for this operator." />
            )}

            {fin.multi_currency_split_observations?.length > 0 && (
              <div style={{ marginTop: 12 }}>
                <h4>Multi-Currency Split Observations ({fin.multi_currency_split_observations.length})</h4>
                <pre style={{ background: "#f8fafc", padding: 10, borderRadius: 6, fontSize: "0.78rem", overflowX: "auto" }}>
                  {JSON.stringify(fin.multi_currency_split_observations, null, 2)}
                </pre>
              </div>
            )}
          </div>

          <div className="card">
            <h3>Historical Financial Series ({fhist.records_count ?? 0} rows, Native Currency &amp; Fiscal Boundary Preserved)</h3>
            {fhist.financial_history_observations?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>FY &amp; Period Length</th>
                      <th>Entity &amp; Boundary</th>
                      <th>Currency / Reporting Geo</th>
                      <th>Total Revenue</th>
                      <th>DC Segment Revenue</th>
                      <th>EBITDA / NPI (Typed)</th>
                      <th>EBIT / PAT</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {fhist.financial_history_observations.map((h) => (
                      <tr key={h.fin_hist_id}>
                        <td><strong>{h.fiscal_year}</strong><div className="muted-footnote">{h.period_length} ({h.fy_start} to {h.fy_end})</div></td>
                        <td>{h.reporting_entity_name}<div className="muted-footnote">{h.reporting_boundary}</div></td>
                        <td><code>{h.currency}</code> ({h.amount_unit_scale})<div className="muted-footnote">Geo: {h.verified_reporting_geography || "NULL"}</div></td>
                        <td>{formatNullableNumber(h.total_revenue_native, { suffix: formatMonetaryUnit(h.currency, h.amount_unit_scale) })}</td>
                        <td>{formatNullableNumber(h.dc_segment_revenue_native, { suffix: formatMonetaryUnit(h.currency, h.amount_unit_scale) })}</td>
                        <td>
                          {formatNullableNumber(h.ebitda_or_npi_native, {
                            suffix: formatMonetaryUnit(h.currency, h.amount_unit_scale),
                            availabilityStatus: h.ebitda_metric_type,
                          })}
                          <div><StatusBadge status={h.ebitda_metric_type || "UNAVAILABLE"} /></div>
                        </td>
                        <td>
                          <div>EBIT: {formatNullableNumber(h.ebit_operating_income_native, { suffix: formatMonetaryUnit(h.currency, h.amount_unit_scale) })}</div>
                          <div>PAT: {formatNullableNumber(h.pat_net_income_native, { suffix: formatMonetaryUnit(h.currency, h.amount_unit_scale) })}</div>
                        </td>
                        <td><SourceLink sourceId={h.global_source_id} sourceUrl={h.source_url} evidenceGrade={h.evidence_grade} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState message="No historical multi-year financial rows disclosed for this operator." />
            )}
          </div>
        </div>
      )}

      {/* SECTION 3: CAPEX, OPEX & UTILITY EXPENDITURE */}
      {detailBundle && comp && activeSection === "capex-opex" && (
        <div>
          <GovernanceBanner
            title="8 CapEx Accounting Categories & Utility Expense vs Power Pass-Through Revenue"
            notices={[
              "Digital Realty utility expenditure (EXP-057: $1,426.49M operating utility expense) is strictly distinguished from Global Switch power pass-through revenue (EXP-058: £139.3M billed to customers).",
              "All 8 CapEx accounting categories, reporting boundaries, native currencies, and unit scales are preserved without allocating expenditure down to individual buildings.",
            ]}
          />

          <div className="card">
            <h3>
              CapEx, Operating Expenditure, Depreciation &amp; Utility Disclosures for {comp.canonical_company_name} (
              {capex.records_count ?? 0} rows)
            </h3>
            {capex.expenditure_observations?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Exp Obs ID</th>
                      <th>Domain &amp; Accounting Category</th>
                      <th>Boundary &amp; Period</th>
                      <th>Verified Reporting Geo</th>
                      <th>Standardized Value (Native Currency)</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {capex.expenditure_observations.map((x) => (
                      <tr key={x.exp_obs_id}>
                        <td><code>{x.exp_obs_id}</code></td>
                        <td>
                          <strong>{x.expenditure_domain}</strong>
                          <div className="muted-footnote">{x.accounting_category}</div>
                        </td>
                        <td>{x.boundary_level} • {x.fiscal_period}</td>
                        <td>
                          <strong>{x.verified_reporting_geography || "NULL / Unallocated"}</strong>
                          <div className="muted-footnote">HQ: {capex.corporate_hq_country}</div>
                        </td>
                        <td><MetricContractCell metric={x.standardized_metric} /></td>
                        <td><SourceLink sourceId={x.global_source_id} sourceUrl={x.source_url} evidenceGrade={x.source_evidence_grade} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState message="No CapEx/OpEx/utility expenditure rows recorded for this company. Try COMP-003 (Digital Realty) or COMP-032 (Global Switch)." />
            )}
          </div>
        </div>
      )}

      {/* SECTION 4: DEBT & FINANCING */}
      {detailBundle && comp && activeSection === "debt" && (
        <div>
          <GovernanceBanner
            title="Debt Cohort Reconciliation & Instrument Non-Additivity Rules"
            notices={[
              ...(debt.governance_notices || []),
              ...(inst.governance_notices || []),
              ...(dhist.governance_notices || []),
            ]}
          />

          <div className="grid-4" style={{ marginBottom: 16 }}>
            <div className="card">
              <div className="muted-meta">Reported Borrowing Operators</div>
              <div className="val-lg">
                {globalLoading && !overview
                  ? "Loading..."
                  : formatNullableNumber(overview?.debt_company_status_counts?.REPORTED, { decimals: 0, verifiedZero: true })}
              </div>
              <div className="muted-footnote">From corporate_debt_summary</div>
            </div>
            <div className="card">
              <div className="muted-meta">Verified Zero Debt Operator</div>
              <div className="val-lg">
                {globalLoading && !overview
                  ? "Loading..."
                  : formatNullableNumber(overview?.debt_company_status_counts?.VERIFIED_ZERO, { decimals: 0, verifiedZero: true })}
              </div>
              <div className="muted-footnote">RailTel (COMP-034) separate from Unavailable</div>
            </div>
            <div className="card">
              <div className="muted-meta">Partial / Unavailable Debt</div>
              <div className="val-lg">
                {globalLoading && !overview ? (
                  "Loading..."
                ) : (
                  <>
                    {formatNullableNumber(overview?.debt_company_status_counts?.PARTIAL, { decimals: 0, verifiedZero: true })} /{" "}
                    {formatNullableNumber(overview?.debt_company_status_counts?.UNAVAILABLE, { decimals: 0, verifiedZero: true })}
                  </>
                )}
              </div>
              <div className="muted-footnote">Never rendered as 0</div>
            </div>
            <div className="card">
              <div className="muted-meta">Itemized Debt Instruments</div>
              <div className="val-lg">
                {globalLoading && !overview ? (
                  "Loading..."
                ) : (
                  <>
                    {formatNullableNumber(overview?.debt_instruments_total, { decimals: 0, verifiedZero: true })} rows /{" "}
                    {formatNullableNumber(overview?.debt_instrument_operators_count, { decimals: 0, verifiedZero: true })} ops
                  </>
                )}
              </div>
              <div className="muted-footnote">Never summed into corporate balance</div>
            </div>
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Authoritative Corporate Debt Balance: {comp.canonical_company_name}</h3>
            {debt.debt_summary ? (
              <div className="grid-2">
                <div className="subcard">
                  <div><strong>Legal Borrower Entity:</strong> {debt.debt_summary.legal_borrower_entity}</div>
                  <div><strong>Status &amp; Classification:</strong> <StatusBadge status={debt.debt_summary.debt_availability_code} /> <span className="muted-footnote">{debt.debt_summary.debt_classification}</span></div>
                  <div><strong>As-Of Date:</strong> {debt.debt_summary.reporting_as_of_date || "N/A"} • <strong>Currency:</strong> <code>{debt.debt_summary.reporting_currency || "N/A"}</code> ({debt.debt_summary.debt_unit_scale})</div>
                  <div style={{ marginTop: 8 }}>
                    <strong>Conventional Borrowings:</strong>
                    <MetricContractCell metric={debt.standardized_debt_metric} />
                  </div>
                </div>
                <div className="subcard">
                  <div><strong>Lease Liabilities (Strictly Separate):</strong></div>
                  <MetricContractCell metric={debt.standardized_lease_liability_metric} />
                  <div className="muted-footnote" style={{ marginTop: 6 }}>
                    Instrument Itemization: <code>{debt.debt_summary.instrument_itemization_status}</code> •{" "}
                    <SourceLink sourceId={debt.debt_summary.global_source_id} sourceUrl={debt.debt_summary.source_url} evidenceGrade={debt.debt_summary.source_evidence_grade} />
                  </div>
                </div>
              </div>
            ) : (
              <EmptyState message="No debt summary record." />
            )}

            {debt.debt_auxiliary_schedules?.length > 0 && (
              <div style={{ marginTop: 14 }}>
                <h4>Auxiliary / Dual-Date Schedules ({debt.debt_auxiliary_schedules.length}, e.g. Keppel FY2025 vs Sep 2026)</h4>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Aux ID</th><th>Reporting Entity</th><th>As-Of / Period</th><th>Metric &amp; Assurance</th><th>Value (Native Currency)</th><th>Source</th></tr></thead>
                    <tbody>
                      {debt.debt_auxiliary_schedules.map((a) => (
                        <tr key={a.aux_debt_id}>
                          <td><code>{a.aux_debt_id}</code></td>
                          <td>{a.reporting_entity_name}</td>
                          <td><strong>{a.as_of_date_or_period}</strong></td>
                          <td>{a.metric_name} <div className="muted-footnote">{a.schedule_type} • {a.audit_assurance_level}</div></td>
                          <td>{formatNullableNumber(a.metric_value_numeric, { suffix: formatMonetaryUnit(a.currency, a.amount_unit_scale) })}</td>
                          <td><SourceLink sourceId={a.global_source_id} sourceUrl={a.source_url} evidenceGrade={a.source_evidence_grade} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>Debt Instruments &amp; Multi-Currency Tranches ({inst.instruments_count ?? 0} instruments)</h3>
            {inst.debt_instruments?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>ID &amp; Status</th>
                      <th>Legal Issuer &amp; Description</th>
                      <th>Currency / Scale</th>
                      <th>Drawn Outstanding vs Limits / Issuance / Undrawn</th>
                      <th>Additivity Governance</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {inst.debt_instruments.map((di) => (
                      <tr key={di.instrument_id}>
                        <td>
                          <code>{di.instrument_id}</code>
                          <div><StatusBadge status={di.instrument_lifecycle_status} /></div>
                          <div className="muted-footnote">{di.reporting_as_of_date || di.balance_as_of_date || di.reporting_date}</div>
                        </td>
                        <td>
                          <strong>{di.legal_issuer_or_borrower}</strong>
                          <div className="muted-footnote">{di.instrument_description} ({di.accounting_classification})</div>
                          <div className="muted-footnote">Rate: {di.interest_rate_or_spread || "N/A"} • Maturity: {di.maturity_date_or_year || "N/A"}</div>
                        </td>
                        <td><code>{di.currency || "Multi/N/A"}</code> ({di.amount_unit_scale})</td>
                        <td>
                          <div>
                            Drawn Outstanding:{" "}
                            {formatNullableNumber(di.drawn_outstanding_principal, {
                              suffix: formatMonetaryUnit(di.currency, di.amount_unit_scale),
                              availabilityStatus: di.principal_availability_status,
                            })}
                          </div>
                          <div className="muted-footnote">
                            Committed Limit:{" "}
                            {formatNullableNumber(di.committed_facility_limit, {
                              suffix: formatMonetaryUnit(di.currency, di.amount_unit_scale),
                            })}{" "}
                            • Issuance:{" "}
                            {formatNullableNumber(di.original_issuance_amount, {
                              suffix: formatMonetaryUnit(di.currency, di.amount_unit_scale),
                            })}{" "}
                            • Undrawn:{" "}
                            {formatNullableNumber(di.undrawn_amount, {
                              suffix: formatMonetaryUnit(di.currency, di.amount_unit_scale),
                              verifiedZero: di.undrawn_amount === 0,
                            })}
                          </div>
                        </td>
                        <td>
                          <StatusBadge status={di.additivity_status || di.principal_availability_status} />
                          <div className="muted-footnote">{di.unconverted_approximate_aggregate_note}</div>
                        </td>
                        <td><SourceLink sourceId={di.global_source_id} sourceUrl={di.source_url} evidenceGrade={di.source_evidence_grade} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState message="No itemized debt instruments for this operator." />
            )}

            {inst.multi_currency_components?.length > 0 && (
              <div style={{ marginTop: 14 }}>
                <h4>Multi-Currency Instrument Components ({inst.multi_currency_components.length}, Unconverted Tranches)</h4>
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Component ID</th><th>Parent Instrument</th><th>Currency &amp; Basis</th><th>Original Issuance</th><th>Drawn Outstanding</th><th>Source</th></tr></thead>
                    <tbody>
                      {inst.multi_currency_components.map((mc) => (
                        <tr key={mc.component_id}>
                          <td><code>{mc.component_id}</code></td>
                          <td><code>{mc.parent_instrument_id}</code>: {mc.component_description}</td>
                          <td><code>{mc.currency}</code> ({mc.amount_unit_scale}) • {mc.amount_basis}</td>
                          <td>{formatNullableNumber(mc.original_issuance_amount, { suffix: formatMonetaryUnit(mc.currency, mc.amount_unit_scale) })}</td>
                          <td>{formatNullableNumber(mc.drawn_outstanding_principal, { suffix: formatMonetaryUnit(mc.currency, mc.amount_unit_scale) })}</td>
                          <td><SourceLink sourceId={mc.global_source_id} sourceUrl={mc.source_url} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              </div>
            )}
          </div>

          <div className="card">
            <h3>
              Compatible Annual Debt Growth Pairs ({dhist.compatible_annual_growth_pairs?.length ?? 0}) vs Raw History (
              {dhist.raw_history_count ?? 0})
            </h3>
            {dhist.compatible_annual_growth_pairs?.length > 0 ? (
              <div className="table-scroll" style={{ marginBottom: 12 }}>
                <table>
                  <thead><tr><th>Legal Entity &amp; Metric Basis</th><th>Prior Date → Current Date</th><th>Prior vs Current Value</th><th>YoY Change (%)</th></tr></thead>
                  <tbody>
                    {dhist.compatible_annual_growth_pairs.map((g, idx) => (
                      <tr key={idx}>
                        <td>{g.legal_reporting_entity} <div className="muted-footnote">{g.debt_metric_basis} ({g.currency} {g.amount_unit_scale})</div></td>
                        <td>{g.prior_as_of_date} → {g.current_as_of_date} ({g.period_days_delta} days)</td>
                        <td>
                          {formatNullableNumber(g.prior_debt_value, { suffix: formatMonetaryUnit(g.currency, g.amount_unit_scale) })} →{" "}
                          {formatNullableNumber(g.current_debt_value, { suffix: formatMonetaryUnit(g.currency, g.amount_unit_scale) })}
                        </td>
                        <td><strong>{formatNullableNumber(g.yoy_pct_change, { suffix: "%" })}</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="muted-meta">No consecutive 350–380 day compatible annual debt growth pairs in v_compatible_annual_debt_growth_series for this operator.</p>
            )}
          </div>
        </div>
      )}

      {/* SECTION 5: GOVERNMENT FUNDING */}
      {activeSection === "govt-funding" && (
        <div>
          <GovernanceBanner
            title="Government Funding, NIC Deduplication & Sanction vs Actual Expenditure"
            notices={[
              ...(globalBudgets?.governance_notices || []),
              "NIC shared budget BUDGET-NIC-001 (INR 1,595 Cr) carries unique_budget_amount_counting_flag=1 only once across COMP-052, COMP-058, and COMP-072.",
              "Uttarakhand separates INR 40 Cr direct SDC allocation (BUDGET-UK-001A) from INR 25 Cr broader ITDA grant (BUDGET-UK-001B) = INR 65 Cr package.",
              "Puducherry BUDGET-PY-001 (INR 29.69 Cr historical 5-year sanction) retains actual_expenditure_status = UNAVAILABLE.",
            ]}
          />

          <div className="card" style={{ marginBottom: 16 }}>
            <h3>
              Deduplicated Unique Government Budgets (
              {globalBudgets
                ? `${classifyNumericDisplay(globalBudgets.unique_budgets_count, { decimals: 0, verifiedZero: true }).text} unique budgets across ${classifyNumericDisplay(globalBudgets.entity_budget_links_count, { decimals: 0, verifiedZero: true }).text} operator links`
                : "Loading budget totals..."}
              )
            </h3>
            {globalLoading && !globalBudgets ? (
              <LoadingState label="Loading government budget tables..." />
            ) : globalBudgets?.unique_government_budgets?.length ? (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Unique Budget ID</th>
                      <th>Authority &amp; Category</th>
                      <th>Fiscal Year &amp; Stage</th>
                      <th>Budget Amount (Native)</th>
                      <th>Actual Expenditure</th>
                      <th>Links / Counting Flag</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {globalBudgets.unique_government_budgets.map((b) => (
                      <tr key={b.unique_budget_id}>
                        <td><code>{b.unique_budget_id}</code><div className="muted-footnote">{b.parent_budget_group}</div></td>
                        <td><strong>{b.funding_authority}</strong><div className="muted-footnote">{b.budget_category}</div></td>
                        <td>{b.fiscal_year_and_stage}</td>
                        <td>
                          <strong>{formatNullableNumber(b.budget_amount_native, { suffix: formatMonetaryUnit(b.currency, b.amount_unit_scale) })}</strong>
                        </td>
                        <td><StatusBadge status={b.actual_expenditure_status} /></td>
                        <td>{b.linked_entities_count} entities • count flag = <strong>{b.counting_flag_sum}</strong></td>
                        <td><SourceLink sourceId={b.global_source_id} sourceUrl={b.source_url} evidenceGrade={b.evidence_grade} /></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <EmptyState message="Government budgets payload unavailable or empty." />
            )}
          </div>

          {detailBundle && comp && (
            <div className="card">
              <h3>Selected Operator Government Budget Links: {comp.canonical_company_name}</h3>
              {cgov?.government_budget_links?.length ? (
                <div className="table-scroll">
                  <table>
                    <thead><tr><th>Link ID</th><th>Unique Budget</th><th>Shared Flag</th><th>Counting Flag</th><th>Amount &amp; Actual Status</th><th>Source</th></tr></thead>
                    <tbody>
                      {cgov.government_budget_links.map((l) => (
                        <tr key={l.govt_link_id}>
                          <td><code>{l.govt_link_id}</code></td>
                          <td><code>{l.unique_budget_id}</code>: {l.funding_authority}</td>
                          <td>{String(l.shared_budget_flag)}</td>
                          <td><strong>{l.unique_budget_amount_counting_flag}</strong></td>
                          <td>
                            {formatNullableNumber(l.budget_amount_native, { suffix: formatMonetaryUnit(l.currency, l.amount_unit_scale) })}{" "}
                            <StatusBadge status={l.actual_expenditure_status} />
                          </td>
                          <td><SourceLink sourceId={l.global_source_id} sourceUrl={l.source_url} evidenceGrade={l.evidence_grade} /></td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <EmptyState message="Selected operator has no government budget links. Try COMP-052 (NIC Tripura) or inspect all unique budgets above." />
              )}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
