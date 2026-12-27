import React, { useEffect, useState } from "react";

const TABS = [
  ["overview", "OVERVIEW"],
  ["infrastructure", "INFRASTRUCTURE"],
  ["electricity", "ELECTRICITY & CARBON"],
  ["water", "WATER & ENVIRONMENT"],
  ["financial", "FINANCIAL & CORPORATE"],
  ["sources", "SOURCES & VERIFICATION"],
];

const STATUS_META = {
  REPORTED_MEASURED: { label: "Reported measured", bg: "#dcfce7", fg: "#166534", bd: "#86efac" },
  REPORTED_DESIGN: { label: "Reported design", bg: "#dbeafe", fg: "#1e40af", bd: "#93c5fd" },
  REPORTED_ESTIMATE: { label: "Reported estimate", bg: "#fef3c7", fg: "#92400e", bd: "#fcd34d" },
  REPORTED_PLANNED: { label: "Reported planned", bg: "#ffedd5", fg: "#9a3412", bd: "#fdba74" },
  REPORTED_HISTORICAL: { label: "Reported historical", bg: "#e0e7ff", fg: "#3730a3", bd: "#a5b4fc" },
  CONTEXT_ONLY: { label: "Context only", bg: "#f3e8ff", fg: "#6b21a8", bd: "#d8b4fe" },
  CONFLICTING_EVIDENCE: { label: "Conflicting evidence", bg: "#fee2e2", fg: "#991b1b", bd: "#fca5a5" },
  IDENTIFIED_NOT_VERIFIED: { label: "Identified but not verified", bg: "#fef9c3", fg: "#854d0e", bd: "#fde047" },
  UNAVAILABLE_AFTER_RESEARCH: { label: "Unavailable after research", bg: "#f1f5f9", fg: "#475569", bd: "#cbd5e1" },
  NOT_APPLICABLE: { label: "Not applicable", bg: "#f8fafc", fg: "#64748b", bd: "#e2e8f0" },
  WITHHELD_SENSITIVE: { label: "Withheld sensitive", bg: "#fce7f3", fg: "#9d174d", bd: "#f9a8d4" },
};

const BOUNDARY_PALETTE = {
  FACILITY: ["#dcfce7", "#166534"],
  CAMPUS: ["#ccfbf1", "#115e59"],
  PROJECT: ["#ffedd5", "#9a3412"],
  OPERATOR: ["#ede9fe", "#5b21b6"],
  PARENT: ["#f3e8ff", "#6b21a8"],
  COMPANY: ["#ede9fe", "#5b21b6"],
  DISTRICT: ["#dbeafe", "#1e40af"],
  STATE: ["#fef3c7", "#92400e"],
  NATIONAL: ["#f1f5f9", "#334155"],
  REGIONAL_GRID: ["#e0f2fe", "#075985"],
  ACADEMIC_HOST: ["#cffafe", "#155e75"],
};

function disp(v, suffix = "") {
  if (v === null || v === undefined || v === "") return "Data unavailable";
  return `${v}${suffix}`;
}

function StatusBadge({ status }) {
  const key = String(status || "UNAVAILABLE_AFTER_RESEARCH").toUpperCase();
  const meta = STATUS_META[key] || { label: status || "Unavailable", bg: "#f1f5f9", fg: "#475569", bd: "#cbd5e1" };
  return (
    <span
      style={{
        display: "inline-block",
        background: meta.bg,
        color: meta.fg,
        border: `1px solid ${meta.bd}`,
        fontSize: "0.65rem",
        fontWeight: 700,
        padding: "1px 6px",
        borderRadius: 999,
        whiteSpace: "nowrap",
      }}
    >
      {meta.label}
    </span>
  );
}

function ScopeTag({ label }) {
  const norm = String(label || "NATIONAL").toUpperCase();
  const [bg, fg] = BOUNDARY_PALETTE[norm] || BOUNDARY_PALETTE.NATIONAL;
  return (
    <span
      style={{
        display: "inline-block",
        background: bg,
        color: fg,
        fontSize: "0.63rem",
        fontWeight: 700,
        padding: "1px 6px",
        borderRadius: 4,
        marginLeft: 5,
        whiteSpace: "nowrap",
      }}
    >
      {norm.replace(/_/g, " ")}
    </span>
  );
}

function FieldGrid({ items }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(185px, 1fr))", gap: 7, marginBottom: 12 }}>
      {items.map(([k, v]) => (
        <div key={k} style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "6px 8px" }}>
          <div style={{ fontSize: "0.67rem", color: "#64748b" }}>{k}</div>
          <div style={{ fontSize: "0.79rem", color: v === "Data unavailable" ? "#94a3b8" : "#0f172a", fontWeight: v === "Data unavailable" ? 400 : 600, wordBreak: "break-word" }}>
            {v}
          </div>
        </div>
      ))}
    </div>
  );
}

