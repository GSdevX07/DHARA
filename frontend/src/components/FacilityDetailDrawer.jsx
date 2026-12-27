import React, { useEffect, useState } from "react";

const TABS = [
  ["overview", "OVERVIEW"],
  ["infrastructure", "INFRASTRUCTURE"],
  ["electricity", "ELECTRICITY & CARBON"],
  ["water", "WATER & ENVIRONMENT"],
  ["financial", "FINANCIAL & CORPORATE"],
  ["sources", "SOURCES & VERIFICATION"],
];

function disp(v, suffix = "") {
  if (v === null || v === undefined || v === "") return "Data unavailable";
  return `${v}${suffix}`;
}

function ScopeTag({ label }) {
  const palette = {
    FACILITY: ["#dcfce7", "#166534"],
    DISTRICT: ["#dbeafe", "#1e40af"],
    STATE: ["#fef3c7", "#92400e"],
    COMPANY: ["#ede9fe", "#5b21b6"],
    NATIONAL: ["#f1f5f9", "#334155"],
  };
  const [bg, fg] = palette[label] || palette.NATIONAL;
  return (
    <span style={{ background: bg, color: fg, fontSize: "0.66rem", fontWeight: 700, padding: "1px 6px", borderRadius: 4, marginLeft: 6 }}>
      {label}
    </span>
  );
}

function FieldGrid({ items }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(185px, 1fr))", gap: 8, marginBottom: 12 }}>
      {items.map(([k, v]) => (
        <div key={k} style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "6px 8px" }}>
          <div style={{ fontSize: "0.68rem", color: "#64748b" }}>{k}</div>
          <div style={{ fontSize: "0.8rem", color: v === "Data unavailable" ? "#94a3b8" : "#0f172a", fontWeight: v === "Data unavailable" ? 400 : 600, wordBreak: "break-word" }}>
            {v}
          </div>
        </div>
      ))}
    </div>
  );
}

