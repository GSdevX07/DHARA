import React, { useCallback, useEffect, useState } from "react";
import { EmptyState, ErrorRetryBox, LoadingState } from "./ResearchCommon";

const SUBTABS = [
  ["governance", "Governance & Populations"],
  ["entities", "India Canonical Entities"],
  ["spatial", "Spatial Coverage Guard"],
  ["groundwater", "CGWB Separated (NAT-I34)"],
  ["tariffs", "Tariffs & Emissions"],
  ["capacities", "Typed Capacities"],
  ["disclosures", "Disclosure Matrix"],
  ["documents", "Documents (NAT-I36)"],
];

async function fetchJson(url, signal) {
  const res = await fetch(url, { signal });
  if (!res.ok) {
    let msg = `HTTP ${res.status}`;
    try {
      const err = await res.json();
      if (err && err.detail) msg = `${msg}: ${err.detail}`;
    } catch {
      // keep status message
    }
    throw new Error(msg);
  }
  return res.json();
}

function fmtNum(val) {
  if (val === null || val === undefined || val === "") return "UNAVAILABLE";
  if (typeof val === "number" && Number.isFinite(val)) return val.toLocaleString();
  return String(val);
}

export default function NationalCandidatePreview() {
  const [subtab, setSubtab] = useState("governance");
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [reloadTick, setReloadTick] = useState(0);

  const [gov, setGov] = useState(null);
  const [data, setData] = useState(null);
  const [search, setSearch] = useState("");
  const [gwDataset, setGwDataset] = useState("summary");
  const [unitClass, setUnitClass] = useState("");
  const [dispClass, setDispClass] = useState("");
  const [energyKind, setEnergyKind] = useState("tariffs");
  const [proposedOnly, setProposedOnly] = useState(false);

  const retry = useCallback(() => setReloadTick((t) => t + 1), []);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    fetchJson("/api/v2/national/governance", ctrl.signal)
      .then((d) => setGov(d))
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message || "Failed to load governance metadata.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [reloadTick]);

  useEffect(() => {
    if (subtab === "governance") {
      setData(null);
      return undefined;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    setData(null);

    let url = "";
    const sp = new URLSearchParams();
    if (subtab === "entities") {
      sp.set("page", "1");
      sp.set("page_size", "25");
      if (proposedOnly) sp.set("proposed_operating_only", "true");
      if (search.trim()) sp.set("q", search.trim());
      url = `/api/v2/national/entities?${sp.toString()}`;
    } else if (subtab === "spatial") {
      url = "/api/v2/national/spatial?page=1&page_size=100";
    } else if (subtab === "groundwater") {
      sp.set("dataset", gwDataset);
      if (gwDataset !== "summary") {
        sp.set("page", "1");
        sp.set("page_size", "25");
        if (search.trim()) sp.set("q", search.trim());
      }
      url = `/api/v2/national/groundwater?${sp.toString()}`;
    } else if (subtab === "tariffs") {
      sp.set("page", "1");
      sp.set("page_size", "25");
      if (search.trim()) sp.set("q", search.trim());
      url = `/api/v2/national/${energyKind}?${sp.toString()}`;
    } else if (subtab === "capacities") {
      sp.set("page", "1");
      sp.set("page_size", "25");
      if (unitClass) sp.set("unit_class", unitClass);
      url = `/api/v2/national/capacities?${sp.toString()}`;
    } else if (subtab === "disclosures") {
      sp.set("page", "1");
      sp.set("page_size", "25");
      if (search.trim()) sp.set("scope_code", search.trim());
      url = `/api/v2/national/disclosure-matrix?${sp.toString()}`;
    } else if (subtab === "documents") {
      sp.set("page", "1");
      sp.set("page_size", "25");
      if (dispClass) sp.set("document_class", dispClass);
      if (search.trim()) sp.set("q", search.trim());
      url = `/api/v2/national/documents?${sp.toString()}`;
    }

    fetchJson(url, ctrl.signal)
      .then((d) => setData(d))
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message || "Failed to load candidate research endpoint.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });

    return () => ctrl.abort();
  }, [subtab, gwDataset, unitClass, dispClass, energyKind, proposedOnly, search, reloadTick]);

  const pop = gov?.population_reconciliation;
  const elig = gov?.operating_eligibility_summary;
  const spReg = gov?.spatial_coverage_registry;
  const meta = gov?.database_metadata;

  return (
    <div>
      <div className="card" style={{ marginBottom: 14, borderLeft: "4px solid #b45309" }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8 }}>
          <div>
            <h3 style={{ margin: 0, color: "var(--navy)" }}>
              Phase 15C V1.1 Production Candidate Preview (Read-Only /api/v2/national/*)
            </h3>
            <p className="muted-meta" style={{ margin: "4px 0 0" }}>
              Isolated development preview • actual_production_eligibility:{" "}
              <strong>{meta ? String(meta.actual_production_eligibility) : "loading"}</strong> •
              DB application_compatibility_status:{" "}
              <strong>{meta ? meta.application_compatibility_status : "loading"}</strong>
            </p>
          </div>
          <span
            style={{
              alignSelf: "center",
              background: "#fef3c7",
              color: "#92400e",
              padding: "4px 10px",
              borderRadius: 999,
              fontSize: "0.78rem",
              fontWeight: 600,
            }}
          >
            NOT PROMOTED TO LIVE DB
          </span>
        </div>

        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 12 }}>
          {SUBTABS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`research-pill-btn ${subtab === key ? "active" : ""}`}
              onClick={() => {
                setSubtab(key);
                setSearch("");
              }}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {error && <ErrorRetryBox message={error} onRetry={retry} />}
      {loading && <LoadingState label="Loading read-only Phase 15C V1.1 candidate data..." />}

      {!loading && !error && subtab === "governance" && gov && (
        <div className="card">
          <h4 style={{ marginTop: 0 }}>Authoritative Candidate Population Reconciliation</h4>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(185px, 1fr))", gap: 10, marginBottom: 14 }}>
            <KpiCard label="Global Historical (919)" value={fmtNum(pop?.global_historical_facilities_919)} note="508 frozen + 411 expanded" />
            <KpiCard label="India Canonical Entities" value={fmtNum(pop?.india_canonical_entities_654)} note="Academic HPC subset separate" />
            <KpiCard label="Proposed Operating (Global)" value={fmtNum(elig?.proposed_operating_global)} note={`India ${fmtNum(elig?.proposed_operating_india)} + Non-India ${fmtNum(elig?.proposed_operating_non_india)}`} />
            <KpiCard label="Academic HPC Hosts" value={fmtNum(pop?.academic_hpc_hosts_table)} note="Distinct from commercial DCs" />
            <KpiCard label="Atomic Organizations" value={fmtNum(pop?.atomic_organizations_retained)} note={`${fmtNum(pop?.retired_duplicate_organizations)} duplicates retired`} />
            <KpiCard label="Revenue Districts (v1.3)" value={fmtNum(pop?.legally_effective_revenue_districts)} note={`Out of ${fmtNum(pop?.administrative_district_records_total)} records`} />
            <KpiCard label="Immutable Controls" value={fmtNum(meta?.immutable_controls_total)} note={`Tables: ${fmtNum(pop?.candidate_tables_total)} • Views: ${fmtNum(pop?.candidate_views_total)}`} />
            <KpiCard label="Nearest-DC Coverage" value={spReg ? `${spReg.exact_nearest_dc_coverage_pct}%` : "UNAVAILABLE"} note={spReg?.nearest_dc_service_status || "UNAVAILABLE"} />
          </div>

          <div className="banner-warn" style={{ marginBottom: 12 }}>
            <strong>Governance Notices:</strong>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
              {(gov.governance_notices || []).map((n, i) => (
                <li key={i}>{n}</li>
              ))}
            </ul>
          </div>

          <p className="muted-meta" style={{ wordBreak: "break-all" }}>
            Candidate Version: <code>{meta?.candidate_version}</code> • H733:{" "}
            <code>{meta?.h733_sha256}</code>
          </p>
        </div>
      )}

      {!loading && !error && subtab === "entities" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <input
              type="text"
              placeholder="Search name, ID, district..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ padding: "6px 10px", minWidth: 240 }}
            />
            <label style={{ display: "flex", alignItems: "center", gap: 6, fontSize: "0.88rem" }}>
              <input
                type="checkbox"
                checked={proposedOnly}
                onChange={(e) => setProposedOnly(e.target.checked)}
              />
              Proposed operating only (184)
            </label>
            <span className="muted-meta">Total matching: {fmtNum(data.pagination?.total_items)}</span>
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          {(!data.items || data.items.length === 0) ? (
            <EmptyState message="No canonical entities match the current filter." />
          ) : (
            <SimpleTable
              columns={[
                "canonical_entity_id",
                "historical_facility_id",
                "entity_name",
                "jurisdiction_id",
                "primary_lifecycle_class",
                "proposed_additive_operating_flag",
                "coordinate_status",
                "exact_distance_calculation_eligibility",
              ]}
              rows={data.items}
            />
          )}
        </div>
      )}

      {!loading && !error && subtab === "spatial" && data && (
        <div className="card">
          <div className="banner-warn" style={{ marginBottom: 12 }}>
            <strong>{data.nearest_dc_service_status}:</strong>{" "}
            {data.coverage_registry?.governance_note} (Exact public markers:{" "}
            {fmtNum(data.coverage_registry?.exact_public_markers)}, Generalized:{" "}
            {fmtNum(data.coverage_registry?.generalized_public_markers)}, NULL geometry:{" "}
            {fmtNum(data.coverage_registry?.null_geometry_features)}). Restricted coordinates exposed:{" "}
            <strong>{String(data.restricted_coordinates_exposed)}</strong>.
          </div>
          <SimpleTable
            columns={[
              "canonical_entity_id",
              "jurisdiction_id",
              "entity_name",
              "coordinate_status",
              "generalized_geography_flag",
              "exact_distance_calculation_eligibility",
            ]}
            rows={data.public_safe_markers || []}
          />
        </div>
      )}

      {!loading && !error && subtab === "groundwater" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <select value={gwDataset} onChange={(e) => setGwDataset(e.target.value)} style={{ padding: "6px 8px" }}>
              <option value="summary">Summary (Separated Counts)</option>
              <option value="district_year">District-Year Observations (794)</option>
              <option value="statewide_year">Statewide-Year Observations (77)</option>
              <option value="retrieval_denominators">Retrieval Denominators (16)</option>
              <option value="assessment_units">Assessment Units (8)</option>
              <option value="unit_classifications">Unit Classifications (72)</option>
              <option value="historical_boundaries">Historical Boundaries (59)</option>
              <option value="water_quality">Water Quality Sampling (22)</option>
            </select>
            {gwDataset !== "summary" && (
              <input
                type="text"
                placeholder="Filter text..."
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                style={{ padding: "6px 10px" }}
              />
            )}
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          {gwDataset === "summary" ? (
            <SimpleTable columns={["table_name", "row_count"]} rows={data.summary || []} />
          ) : (
            <SimpleTable
              columns={data.items && data.items[0] ? Object.keys(data.items[0]) : []}
              rows={data.items || []}
            />
          )}
        </div>
      )}

      {!loading && !error && subtab === "tariffs" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <select value={energyKind} onChange={(e) => setEnergyKind(e.target.value)} style={{ padding: "6px 8px" }}>
              <option value="tariffs">Electricity Tariffs (341)</option>
              <option value="emissions">Generation &amp; Emissions (105 — NAT-I33)</option>
              <option value="water">Water &amp; Wastewater (361)</option>
              <option value="hardware">Hardware Observations (312)</option>
            </select>
            <input
              type="text"
              placeholder="Filter text..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ padding: "6px 10px" }}
            />
            <span className="muted-meta">Total matching: {fmtNum(data.pagination?.total_items)}</span>
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          <SimpleTable
            columns={data.items && data.items[0] ? Object.keys(data.items[0]).slice(0, 8) : []}
            rows={data.items || []}
          />
        </div>
      )}

      {!loading && !error && subtab === "capacities" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <select value={unitClass} onChange={(e) => setUnitClass(e.target.value)} style={{ padding: "6px 8px" }}>
              <option value="">All unit classes</option>
              <option value="MW">MW</option>
              <option value="kW">kW</option>
              <option value="Racks">Racks</option>
              <option value="SqFt">SqFt</option>
              <option value="FLOPS_HPC">FLOPS_HPC</option>
              <option value="Non_Numeric_Text_Note">Non_Numeric_Text_Note</option>
            </select>
            <span className="muted-meta">Total matching: {fmtNum(data.pagination?.total_items)}</span>
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          <SimpleTable
            columns={["capacity_obs_id", "canonical_entity_id", "jurisdiction_id", "unit_class", "numeric_quantity", "raw_text"]}
            rows={data.items || []}
          />
        </div>
      )}

      {!loading && !error && subtab === "disclosures" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <input
              type="text"
              placeholder="Scope code (e.g. INDIA_36, GLOBAL_43, JUR-IN-14)"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ padding: "6px 10px", minWidth: 280 }}
            />
            <span className="muted-meta">Total matching: {fmtNum(data.pagination?.total_items)}</span>
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          <SimpleTable
            columns={["scope_code", "cohort_name", "metric_id", "eligible_denominator", "disclosed_numerator", "disclosure_rate_pct", "availability_status"]}
            rows={data.items || []}
          />
        </div>
      )}

      {!loading && !error && subtab === "documents" && data && (
        <div className="card">
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 10 }}>
            {Object.entries(data.verification_disposition_summary || {}).map(([k, v]) => (
              <span key={k} style={{ background: "#f1f5f9", padding: "3px 8px", borderRadius: 6, fontSize: "0.78rem" }}>
                <strong>{k}</strong>: {fmtNum(v)}
              </span>
            ))}
          </div>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", alignItems: "center", marginBottom: 10 }}>
            <select value={dispClass} onChange={(e) => setDispClass(e.target.value)} style={{ padding: "6px 8px" }}>
              <option value="">All canonical document classes</option>
              <option value="VERIFIED_ONLINE_DOCUMENT">VERIFIED_ONLINE_DOCUMENT</option>
              <option value="VERIFIED_OFFLINE_PRIMARY_DOCUMENT">VERIFIED_OFFLINE_PRIMARY_DOCUMENT</option>
            </select>
            <input
              type="text"
              placeholder="Search title or URL..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ padding: "6px 10px" }}
            />
            <span className="muted-meta">Total matching: {fmtNum(data.pagination?.total_items)}</span>
          </div>
          <p className="muted-meta" style={{ marginTop: 0 }}>{data.notice}</p>
          <SimpleTable columns={["document_id", "document_title", "document_class", "normalized_url"]} rows={data.items || []} />
        </div>
      )}
    </div>
  );
}

function KpiCard({ label, value, note }) {
  return (
    <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 8, padding: 10 }}>
      <div style={{ fontSize: "0.76rem", color: "#475569" }}>{label}</div>
      <div style={{ fontSize: "1.25rem", fontWeight: 700, color: "#0f172a", margin: "2px 0" }}>{value}</div>
      <div style={{ fontSize: "0.72rem", color: "#64748b" }}>{note}</div>
    </div>
  );
}

function SimpleTable({ columns, rows }) {
  if (!columns || columns.length === 0 || !rows || rows.length === 0) {
    return <EmptyState message="No records available." />;
  }
  return (
    <div style={{ overflowX: "auto" }}>
      <table className="data-table">
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c}>{c}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, idx) => (
            <tr key={idx}>
              {columns.map((c) => (
                <td key={c} style={{ maxWidth: 320, wordBreak: "break-word" }}>
                  {r[c] === null || r[c] === undefined ? <span className="muted-meta">NULL</span> : String(r[c])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