function V3ParameterCards({ rows, emptyMsg = "No V3 parameters available for this domain." }) {
  if (!rows || rows.length === 0) {
    return <p style={{ fontSize: "0.78rem", color: "#94a3b8", margin: "4px 0 12px" }}>{emptyMsg}</p>;
  }
  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 12 }}>
      {rows.map((p, idx) => {
        const hasVal = p.value_text !== null && p.value_text !== undefined && String(p.value_text).trim() !== "";
        const isContextOnly = p.availability_status === "CONTEXT_ONLY";
        const isWithheld = p.availability_status === "WITHHELD_SENSITIVE";
        const isUnavailable = p.availability_status === "UNAVAILABLE_AFTER_RESEARCH" || p.availability_status === "NOT_APPLICABLE";
        return (
          <div
            key={`${p.parameter_id}-${idx}`}
            data-testid={`v3-param-${p.parameter_id}`}
            style={{
              background: isContextOnly ? "#faf5ff" : isWithheld ? "#fdf2f8" : isUnavailable ? "#f8fafc" : "#ffffff",
              border: `1px solid ${isContextOnly ? "#d8b4fe" : isWithheld ? "#f9a8d4" : isUnavailable ? "#e2e8f0" : "#cbd5e1"}`,
              borderRadius: 6,
              padding: "8px 10px",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6, alignItems: "center", marginBottom: 4 }}>
              <div style={{ fontSize: "0.8rem", fontWeight: 700, color: "#0f172a" }}>
                {p.parameter_name || p.parameter_id}
                <ScopeTag label={p.observation_level || "FACILITY"} />
              </div>
              <StatusBadge status={p.availability_status} />
            </div>
            <div style={{ fontSize: "0.8rem", color: hasVal ? "#0f172a" : "#64748b", fontWeight: hasVal ? 600 : 400, wordBreak: "break-word", marginBottom: 4 }}>
              {hasVal ? (
                <>
                  {p.value_text}
                  {p.unit ? <span style={{ color: "#475569", fontWeight: 400 }}> ({p.unit})</span> : null}
                </>
              ) : (
                p.missing_reason || "Data unavailable — never substituted with zero."
              )}
            </div>
            <div style={{ display: "flex", flexWrap: "wrap", gap: 10, fontSize: "0.68rem", color: "#64748b" }}>
              {p.measurement_basis && <span><strong>Basis:</strong> {p.measurement_basis}</span>}
              {p.reporting_period && <span><strong>Period:</strong> {p.reporting_period}</span>}
              {p.evidence_grade && <span><strong>Grade:</strong> {p.evidence_grade}</span>}
              {isContextOnly && (
                <span style={{ color: "#6b21a8", fontWeight: 600 }}>
                  Operator/regional context only — NOT a facility-level measurement
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ContextBox({ title, scope, text, disclaimer }) {
  if (!text) return null;
  return (
    <div style={{ background: "#f0f9ff", border: "1px solid #bae6fd", borderRadius: 6, padding: "7px 10px", marginBottom: 10 }}>
      <div style={{ fontSize: "0.75rem", fontWeight: 700, color: "#0c4a6e", marginBottom: 2 }}>
        {title}<ScopeTag label={scope} />
      </div>
      <div style={{ fontSize: "0.76rem", color: "#0f172a", wordBreak: "break-word" }}>{text}</div>
      {disclaimer && <div style={{ fontSize: "0.67rem", color: "#475569", marginTop: 3 }}>{disclaimer}</div>}
    </div>
  );
}

function DataTable({ rows, emptyMsg = "Data unavailable", maxCols = 6 }) {
  if (!rows || rows.length === 0) {
    return <p style={{ fontSize: "0.76rem", color: "#94a3b8", margin: "4px 0 10px" }}>{emptyMsg}</p>;
  }
  const cols = Object.keys(rows[0])
    .filter((c) => c !== "global_source_id" && c !== "raw_state_json" && c !== "canonical_entity_id")
    .slice(0, maxCols);
  return (
    <div style={{ overflowX: "auto", marginBottom: 12, border: "1px solid #e2e8f0", borderRadius: 6 }}>
      <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.73rem" }}>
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
                  <td key={c} style={{ padding: "4px 6px", maxWidth: 210, wordBreak: "break-word" }}>
                    {v === null || v === undefined || v === "" ? (
                      <span style={{ color: "#94a3b8" }}>Data unavailable</span>
                    ) : String(v).startsWith("http") ? (
                      <a href={String(v)} target="_blank" rel="noreferrer" style={{ color: "#0369a1" }}>Link</a>
                    ) : c === "availability_status" ? (
                      <StatusBadge status={v} />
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
  const geoCtx = detail?.geographic_context || {};
  const appAudit = detail?.applicability_audit || {};

  return (
    <aside
      role="dialog"
      aria-label="Facility Research Details Drawer"
      style={{
        position: "fixed",
        top: 0,
        right: 0,
        bottom: 0,
        width: "min(600px, 96vw)",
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
          <div style={{ fontSize: "0.7rem", color: "#94a3b8", letterSpacing: 0.35 }}>
            {ov.canonical_entity_id || "—"} • {ov.historical_facility_id || "—"} • V3 Read-Only • Grade: {disp(ov.evidence_grade)}
          </div>
          <h3 style={{ margin: "3px 0 2px", fontSize: "0.98rem", color: "#fff", wordBreak: "break-word" }}>
            {loading ? "Loading V3 facility research profile..." : disp(ov.entity_name)}
          </h3>
          {!loading && ov.state_ut && (
            <div style={{ fontSize: "0.74rem", color: "#cbd5e1", display: "flex", flexWrap: "wrap", gap: 6, alignItems: "center" }}>
              <span>{ov.state_ut} • {disp(ov.district)} • {disp(ov.operational_status)}</span>
              {ov.applicability_class && (
                <span style={{ background: "#1e293b", border: "1px solid #475569", padding: "0 6px", borderRadius: 4, fontSize: "0.66rem" }}>
                  {ov.applicability_class}
                </span>
              )}
              {ov.is_sensitive_withheld === 1 && (
                <span style={{ background: "#9d174d", color: "#fff", padding: "0 6px", borderRadius: 4, fontSize: "0.66rem", fontWeight: 700 }}>
                  Sensitive / Withheld
                </span>
              )}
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
        {loading && <p style={{ color: "#64748b", fontSize: "0.85rem" }}>Fetching complete V3 record across all 6 read-only views (14 domains)...</p>}
        {error && <div className="banner-err">Error loading V3 facility details: {error}</div>}

        {!loading && !error && detail && tab === "overview" && (
          <div>
            <h4 style={{ marginTop: 0, fontSize: "0.86rem" }}>Identity, Applicability &amp; Location<ScopeTag label="FACILITY" /></h4>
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
                ["V3 Applicability Class", disp(ov.applicability_class)],
                ["Operating Consumption Applicable?", ov.operating_consumption_applicable === 1 ? "Yes" : "No"],
                ["Design Specs Applicable?", ov.design_specs_applicable === 1 ? "Yes" : "No"],
                ["Sensitive / Withheld?", ov.is_sensitive_withheld === 1 ? "Yes (Protected)" : "No"],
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
                ["Production Eligibility", "NULL (Unapproved Research Candidate)"],
              ]}
            />
            {appAudit.applicability_note && (
              <div style={{ fontSize: "0.75rem", background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "7px 9px", marginBottom: 10 }}>
                <strong>Applicability Note:</strong> {appAudit.applicability_note}
              </div>
            )}
            <h4 style={{ fontSize: "0.84rem" }}>V3 14-Parameter Availability Snapshot</h4>
            <DataTable
              rows={(detail.parameter_matrix || []).map((p) => ({
                parameter_id: p.parameter_id,
                availability_status: p.availability_status,
                observation_level: p.observation_level,
                value_text: p.value_text ? String(p.value_text).slice(0, 90) : null,
                evidence_grade: p.evidence_grade,
              }))}
              maxCols={5}
            />
          </div>
        )}

        {!loading && !error && detail && tab === "infrastructure" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{inf.scope_note}</p>
            <h4 style={{ fontSize: "0.85rem", marginTop: 4 }}>V3 Infrastructure Parameters (<code>v_v3_tab2_infrastructure</code>)</h4>
            <V3ParameterCards rows={inf.v3_parameters} />
            <FieldGrid
              items={[
                ["Frozen Disclosed IT Load (MW)", disp(inf.frozen_it_load_mw, " MW")],
                ["Typed Capacity Records", String(inf.typed_capacity_observations?.length || 0)],
                ["Hardware / Rack Records", String((inf.hardware_gpu_tpu_racks?.length || 0) + (inf.atomic_hardware_observations?.length || 0))],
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
            <h4 style={{ fontSize: "0.84rem" }}>Academic HPC Links (Non-Additive)<ScopeTag label="ACADEMIC_HOST" /></h4>
            <DataTable rows={inf.academic_hpc_links} />
          </div>
        )}

        {!loading && !error && detail && tab === "electricity" && (
          <div>
            <p style={{ fontSize: "0.75rem", color: "#475569", marginTop: 0 }}>{elec.scope_note}</p>
            <h4 style={{ fontSize: "0.85rem", marginTop: 4 }}>V3 Electricity, PUE, Carbon &amp; Renewables (<code>v_v3_tab3_electricity_carbon</code>)</h4>
            <V3ParameterCards rows={elec.v3_parameters} />
            <ContextBox
              title="State Electricity Tariff Context"
              scope="STATE"
              text={geoCtx.state_electricity_tariff_context}
              disclaimer={geoCtx.boundary_disclaimer}
            />
            <ContextBox
              title="Regional Grid Emission Factor Context"
              scope="REGIONAL_GRID"
              text={geoCtx.grid_emission_context}
              disclaimer="Grid average factor — NOT facility-specific metered emissions."
            />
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
            <h4 style={{ fontSize: "0.85rem", marginTop: 4 }}>V3 Water Source, Consumption &amp; WUE (<code>v_v3_tab4_water_environment</code>)</h4>
            <V3ParameterCards rows={wat.v3_parameters} />
            <ContextBox
              title={`CGWB Groundwater Context (${geoCtx.cgwb_context_level || "REGIONAL"})`}
              scope={geoCtx.cgwb_context_level || "DISTRICT"}
              text={geoCtx.cgwb_groundwater_context}
              disclaimer={geoCtx.boundary_disclaimer || "Spatial proximity does NOT establish aquifer connectivity or data-center-caused depletion."}
            />
            <ContextBox
              title="IMD Climate &amp; Rainfall Context"
              scope="STATE"
              text={geoCtx.imd_climate_context}
              disclaimer="Regional climatology context only."
            />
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
            <h4 style={{ fontSize: "0.85rem", marginTop: 4 }}>V3 Corporate &amp; Investment Parameters (<code>v_v3_tab5_financial_corporate</code>)</h4>
            <V3ParameterCards rows={fin.v3_parameters} />
            <ContextBox
              title="State Data Center Policy &amp; Incentive Context"
              scope="STATE"
              text={geoCtx.state_dc_policy_context}
            />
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
                ["V3 Web-Verified Obs", String(src.v3_web_verified_observations?.length || 0)],
                ["V3 Recovered Existing Obs", String(src.v3_existing_observation_recovery?.length || 0)],
                ["Source Workbook", disp(src.source_workbook_metadata?.filename)],
                ["Sheet / Row", `${disp(src.sheet)} / ${disp(src.source_row)}`],
                ["Production Eligibility", "NULL (Locked)"],
              ]}
            />
            <h4 style={{ fontSize: "0.84rem" }}>V3 Web-Verified Observations ({src.v3_web_verified_observations?.length || 0})</h4>
            <DataTable
              rows={(src.v3_web_verified_observations || []).map((r) => ({
                parameter_id: r.parameter_id,
                value_text: r.value_text,
                observation_level: r.observation_level,
                availability_status: r.availability_status,
                publisher: r.publisher,
                source_url: r.source_url,
              }))}
              emptyMsg="No newly web-verified V3 observations linked to this entity."
              maxCols={6}
            />
            <h4 style={{ fontSize: "0.84rem" }}>V3 Cited Web Sources ({src.v3_web_sources?.length || 0})</h4>
            <DataTable rows={src.v3_web_sources} emptyMsg="No V3 primary web source documents linked to this entity." maxCols={6} />
            <h4 style={{ fontSize: "0.84rem" }}>V3 Existing Observation Recovery ({src.v3_existing_observation_recovery?.length || 0})</h4>
            <DataTable
              rows={(src.v3_existing_observation_recovery || []).slice(0, 25).map((r) => ({
                parameter_id: r.parameter_id,
                value_text: r.value_text ? String(r.value_text).slice(0, 80) : null,
                availability_status: r.availability_status,
                original_artifact: r.original_artifact,
                original_sheet_or_table: r.original_sheet_or_table,
              }))}
              emptyMsg="No recovered existing observations for this entity."
              maxCols={5}
            />
            <h4 style={{ fontSize: "0.84rem" }}>V3 Complete Source Matrix (<code>v_v3_tab6_sources_verification</code>)</h4>
            <DataTable rows={src.v3_parameters} maxCols={6} />
            <h4 style={{ fontSize: "0.84rem" }}>Location Evidence &amp; Conflicts</h4>
            <p style={{ fontSize: "0.78rem", color: "#334155", marginTop: 2 }}>
              <strong>Evidence Summary:</strong> {disp(src.location_evidence_summary)}<br />
              <strong>Conflicting Evidence:</strong> {disp(src.conflicting_evidence)}<br />
              <strong>Review Note:</strong> {disp(src.review_note)}
            </p>
            <h4 style={{ fontSize: "0.84rem" }}>Verified Web Sources (Phase 16C V2)</h4>
            <DataTable rows={src.map_web_sources_v2} maxCols={6} />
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