function DataTable({ rows, emptyMsg = "Data unavailable", maxCols = 6 }) {
  if (!rows || rows.length === 0) {
    return <p style={{ fontSize: "0.78rem", color: "#94a3b8", margin: "4px 0 12px" }}>{emptyMsg}</p>;
  }
  const cols = Object.keys(rows[0]).filter((c) => c !== "global_source_id" && c !== "raw_state_json").slice(0, maxCols);
  return (
    <div style={{ overflowX: "auto", marginBottom: 12, border: "1px solid #e2e8f0", borderRadius: 6 }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.74rem" }}>
        <thead>
          <tr style={{ background: "#f1f5f9" }}>
            {cols.map((c) => (
              <th key={c} style={{ textAlign: "left", padding: "5px 6px", borderBottom: "1px solid #cbd5e1", whiteSpace: "nowrap" }}>
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} style={{ borderBottom: "1px solid #f1f5f9" }}>
              {cols.map((c) => {
                const v = r[c];
                return (
                  <td key={c} style={{ padding: "4px 6px", maxWidth: 200, wordBreak: "break-word" }}>
                    {v === null || v === undefined || v === "" ? (
                      <span style={{ color: "#94a3b8" }}>Data unavailable</span>
                    ) : String(v).startsWith("http") ? (
                      <a href={String(v)} target="_blank" rel="noreferrer" style={{ color: "#0369a1" }}>Link</a>
                    ) : (
                      String(v)
                    )}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function FacilityDetailDrawer({ detail, loading, error, onClose, onZoomTo, initialTab = "overview" }) {
  const [tab, setTab] = useState(initialTab);

  useEffect(() => {
    setTab(initialTab || "overview");
  }, [detail?.overview?.canonical_entity_id, initialTab]);

  if (!loading && !error && !detail) return null;

  const ov = detail?.overview || {};
  const inf = detail?.infrastructure || {};
  const elec = detail?.electricity_and_carbon || {};
  const wat = detail?.water_and_environment || {};
  const fin = detail?.financial_and_corporate || {};
  const src = detail?.sources_and_verification || {};

  return (
    <aside
      role="dialog"
      aria-label="Facility Research Details Drawer"
      style={{
        position: "fixed",
        top: 0,
        right: 0,
        bottom: 0,
        width: "min(560px, 96vw)",
        background: "#ffffff",
        boxShadow: "-8px 0 30px rgba(15,23,42,0.28)",
        zIndex: 3000,
        display: "flex",
        flexDirection: "column",
        borderLeft: "2px solid #0f172a",
      }}
    >
      {/* Header */}
      <div style={{ padding: "12px 14px", background: "#0f172a", color: "#fff", display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10 }}>
        <div style={{ minWidth: 0 }}>
          <div style={{ fontSize: "0.7rem", color: "#94a3b8", letterSpacing: 0.4 }}>
            {ov.canonical_entity_id || "—"} • {ov.historical_facility_id || "—"} • Grade: {disp(ov.evidence_grade)}
          </div>
          <h3 style={{ margin: "3px 0 2px", fontSize: "0.98rem", color: "#fff", wordBreak: "break-word" }}>
            {loading ? "Loading V2 facility research profile..." : disp(ov.entity_name)}
          </h3>
          {!loading && ov.state_ut && (
            <div style={{ fontSize: "0.74rem", color: "#cbd5e1" }}>
              {ov.state_ut} • {disp(ov.district)} • {disp(ov.operational_status)}
            </div>
          )}
        </div>
        <div style={{ display: "flex", gap: 6, flexShrink: 0 }}>
          {ov.display_lat != null && ov.display_lon != null && onZoomTo && (
            <button
              type="button"
              onClick={() => onZoomTo(ov.display_lat, ov.display_lon)}
              style={{ background: "#0d9488", color: "#fff", border: "none", borderRadius: 4, padding: "4px 9px", fontSize: "0.74rem", cursor: "pointer" }}
            >
              Zoom
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Close Facility Detail Drawer"
            style={{ background: "#334155", color: "#fff", border: "none", borderRadius: 4, padding: "4px 10px", fontSize: "0.8rem", cursor: "pointer" }}
          >
            ✕
          </button>
        </div>
      </div>

      {/* 6 Tab Bar */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 4, padding: "8px 10px", background: "#f8fafc", borderBottom: "1px solid #cbd5e1" }}>
        {TABS.map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            data-testid={`drawer-tab-${k}`}
            onClick={() => setTab(k)}
            style={{
              padding: "4px 8px",
              borderRadius: 4,
              border: tab === k ? "1px solid #0f172a" : "1px solid #cbd5e1",
              background: tab === k ? "#0f172a" : "#ffffff",
              color: tab === k ? "#ffffff" : "#334155",
              fontSize: "0.68rem",
              fontWeight: 700,
              cursor: "pointer",
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      {/* Scrollable Body */}
      <div style={{ flex: 1, overflowY: "auto", padding: "12px 14px" }}>
        {loading && <p style={{ color: "#64748b", fontSize: "0.85rem" }}>Fetching complete V2 record across all 6 research domains...</p>}
        {error && <div className="banner-err">Error loading facility details: {error}</div>}

        {!loading && !error && detail && tab === "overview" && (
          <div>
            <h4 style={{ marginTop: 0, fontSize: "0.86rem" }}>Identity &amp; Location<ScopeTag label="FACILITY" /></h4>
            <FieldGrid
              items={[
                ["Data Center Name", disp(ov.entity_name)],
                ["Facility ID (Hist)", disp(ov.historical_facility_id)],
                ["Canonical Entity ID", disp(ov.canonical_entity_id)],
                ["Operator", disp(ov.operator)],
                ["Parent Company", disp(ov.parent_company)],
                ["Ownership Structure", disp(ov.ownership_structure)],
                ["Facility Type", disp(ov.facility_type)],
                ["Operational Status", disp(ov.operational_status)],
                ["Proposed Operating Flag", ov.proposed_operating_flag === 1 ? "Yes (Proposal)" : "No"],
                ["Commissioning Year", disp(ov.commissioning_year)],
                ["Evidence Grade", disp(ov.evidence_grade)],
                ["State / UT", disp(ov.state_ut)],
                ["District", disp(ov.district)],
                ["City / Locality", disp(ov.city)],
                ["Authorized Public Address", disp(ov.authorized_public_address)],
                ["Display Coordinates", ov.display_lat != null && ov.display_lon != null ? `${ov.display_lat}, ${ov.display_lon}` : "Data unavailable (Inventory-Only)"],
                ["Coordinate Precision", disp(ov.coordinate_precision)],
                ["Location Category", disp(ov.location_category)],
                ["Exact Distance Eligible", ov.exact_distance_eligible === 1 ? "Yes (IN-MH-039)" : "No (Prohibited)"],
                ["Verification Confidence", disp(ov.verification_confidence)],
                ["Location Basis", disp(ov.location_basis)],
                ["Production Eligibility", "NULL (Unapproved Research Candidate)"],
              ]}
            />
          </div>
        )}

        {!loading && !error && detail && tab === "infrastructure" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{inf.scope_note}</p>
            <FieldGrid
              items={[
                ["Frozen Disclosed IT Load (MW)", disp(inf.frozen_it_load_mw, " MW")],
                ["Commissioned / Operational IT", "Data unavailable unless listed below"],
                ["Planned / Rack / Server Count", `${(inf.typed_capacity_observations?.length || 0)} capacity / ${(inf.hardware_gpu_tpu_racks?.length || 0) + (inf.atomic_hardware_observations?.length || 0)} hardware rows`],
              ]}
            />
            <h4 style={{ fontSize: "0.84rem" }}>Typed Capacity Observations<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={inf.typed_capacity_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>GPU / Accelerator / Rack Disclosures<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={inf.hardware_gpu_tpu_racks} />
            <h4 style={{ fontSize: "0.84rem" }}>Atomic Hardware &amp; Compute Systems<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={inf.atomic_hardware_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>Cooling Technology &amp; Water Sources<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={inf.cooling_and_water_sources} />
            <h4 style={{ fontSize: "0.84rem" }}>Academic HPC Links (Non-Additive)<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={inf.academic_hpc_links} />
          </div>
        )}

        {!loading && !error && detail && tab === "electricity" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{elec.scope_note}</p>
            <h4 style={{ fontSize: "0.84rem" }}>Facility Electricity Observations<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={elec.facility_electricity_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>Facility PUE &amp; Carbon<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={elec.facility_pue_and_carbon} />
            <h4 style={{ fontSize: "0.84rem" }}>Renewable Energy Disclosures<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={elec.facility_renewable_disclosures} />
            <h4 style={{ fontSize: "0.84rem" }}>Applicable State Electricity Tariffs<ScopeTag label="STATE" /></h4>
            <DataTable rows={elec.state_electricity_tariffs} />
            <h4 style={{ fontSize: "0.84rem" }}>State Generation &amp; Emission Factors (NAT-I33)<ScopeTag label="STATE" /></h4>
            <DataTable rows={elec.state_generation_and_emissions} />
          </div>
        )}

        {!loading && !error && detail && tab === "water" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{wat.scope_note}</p>
            <h4 style={{ fontSize: "0.84rem" }}>Facility Water &amp; WUE Observations<ScopeTag label="FACILITY" /></h4>
            <DataTable rows={wat.facility_water_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>CGWB District Groundwater (NAT-I34)<ScopeTag label="DISTRICT" /></h4>
            <DataTable rows={wat.cgwb_district_year_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>CGWB Statewide Groundwater Context<ScopeTag label="STATE" /></h4>
            <DataTable rows={wat.cgwb_statewide_year_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>Water Quality Samples<ScopeTag label="STATE" /></h4>
            <DataTable rows={wat.water_quality_samples} />
            <h4 style={{ fontSize: "0.84rem" }}>State Water &amp; Wastewater<ScopeTag label="STATE" /></h4>
            <DataTable rows={wat.state_water_wastewater} />
            <h4 style={{ fontSize: "0.84rem" }}>IMD Climate &amp; Rainfall<ScopeTag label="STATE" /></h4>
            <DataTable rows={wat.imd_climate_observations} />
            <h4 style={{ fontSize: "0.84rem" }}>Environmental Regulations<ScopeTag label="STATE" /></h4>
            <DataTable rows={wat.environmental_regulations} />
          </div>
        )}

        {!loading && !error && detail && tab === "financial" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{fin.scope_note}</p>
            <h4 style={{ fontSize: "0.84rem" }}>Corporate Identity &amp; Ownership<ScopeTag label="COMPANY" /></h4>
            <FieldGrid
              items={[
                ["Canonical Company", disp(fin.canonical_company?.canonical_company_name)],
                ["Operating Legal Entity", disp(fin.canonical_company?.operating_entity_legal_name)],
                ["Ultimate Parent", disp(fin.canonical_company?.ultimate_parent_name)],
                ["HQ Country", disp(fin.canonical_company?.hq_country)],
                ["Ownership Type", disp(fin.corporate_ownership?.ownership_structure_type)],
                ["Listing Status", disp(fin.corporate_ownership?.public_listing_status)],
              ]}
            />
            <h4 style={{ fontSize: "0.84rem" }}>Company Financial Performance<ScopeTag label="COMPANY" /></h4>
            <DataTable rows={fin.company_financial_performance} />
            <h4 style={{ fontSize: "0.84rem" }}>CapEx / OpEx / Utility Expenditure<ScopeTag label="COMPANY" /></h4>
            <DataTable rows={fin.company_capex_opex_utility} />
            <h4 style={{ fontSize: "0.84rem" }}>Company Debt Summary<ScopeTag label="COMPANY" /></h4>
            <DataTable rows={fin.company_debt_summary} />
            <h4 style={{ fontSize: "0.84rem" }}>State Financing &amp; Project Costs<ScopeTag label="STATE" /></h4>
            <DataTable rows={fin.state_financing_and_debt} />
            <h4 style={{ fontSize: "0.84rem" }}>State Budgets &amp; Schemes (Umbrella)<ScopeTag label="STATE" /></h4>
            <DataTable rows={fin.state_budgets_and_schemes} />
            <h4 style={{ fontSize: "0.84rem" }}>Policies &amp; Incentives<ScopeTag label="STATE" /></h4>
            <DataTable rows={fin.state_policies_and_incentives} />
          </div>
        )}

        {!loading && !error && detail && tab === "sources" && (
          <div>
            <FieldGrid
              items={[
                ["V2 Transition Category", disp(src.transition_category)],
                ["Mapped in V1?", src.was_mapped_in_v1 === 1 ? "Yes" : "No (Recovered/Added in V2)"],
                ["Verification Confidence", disp(src.verification_confidence)],
                ["Location Category", disp(src.location_category)],
                ["Coordinate Precision", disp(src.coordinate_precision)],
                ["Source Workbook", disp(src.source_workbook_metadata?.filename)],
                ["Sheet / Row", `${disp(src.sheet)} / ${disp(src.source_row)}`],
                ["Production Eligibility", "NULL (Locked)"],
              ]}
            />
            <h4 style={{ fontSize: "0.84rem" }}>Location Evidence &amp; Conflicts</h4>
            <p style={{ fontSize: "0.78rem", color: "#334155", marginTop: 2 }}>
              <strong>Evidence Summary:</strong> {disp(src.location_evidence_summary)}<br />
              <strong>Conflicting Evidence:</strong> {disp(src.conflicting_evidence)}<br />
              <strong>Review Note:</strong> {disp(src.review_note)}
            </p>
            <h4 style={{ fontSize: "0.84rem" }}>Verified Web Sources (Phase 16C V2)</h4>
            <DataTable rows={src.map_web_sources_v2} maxCols={7} />
            <h4 style={{ fontSize: "0.84rem" }}>Direct Source Links</h4>
            <div style={{ display: "flex", flexDirection: "column", gap: 4, fontSize: "0.8rem" }}>
              {src.primary_web_url ? <a href={src.primary_web_url} target="_blank" rel="noreferrer">{src.primary_web_url}</a> : <span style={{ color: "#94a3b8" }}>Primary web URL: Data unavailable</span>}
              {src.area_url && <a href={src.area_url} target="_blank" rel="noreferrer">Area reference: {src.area_url}</a>}
              {src.source_url && <a href={src.source_url} target="_blank" rel="noreferrer">Archive source: {src.source_url}</a>}
              {src.source_workbook_metadata?.drive_url && (
                <a href={src.source_workbook_metadata.drive_url} target="_blank" rel="noreferrer">
                  Source workbook (Drive): {src.source_workbook_metadata.filename}
                </a>
              )}
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
