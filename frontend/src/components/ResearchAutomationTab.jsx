import React, { useCallback, useEffect, useState } from "react";
import LiteraturePanel from "./LiteraturePanel.jsx";
import AdminSatellitePanel from "./AdminSatellitePanel.jsx";
import { formatIST } from "../utils/formatIST.js";

const STATUS_BADGE = {
  succeeded: "pe-pill pe-pill-ok",
  partial: "pe-pill pe-pill-warn",
  failed: "pe-pill pe-pill-err",
  running: "pe-pill pe-pill-info",
  paused: "pe-pill pe-pill-warn",
  pending: "pe-pill pe-pill-info",
  pending_review: "pe-pill pe-pill-info",
  eligible_for_approval: "pe-pill pe-pill-ok",
  approved: "pe-pill pe-pill-ok",
  published: "pe-pill pe-pill-ok",
  rejected: "pe-pill pe-pill-err",
  duplicate: "pe-pill pe-pill-warn",
  identity_unresolved: "pe-pill pe-pill-warn",
  insufficient_evidence: "pe-pill pe-pill-warn",
  needs_research: "pe-pill pe-pill-info",
  recovered: "pe-pill pe-pill-ok",
  no_new_info: "pe-pill pe-pill-warn",
  queued: "pe-pill pe-pill-info",
  open: "pe-pill pe-pill-warn",
  critical: "pe-pill pe-pill-err",
  warning: "pe-pill pe-pill-warn",
  info: "pe-pill pe-pill-info",
  new_facility: "pe-pill pe-pill-ok",
  recovered_missing: "pe-pill pe-pill-ok",
  updated_period: "pe-pill pe-pill-info",
  correction: "pe-pill pe-pill-warn",
  conflict: "pe-pill pe-pill-err",
};

const REVIEW_LABEL = {
  pending_review: "Pending review",
  eligible_for_approval: "Eligible for approval",
  duplicate: "Duplicate",
  identity_unresolved: "Identity unresolved",
  insufficient_evidence: "Insufficient evidence",
  conflict: "Conflict",
  needs_research: "Research requested",
  approved: "Approved",
  published: "Published",
  rejected: "Rejected",
};

const REVIEW_FILTERS = [
  ["all", "All"],
  ["pending", "Pending Review"],
  ["approved", "Approved"],
  ["published", "Published"],
  ["duplicates", "Duplicates"],
  ["unresolved", "Unresolved Findings"],
  ["rejected", "Rejected"],
];

const STAGED_KINDS = [
  "corrections",
  "facilities",
  "observations",
  "activity_log",
  "task_queue",
  "monitoring_events",
  "literature",
  "findings",
  "conflicts",
];

const REVIEWABLE_KINDS = ["facilities", "observations", "corrections"];

function formatOpStatus(raw) {
  const s = String(raw || "unknown").replace(/_/g, " ");
  return s.charAt(0).toUpperCase() + s.slice(1);
}

function formatNextRun(val) {
  if (!val) return "Not scheduled";
  if (val === "On demand") return "On demand";
  return formatIST(val, { includeSeconds: true, fallback: "Not scheduled" });
}

