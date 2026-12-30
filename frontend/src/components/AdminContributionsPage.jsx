import React, { useCallback, useEffect, useState } from "react";
import ResearchAutomationTab from "./ResearchAutomationTab.jsx";
import { formatIST } from "../utils/formatIST.js";

const SESSION_KEY = "contrib_admin_session_token";

export default function AdminContributionsPage({ onDataChanged, onOpenFacility }) {
  const [token, setToken] = useState(() => (typeof window !== "undefined" ? window.sessionStorage.getItem(SESSION_KEY) || "" : ""));
  const [password, setPassword] = useState("");
  const [authError, setAuthError] = useState("");
  const [authed, setAuthed] = useState(false);

  const [tab, setTab] = useState("queue"); // queue | overlay | contributors | audit
  const [statusFilter, setStatusFilter] = useState("all");
  const [catFilter, setCatFilter] = useState("all");
  const [search, setSearch] = useState("");

  const [items, setItems] = useState([]);
  const [overlay, setOverlay] = useState([]);
  const [contributors, setContributors] = useState([]);
  const [audit, setAudit] = useState([]);
  const [selected, setSelected] = useState(null);
  const [reviewNotes, setReviewNotes] = useState("");
  const [correctedVal, setCorrectedVal] = useState("");
  const [conflictFlag, setConflictFlag] = useState(false);
  const [actionMsg, setActionMsg] = useState("");
  const [actionErr, setActionErr] = useState("");

  const authHeaders = useCallback(
    () => (token ? { Authorization: `Bearer ${token}` } : {}),
    [token]
  );

  const handleLogout = useCallback(async () => {
    if (token) {
      await fetch("/api/v1/contributions/admin/logout", { method: "POST", headers: authHeaders() }).catch(() => {});
    }
    try { window.sessionStorage.removeItem(SESSION_KEY); } catch { /* ignore */ }
    setToken("");
    setAuthed(false);
    setSelected(null);
  }, [token, authHeaders]);

  const loadData = useCallback(async () => {
    if (!token) return;
    try {
      const me = await fetch("/api/v1/contributions/admin/me", { headers: authHeaders() });
      if (!me.ok) {
        setAuthed(false);
        return;
      }
      setAuthed(true);
      const sp = new URLSearchParams();
      if (statusFilter !== "all") sp.set("status", statusFilter);
      if (catFilter !== "all") sp.set("category", catFilter);
      if (search.trim()) sp.set("search", search.trim());

      const [subR, ovR, ctR, auR] = await Promise.all([
        fetch(`/api/v1/contributions/admin/submissions?${sp.toString()}`, { headers: authHeaders() }),
        fetch("/api/v1/contributions/admin/overlay", { headers: authHeaders() }),
        fetch("/api/v1/contributions/admin/contributors", { headers: authHeaders() }),
        fetch("/api/v1/contributions/admin/audit", { headers: authHeaders() }),
      ]);
      if (subR.ok) setItems((await subR.json()).items || []);
      if (ovR.ok) setOverlay((await ovR.json()).items || []);
      if (ctR.ok) setContributors((await ctR.json()).items || []);
      if (auR.ok) setAudit((await auR.json()).items || []);
    } catch {
      setActionErr("Could not reach admin API.");
    }
  }, [token, authHeaders, statusFilter, catFilter, search]);

  useEffect(() => {
    loadData();
  }, [loadData]);

  const handleLogin = async (e) => {
    e.preventDefault();
    setAuthError("");
    try {
      const r = await fetch("/api/v1/contributions/admin/login", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ password }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Sign-in failed.");
      setToken(d.token);
      setPassword("");
      try { window.sessionStorage.setItem(SESSION_KEY, d.token); } catch { /* ignore */ }
    } catch (err) {
      setAuthError(err.message);
    }
  };

  const openDetail = async (id) => {
    setActionErr("");
    setActionMsg("");
    const r = await fetch(`/api/v1/contributions/admin/submissions/${id}`, { headers: authHeaders() });
    if (r.ok) {
      const d = await r.json();
      setSelected(d);
      setCorrectedVal(d.submission?.proposed_value_text || "");
      setReviewNotes("");
      setConflictFlag(false);
    }
  };

  const runReview = async (action) => {
    if (!selected?.submission?.id) return;
    setActionErr("");
    setActionMsg("");
    const r = await fetch(`/api/v1/contributions/admin/submissions/${selected.submission.id}/review`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({
        action,
        verification_notes: reviewNotes || `Reviewed as ${action}`,
        corrected_value: correctedVal || undefined,
        conflict_flag: conflictFlag,
      }),
    });
    const d = await r.json();
    if (!r.ok) { setActionErr(d.detail || "Review action failed."); return; }
    setActionMsg(`Saved: ${d.reference_code} → ${d.status}${d.overlay_id ? " (overlay approved, NOT published yet. Use Publish in the Overlay tab)" : ""}`);
    await openDetail(selected.submission.id);
    await loadData();
  };

  const publishOverlay = async (oid) => {
    setActionErr("");
    setActionMsg("");
    const r = await fetch(`/api/v1/contributions/admin/overlay/${oid}/publish`, { method: "POST", headers: authHeaders() });
    const d = await r.json();
    if (!r.ok) { setActionErr(d.detail || "Publish failed."); return; }
    setActionMsg(`Published overlay entry #${oid}. Changes are now synchronized across the website.`);
    await loadData();
    onDataChanged?.();
  };

  const rollbackOverlay = async (oid) => {
    const reason = window.prompt("Enter rollback reason (required):") || "";
    if (reason.trim().length < 5) return;
    setActionErr("");
    setActionMsg("");
    const r = await fetch(`/api/v1/contributions/admin/overlay/${oid}/rollback`, {
      method: "POST",
      headers: { "Content-Type": "application/json", ...authHeaders() },
      body: JSON.stringify({ reason }),
    });
    const d = await r.json();
    if (!r.ok) { setActionErr(d.detail || "Rollback failed."); return; }
    setActionMsg(`Rolled back overlay entry #${oid}. Previous database state has been restored.`);
    await loadData();
    onDataChanged?.();
  };

  const downloadAttachment = async (att) => {
    const r = await fetch(`/api/v1/contributions/admin/attachments/${att.id}`, { headers: authHeaders() });
    if (!r.ok) { setActionErr("Could not download attachment."); return; }
    const blob = await r.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = att.original_filename;
    a.click();
    URL.revokeObjectURL(url);
  };

  if (!authed) {
    return (
      <div className="card" style={{ maxWidth: 440, margin: "48px auto", textAlign: "center" }}>
        <div className="apple-feature-kicker">Private Reviewer Access</div>
        <h3 style={{ marginTop: 4 }}>DHARA Administrator Sign In</h3>
        <p className="muted-meta" style={{ marginBottom: 18 }}>
          This review dashboard is protected by server-side authentication configured in the backend environment.
        </p>
        <form onSubmit={handleLogin} style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <input
            className="input"
            type="password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            placeholder="Administrator password"
            required
          />
          <button type="submit" className="btn">Sign in</button>
        </form>
        {authError && <div className="banner-err" style={{ marginTop: 12, marginBottom: 0 }}>{authError}</div>}
      </div>
    );
  }

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div>
          <div className="apple-feature-kicker">Private Review Console</div>
          <h2 style={{ margin: 0, fontSize: "1.6rem", fontWeight: 700, color: "var(--text)" }}>DHARA Contribution Review Dashboard</h2>
        </div>
        <button type="button" className="btn-secondary" onClick={handleLogout}>Sign out</button>
      </div>

      <div className="subnav-pills" style={{ marginBottom: 0 }}>
        <button type="button" className={tab === "queue" ? "btn" : "btn-secondary"} onClick={() => setTab("queue")}>Submissions ({items.length})</button>
        <button type="button" className={tab === "overlay" ? "btn" : "btn-secondary"} onClick={() => { loadData(); setTab("overlay"); }}>Approved Overlay ({overlay.length})</button>
        <button type="button" className={tab === "automation" ? "btn" : "btn-secondary"} onClick={() => setTab("automation")}>Research Automation</button>
        <button type="button" className={tab === "contributors" ? "btn" : "btn-secondary"} onClick={() => setTab("contributors")}>Contributors ({contributors.length})</button>
        <button type="button" className={tab === "audit" ? "btn" : "btn-secondary"} onClick={() => setTab("audit")}>Audit Log ({audit.length})</button>
      </div>

      {tab === "automation" && (
        <ResearchAutomationTab
          authHeaders={authHeaders}
          onOpenFacility={onOpenFacility}
          onSwitchToOverlay={() => {
            loadData();
            setTab("overlay");
          }}
          onOverlayChanged={loadData}
        />
      )}

      {actionMsg && <div className="banner-info" style={{ marginBottom: 0 }}>{actionMsg}</div>}
      {actionErr && <div className="banner-err" style={{ marginBottom: 0 }}>{actionErr}</div>}

      {tab === "queue" && (
        <div className="grid-2" style={{ alignItems: "start" }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginBottom: 12 }}>
              <select className="input" style={{ maxWidth: 155 }} value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
                <option value="all">All statuses</option>
                <option value="submitted">Submitted</option>
                <option value="under_review">Under review</option>
                <option value="needs_evidence">Needs evidence</option>
                <option value="accepted">Accepted</option>
                <option value="rejected">Rejected</option>
                <option value="implemented">Implemented</option>
                <option value="duplicate">Duplicate</option>
              </select>
              <select className="input" style={{ maxWidth: 155 }} value={catFilter} onChange={(e) => setCatFilter(e.target.value)}>
                <option value="all">All types</option>
                <option value="correction">Correction</option>
                <option value="missing_data">Missing data</option>
                <option value="new_facility">New facility</option>
                <option value="feature">Feature</option>
                <option value="problem">Problem</option>
              </select>
              <input className="input" style={{ maxWidth: 180 }} value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search..." />
            </div>

            {items.length === 0 ? (
              <p className="muted-meta">No submissions match your filters.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 8, maxHeight: 520, overflowY: "auto" }}>
                {items.map((it) => (
                  <button
                    key={it.id}
                    type="button"
                    className="subcard"
                    onClick={() => openDetail(it.id)}
                    style={{
                      textAlign: "left",
                      cursor: "pointer",
                      borderColor: selected?.submission?.id === it.id ? "var(--accent)" : "var(--border-subtle)",
                    }}
                  >
                    <div style={{ display: "flex", justifyContent: "space-between", gap: 6, flexWrap: "wrap" }}>
                      <strong>{it.reference_code}</strong>
                      <span className="pe-pill pe-pill-info">{it.status}</span>
                    </div>
                    <div style={{ fontSize: "0.82rem", color: "var(--text)", marginTop: 4 }}>
                      {it.category.replace("_", " ")} {it.facility_name_snapshot ? `• ${it.facility_name_snapshot}` : ""}
                    </div>
                    <div className="muted-footnote" style={{ marginTop: 2 }}>
                      {it.display_name} • {formatIST(it.created_at)}
                    </div>
                  </button>
                ))}
              </div>
            )}
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            {!selected ? (
              <p className="muted-meta" style={{ margin: 0 }}>Select a submission to inspect side-by-side scientific evidence and record a review decision.</p>
            ) : (
              <div style={{ display: "flex", flexDirection: "column", gap: 12 }}>
                <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
                  <button
                    type="button"
                    className="btn-secondary"
                    style={{ padding: "5px 11px", fontSize: "0.78rem" }}
                    onClick={() => setSelected(null)}
                  >
                    ← Back to submissions
                  </button>
                  <span className="pe-pill pe-pill-info">{selected.submission.status}</span>
                </div>
                <h3 style={{ margin: 0 }}>{selected.submission.reference_code}</h3>

                {/* Side-by-side Scientific Comparison */}
                <div className="grid-2" style={{ gap: 10 }}>
                  <div className="subcard">
                    <div className="label-sm">Existing Research Record</div>
                    <div style={{ fontSize: "0.84rem", marginTop: 4 }}>
                      <div><strong>Facility:</strong> {selected.live_v8_snapshot?.entity_name || "N/A"}</div>
                      <div><strong>Parameter:</strong> {selected.submission.parameter_key || "N/A"}</div>
                      <div><strong>Value:</strong> {selected.submission.existing_value_text || <span className="text-unavail">Unavailable</span>}</div>
                      <div><strong>Boundary:</strong> {selected.live_v8_snapshot?.existing_boundary || "N/A"}</div>
                      {selected.live_v8_snapshot?.existing_source && (
                        <a href={selected.live_v8_snapshot.existing_source} target="_blank" rel="noreferrer" className="source-link">Existing source ↗</a>
                      )}
                    </div>
                  </div>
                  <div className="subcard">
                    <div className="label-sm">Proposed Contribution</div>
                    <div style={{ fontSize: "0.84rem", marginTop: 4 }}>
                      <div><strong>Value:</strong> {selected.submission.proposed_value_text || "N/A"} {selected.submission.unit || ""}</div>
                      <div><strong>Period:</strong> {selected.submission.reporting_period || "N/A"}</div>
                      <div><strong>Boundary:</strong> {selected.submission.measurement_boundary || "N/A"}</div>
                      <div><strong>Contributor:</strong> {selected.submission.display_name}{selected.submission.contact_email_private ? ` (${selected.submission.contact_email_private})` : ""}</div>
                    </div>
                  </div>
                </div>

                <div className="subcard" style={{ fontSize: "0.85rem" }}>
                  <strong>Explanation:</strong> {selected.submission.explanation}
                </div>

                {selected.sources?.length > 0 && (
                  <div style={{ fontSize: "0.84rem" }}>
                    <strong>Submitted Sources:</strong>
                    <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                      {selected.sources.map((s) => (
                        <li key={s.id}>
                          <a href={s.url} target="_blank" rel="noreferrer" className="source-link">{s.url}</a>
                          {s.page_or_section ? ` (${s.page_or_section})` : ""}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {selected.attachments?.length > 0 && (
                  <div style={{ fontSize: "0.84rem" }}>
                    <strong>Private Attachments:</strong>
                    <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginTop: 4 }}>
                      {selected.attachments.map((att) => (
                        <button key={att.id} type="button" className="btn-secondary" style={{ fontSize: "0.78rem", padding: "4px 10px" }} onClick={() => downloadAttachment(att)}>
                          Download {att.original_filename}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <label className="calc-lbl">Verified value override (optional)
                  <input className="input" value={correctedVal} onChange={(e) => setCorrectedVal(e.target.value)} />
                </label>
                <label className="calc-lbl">Verification findings / reason (required for approve/reject)
                  <textarea className="input" rows={2} value={reviewNotes} onChange={(e) => setReviewNotes(e.target.value)} placeholder="Record source check, boundary verification, and reason..." />
                </label>
                <label className="checkbox-label">
                  <input type="checkbox" checked={conflictFlag} onChange={(e) => setConflictFlag(e.target.checked)} />
                  Flag as conflicting evidence (preserve alongside existing value)
                </label>

                <div style={{ display: "flex", flexWrap: "wrap", gap: 6 }}>
                  <button type="button" className="btn" onClick={() => runReview("approve")}>Approve (Unpublished)</button>
                  <button type="button" className="btn-secondary" onClick={() => runReview("under_review")}>Under Review</button>
                  <button type="button" className="btn-secondary" onClick={() => runReview("needs_evidence")}>Request Evidence</button>
                  <button type="button" className="btn-secondary" onClick={() => runReview("implemented")}>Mark Implemented</button>
                  <button type="button" className="btn-secondary" onClick={() => runReview("duplicate")}>Mark Duplicate</button>
                  <button type="button" className="btn-secondary" onClick={() => runReview("quarantine_conflict")}>Quarantine Conflict</button>
                  <button type="button" className="btn-secondary" style={{ color: "var(--err)", borderColor: "var(--err-border)" }} onClick={() => runReview("reject")}>Reject</button>
                </div>
              </div>
            )}
          </div>
        </div>
      )}

      {tab === "overlay" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Approved Research Updates (Separate from Main Database)</h3>
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Ref</th>
                  <th>Facility</th>
                  <th>Parameter</th>
                  <th>Old → New</th>
                  <th>Status</th>
                  <th>Actions</th>
                </tr>
              </thead>
              <tbody>
                {overlay.map((o) => (
                  <tr key={o.id}>
                    <td>{o.id}</td>
                    <td>
                      <div><strong>{o.canonical_entity_id || o.reference_code}</strong></div>
                      {o.canonical_entity_id && o.reference_code && o.canonical_entity_id !== o.reference_code && (
                        <div className="muted-footnote" style={{ fontSize: "0.72rem" }}>Ref: {o.reference_code}</div>
                      )}
                    </td>
                    <td>{o.facility_name || o.canonical_entity_id || "N/A"}</td>
                    <td>{o.parameter_key}</td>
                    <td>{o.original_value || "N/A"} → <strong>{o.new_value} {o.new_unit || ""}</strong></td>
                    <td><span className="pe-pill pe-pill-info">{o.approval_status}</span></td>
                    <td style={{ display: "flex", gap: 6 }}>
                      {o.approval_status === "approved" && (
                        <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: "0.76rem" }} onClick={() => publishOverlay(o.id)}>Publish</button>
                      )}
                      {(o.approval_status === "published" || o.approval_status === "approved") && (
                        <button type="button" className="btn-secondary" style={{ padding: "4px 10px", fontSize: "0.76rem" }} onClick={() => rollbackOverlay(o.id)}>Rollback</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "contributors" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Contributor Records (Private Admin View)</h3>
          <div className="table-scroll">
            <table>
              <thead><tr><th>ID</th><th>Display Name</th><th>Org (Self-Reported)</th><th>Email (Private)</th><th>Consent</th><th>Anon</th></tr></thead>
              <tbody>
                {contributors.map((c) => (
                  <tr key={c.id}>
                    <td>{c.id}</td><td>{c.display_name}</td><td>{c.organization_self_reported || "N/A"}</td>
                    <td>{c.contact_email_private || "N/A"}</td>
                    <td>{c.recognition_consent ? "Yes" : "No"}</td>
                    <td>{c.is_anonymous ? "Yes" : "No"}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {tab === "audit" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Audit Log</h3>
          <div className="table-scroll">
            <table>
              <thead><tr><th>Time (IST)</th><th>Actor</th><th>Action</th><th>Target</th><th>Details</th></tr></thead>
              <tbody>
                {audit.map((a) => (
                  <tr key={a.id}>
                    <td style={{ whiteSpace: "nowrap", fontSize: "0.8rem" }}>{formatIST(a.created_at)}</td><td>{a.actor}</td><td><strong>{a.action}</strong></td>
                    <td>{a.entity_type} {a.entity_id || ""}</td>
                    <td style={{ fontSize: "0.76rem" }}>{a.details_json}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
