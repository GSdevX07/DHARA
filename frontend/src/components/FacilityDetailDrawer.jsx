import React, { useEffect, useState } from "react";
import {
  cleanContextText,
  cleanValue,
  friendlyApplicability,
  friendlyConfidence,
  friendlyLifecycle,
  friendlyParamName,
  friendlyPrecision,
  hasRealValue,
  InfoTip,
  PARAM_QUESTIONS,
  ScopeChip,
  StatusPill,
} from "../utils/plainEnglish.jsx";

const TABS = [
  ["overview", "About"],
  ["infrastructure", "Infrastructure"],
  ["electricity", "Electricity"],
  ["water", "Water & Environment"],
  ["financial", "Company & Investment"],
  ["sources", "Sources"],
];

const PARAM_TIPS = {
  P02_CAPACITY: "it_capacity",
  P07_PUE: "pue",
  P08_WUE: "wue",
  P09_CARBON_EMISSIONS: "scope2",
  G08_OPERATIONAL_IT_MW: "it_capacity",
  G09_PLANNED_IT_MW: "it_capacity",
  G20_PUE_MEASURED_OR_DESIGN: "pue",
  G26_WUE: "wue",
  G28_CARBON_EMISSIONS_CUE: "scope2",
};

function AnswerCard({ question, value, status, observationLevel, period, missingReason, tipKey, extraNote }) {
  const real = hasRealValue(value);
  return (
    <div
      style={{
        background: real ? "#ffffff" : "#f8fafc",
        border: `1px solid ${real ? "#cbd9ec" : "#e2e8f0"}`,
        borderRadius: 10,
        padding: "11px 13px",
      }}
    >
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6, alignItems: "center", marginBottom: 5 }}>
        <div style={{ fontSize: "0.86rem", fontWeight: 700, color: "#142c4c" }}>
          {question}
          {tipKey && <InfoTip termKey={tipKey} />}
        </div>
        <div style={{ display: "flex", gap: 4, flexWrap: "wrap", alignItems: "center" }}>
          <StatusPill status={status} observationLevel={observationLevel} />
          {observationLevel && observationLevel !== "FACILITY" && <ScopeChip level={observationLevel} />}
        </div>
      </div>
      <div style={{ fontSize: "0.9rem", color: real ? "#0f172a" : "#64748b", fontWeight: real ? 600 : 400 }} className="word-safe">
        {real ? value : (cleanContextText(missingReason) || "Not publicly available")}
      </div>
      {(period || extraNote) && (
        <div style={{ fontSize: "0.75rem", color: "#64748b", marginTop: 4 }}>
          {period && <span>Year / period: {cleanContextText(period)}</span>}
          {period && extraNote && <span> • </span>}
          {extraNote && <span>{extraNote}</span>}
        </div>
      )}
    </div>
  );
}

function SimpleFactGrid({ items }) {
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(210px, 1fr))", gap: 9, marginBottom: 14 }}>
      {items.map(([label, val, tipKey]) => {
        const isMissing = val === "Not publicly available" || !val;
        return (
          <div key={label} style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 8, padding: "9px 11px" }}>
            <div style={{ fontSize: "0.75rem", color: "#5b6b7f", marginBottom: 2 }}>
              {label}
              {tipKey && <InfoTip termKey={tipKey} />}
            </div>
            <div style={{ fontSize: "0.88rem", color: isMissing ? "#64748b" : "#0f172a", fontWeight: isMissing ? 400 : 600 }} className="word-safe">
              {val || "Not publicly available"}
            </div>
          </div>
        );
      })}
    </div>
  );
}

function ContextNote({ title, text, note, tipKey }) {
  const cleaned = cleanContextText(text);
  if (!cleaned) return null;
  return (
    <div style={{ background: "#f0f9ff", border: "1px solid #bae6fd", borderRadius: 9, padding: "10px 12px", marginBottom: 12 }}>
      <div style={{ fontSize: "0.82rem", fontWeight: 700, color: "#0c4a6e", marginBottom: 3 }}>
        {title}
        {tipKey && <InfoTip termKey={tipKey} />}
        <ScopeChip level="REGIONAL_GRID" />
      </div>
      <div style={{ fontSize: "0.84rem", color: "#0f172a" }} className="word-safe">{cleaned}</div>
      {note && <div style={{ fontSize: "0.75rem", color: "#475569", marginTop: 4 }}>{note}</div>}
    </div>
  );
}