export default function ResearchAutomationTab({
  authHeaders,
  onOpenFacility,
  onSwitchToOverlay,
  onOverlayChanged,
}) {
  const [overview, setOverview] = useState(null);
  const [subTab, setSubTab] = useState("facilities");
  const [statusFilter, setStatusFilter] = useState("all");
  const [stagedItems, setStagedItems] = useState([]);
  const [totalUnfiltered, setTotalUnfiltered] = useState(0);
  const [busyCode, setBusyCode] = useState("");
  const [busyAction, setBusyAction] = useState("");
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [notes, setNotes] = useState("");
  const [evidenceState, setEvidenceState] = useState(null); // { kind, item }

  // Optional authorized public map-pin fields for eligible new facility approvals
  const [pinEnabled, setPinEnabled] = useState(false);
  const [pinLat, setPinLat] = useState("");
  const [pinLon, setPinLon] = useState("");
  const [pinPrecision, setPinPrecision] = useState("City_or_Park_Approximate");
  const [pinBasis, setPinBasis] = useState("");

  const loadOverview = useCallback(async () => {
    try {
      const r = await fetch("/api/v1/automation/admin/overview", { headers: authHeaders(), cache: "no-store" });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not load automation overview.");
      setOverview(d);
    } catch (e) {
      setErr(e.message);
    }
  }, [authHeaders]);

  const loadStaged = useCallback(
    async (kind, sf = "all") => {
      if (!STAGED_KINDS.includes(kind)) return;
      try {
        const qp = new URLSearchParams({ kind });
        if (REVIEWABLE_KINDS.includes(kind)) qp.set("status_filter", sf);
        const r = await fetch(`/api/v1/automation/admin/staged?${qp.toString()}`, { headers: authHeaders(), cache: "no-store" });
        const d = await r.json().catch(() => ({}));
        if (r.ok) {
          setStagedItems(d.items || []);
          setTotalUnfiltered(d.total_unfiltered ?? (d.items || []).length);
        }
      } catch {
        setStagedItems([]);
      }
    },
    [authHeaders]
  );

  useEffect(() => {
    loadOverview();
  }, [loadOverview]);

  useEffect(() => {
    loadStaged(subTab, REVIEWABLE_KINDS.includes(subTab) ? statusFilter : "all");
  }, [subTab, statusFilter, loadStaged]);

  const openEvidence = (kind, item) => {
    setEvidenceState({ kind, item });
    setPinEnabled(Boolean(item.public_location_eligible));
    setPinLat(item.authorized_public_lat ?? "");
    setPinLon(item.authorized_public_lon ?? "");
    setPinPrecision(item.location_precision || "City_or_Park_Approximate");
    setPinBasis(item.location_basis || "");
  };

  const openExistingFacility = (cid) => {
    if (!cid) return;
    if (onOpenFacility) {
      onOpenFacility(cid);
    } else {
      window.open(`/?tab=data-centers&facility=${encodeURIComponent(cid)}`, "_blank", "noopener,noreferrer");
    }
  };

  const runWorkflow = async (code) => {
    setBusyCode(code);
    setMsg("");
    setErr("");
    try {
      const r = await fetch(`/api/v1/automation/admin/workflows/${encodeURIComponent(code)}/run`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({}),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `Workflow ${code} failed.`);
      setMsg(
        `Workflow ${code} (${d.status}): scanned ${d.items_scanned}, staged ${d.items_staged}, Gemini calls ${d.gemini_calls || 0}, errors ${d.errors_count}.`
      );
      await loadOverview();
      await loadStaged(subTab, statusFilter);
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyCode("");
    }
  };

  const togglePause = async (code) => {
    setMsg("");
    setErr("");
    try {
      const r = await fetch(`/api/v1/automation/admin/workflows/${encodeURIComponent(code)}/toggle-pause`, {
        method: "POST",
        headers: authHeaders(),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not update workflow pause state.");
      setMsg(`Workflow ${code} is now ${d.paused ? "paused" : "resumed"}.`);
      await loadOverview();
    } catch (e) {
      setErr(e.message);
    }
  };

  const reviewItem = async (kind, id, action, customNotes = null) => {
    const finalNotes = (customNotes !== null ? customNotes : notes).trim();
    if (finalNotes.length < 3) {
      setErr("Enter brief review notes (at least 3 characters) before recording a decision.");
      return;
    }
    const payload = { action, review_notes: finalNotes };
    if (kind === "facilities" && action === "approve") {
      if (pinEnabled) {
        const la = Number(pinLat);
        const lo = Number(pinLon);
        if (!Number.isFinite(la) || !Number.isFinite(lo) || la < 5 || la > 38 || lo < 67 || lo > 98) {
          setErr("Authorized public pin requires valid India latitude (5 to 38) and longitude (67 to 98).");
          return;
        }
        payload.public_location_eligible = true;
        payload.display_lat = la;
        payload.display_lon = lo;
        payload.location_precision = pinPrecision;
        payload.location_basis = pinBasis.trim() || "Verified authorized public location";
      } else {
        payload.public_location_eligible = false;
      }
    }

    setBusyAction(`${kind}-${id}-${action}`);
    setMsg("");
    setErr("");
    try {
      const r = await fetch(`/api/v1/automation/admin/${encodeURIComponent(kind)}/${id}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify(payload),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Review action failed.");
      const extraId = d.assigned_canonical_id ? ` (${d.assigned_canonical_id})` : "";
      setMsg(d.note ? `Saved${extraId}: ${d.status}. ${d.note}` : `Saved${extraId}: marked as ${REVIEW_LABEL[d.status] || d.status}.`);
      setNotes("");
      setEvidenceState(null);
      await loadOverview();
      await loadStaged(subTab, statusFilter);
      if (d.overlay_id && onOverlayChanged) await onOverlayChanged();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyAction("");
    }
  };

  const k = overview?.kpis || {};
  const gcap = overview?.gemini_grounding_capability || {};
  const workflows = overview?.workflows || [];
  const backups = overview?.backups || [];
  const summaries = overview?.weekly_summaries || [];
  const errors = overview?.errors || [];

  const renderActionButtons = (kind, it, compact = true) => {
    const canApprove = Boolean(it.eligible_for_approval);
    const ds = it.display_review_status;
    const lockedFinal = ds === "published";
    const isApproved = ds === "approved";
    const btnPad = compact ? { padding: "4px 8px", fontSize: "0.75rem" } : { padding: "6px 12px", fontSize: "0.82rem" };
    const isBusy = busyAction.startsWith(`${kind}-${it.id}-`);

    return (
      <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
        {compact && (
          <button
            type="button"
            className="btn-secondary"
            style={btnPad}
            onClick={() => openEvidence(kind, it)}
          >
            View Evidence
          </button>
        )}
        {isApproved && onSwitchToOverlay && (
          <button
            type="button"
            className="btn"
            style={btnPad}
            onClick={onSwitchToOverlay}
          >
            Publish in Overlay
          </button>
        )}
        {!lockedFinal && !isApproved && (
          <>
            <button
              type="button"
              className="btn"
              style={{
                ...btnPad,
                opacity: canApprove ? 1 : 0.45,
                cursor: canApprove ? "pointer" : "not-allowed",
              }}
              disabled={!canApprove || isBusy}
              title={canApprove ? "Approve into Approved Overlay (requires separate Publish)" : (it.ineligible_reason || "Not eligible for approval")}
              onClick={() => reviewItem(kind, it.id, "approve")}
            >
              Approve
            </button>
            <button
              type="button"
              className="btn-secondary"
              style={btnPad}
              disabled={isBusy}
              onClick={() => reviewItem(kind, it.id, "conflict")}
            >
              Conflict
            </button>
            <button
              type="button"
              className="btn-secondary"
              style={btnPad}
              disabled={isBusy}
              onClick={() => reviewItem(kind, it.id, "request_research")}
            >
              Request Research
            </button>
            <button
              type="button"
              className="btn-secondary"
              style={{ ...btnPad, color: "var(--err)", borderColor: "var(--err-border)" }}
              disabled={isBusy}
              onClick={() => reviewItem(kind, it.id, "reject")}
            >
              Reject
            </button>
          </>
        )}
      </div>
    );
  };

  const renderFilterBar = () => (
    <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12, alignItems: "center" }}>
      {REVIEW_FILTERS.map(([key, label]) => (
        <button
          key={key}
          type="button"
          className={statusFilter === key ? "btn" : "btn-secondary"}
          style={{ padding: "5px 10px", fontSize: "0.78rem" }}
          onClick={() => setStatusFilter(key)}
        >
          {label}
        </button>
      ))}
      <span className="muted-footnote" style={{ margin: "0 0 0 auto" }}>
        Showing {stagedItems.length} of {totalUnfiltered}
      </span>
    </div>
  );

  const renderMatchedFacilityLink = (it) => {
    const m = it.matched_existing_facility;
    if (!m?.canonical_entity_id) {
      if (it.assigned_canonical_id) {
        return (
          <button
            type="button"
            className="source-link"
            style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontSize: "0.82rem" }}
            onClick={() => openExistingFacility(it.assigned_canonical_id)}
          >
            {it.assigned_canonical_id}
          </button>
        );
      }
      return <span className="muted-footnote" style={{ margin: 0 }}>None</span>;
    }
    return (
      <div style={{ display: "flex", flexDirection: "column", gap: 2 }}>
        <button
          type="button"
          className="source-link"
          style={{ background: "none", border: "none", padding: 0, cursor: "pointer", textAlign: "left", fontWeight: 600, fontSize: "0.82rem" }}
          onClick={() => openExistingFacility(m.canonical_entity_id)}
          title={m.match_reason || "Open existing documented facility"}
        >
          {m.canonical_entity_id}
        </button>
        {m.entity_name && (
          <span className="muted-footnote" style={{ margin: 0 }}>{m.entity_name}</span>
        )}
      </div>
    );
  };

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      {msg && <div className="banner-info" style={{ marginBottom: 0 }}>{msg}</div>}
      {err && <div className="banner-err" style={{ marginBottom: 0 }}>{err}</div>}

      {/* Separate Research Discovery KPIs vs Automation Health KPIs */}
      <div style={{ display: "flex", flexDirection: "column", gap: 8 }}>
        <div className="label-sm" style={{ marginLeft: 2 }}>Research Discovery Metrics (Genuine Evidence Only)</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 10 }}>
          {[
            ["New Facilities", k.pending_facilities ?? 0],
            ["Recovered Evidence", k.pending_observations ?? 0],
            ["Proposed Corrections", k.pending_corrections ?? 0],
            ["Published Updates", k.published_updates_count ?? 0],
            ["Extractions (Gemini)", k.observations_extracted_total ?? 0],
            ["Task Queue", k.research_tasks_queued ?? 0],
            ["No-Result Attempts", k.no_result_attempts ?? 0],
            ["Open Conflicts", k.open_conflicts ?? 0],
          ].map(([label, val]) => (
            <div key={label} className="subcard" style={{ padding: "10px 12px" }}>
              <div className="label-sm">{label}</div>
              <div className="tabular-nums" style={{ fontSize: "1.3rem", fontWeight: 700, color: "var(--text)" }}>{val}</div>
            </div>
          ))}
        </div>
        <div className="label-sm" style={{ marginLeft: 2, marginTop: 4 }}>Automation Infrastructure Metrics</div>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(140px, 1fr))", gap: 10 }}>
          {[
            ["Workflow Runs", k.total_executions ?? 0],
            ["Sources Accessed", k.sources_accessed ?? 0],
            ["Monitoring Events", k.monitoring_events_count ?? 0],
            ["Literature Staged", k.literature_count ?? 0],
            ["Backups Verified", k.backups_count ?? 0],
            ["Failed Runs", k.failed_executions ?? 0],
          ].map(([label, val]) => (
            <div key={label} className="subcard" style={{ padding: "10px 12px" }}>
              <div className="label-sm">{label}</div>
              <div className="tabular-nums" style={{ fontSize: "1.15rem", fontWeight: 600, color: "var(--text-secondary)" }}>{val}</div>
            </div>
          ))}
        </div>
      </div>

      {/* Capability & Local n8n Banner */}
      <div className="subcard" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10, fontSize: "0.84rem" }}>
        <div style={{ color: "var(--text-secondary)" }}>
          <strong style={{ color: "var(--text)" }}>Extraction model:</strong> {gcap.structured_extraction_model || "gemini-3.1-flash-lite"}{" "}
          · <strong style={{ color: "var(--text)" }}>Built-in Google Search tool:</strong> unavailable (HTTP 429 on this key tier); live web discovery uses Google News RSS + permitted directories + HTML/PDF parsing.{" "}
          · <a href="http://127.0.0.1:5678/home/workflows" target="_blank" rel="noreferrer" className="source-link">Open n8n</a>
        </div>
        <button
          type="button"
          className="btn-secondary"
          style={{ fontSize: "0.8rem", padding: "6px 12px" }}
          onClick={() => {
            loadOverview();
            loadStaged(subTab, statusFilter);
          }}
        >
          Refresh
        </button>
      </div>

      {/* Sub-navigation */}
      <div className="subnav-pills" style={{ marginBottom: 0 }}>
        {[
          ["facilities", "New Facilities"],
          ["observations", "Recovered Evidence"],
          ["corrections", "Proposed Corrections"],
          ["activity_log", "Research Activity"],
          ["task_queue", "Task Queue"],
          ["monitoring_events", "Monitoring Logs"],
          ["workflows", "Workflows (A to L)"],
          ["literature", "Literature"],
          ["findings", "Audit"],
          ["conflicts", "Conflicts"],
          ["backups", "Backups"],
          ["summary", "Weekly Summary"],
          ["satellite", "Satellite & ₹0 Policy"],
        ].map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={subTab === key ? "btn" : "btn-secondary"}
            onClick={() => {
              setSubTab(key);
              if (REVIEWABLE_KINDS.includes(key)) setStatusFilter("all");
            }}
          >
            {label}
          </button>
        ))}
      </div>

      {/* Evidence Inspection Modal / Panel */}
      {evidenceState && (() => {
        const { kind, item } = evidenceState;
        const ds = item.display_review_status || "pending_review";
        const m = item.matched_existing_facility;
        return (
          <div className="card" style={{ borderColor: "var(--accent)", marginBottom: 0 }}>
            <div style={{ marginBottom: 10 }}>
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: "6px 12px", fontSize: "0.82rem", fontWeight: 600 }}
                onClick={() => setEvidenceState(null)}
              >
                ← Back to list
              </button>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 10, flexWrap: "wrap" }}>
              <div>
                <div className="label-sm">Evidence &amp; Scientific Review</div>
                <h3 style={{ margin: "2px 0 0" }}>{item.facility_name || item.canonical_entity_id || "Candidate"}</h3>
              </div>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <span className={STATUS_BADGE[ds] || "pe-pill pe-pill-info"}>{REVIEW_LABEL[ds] || ds}</span>
              </div>
            </div>

            {!item.eligible_for_approval && item.ineligible_reason && (
              <div className="banner-warn" style={{ marginTop: 12, marginBottom: 0 }}>
                <strong>Approval unavailable:</strong> {item.ineligible_reason}
              </div>
            )}

            <div className="grid-2" style={{ gap: 12, marginTop: 12, fontSize: "0.88rem" }}>
              <div className="subcard">
                <div className="label-sm">Extracted Information</div>
                {kind === "facilities" ? (
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 4 }}>
                    <div><strong>Operator:</strong> {item.operator || "Unavailable"}</div>
                    {item.parent_company && <div><strong>Parent company:</strong> {item.parent_company}</div>}
                    <div><strong>Location:</strong> {[item.city, item.district, item.state_ut].filter(Boolean).join(", ") || "Unavailable"}</div>
                    <div><strong>Operational status:</strong> {formatOpStatus(item.operational_status)}</div>
                    <div><strong>Capacity:</strong> {item.operational_capacity_mw ? `${item.operational_capacity_mw} MW operating` : ""}{item.operational_capacity_mw && item.planned_capacity_mw ? " · " : ""}{item.planned_capacity_mw ? `${item.planned_capacity_mw} MW planned` : (!item.operational_capacity_mw ? "Unavailable" : "")}</div>
                    {item.assigned_canonical_id && <div><strong>Assigned ID:</strong> <code>{item.assigned_canonical_id}</code></div>}
                  </div>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 4, marginTop: 4 }}>
                    <div><strong>Parameter:</strong> {item.parameter_key}</div>
                    {kind === "corrections" && <div><strong>Previous:</strong> {item.existing_value || "Unavailable"}</div>}
                    <div><strong>{kind === "corrections" ? "Proposed:" : "Extracted value:"}</strong> {item.proposed_value || item.value_text || "Unavailable"} {item.unit || ""}</div>
                    <div><strong>Period:</strong> {item.reporting_period || "Not specified"} · <strong>Boundary:</strong> {item.measurement_boundary || "unknown"}</div>
                    {item.canonical_entity_id && (
                      <div>
                        <strong>Facility ID:</strong>{" "}
                        <button
                          type="button"
                          className="source-link"
                          style={{ background: "none", border: "none", padding: 0, cursor: "pointer" }}
                          onClick={() => openExistingFacility(item.canonical_entity_id)}
                        >
                          {item.canonical_entity_id}
                        </button>
                      </div>
                    )}
                  </div>
                )}
              </div>

              <div className="subcard">
                <div className="label-sm">Supporting Sources &amp; Passage</div>
                <div style={{ fontStyle: "italic", color: "var(--text)", marginTop: 4 }}>
                  &ldquo;{item.supporting_passage || "No passage recorded."}&rdquo;
                </div>
                {(item.reason_relevant || item.reason_new || item.reason) && (
                  <div style={{ marginTop: 6, color: "var(--text-secondary)" }}>
                    {item.reason_relevant || item.reason_new || item.reason}
                  </div>
                )}
                {item.source_url && (
                  <div style={{ marginTop: 8 }}>
                    <a href={item.source_url} target="_blank" rel="noreferrer" className="source-link">
                      {item.source_title || item.source_name || "Open supporting source"}
                    </a>
                  </div>
                )}
                {item.verification_limitations && (
                  <div className="muted-footnote" style={{ marginTop: 6, marginBottom: 0 }}>
                    Limitations: {item.verification_limitations}
                  </div>
                )}
              </div>
            </div>

            {/* Identity Verification & Duplicate Match */}
            <div className="subcard" style={{ marginTop: 12, fontSize: "0.86rem" }}>
              <div className="label-sm">Identity Verification &amp; Classification Reason</div>
              <div style={{ marginTop: 4 }}>
                <strong>Comparison class:</strong> {item.comparison_class || item.evidence_classification || "Not classified"}{" "}
                · <strong>Review notes:</strong> {item.review_notes || "No review notes yet."}
              </div>
              {m?.canonical_entity_id ? (
                <div style={{ marginTop: 6 }}>
                  <strong>Matched existing facility:</strong>{" "}
                  <button
                    type="button"
                    className="source-link"
                    style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontWeight: 600 }}
                    onClick={() => openExistingFacility(m.canonical_entity_id)}
                  >
                    {m.canonical_entity_id}
                  </button>
                  {m.entity_name ? ` (${m.entity_name})` : ""}
                  {m.match_reason ? ` · ${m.match_reason}` : ""}
                </div>
              ) : (
                <div style={{ marginTop: 4, color: "var(--text-secondary)" }}>
                  No existing duplicate facility matched in the current inventory.
                </div>
              )}
            </div>

            {/* Optional Authorized Public Pin (ONLY for eligible new facility approvals) */}
            {kind === "facilities" && item.eligible_for_approval && (
              <div className="subcard" style={{ marginTop: 12, fontSize: "0.86rem" }}>
                <label className="checkbox-label" style={{ fontWeight: 600 }}>
                  <input
                    type="checkbox"
                    checked={pinEnabled}
                    onChange={(e) => setPinEnabled(e.target.checked)}
                  />
                  Authorize public map pin (leave unchecked for inventory-only record)
                </label>
                <div className="muted-footnote" style={{ marginTop: 4, marginBottom: pinEnabled ? 10 : 0 }}>
                  Only check when non-sensitive, publicly verified coordinates are confirmed. Otherwise this facility stays searchable without placing a map pin.
                </div>
                {pinEnabled && (
                  <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(150px, 1fr))", gap: 8 }}>
                    <input className="input" placeholder="Latitude (e.g. 17.44)" value={pinLat} onChange={(e) => setPinLat(e.target.value)} />
                    <input className="input" placeholder="Longitude (e.g. 78.38)" value={pinLon} onChange={(e) => setPinLon(e.target.value)} />
                    <select className="input" value={pinPrecision} onChange={(e) => setPinPrecision(e.target.value)}>
                      <option value="City_or_Park_Approximate">City / Park Approximate</option>
                      <option value="District_Approximate">District Approximate</option>
                      <option value="Public_Campus_Verified">Public Campus Verified</option>
                    </select>
                    <input className="input" placeholder="Location basis / source" value={pinBasis} onChange={(e) => setPinBasis(e.target.value)} />
                  </div>
                )}
              </div>
            )}

            {/* Notes + Controls */}
            <div style={{ marginTop: 12, display: "flex", flexDirection: "column", gap: 10 }}>
              <input
                className="input"
                placeholder="Review notes (required before Approve, Conflict, Request Research, or Reject)"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8 }}>
                {renderActionButtons(kind, item, false)}
                <button
                  type="button"
                  className="btn-secondary"
                  style={{ padding: "6px 12px", fontSize: "0.82rem" }}
                  onClick={() => setEvidenceState(null)}
                >
                  ← Back to list
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Shared Review Notes Input for Table Actions */}
      {REVIEWABLE_KINDS.includes(subTab) && !evidenceState && (
        <input
          className="input"
          placeholder="Review notes (required before Approve, Conflict, Request Research, or Reject)"
          value={notes}
          onChange={(e) => setNotes(e.target.value)}
        />
      )}

      {/* New Facilities */}
      {subTab === "facilities" && !evidenceState && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Discovered New Data Center Candidates</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            Operational status reflects the facility&apos;s real-world lifecycle. Research review status reflects verification eligibility. Approval never publishes automatically; use the Approved Overlay tab to publish.
          </p>
          {renderFilterBar()}
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No facility candidates match this filter.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Facility</th>
                    <th>Operator</th>
                    <th>Location</th>
                    <th>Operational Status</th>
                    <th>Research Review Status</th>
                    <th>Matched Existing</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {stagedItems.map((it) => {
                    const ds = it.display_review_status || "pending_review";
                    return (
                      <tr key={it.id}>
                        <td>
                          <strong>{it.facility_name}</strong>
                          {(it.operational_capacity_mw || it.planned_capacity_mw) && (
                            <div className="muted-footnote" style={{ margin: 0 }}>
                              {it.operational_capacity_mw ? `${it.operational_capacity_mw} MW op.` : ""}
                              {it.operational_capacity_mw && it.planned_capacity_mw ? " · " : ""}
                              {it.planned_capacity_mw ? `${it.planned_capacity_mw} MW planned` : ""}
                            </div>
                          )}
                        </td>
                        <td>{it.operator || "N/A"}</td>
                        <td>{[it.city, it.state_ut].filter(Boolean).join(", ") || "N/A"}</td>
                        <td style={{ whiteSpace: "nowrap" }}>{formatOpStatus(it.operational_status)}</td>
                        <td>
                          <span className={STATUS_BADGE[ds] || "pe-pill pe-pill-info"}>{REVIEW_LABEL[ds] || ds}</span>
                          {!it.eligible_for_approval && it.ineligible_reason && ds !== "published" && ds !== "approved" && (
                            <div className="muted-footnote" style={{ margin: "3px 0 0", maxWidth: 220 }}>
                              {it.ineligible_reason}
                            </div>
                          )}
                        </td>
                        <td>{renderMatchedFacilityLink(it)}</td>
                        <td>{renderActionButtons("facilities", it, true)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Recovered Scientific Evidence */}
      {subTab === "observations" && !evidenceState && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Recovered Scientific Evidence</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            Only source-backed values extracted by Gemini appear here. Missing-parameter tasks live in Task Queue.
          </p>
          {renderFilterBar()}
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No recovered observations match this filter.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Facility</th>
                    <th>Parameter</th>
                    <th>Value</th>
                    <th>Research Review Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {stagedItems.map((it) => {
                    const ds = it.display_review_status || "pending_review";
                    return (
                      <tr key={it.id}>
                        <td>
                          <strong>{it.facility_name || it.canonical_entity_id}</strong>
                          {it.canonical_entity_id && (
                            <div>
                              <button
                                type="button"
                                className="source-link"
                                style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontSize: "0.78rem" }}
                                onClick={() => openExistingFacility(it.canonical_entity_id)}
                              >
                                {it.canonical_entity_id}
                              </button>
                            </div>
                          )}
                        </td>
                        <td>{it.parameter_key}</td>
                        <td><strong>{it.value_text} {it.unit || ""}</strong></td>
                        <td>
                          <span className={STATUS_BADGE[ds] || "pe-pill pe-pill-info"}>{REVIEW_LABEL[ds] || ds}</span>
                          {!it.eligible_for_approval && it.ineligible_reason && ds !== "published" && ds !== "approved" && (
                            <div className="muted-footnote" style={{ margin: "3px 0 0", maxWidth: 220 }}>
                              {it.ineligible_reason}
                            </div>
                          )}
                        </td>
                        <td>{renderActionButtons("observations", it, true)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Proposed Corrections (scientific only; hash changes excluded) */}
      {subTab === "corrections" && !evidenceState && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Proposed Scientific Corrections</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            Only genuine passage-backed factual changes appear here. Raw content-hash changes are isolated in Monitoring Logs and cannot be approved as corrections.
          </p>
          {renderFilterBar()}
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No scientific corrections match this filter.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Facility</th>
                    <th>Parameter</th>
                    <th>Previous → New</th>
                    <th>Period</th>
                    <th>Research Review Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {stagedItems.map((it) => {
                    const ds = it.display_review_status || "pending_review";
                    return (
                      <tr key={it.id}>
                        <td>
                          <strong>{it.facility_name || it.canonical_entity_id || "N/A"}</strong>
                          {it.canonical_entity_id && (
                            <div>
                              <button
                                type="button"
                                className="source-link"
                                style={{ background: "none", border: "none", padding: 0, cursor: "pointer", fontSize: "0.78rem" }}
                                onClick={() => openExistingFacility(it.canonical_entity_id)}
                              >
                                {it.canonical_entity_id}
                              </button>
                            </div>
                          )}
                        </td>
                        <td>{it.parameter_key}</td>
                        <td>{it.existing_value || "Unavailable"} → <strong>{it.proposed_value} {it.unit || ""}</strong></td>
                        <td>{it.reporting_period || "N/A"}</td>
                        <td>
                          <span className={STATUS_BADGE[ds] || "pe-pill pe-pill-info"}>{REVIEW_LABEL[ds] || ds}</span>
                          {!it.eligible_for_approval && it.ineligible_reason && ds !== "published" && ds !== "approved" && (
                            <div className="muted-footnote" style={{ margin: "3px 0 0", maxWidth: 220 }}>
                              {it.ineligible_reason}
                            </div>
                          )}
                        </td>
                        <td>{renderActionButtons("corrections", it, true)}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Research Activity Log */}
      {subTab === "activity_log" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Gemini Research Activity Log</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>Factual log of queries, retrieved sources, Gemini extractions, comparisons, and no-result attempts.</p>
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No Gemini research runs logged yet. Run WF-A, WF-B, or WF-C to populate.</p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {stagedItems.map((a) => (
                <div key={a.id} className="subcard">
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6 }}>
                    <strong>WF-{a.workflow_code}: {a.objective}</strong>
                    <span className="muted-footnote" style={{ margin: 0 }}>{formatIST(a.created_at)} · {a.duration_ms} ms</span>
                  </div>
                  <div style={{ fontSize: "0.86rem", color: "var(--text-secondary)", marginTop: 6 }}>{a.summary_note}</div>
                  <div className="muted-footnote" style={{ marginTop: 6, marginBottom: 0 }}>
                    <strong>Scientific classification:</strong> Extracted: <strong>{a.observations_extracted ?? "—"}</strong> · Genuinely new/revised: <strong>{a.genuinely_new_count ?? "—"}</strong> · Existing: <strong>{a.existing_count ?? "—"}</strong> · Conflicts: <strong>{a.conflicts_count ?? "—"}</strong> · Incomplete metadata: <strong>{a.incomplete_metadata_count ?? "—"}</strong> · Unsupported/unresolved: <strong>{a.unsupported_or_unresolved_count ?? "—"}</strong>
                  </div>
                  <div className="muted-footnote" style={{ marginTop: 3, marginBottom: 0 }}>
                    <strong>DB storage &amp; retrieval:</strong> Inserted: <strong>{a.inserted_db_count ?? "—"}</strong> · Deduplicated: <strong>{a.deduped_db_count ?? "—"}</strong> · Sources OK: <strong>{a.sources_retrieved}</strong> (unavailable: {a.sources_unavailable}) · Model: <strong>{a.gemini_model || "none"}</strong> ({a.gemini_calls} calls) · No-result: {a.no_result_attempts}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Research Task Queue */}
      {subTab === "task_queue" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Research Priority Task Queue</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>Missing scientific parameters and follow-up research requests awaiting external verification.</p>
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>Queue is empty.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Facility</th><th>Parameter / Task</th><th>Attempts</th><th>Status</th><th>Last Attempt (IST)</th><th>Last Outcome</th></tr></thead>
                <tbody>
                  {stagedItems.map((t) => (
                    <tr key={t.id}>
                      <td><strong>{t.facility_name || t.canonical_entity_id}</strong></td>
                      <td>{t.parameter_key}</td>
                      <td>{t.attempts_count}</td>
                      <td><span className={STATUS_BADGE[t.status] || "pe-pill pe-pill-info"}>{t.status}</span></td>
                      <td style={{ whiteSpace: "nowrap", fontSize: "0.8rem" }}>{formatIST(t.last_attempt_at || t.updated_at || t.created_at)}</td>
                      <td style={{ fontSize: "0.82rem" }}>{t.last_outcome || "Queued"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Source Monitoring Logs */}
      {subTab === "monitoring_events" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Internal Source Monitoring Logs</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>Webpage hash changes are internal triggers only and are never treated as scientific corrections.</p>
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No monitoring events recorded.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead><tr><th>Facility</th><th>Event</th><th>Hash Transition</th><th>Detected (IST)</th><th>Note</th></tr></thead>
                <tbody>
                  {stagedItems.map((m) => (
                    <tr key={m.id}>
                      <td><strong>{m.facility_name || m.canonical_entity_id || "Source"}</strong></td>
                      <td>{m.event_type}</td>
                      <td><code>{m.old_hash || "N/A"}</code> → <code>{m.new_hash || "N/A"}</code></td>
                      <td style={{ whiteSpace: "nowrap", fontSize: "0.8rem" }}>{formatIST(m.detected_at || m.created_at)}</td>
                      <td style={{ fontSize: "0.82rem" }}>{m.note}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Workflows Table */}
      {subTab === "workflows" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Automation Workflows (A to L)</h3>
          <div className="table-scroll">
            <table>
              <thead><tr><th>Code</th><th>Workflow</th><th>Schedule</th><th>Next Run</th><th>Last Status</th><th>Controls</th></tr></thead>
              <tbody>
                {workflows.map((w) => (
                  <tr key={w.code}>
                    <td><strong>{w.code}</strong></td>
                    <td><div style={{ fontWeight: 600 }}>{w.name}</div><div className="muted-footnote" style={{ margin: 0 }}>{w.description}</div></td>
                    <td style={{ whiteSpace: "nowrap" }}>{w.schedule_label}</td>
                    <td style={{ whiteSpace: "nowrap", fontSize: "0.82rem" }}>{w.enabled === 1 ? formatNextRun(w.next_run_at) : "Manual only"}</td>
                    <td>{w.paused === 1 ? <span className="pe-pill pe-pill-warn">paused</span> : (w.last_status ? <span className={STATUS_BADGE[w.last_status] || "pe-pill pe-pill-info"}>{w.last_status}</span> : "Not run")}</td>
                    <td style={{ whiteSpace: "nowrap" }}>
                      <div style={{ display: "flex", gap: 6 }}>
                        <button type="button" className="btn" style={{ padding: "5px 10px", fontSize: "0.78rem" }} disabled={busyCode === w.code || w.is_running === 1} onClick={() => runWorkflow(w.code)}>{busyCode === w.code ? "Running..." : "Run"}</button>
                        <button type="button" className="btn-secondary" style={{ padding: "5px 10px", fontSize: "0.78rem" }} onClick={() => togglePause(w.code)}>{w.paused === 1 ? "Resume" : "Pause"}</button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {errors.length > 0 && (
            <div style={{ marginTop: 16 }}>
              <h4 style={{ marginBottom: 8 }}>Recent Errors</h4>
              <div className="table-scroll">
                <table>
                  <thead><tr><th>WF</th><th>Type</th><th>Message</th><th>Time</th></tr></thead>
                  <tbody>
                    {errors.slice(0, 10).map((er) => (
                      <tr key={er.id}><td><strong>{er.workflow_code}</strong></td><td>{er.error_type}</td><td>{er.message}</td><td style={{ whiteSpace: "nowrap", fontSize: "0.8rem" }}>{formatIST(er.created_at)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Literature Panel (Enhanced Phase 22) */}
      {subTab === "literature" && (
        <LiteraturePanel
          authHeaders={authHeaders}
          onRunWfI={() => runWorkflow("I")}
          runningWfI={busyCode === "I"}
        />
      )}

      {/* Audit / Conflicts */}
      {["findings", "conflicts"].includes(subTab) && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0, textTransform: "capitalize" }}>{subTab}</h3>
          {stagedItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No items recorded yet.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead><tr><th>ID</th><th>Details</th><th>Status</th><th>Source</th></tr></thead>
                <tbody>
                  {stagedItems.map((it) => (
                    <tr key={it.id}>
                      <td>{it.id}</td>
                      <td><strong>{it.title || it.finding_type || it.parameter_key}</strong><div className="muted-footnote" style={{ margin: 0 }}>{it.message || it.notes || it.authors_text || ""}</div></td>
                      <td><span className={STATUS_BADGE[it.review_status || it.severity || it.status] || "pe-pill pe-pill-info"}>{it.review_status || it.severity || it.status}</span></td>
                      <td>{it.source_url ? <a href={it.source_url} target="_blank" rel="noreferrer" className="source-link">Source</a> : formatIST(it.created_at || it.detected_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Backups */}
      {subTab === "backups" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
            <h3 style={{ margin: 0 }}>SQLite-Safe Backups</h3>
            <button type="button" className="btn" disabled={busyCode === "K"} onClick={() => runWorkflow("K")}>{busyCode === "K" ? "Backing up..." : "Run backup now"}</button>
          </div>
          {backups.length === 0 ? <p className="muted-meta">No backups yet.</p> : (
            <div className="table-scroll" style={{ marginTop: 12 }}>
              <table>
                <thead><tr><th>Folder</th><th>Created (IST)</th><th>Size</th><th>Restore Verified</th><th>Manifest SHA-256</th></tr></thead>
                <tbody>
                  {backups.map((b) => (
                    <tr key={b.id}>
                      <td><strong>{b.backup_folder}</strong></td>
                      <td style={{ whiteSpace: "nowrap", fontSize: "0.8rem" }}>{formatIST(b.created_at)}</td>
                      <td>{(b.total_size_bytes / 1024).toFixed(1)} KB</td>
                      <td><span className={b.restore_verified === 1 ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-err"}>{b.restore_verified === 1 ? "Verified" : "Failed"}</span></td>
                      <td><code style={{ fontSize: "0.75rem" }}>{String(b.manifest_sha256).slice(0, 16)}...</code></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Weekly Summary */}
      {subTab === "summary" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 10 }}>
            <h3 style={{ margin: 0 }}>Weekly Research Summary</h3>
            <button type="button" className="btn" disabled={busyCode === "L"} onClick={() => runWorkflow("L")}>{busyCode === "L" ? "Generating..." : "Generate summary"}</button>
          </div>
          {summaries.map((s) => (
            <div key={s.id} className="subcard" style={{ marginTop: 10 }}>
              <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6 }}>
                <span style={{ fontWeight: 600 }}>{s.period_label}</span>
                {s.created_at && <span className="muted-footnote" style={{ margin: 0 }}>{formatIST(s.created_at)}</span>}
              </div>
              <div style={{ fontSize: "0.88rem", color: "var(--text-secondary)", marginTop: 4 }}>{s.summary_text}</div>
            </div>
          ))}
        </div>
      )}

      {/* Phase 23: Satellite & ₹0.00 Zero-Cost Policy */}
      {subTab === "satellite" && (
        <AdminSatellitePanel authHeaders={authHeaders} />
      )}
    </div>
  );
}
