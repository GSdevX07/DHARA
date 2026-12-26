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
  SourceLink,
  formatNullableNumber,
} from "./ResearchCommon";

const MISSING_TAXONOMY = [
  ["UNAVAILABLE", "Genuine non-disclosure in public/verified sources — never displayed as 0."],
  ["VERIFIED_ZERO", "Confirmed 0.0 (e.g. RailTel conventional borrowings = 0.0 INR; Lakshadweep 0 DCs)."],
  ["PARTIAL", "Disclosed only for a subset of entities, fiscal periods, or balance components."],
  ["HISTORICAL", "Valid prior-year or historical snapshot; superseded or unconfirmed for current year."],
  ["CALCULATED", "Derived directly via verifiable accounting formula (e.g. Digital Realty Calculated EBITDA)."],
  ["ADJUSTED", "Issuer-adjusted non-GAAP metric (e.g. Adjusted EBITDA, NPI, Rating Agency PBILDT)."],
  ["REPORTED", "Directly stated in audited filings or official operator reports."],
  ["DESIGN_OR_TARGET", "Design/permitted engineering ceiling — NOT measured operational utilization."],
  ["SPECIFICATION_ONLY", "Hardware/rack technical spec — NEVER converted to synthetic electricity kWh."],
];

export default function TransparencyGovernanceSection({ activeSection, onSelectFacility, onSelectCompany }) {
  const [availFilters, setAvailFilters] = useState({
    entity_level: "",
    availability_status: "",
    page: 1,
    page_size: 25,
  });
  const [availResp, setAvailResp] = useState(null);
  const [limitations, setLimitations] = useState(null);

  const [srcFilters, setSrcFilters] = useState({
    evidence_grade: "",
    publisher: "",
    research_phase: "",
    search: "",
    page: 1,
    page_size: 25,
  });
  const [srcResp, setSrcResp] = useState(null);
  const [methodology, setMethodology] = useState(null);

  // Source detail sub-panel state (isolated error & loading)
  const [selectedSource, setSelectedSource] = useState(null);
  const [sourceLoading, setSourceLoading] = useState(false);
  const [sourceError, setSourceError] = useState(null);

  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);

    if (activeSection === "availability") {
      Promise.all([
        researchApi.listDataAvailability(
          {
            entity_level: availFilters.entity_level || undefined,
            availability_status: availFilters.availability_status || undefined,
            page: availFilters.page,
            page_size: availFilters.page_size,
          },
          { signal: ctrl.signal }
        ),
        researchApi.getLimitations({ signal: ctrl.signal }),
      ])
        .then(([av, lim]) => {
          if (mySeq !== reqSeq.current) return;
          setAvailResp(av);
          setLimitations(lim);
          setLoading(false);
        })
        .catch((err) => {
          if (err.name !== "AbortError" && mySeq === reqSeq.current) {
            setError(err);
            setLoading(false);
          }
        });
    } else {
      Promise.all([
        researchApi.listSources(
          {
            evidence_grade: srcFilters.evidence_grade || undefined,
            publisher: srcFilters.publisher.trim() || undefined,
            research_phase: srcFilters.research_phase.trim() || undefined,
            search: srcFilters.search.trim() || undefined,
            page: srcFilters.page,
            page_size: srcFilters.page_size,
          },
          { signal: ctrl.signal }
        ),
        researchApi.getMethodology({ signal: ctrl.signal }),
      ])
        .then(([srcs, meth]) => {
          if (mySeq !== reqSeq.current) return;
          setSrcResp(srcs);
          setMethodology(meth);
          setLoading(false);
        })
        .catch((err) => {
          if (err.name !== "AbortError" && mySeq === reqSeq.current) {
            setError(err);
            setLoading(false);
          }
        });
    }
    return () => ctrl.abort();
  }, [activeSection, availFilters, srcFilters, reloadKey]);

  const inspectSource = (sourceId) => {
    setSourceLoading(true);
    setSourceError(null);
    researchApi
      .getSourceDetail(sourceId)
      .then((res) => {
        setSelectedSource(res);
        setSourceLoading(false);
      })
      .catch((err) => {
        setSourceError(err);
        setSourceLoading(false);
      });
  };

  if (activeSection === "availability") {
    const availTotal = availResp?.pagination?.total_items;
    const govRulesTotal = limitations?.total_governance_rules;

    return (
      <div>
        {error && (
          <>
            <ErrorRetryBox error={error} contextLabel="Availability & Limits Request Failed" onRetry={() => setReloadKey((k) => k + 1)} />
            <StaleDataWarning visible={Boolean(availResp || limitations)} onRetry={() => setReloadKey((k) => k + 1)} />
          </>
        )}

        <GovernanceBanner
          title="Missing-Data Semantics & Non-Fabrication Rules"
          notices={
            availResp?.governance_notices || [
              "Unavailable values strictly remain UNAVAILABLE / JSON null and are NEVER displayed as 0.",
              "Nine-code research classification preserves Verified Zero separately from Non-Disclosed.",
            ]
          }
        />

        <div className="grid-2" style={{ marginBottom: 16 }}>
          <div className="card">
            <h3>Nine-Code Research Classification &amp; Availability Taxonomy</h3>
            <div className="table-scroll" style={{ maxHeight: 330 }}>
              <table>
                <thead><tr><th>Code</th><th>Scientific Meaning</th></tr></thead>
                <tbody>
                  {MISSING_TAXONOMY.map(([code, desc]) => (
                    <tr key={code}>
                      <td><StatusBadge status={code} /></td>
                      <td className="muted-footnote">{desc}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="card">
            <h3>
              Accepted Research Governance Rules (
              {govRulesTotal !== undefined ? `${govRulesTotal} Rules` : "Loading..."}{" "}
              {limitations?.research_version ? `— ${limitations.research_version}` : ""})
            </h3>
            {limitations?.rules ? (
              <div className="table-scroll" style={{ maxHeight: 330 }}>
                <table>
                  <thead><tr><th>Rule</th><th>Topic &amp; Constraint</th></tr></thead>
                  <tbody>
                    {limitations.rules.map((r) => (
                      <tr key={r.id}>
                        <td><code>{r.id}</code></td>
                        <td>
                          <strong>{r.topic}</strong>
                          <div className="muted-footnote">{r.rule}</div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : loading ? (
              <LoadingState label="Loading governance rules..." />
            ) : (
              <EmptyState message="Governance rules unavailable." />
            )}
          </div>
        </div>

        <div className="card">
          <h3>
            Data Availability Matrix ({availTotal !== undefined ? `${availTotal.toLocaleString("en-US")} audit rows` : "Loading count..."})
          </h3>
          <div className="research-filter-grid">
            <div>
              <label className="filter-label" htmlFor="avail-level">Entity Level</label>
              <select
                id="avail-level"
                className="select"
                value={availFilters.entity_level}
                onChange={(e) => setAvailFilters((p) => ({ ...p, entity_level: e.target.value, page: 1 }))}
              >
                <option value="">All Levels</option>
                <option value="FACILITY">Facility</option>
                <option value="COMPANY">Company</option>
              </select>
            </div>
            <div>
              <label className="filter-label" htmlFor="avail-status">Availability Status</label>
              <select
                id="avail-status"
                className="select"
                value={availFilters.availability_status}
                onChange={(e) => setAvailFilters((p) => ({ ...p, availability_status: e.target.value, page: 1 }))}
              >
                <option value="">All Statuses</option>
                <option value="REPORTED">Reported</option>
                <option value="PARTIAL">Partial</option>
                <option value="HISTORICAL">Historical</option>
                <option value="VERIFIED_ZERO">Verified Zero</option>
                <option value="UNAVAILABLE">Unavailable</option>
              </select>
            </div>
          </div>

          {loading && !availResp ? (
            <LoadingState label="Querying data_availability_audit..." />
          ) : !availResp?.items?.length ? (
            <EmptyState />
          ) : (
            <>
              <div className="table-scroll">
                <table>
                  <thead><tr><th>Audit ID</th><th>Level</th><th>Facility / Company</th><th>Domain Metric Group</th><th>Status</th><th>UI Badge Text</th></tr></thead>
                  <tbody>
                    {availResp.items.map((a) => (
                      <tr key={a.audit_row_id}>
                        <td><code>{a.audit_row_id}</code></td>
                        <td>{a.entity_level}</td>
                        <td>
                          {a.facility_id && onSelectFacility ? (
                            <button type="button" className="btn-link" onClick={() => onSelectFacility(a.facility_id)}>
                              {a.facility_id}
                            </button>
                          ) : null}{" "}
                          {a.canonical_company_id && onSelectCompany ? (
                            <button type="button" className="btn-link" onClick={() => onSelectCompany(a.canonical_company_id)}>
                              {a.canonical_company_id}
                            </button>
                          ) : null}
                        </td>
                        <td>{a.domain_metric_group}</td>
                        <td><StatusBadge status={a.availability_status} /></td>
                        <td className="muted-footnote">{a.ui_display_badge}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <PaginationControls
                pagination={availResp.pagination}
                onPageChange={(newPage) => setAvailFilters((p) => ({ ...p, page: newPage }))}
              />
            </>
          )}
        </div>
      </div>
    );
  }

  const arch = methodology?.platform_database_architecture;
  const conv = methodology?.endpoint_conventions;
  const totalSources = srcResp?.pagination?.total_items;

  return (
    <div>
      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel="Sources & Methodology Request Failed" onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning visible={Boolean(srcResp || methodology)} onRetry={() => setReloadKey((k) => k + 1)} />
        </>
      )}

      <GovernanceBanner
        title="Global Source Provenance & Architecture Methodology"
        notices={srcResp?.governance_notices || ["Only verified global_sources database rows are returned; missing citations are never fabricated."]}
      />

      {arch && (
        <div className="card" style={{ marginBottom: 16 }}>
          <h3>Database Architecture &amp; Read-Only Research Conventions</h3>
          <div className="grid-2">
            <div className="subcard">
              <div>
                <strong>Total User Tables:</strong>{" "}
                {formatNullableNumber(arch.total_user_tables, { decimals: 0 })} (
                {formatNullableNumber(arch.legacy_and_environmental_tables, { decimals: 0 })} legacy/env +{" "}
                {formatNullableNumber(arch.integrated_research_tables, { decimals: 0 })} research)
              </div>
              <div><strong>Migration Phase:</strong> <code>{arch.migration_phase}</code></div>
              <div><strong>Authoritative Baseline:</strong> <code>{arch.source_baseline}</code></div>
              <div style={{ marginTop: 6 }}>
                <strong>Six Authoritative Governance Views:</strong>
                <ul style={{ margin: "4px 0 0", paddingLeft: 18, fontSize: "0.82rem" }}>
                  {(arch.governance_views || []).map((v) => <li key={v}><code>{v}</code></li>)}
                </ul>
              </div>
            </div>
            <div className="subcard">
              <div><strong>Read-Only Enforcement:</strong> <code>{conv?.read_only_enforcement}</code></div>
              <div><strong>Pagination:</strong> {conv?.pagination}</div>
              <div><strong>Null Semantics:</strong> {conv?.null_semantics}</div>
              <div><strong>Geography Separation:</strong> {conv?.geography_separation}</div>
              <div><strong>Frozen v4 Preservation:</strong> {conv?.frozen_v4_isolation}</div>
            </div>
          </div>
        </div>
      )}

      {sourceError && (
        <ErrorRetryBox
          error={sourceError}
          contextLabel="Source Citation Detail Request Failed"
          onRetry={() => setSourceError(null)}
        />
      )}
      {sourceLoading && <LoadingState label="Loading source citations..." />}

      {selectedSource && !sourceLoading && (
        <div className="card" style={{ marginBottom: 16, borderColor: "var(--info)" }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
            <h3 style={{ margin: 0 }}>
              Source Provenance Detail: <code>{selectedSource.source?.global_source_id}</code>
            </h3>
            <button type="button" className="btn-secondary" onClick={() => setSelectedSource(null)}>
              Close
            </button>
          </div>
          <p className="muted-meta" style={{ marginTop: 6 }}>
            <strong>{selectedSource.source?.source_title}</strong> • {selectedSource.source?.publisher_or_authority} •{" "}
            <SourceLink
              sourceId={selectedSource.source?.global_source_id}
              sourceUrl={selectedSource.source?.source_url}
              evidenceGrade={selectedSource.source?.evidence_grade}
            />
          </p>
          <div className="muted-footnote">
            Phase Citations ({selectedSource.phase_citations_count}):{" "}
            {(selectedSource.phase_citations || []).map((c) => `${c.research_phase} / ${c.original_source_id} (${c.source_workbook_name})`).join(" • ")}
          </div>
        </div>
      )}

      <div className="card">
        <h3>
          Registered Global Sources (
          {totalSources !== undefined ? `${totalSources.toLocaleString("en-US")} verified sources` : "Loading count..."})
        </h3>
        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="src-search">Search Title / Publisher / URL</label>
            <input
              id="src-search"
              className="input"
              placeholder="e.g. Digital Realty, Keppel, CEA, Google"
              value={srcFilters.search}
              onChange={(e) => setSrcFilters((p) => ({ ...p, search: e.target.value, page: 1 }))}
            />
          </div>
          <div>
            <label className="filter-label" htmlFor="src-grade">Evidence Grade</label>
            <select
              id="src-grade"
              className="select"
              value={srcFilters.evidence_grade}
              onChange={(e) => setSrcFilters((p) => ({ ...p, evidence_grade: e.target.value, page: 1 }))}
            >
              <option value="">All Grades</option>
              <option value="A">Grade A (Primary Official)</option>
              <option value="B">Grade B (Reputable Secondary / Technical)</option>
              <option value="C">Grade C (Candidate / Preliminary)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="src-phase">Research Phase Filter</label>
            <input
              id="src-phase"
              className="input"
              placeholder="e.g. 10A, 10C, 11B, 12B"
              value={srcFilters.research_phase}
              onChange={(e) => setSrcFilters((p) => ({ ...p, research_phase: e.target.value, page: 1 }))}
            />
          </div>
        </div>

        {loading && !srcResp ? (
          <LoadingState label="Querying registered global_sources..." />
        ) : !srcResp?.items?.length ? (
          <EmptyState suggestion="Clear search or evidence grade filter." />
        ) : (
          <>
            <div className="table-scroll">
              <table>
                <thead><tr><th>Global Source ID</th><th>Publisher / Title</th><th>Grade &amp; Verified Date</th><th>Citations</th><th>Direct Link &amp; Detail</th></tr></thead>
                <tbody>
                  {srcResp.items.map((s) => (
                    <tr key={s.global_source_id}>
                      <td><code>{s.global_source_id}</code></td>
                      <td>
                        <strong>{s.publisher_or_authority}</strong>
                        <div className="muted-footnote">{s.source_title}</div>
                      </td>
                      <td>
                        <StatusBadge status={`Grade ${s.evidence_grade}`} />
                        <div className="muted-footnote">Verified: {s.verified_as_of_date}</div>
                      </td>
                      <td>{formatNullableNumber(s.citations_count, { decimals: 0, verifiedZero: true })}</td>
                      <td>
                        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
                          <SourceLink sourceId={null} sourceUrl={s.normalized_url} />
                          <button type="button" className="btn-secondary" onClick={() => inspectSource(s.global_source_id)}>
                            Citations
                          </button>
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <PaginationControls
              pagination={srcResp.pagination}
              onPageChange={(newPage) => setSrcFilters((p) => ({ ...p, page: newPage }))}
            />
          </>
        )}
      </div>
    </div>
  );
}