function SimpleTable({ rows, emptyText = "No records publicly available for this section." }) {
  if (!rows || rows.length === 0) {
    return <p style={{ fontSize: "0.84rem", color: "#64748b", margin: "4px 0 12px" }}>{emptyText}</p>;
  }
  const cols = Object.keys(rows[0]).filter((c) => c !== "global_source_id" && c !== "raw_state_json" && c !== "canonical_entity_id").slice(0, 6);
  const prettyCol = (c) => c.replace(/_/g, " ").replace(/\b\w/g, (ch) => ch.toUpperCase());
  return (
    <div className="table-scroll" style={{ marginBottom: 12 }}>
      <table style={{ fontSize: "0.8rem" }}>
        <thead>
          <tr>
            {cols.map((c) => (
              <th key={c} style={{ whiteSpace: "nowrap" }}>{prettyCol(c)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => {
                const v = r[c];
                return (
                  <td key={c} className="word-safe" style={{ maxWidth: 230 }}>
                    {!hasRealValue(v) ? (
                      <span style={{ color: "#64748b" }}>Not publicly available</span>
                    ) : String(v).startsWith("http") ? (
                      <a href={String(v)} target="_blank" rel="noreferrer" className="source-link">Open link →</a>
                    ) : c === "availability_status" ? (
                      <StatusPill status={v} observationLevel={r.observation_level} />
                    ) : (
                      cleanContextText(v)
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

export default function FacilityDetailDrawer({ detail, loading, error, onClose, onZoomTo, onFindNearby, onAskAI, onSuggestCorrection, initialTab = "overview" }) {
  const [tab, setTab] = useState(initialTab);
  const [pubSatObs, setPubSatObs] = useState([]);
  const communityUpdates = detail?.published_community_updates || [];

  useEffect(() => {
    setTab(initialTab || "overview");
  }, [detail?.overview?.canonical_entity_id, initialTab]);

  useEffect(() => {
    const city = detail?.overview?.city || detail?.overview?.district || "";
    if (!city) {
      setPubSatObs([]);
      return;
    }
    fetch(`/api/v1/satellite/observations?hub=${encodeURIComponent(city)}`)
      .then((r) => (r.ok ? r.json() : { observations: [] }))
      .then((d) => setPubSatObs(d.observations || []))
      .catch(() => setPubSatObs([]));
  }, [detail?.overview?.canonical_entity_id, detail?.overview?.city, detail?.overview?.district]);

  if (!loading && !error && !detail) return null;

  const ov = detail?.overview || {};
  const inf = detail?.infrastructure || {};
  const elec = detail?.electricity_and_carbon || {};
  const wat = detail?.water_and_environment || {};
  const fin = detail?.financial_and_corporate || {};
  const src = detail?.sources_and_verification || {};
  const geoCtx = detail?.geographic_context || {};

  const renderParamCards = (rows) => (
    <div style={{ display: "flex", flexDirection: "column", gap: 9, marginBottom: 14 }}>
      {(rows || []).map((p, idx) => (
        <AnswerCard
          key={`${p.parameter_id}-${idx}`}
          question={PARAM_QUESTIONS[p.parameter_id] || friendlyParamName(p.parameter_id, p.parameter_name)}
          value={hasRealValue(p.value_text) ? cleanValue(p.value_text, p.unit) : null}
          status={p.availability_status}
          observationLevel={p.observation_level}
          period={p.reporting_period}
          missingReason={
            p.availability_status === "WITHHELD_SENSITIVE"
              ? "Restricted information (not publicly shared for safety or privacy)."
              : p.availability_status === "NOT_APPLICABLE"
              ? "Not applicable for this type of record."
              : "Not publicly available."
          }
          tipKey={PARAM_TIPS[p.parameter_id]}
          extraNote={
            p.availability_status === "CONTEXT_ONLY"
              ? "Applies to the whole company or region, not just this building."
              : p.availability_status === "REPORTED_DESIGN"
              ? "Designed figure on paper; actual daily use may differ."
              : ""
          }
        />
      ))}
    </div>
  );

  const locationText = [ov.city, ov.district, ov.state_ut].filter((x) => hasRealValue(x)).join(", ") || "Not publicly available";
  const allSources = [
    ...(src.v7_web_sources || []).map((s) => ({
      title: s.source_title || s.publisher || "Source document",
      publisher: s.publisher || "Reference",
      date: s.publication_date || "",
      url: s.url,
    })),
    ...(src.v6_web_sources || []).map((s) => ({
      title: s.source_title || s.publisher || "Source document",
      publisher: s.publisher || "Reference",
      date: s.publication_or_snapshot_date || "",
      url: s.url,
    })),
    ...(src.v3_web_sources || []).map((s) => ({
      title: s.document_title || s.publisher || "Official source",
      publisher: s.publisher || "Source document",
      date: s.publication_date || s.reporting_period || "",
      url: s.source_url,
    })),
    ...(src.map_web_sources_v2 || []).map((s) => ({
      title: s.source_title || s.publisher || "Reference link",
      publisher: s.publisher || "Web reference",
      date: s.retrieved_date || "",
      url: s.url || s.source_url,
    })),
  ].filter((s) => s.url);

  return (
    <aside
      role="dialog"
      aria-label="Data center details"
      style={{
        position: "fixed",
        top: 0,
        right: 0,
        bottom: 0,
        width: "min(620px, 96vw)",
        background: "var(--surface)",
        color: "var(--text)",
        boxShadow: "var(--shadow-lg)",
        zIndex: 3000,
        display: "flex",
        flexDirection: "column",
        borderLeft: "1px solid var(--border-subtle)",
      }}
    >
      {/* Clean Apple-Inspired Header */}
      <div style={{ padding: "18px 20px 14px", background: "var(--surface)", color: "var(--text)", borderBottom: "1px solid var(--border-subtle)", display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12 }}>
        <div style={{ minWidth: 0 }}>
          <h3 style={{ margin: "0 0 4px", fontSize: "1.18rem", fontWeight: 700, letterSpacing: "-0.02em", color: "var(--text)" }} className="word-safe">
            {loading ? "Loading facility information…" : (ov.entity_name || "Data Center Details")}
          </h3>
          {!loading && ov.state_ut && (
            <div style={{ fontSize: "0.84rem", color: "var(--text-muted)" }}>
              {locationText} • {friendlyLifecycle(ov.operational_status)}
            </div>
          )}
        </div>
        <div style={{ display: "flex", gap: 6, flexShrink: 0, flexWrap: "wrap", justifyContent: "flex-end" }}>
          {ov.entity_name && onAskAI && (
            <button
              type="button"
              onClick={() => onAskAI(ov.entity_name)}
              className="btn"
              style={{ padding: "5px 12px", fontSize: "0.78rem" }}
            >
              Ask AI
            </button>
          )}
          {ov.public_marker === 1 && onFindNearby && (
            <button
              type="button"
              onClick={() => onFindNearby(ov.canonical_entity_id)}
              className="btn-secondary"
              style={{ padding: "5px 11px", fontSize: "0.78rem" }}
            >
              Nearby
            </button>
          )}
          {ov.display_lat != null && ov.display_lon != null && onZoomTo && (
            <button
              type="button"
              onClick={() => onZoomTo(ov.display_lat, ov.display_lon)}
              className="btn-secondary"
              style={{ padding: "5px 11px", fontSize: "0.78rem" }}
            >
              On map
            </button>
          )}
          <button
            type="button"
            onClick={onClose}
            aria-label="Back"
            className="btn-secondary"
            style={{ padding: "5px 11px", fontSize: "0.78rem" }}
          >
            ← Back
          </button>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close panel"
            className="nav-icon-btn"
          >
            ✕
          </button>
        </div>
      </div>

      {/* 6 Clean Pill Tabs */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, padding: "10px 16px", background: "var(--surface-subtle)", borderBottom: "1px solid var(--border-subtle)" }}>
        {TABS.map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            data-testid={`drawer-tab-${k}`}
            onClick={() => setTab(k)}
            style={{
              padding: "6px 12px",
              borderRadius: 999,
              border: "none",
              background: tab === k ? "var(--accent)" : "transparent",
              color: tab === k ? "#ffffff" : "var(--text-secondary)",
              fontSize: "0.8rem",
              fontWeight: tab === k ? 600 : 500,
              cursor: "pointer",
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      {/* Body */}
      <div style={{ flex: 1, overflowY: "auto", padding: "14px 16px" }}>
        {loading && <p style={{ color: "#5b6b7f", fontSize: "0.9rem" }}>Loading details for this location...</p>}
        {error && <div className="banner-err">Sorry, we couldn't load details for this location right now.</div>}

        {!loading && !error && detail && tab === "overview" && (
          <div>
            {communityUpdates.length > 0 && (
              <div className="banner-info" style={{ marginBottom: 12, fontSize: "0.82rem" }}>
                <strong>Published community updates ({communityUpdates.length}):</strong>
                <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                  {communityUpdates.map((u) => (
                    <li key={u.id}>
                      <strong>{String(u.parameter_key || "").replace(/_/g, " ")}:</strong> {u.new_value} {u.new_unit || ""}
                      {u.reporting_period ? ` (${u.reporting_period})` : ""}
                      {u.conflict_flag === 1 ? " (conflicting evidence noted)" : ""}
                      {u.new_source_url && (
                        <> {" "}<a href={u.new_source_url} target="_blank" rel="noreferrer" className="source-link">Source ↗</a></>
                      )}
                    </li>
                  ))}
                </ul>
              </div>
            )}
            <SimpleFactGrid
              items={[
                ["Where is this data center?", locationText],
                ["Who owns or operates it?", hasRealValue(ov.parent_company) ? `${ov.operator || ""} (${ov.parent_company})`.trim() : cleanValue(ov.operator)],
                ["Is it operating?", friendlyLifecycle(ov.operational_status)],
                ["What kind of facility is it?", friendlyApplicability(ov.applicability_class)],
                ["Map location accuracy", ov.display_lat != null ? friendlyPrecision(ov.coordinate_precision) : "No map pin available (listed in directory only)"],
                ["Year opened", hasRealValue(ov.commissioning_year) ? String(ov.commissioning_year) : "Not publicly available"],
              ]}
            />
            {ov.is_sensitive_withheld === 1 && (
              <div className="banner-warn" style={{ fontSize: "0.84rem" }}>
                Some details for this location are restricted and not shown publicly for safety or privacy reasons.
              </div>
            )}
            {detail.nearby_summary && (
              <div className="subcard" style={{ marginBottom: 12, display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
                <div style={{ fontSize: "0.84rem" }}>
                  <strong>{detail.nearby_summary.nearby_within_250km}</strong> public data centers within 250 km ({detail.nearby_summary.nearby_within_25km} within 25 km).
                </div>
                {onFindNearby && (
                  <button type="button" className="btn-secondary" style={{ padding: "4px 10px", fontSize: "0.78rem" }} onClick={() => onFindNearby(ov.canonical_entity_id)}>
                    Explore nearby →
                  </button>
                )}
              </div>
            )}
            {detail.aecpi_assessment && (
              <div
                style={{
                  background:
                    detail.aecpi_assessment.overall_outcome === "REPORTED_MEASUREMENT"
                      ? "#f0fdf4"
                      : detail.aecpi_assessment.overall_outcome === "CONDITIONAL_ESTIMATE_RANGE"
                      ? "#fffbeb"
                      : "#f8fafc",
                  border: `1px solid ${
                    detail.aecpi_assessment.overall_outcome === "REPORTED_MEASUREMENT"
                      ? "#bbf7d0"
                      : detail.aecpi_assessment.overall_outcome === "CONDITIONAL_ESTIMATE_RANGE"
                      ? "#fde68a"
                      : "#cbd5e1"
                  }`,
                  borderRadius: 10,
                  padding: "11px 13px",
                  marginBottom: 12,
                }}
              >
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 6, marginBottom: 6 }}>
                  <strong style={{ fontSize: "0.86rem", color: "#142c4c" }}>Can We Estimate Resource Use?</strong>
                  <span
                    className={`pe-pill ${
                      detail.aecpi_assessment.overall_outcome === "REPORTED_MEASUREMENT"
                        ? "pe-pill-ok"
                        : detail.aecpi_assessment.overall_outcome === "CONDITIONAL_ESTIMATE_RANGE"
                        ? "pe-pill-warn"
                        : "pe-pill-muted"
                    }`}
                  >
                    {detail.aecpi_assessment.overall_outcome === "REPORTED_MEASUREMENT"
                      ? "Reported measurement"
                      : detail.aecpi_assessment.overall_outcome === "CONDITIONAL_ESTIMATE_RANGE"
                      ? "Estimated range (conditional)"
                      : "Insufficient input data"}
                  </span>
                </div>
                <p style={{ fontSize: "0.83rem", color: "#334155", margin: "0 0 6px" }}>
                  {detail.aecpi_assessment.overall_outcome === "INSUFFICIENT_DATA"
                    ? detail.aecpi_assessment.abstention_message
                    : detail.aecpi_assessment.decisions?.M2_electricity?.message}
                </p>
                {detail.reconciled_capacity_audit?.reconciliation_status && detail.reconciled_capacity_audit.reconciliation_status !== "NO_OPERATIONAL_MW" && (
                  <div style={{ fontSize: "0.78rem", color: detail.reconciled_capacity_audit.reconciliation_status.startsWith("QUARANTINED") ? "#9a3412" : "#334155", marginBottom: 6 }}>
                    <strong>Capacity reconciliation:</strong> {detail.reconciled_capacity_audit.reconciliation_status.replace(/_/g, " ")}
                    {detail.reconciled_capacity_audit.raw_v8_operational_it_mw != null && ` (reported: ${detail.reconciled_capacity_audit.raw_v8_operational_it_mw} MW → verified: ${detail.reconciled_capacity_audit.reconciled_operational_it_mw ?? "excluded"})`}
                  </div>
                )}
                {detail.recovery_v1_overlay?.cooling?.length > 0 && (
                  <div style={{ fontSize: "0.78rem", color: "#0f766e", marginBottom: 6 }}>
                    <strong>Recovered cooling note:</strong>{" "}
                    {detail.recovery_v1_overlay.cooling[0].cooling_architecture || detail.recovery_v1_overlay.cooling[0].raw_text || "Cooling technology documented."}
                  </div>
                )}
                {detail.cgwb_2025_district?.length > 0 && (
                  <div style={{ fontSize: "0.78rem", color: "#0369a1", marginBottom: 6 }}>
                    <strong>District groundwater update (2025):</strong> {detail.cgwb_2025_district[0].district_name}: {detail.cgwb_2025_district[0].stage_of_extraction_pct != null ? `${detail.cgwb_2025_district[0].stage_of_extraction_pct}% extraction` : ""}{detail.cgwb_2025_district[0].cgwb_category ? ` (${detail.cgwb_2025_district[0].cgwb_category})` : ""}
                  </div>
                )}
                <details className="adv-details" style={{ marginTop: 6, marginBottom: 0 }}>
                  <summary>Why? (Inputs available &amp; missing)</summary>
                  <div style={{ fontSize: "0.79rem", color: "#334155" }}>
                    <div style={{ marginBottom: 6 }}>
                      <strong>Available verified inputs:</strong>{" "}
                      {detail.aecpi_assessment.available_inputs?.length > 0
                        ? detail.aecpi_assessment.available_inputs.join(" • ")
                        : "None verified at single-facility level yet."}
                    </div>
                    <div style={{ display: "flex", flexDirection: "column", gap: 4, marginBottom: 6 }}>
                      {Object.entries(detail.aecpi_assessment.decisions || {}).map(([k, d]) => (
                        <div key={k} style={{ padding: "5px 8px", background: "#fff", border: "1px solid #e2e8f0", borderRadius: 6 }}>
                          <strong>{k.replace(/_/g, " ")}:</strong> {d.label}: {d.message}
                          {d.missing?.length > 0 && (
                            <div style={{ fontSize: "0.74rem", color: "#64748b", marginTop: 2 }}>
                              Missing: {d.missing.join(", ")}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                    {detail.aecpi_assessment.tip_to_improve && (
                      <div style={{ color: "#0c4a6e", fontStyle: "italic" }}>
                        Tip: {detail.aecpi_assessment.tip_to_improve}
                      </div>
                    )}
                  </div>
                </details>
              </div>
            )}
            <h4 style={{ margin: "14px 0 8px", fontSize: "0.92rem", color: "#142c4c" }}>What Information Is Available?</h4>
            <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
              {(detail.parameter_matrix || []).map((p) => (
                <div
                  key={p.parameter_id}
                  style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, padding: "7px 10px", background: "#f8fafc", borderRadius: 7, border: "1px solid #e2e8f0" }}
                >
                  <span style={{ fontSize: "0.84rem", color: "#1e293b" }}>
                    {friendlyParamName(p.parameter_id, p.parameter_name)}
                  </span>
                  <StatusPill status={p.availability_status} observationLevel={p.observation_level} />
                </div>
              ))}
            </div>
            <details className="adv-details">
              <summary>Advanced technical details</summary>
              <SimpleFactGrid
                items={[
                  ["Reference ID", cleanValue(ov.historical_facility_id)],
                  ["Internal Record ID", cleanValue(ov.canonical_entity_id)],
                  ["Map Coordinates", ov.display_lat != null && ov.display_lon != null ? `${ov.display_lat}, ${ov.display_lon}` : "Not publicly available"],
                  ["Confidence Rating", friendlyConfidence(ov.verification_confidence)],
                  ["Evidence Grade", cleanValue(ov.evidence_grade)],
                ]}
              />
            </details>
          </div>
        )}

        {!loading && !error && detail && tab === "infrastructure" && (
          <div>
            {renderParamCards(inf.v3_parameters)}
            {hasRealValue(inf.frozen_it_load_mw) && (
              <SimpleFactGrid items={[["Listed IT power capacity", `${inf.frozen_it_load_mw} MW`, "it_capacity"]]} />
            )}
            <details className="adv-details">
              <summary>Show detailed capacity, cooling &amp; hardware records</summary>
              <h4>Capacity notes</h4>
              <SimpleTable rows={inf.typed_capacity_observations} />
              <h4>Cooling &amp; water setup</h4>
              <SimpleTable rows={inf.cooling_and_water_sources} />
              <h4>Hardware &amp; server racks</h4>
              <SimpleTable rows={[...(inf.hardware_gpu_tpu_racks || []), ...(inf.atomic_hardware_observations || [])]} />
              {inf.academic_hpc_links?.length > 0 && (
                <>
                  <h4>University / research links</h4>
                  <SimpleTable rows={inf.academic_hpc_links} />
                </>
              )}
            </details>
          </div>
        )}

        {!loading && !error && detail && tab === "electricity" && (
          <div>
            {renderParamCards(elec.v3_parameters)}
            <ContextNote
              title="Local state electricity rates (background)"
              text={geoCtx.state_electricity_tariff_context}
              note="These are general state electricity rates, not this facility's exact electricity bill."
            />
            <ContextNote
              title="Regional power grid carbon intensity (background)"
              text={geoCtx.grid_emission_context}
              tipKey="scope2"
              note="Average emissions of the wider power grid, not a direct meter reading from this facility."
            />
            <details className="adv-details">
              <summary>Show detailed electricity &amp; tariff records</summary>
              <h4>Reported facility electricity</h4>
              <SimpleTable rows={elec.facility_electricity_observations} />
              <h4>Reported efficiency (PUE) &amp; carbon</h4>
              <SimpleTable rows={elec.facility_pue_and_carbon} />
              <h4>Renewable energy disclosures</h4>
              <SimpleTable rows={elec.facility_renewable_disclosures} />
              <h4>State electricity tariff references</h4>
              <SimpleTable rows={elec.state_electricity_tariffs} />
            </details>
          </div>
        )}

        {!loading && !error && detail && tab === "water" && (
          <div>
            {renderParamCards(wat.v3_parameters)}
            <ContextNote
              title="Nearby groundwater levels (regional background)"
              text={geoCtx.cgwb_groundwater_context}
              tipKey="groundwater"
              note="Being near a groundwater monitoring well does not prove that a data center caused water levels to change."
            />
            <ContextNote
              title="Local climate & rainfall (regional background)"
              text={geoCtx.imd_climate_context}
              note="General weather and rainfall context for the area."
            />
            <div style={{ background: "var(--surface-subtle)", border: "1px solid var(--border-subtle)", borderRadius: 9, padding: "10px 12px", marginBottom: 12 }}>
              <div style={{ fontSize: "0.82rem", fontWeight: 700, marginBottom: 4 }}>
                Published satellite &amp; station observations (Phase 23)
              </div>
              {pubSatObs.length > 0 ? (
                <ul style={{ margin: 0, paddingLeft: 16, fontSize: "0.82rem" }}>
                  {pubSatObs.slice(0, 4).map((o, idx) => (
                    <li key={idx}>
                      <strong>{o.parameter}:</strong> {o.normalized_value} {o.unit} ({o.observation_period}) — regional context only
                    </li>
                  ))}
                </ul>
              ) : (
                <div style={{ fontSize: "0.81rem", color: "var(--text-muted)" }}>
                  No explicitly approved and published Phase 23 observations are available for this area yet. Unpublished staged research stays administrator-only.
                </div>
              )}
            </div>
            <details className="adv-details">
              <summary>Show detailed water &amp; groundwater records</summary>
              <h4>Reported facility water records</h4>
              <SimpleTable rows={wat.facility_water_observations} />
              <h4>District groundwater measurements</h4>
              <SimpleTable rows={wat.cgwb_district_year_observations} />
              <h4>Statewide groundwater summary</h4>
              <SimpleTable rows={wat.cgwb_statewide_year_observations} />
              <h4>Local climate records</h4>
              <SimpleTable rows={wat.imd_climate_observations} />
              <h4>Water rules &amp; regulations</h4>
              <SimpleTable rows={wat.environmental_regulations} />
            </details>
          </div>
        )}

        {!loading && !error && detail && tab === "financial" && (
          <div>
            {renderParamCards(fin.v3_parameters)}
            <SimpleFactGrid
              items={[
                ["Parent company", cleanValue(fin.canonical_company?.ultimate_parent_name)],
                ["Operating company", cleanValue(fin.canonical_company?.operating_entity_legal_name)],
                ["Headquarters country", cleanValue(fin.canonical_company?.hq_country)],
                ["Ownership type", cleanValue(fin.corporate_ownership?.ownership_structure_type)],
              ]}
            />
            <p className="muted-footnote">
              Company-wide revenue, debt, and investments apply to the whole business. We never divide them equally across individual buildings.
            </p>
            <ContextNote
              title="State policies & incentives (background)"
              text={geoCtx.state_dc_policy_context}
            />
            <details className="adv-details">
              <summary>Show company financials &amp; state policy details</summary>
              <h4>Company financial performance</h4>
              <SimpleTable rows={fin.company_financial_performance} />
              <h4>Company spending &amp; debt</h4>
              <SimpleTable rows={[...(fin.company_capex_opex_utility || []), ...(fin.company_debt_summary || [])]} />
              <h4>State programs &amp; incentives</h4>
              <SimpleTable rows={fin.state_policies_and_incentives} />
            </details>
          </div>
        )}

        {!loading && !error && detail && tab === "sources" && (
          <div>
            {src.v3_parameters?.length > 0 && (
              <>
                <h4 style={{ marginTop: 0, fontSize: "0.9rem", color: "#142c4c" }}>Certifications &amp; Ratings</h4>
                {renderParamCards(src.v3_parameters)}
              </>
            )}
            <p className="muted-meta" style={{ marginTop: 0 }}>
              Every number on this page links back to a public filing, official report, or documented research record. Missing numbers are always labeled clearly.
            </p>
            {allSources.length > 0 ? (
              <div style={{ display: "flex", flexDirection: "column", gap: 8, marginBottom: 14 }}>
                {allSources.map((s, i) => (
                  <div key={i} style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 8, padding: "9px 11px" }}>
                    <div style={{ fontWeight: 600, fontSize: "0.86rem", color: "#142c4c" }} className="word-safe">{s.title}</div>
                    <div style={{ fontSize: "0.78rem", color: "#5b6b7f", margin: "2px 0 4px" }}>
                      {s.publisher}{s.date ? ` • ${s.date}` : ""}
                    </div>
                    <a href={s.url} target="_blank" rel="noreferrer" className="source-link">Open original source →</a>
                  </div>
                ))}
              </div>
            ) : (
              <div className="subcard" style={{ marginBottom: 14, fontSize: "0.86rem", color: "#475569" }}>
                {src.primary_web_url ? (
                  <a href={src.primary_web_url} target="_blank" rel="noreferrer" className="source-link">Open primary reference →</a>
                ) : (
                  "No direct web links listed yet for this record."
                )}
              </div>
            )}

            <div style={{ display: "flex", flexDirection: "column", gap: 5, fontSize: "0.84rem", marginBottom: 12 }}>
              {src.area_url && <a href={src.area_url} target="_blank" rel="noreferrer" className="source-link">Area / neighborhood reference →</a>}
              {src.source_workbook_metadata?.drive_url && (
                <a href={src.source_workbook_metadata.drive_url} target="_blank" rel="noreferrer" className="source-link">
                  Research workbook ({src.source_workbook_metadata.filename}) →
                </a>
              )}
            </div>

            <details className="adv-details">
              <summary>Advanced verification &amp; research notes</summary>
              <SimpleFactGrid
                items={[
                  ["Confidence rating", friendlyConfidence(src.verification_confidence)],
                  ["Location accuracy", friendlyPrecision(src.coordinate_precision)],
                  ["Original file", cleanValue(src.source_workbook_metadata?.filename)],
                  ["Sheet / Row", hasRealValue(src.sheet) ? `${src.sheet} / ${src.source_row ?? "N/A"}` : "Not publicly available"],
                ]}
              />
              {hasRealValue(src.location_evidence_summary) && (
                <p style={{ fontSize: "0.82rem", color: "#334155" }}><strong>Location notes:</strong> {cleanContextText(src.location_evidence_summary)}</p>
              )}
              {hasRealValue(src.conflicting_evidence) && (
                <p style={{ fontSize: "0.82rem", color: "#92400e" }}><strong>Conflicting notes:</strong> {cleanContextText(src.conflicting_evidence)}</p>
              )}
              <h4>All 14 parameter sources</h4>
              <SimpleTable
                rows={(src.v3_parameters || []).map((r) => ({
                  parameter: friendlyParamName(r.parameter_id),
                  status: r.availability_status,
                  source: r.source_url,
                  artifact: r.original_artifact,
                }))}
              />
            </details>
          </div>
        )}
      </div>

      {/* Subtle Contextual Correction Footer */}
      {!loading && !error && ov.canonical_entity_id && onSuggestCorrection && (
        <div
          style={{
            padding: "10px 18px",
            borderTop: "1px solid var(--border-subtle)",
            background: "var(--surface-subtle)",
            display: "flex",
            justifyContent: "space-between",
            alignItems: "center",
            gap: 10,
            fontSize: "0.8rem",
            color: "var(--text-muted)",
          }}
        >
          <span>Spot an error or missing measurement?</span>
          <button
            type="button"
            className="btn-link"
            style={{ fontSize: "0.8rem" }}
            onClick={() => onSuggestCorrection(ov.canonical_entity_id, "it_capacity_mw")}
          >
            Suggest a correction →
          </button>
        </div>
      )}
    </aside>
  );
}
