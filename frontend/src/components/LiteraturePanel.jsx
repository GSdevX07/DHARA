import React, { useCallback, useEffect, useMemo, useState } from "react";
import { formatIST } from "../utils/formatIST.js";

const DEPTH_BADGE = {
  full_text: { cls: "pe-pill pe-pill-ok", label: "Full-text analysis" },
  selected_full_text_excerpts: { cls: "pe-pill pe-pill-ok", label: "Selected full-text excerpts" },
  abstract_only: { cls: "pe-pill pe-pill-info", label: "Abstract-only analysis" },
  metadata_only: { cls: "pe-pill pe-pill-warn", label: "Metadata only" },
};

const PEER_LABEL = {
  peer_reviewed_journal: "Peer-reviewed journal",
  journal_peer_review_unverified: "Journal article (peer review unverified)",
  preprint_not_peer_reviewed: "Preprint (not peer-reviewed)",
  editorial_reviewed_book_chapter: "Book chapter (editorial review)",
  conference_proceedings_review: "Conference proceedings",
  institutional_standard_or_report: "Institutional report / standard",
  unverified_repository_upload: "Repository upload (unverified)",
  unverified: "Unverified",
};

const REL_BADGE = {
  high: "pe-pill pe-pill-ok",
  medium: "pe-pill pe-pill-info",
  low: "pe-pill pe-pill-warn",
  none: "pe-pill pe-pill-err",
};

const STATUS_BADGE = {
  pending: "pe-pill pe-pill-info",
  accepted: "pe-pill pe-pill-ok",
  relevant: "pe-pill pe-pill-ok",
  already_reviewed: "pe-pill pe-pill-warn",
  needs_research: "pe-pill pe-pill-info",
  dismissed: "pe-pill pe-pill-err",
};

const STATUS_LABEL = {
  pending: "Pending review",
  accepted: "Accepted",
  relevant: "Relevant",
  already_reviewed: "Already reviewed",
  needs_research: "Research requested",
  dismissed: "Rejected",
};

function fmtType(raw) {
  if (!raw) return "Unknown";
  return String(raw).replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase());
}

export default function LiteraturePanel({ authHeaders, onRunWfI, runningWfI }) {
  const [view, setView] = useState("discovered"); // discovered | register
  const [filter, setFilter] = useState("all"); // all | pending | new | already_reviewed | accepted | needs_research | dismissed
  const [items, setItems] = useState([]);
  const [registerItems, setRegisterItems] = useState([]);
  const [selected, setSelected] = useState(null);
  const [notes, setNotes] = useState("");
  const [busyId, setBusyId] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");

  const loadAll = useCallback(async () => {
    try {
      const [lr, rr] = await Promise.all([
        fetch("/api/v1/automation/admin/staged?kind=literature", { headers: authHeaders() }),
        fetch("/api/v1/automation/admin/literature-register", { headers: authHeaders() }),
      ]);
      const ld = await lr.json().catch(() => ({}));
      const rd = await rr.json().catch(() => ({}));
      if (lr.ok) {
        const list = ld.items || [];
        setItems(list);
        setSelected((prev) => (prev ? list.find((x) => x.id === prev.id) || prev : null));
      }
      if (rr.ok) setRegisterItems(rd.items || []);
    } catch {
      setErr("Could not load literature records.");
    }
  }, [authHeaders]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  const counts = useMemo(() => {
    const c = { full: 0, abs: 0, meta: 0, dup: 0, acc: 0 };
    for (const it of items) {
      if (it.analysis_depth === "full_text" || it.analysis_depth === "selected_full_text_excerpts") c.full += 1;
      else if (it.analysis_depth === "abstract_only") c.abs += 1;
      else c.meta += 1;
      if (it.is_already_reviewed === 1) c.dup += 1;
      if (it.review_status === "accepted") c.acc += 1;
    }
    return c;
  }, [items]);

  const filtered = useMemo(() => {
    return items.filter((it) => {
      if (filter === "all") return true;
      if (filter === "pending") return it.review_status === "pending";
      if (filter === "new") return it.is_already_reviewed !== 1;
      if (filter === "already_reviewed") return it.is_already_reviewed === 1 || it.review_status === "already_reviewed";
      if (filter === "accepted") return it.review_status === "accepted";
      if (filter === "needs_research") return it.review_status === "needs_research";
      if (filter === "dismissed") return it.review_status === "dismissed";
      return true;
    });
  }, [items, filter]);

  const runAnalysis = async (litId) => {
    setBusyId(`an-${litId}`);
    setMsg("");
    setErr("");
    try {
      const r = await fetch(`/api/v1/automation/admin/literature/${litId}/analyze`, {
        method: "POST",
        headers: authHeaders(),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Analysis failed.");
      setMsg(
        `Analyzed #${litId} (${d.analysis_depth}, ${d.is_already_reviewed ? `matched ${d.matched_ref_id}` : "new publication"}, model: ${d.gemini_model || "none"}).`
      );
      await loadAll();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyId(null);
    }
  };

  const reviewPaper = async (litId, action) => {
    const finalNotes = notes.trim();
    if (finalNotes.length < 3) {
      setErr("Enter brief review notes (at least 3 characters) before recording a decision.");
      return;
    }
    setBusyId(`rv-${litId}-${action}`);
    setMsg("");
    setErr("");
    try {
      const r = await fetch(`/api/v1/automation/admin/literature/${litId}/review`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...authHeaders() },
        body: JSON.stringify({ action, review_notes: finalNotes }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Review decision failed.");
      setMsg(d.note || `Updated publication #${litId} to ${STATUS_LABEL[d.status] || d.status}.`);
      setNotes("");
      await loadAll();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusyId(null);
    }
  };

  const openUrl = (it) => it.oa_pdf_url || it.source_url || (it.doi ? (String(it.doi).startsWith("http") ? it.doi : `https://doi.org/${it.doi}`) : "");

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      {msg && <div className="banner-info" style={{ marginBottom: 0 }}>{msg}</div>}
      {err && <div className="banner-err" style={{ marginBottom: 0 }}>{err}</div>}

      {/* Top Controls & Summary */}
      <div className="subcard" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <div style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" className={view === "discovered" ? "btn" : "btn-secondary"} style={{ padding: "6px 12px", fontSize: "0.82rem" }} onClick={() => setView("discovered")}>
            Discovered Papers ({items.length})
          </button>
          <button type="button" className={view === "register" ? "btn" : "btn-secondary"} style={{ padding: "6px 12px", fontSize: "0.82rem" }} onClick={() => setView("register")}>
            Accepted Register v1.0 ({registerItems.length})
          </button>
          <span className="muted-footnote" style={{ margin: "0 0 0 6px" }}>
            Full-text: <strong>{counts.full}</strong> · Abstract-only: <strong>{counts.abs}</strong> · Metadata-only: <strong>{counts.meta}</strong> · Already reviewed: <strong>{counts.dup}</strong>
          </span>
        </div>
        <div style={{ display: "flex", gap: 6 }}>
          {onRunWfI && (
            <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.8rem" }} disabled={runningWfI} onClick={async () => { await onRunWfI(); await loadAll(); }}>
              {runningWfI ? "Running WF-I..." : "Run WF-I"}
            </button>
          )}
          <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.8rem" }} onClick={loadAll}>
            Refresh
          </button>
        </div>
      </div>

      {/* Detailed Research Analysis Panel */}
      {selected && view === "discovered" && (() => {
        const db = DEPTH_BADGE[selected.analysis_depth] || DEPTH_BADGE.metadata_only;
        const paperLink = openUrl(selected);
        return (
          <div className="card" style={{ borderColor: "var(--accent)", marginBottom: 0 }}>
            <div style={{ marginBottom: 12 }}>
              <button
                type="button"
                className="btn-secondary"
                style={{ padding: "6px 12px", fontSize: "0.82rem", fontWeight: 600 }}
                onClick={() => setSelected(null)}
              >
                ← Back to papers
              </button>
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "flex-start", gap: 12, flexWrap: "wrap" }}>
              <div style={{ flex: 1, minWidth: 260 }}>
                <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center", marginBottom: 6 }}>
                  <span className={db.cls}>{db.label}</span>
                  <span className={STATUS_BADGE[selected.review_status] || "pe-pill pe-pill-info"}>{STATUS_LABEL[selected.review_status] || selected.review_status}</span>
                  {selected.project_relevance && (
                    <span className={REL_BADGE[selected.project_relevance] || "pe-pill pe-pill-info"}>Relevance: {selected.project_relevance}</span>
                  )}
                  {selected.is_already_reviewed === 1 && (
                    <span className="pe-pill pe-pill-warn">Already reviewed ({selected.matched_ref_id})</span>
                  )}
                  {selected.register_code && (
                    <span className="pe-pill pe-pill-ok">{selected.register_code}</span>
                  )}
                </div>
                <h3 style={{ margin: "2px 0 4px", fontSize: "1.15rem", lineHeight: 1.35 }}>{selected.title}</h3>
                <div className="muted-meta" style={{ fontSize: "0.86rem", marginBottom: 0 }}>
                  {selected.authors_text || "Authors unavailable"} · {selected.publication_year || "n.d."} · {selected.venue || selected.source_api}
                </div>
              </div>
              <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                {paperLink && (
                  <a href={paperLink} target="_blank" rel="noreferrer" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.8rem", textDecoration: "none" }}>
                    Open original paper
                  </a>
                )}
                <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.8rem" }} disabled={busyId === `an-${selected.id}`} onClick={() => runAnalysis(selected.id)}>
                  {busyId === `an-${selected.id}` ? "Analyzing..." : "Re-analyze"}
                </button>
              </div>
            </div>

            {/* Metadata Grid */}
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(190px, 1fr))", gap: 10, marginTop: 14, fontSize: "0.84rem" }}>
              <div className="subcard">
                <div className="label-sm">Publication Type</div>
                <div>{fmtType(selected.publication_type)}</div>
              </div>
              <div className="subcard">
                <div className="label-sm">Peer-Review Status</div>
                <div>{PEER_LABEL[selected.peer_review_status] || fmtType(selected.peer_review_status)}</div>
              </div>
              <div className="subcard">
                <div className="label-sm">DOI &amp; Source</div>
                <div style={{ wordBreak: "break-all" }}>{selected.doi || selected.source_api}</div>
              </div>
              <div className="subcard">
                <div className="label-sm">Applicable M1 to M8 Models</div>
                <div>
                  {(selected.applicable_models || []).length > 0
                    ? selected.applicable_models.map((m) => (
                        <span key={m} className="pe-pill pe-pill-info" style={{ marginRight: 4 }}>{m}</span>
                      ))
                    : "None identified"}
                </div>
              </div>
            </div>

            {/* Existing Register Match Alert */}
            {selected.is_already_reviewed === 1 && (
              <div className="banner-warn" style={{ marginTop: 12, marginBottom: 0 }}>
                <strong>Matched existing reviewed literature:</strong> {selected.matched_ref_id} ({selected.matched_source}, {selected.match_type}, score {selected.match_score}). {selected.matched_citation}
              </div>
            )}

            {/* Scientific Analysis Content */}
            <div className="grid-2" style={{ gap: 12, marginTop: 12, fontSize: "0.88rem" }}>
              <div className="subcard">
                <div className="label-sm">Research Objective</div>
                <p style={{ margin: "4px 0 10px" }}>{selected.research_objective || "Not yet analyzed."}</p>
                <div className="label-sm">Key Scientific Findings</div>
                {(selected.key_findings || []).length > 0 ? (
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {selected.key_findings.map((f, i) => <li key={i} style={{ marginBottom: 4 }}>{f}</li>)}
                  </ul>
                ) : (
                  <p className="muted-footnote" style={{ margin: "4px 0 0" }}>No findings extracted from accessible content.</p>
                )}
              </div>

              <div className="subcard">
                <div className="label-sm">Relevance to Our Project</div>
                <p style={{ margin: "4px 0 10px" }}>{selected.relevance_note || "Not yet assessed."}</p>
                <div className="label-sm">Potential Improvements (No Auto-Changes)</div>
                <p style={{ margin: "4px 0 10px" }}>{selected.potential_improvements || "None noted."}</p>
                <div className="label-sm">Scientific Limitations</div>
                <p style={{ margin: "4px 0 0", color: "var(--text-secondary)" }}>{selected.scientific_limitations || "None noted."}</p>
              </div>
            </div>

            <div className="grid-2" style={{ gap: 12, marginTop: 12, fontSize: "0.86rem" }}>
              <div className="subcard">
                <div className="label-sm">Relevant Mathematical Equations</div>
                {(selected.relevant_equations || []).length > 0 ? (
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {selected.relevant_equations.map((eq, i) => <li key={i}><code>{eq}</code></li>)}
                  </ul>
                ) : (
                  <p className="muted-footnote" style={{ margin: "4px 0 0" }}>
                    {selected.analysis_depth === "full_text"
                      ? "No explicit mathematical equations extracted from the retrieved open-access excerpt."
                      : "Not accessible in abstract/metadata-only analysis. Equations are never fabricated."}
                  </p>
                )}
              </div>
              <div className="subcard">
                <div className="label-sm">Available Empirical Measurements</div>
                {(selected.empirical_measurements || []).length > 0 ? (
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {selected.empirical_measurements.map((em, i) => <li key={i}>{em}</li>)}
                  </ul>
                ) : (
                  <p className="muted-footnote" style={{ margin: "4px 0 0" }}>
                    {selected.analysis_depth === "full_text"
                      ? "No explicit empirical measurements extracted from the retrieved excerpt."
                      : "Not accessible in abstract/metadata-only analysis. Values are never fabricated."}
                  </p>
                )}
              </div>
            </div>

            {selected.abstract_snippet && (
              <details className="subcard" style={{ marginTop: 12, fontSize: "0.84rem" }}>
                <summary style={{ cursor: "pointer", fontWeight: 600 }}>Retrieved Abstract Text</summary>
                <p style={{ margin: "8px 0 0", color: "var(--text-secondary)", lineHeight: 1.55 }}>{selected.abstract_snippet}</p>
              </details>
            )}

            <div className="muted-footnote" style={{ marginTop: 8, marginBottom: 0 }}>
              Analysis model: <strong>{selected.gemini_model || "pending"}</strong> · Retrieval: {selected.retrieval_notes || "None"} · Mathematical equations, coefficients, and validation results are never modified automatically.
            </div>

            {/* Admin Review Actions */}
            <div style={{ marginTop: 14, display: "flex", flexDirection: "column", gap: 10 }}>
              <input
                className="input"
                placeholder="Review notes (required before Accept, Already Reviewed, Request Research, or Reject)"
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                <button type="button" className="btn" style={{ padding: "6px 12px", fontSize: "0.82rem" }} disabled={Boolean(busyId)} onClick={() => reviewPaper(selected.id, "accept")}>
                  Accept into literature register
                </button>
                <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.82rem" }} disabled={Boolean(busyId)} onClick={() => reviewPaper(selected.id, "already_reviewed")}>
                  Mark as already reviewed
                </button>
                <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.82rem" }} disabled={Boolean(busyId)} onClick={() => reviewPaper(selected.id, "request_research")}>
                  Request further research
                </button>
                <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.82rem", color: "var(--err)", borderColor: "var(--err-border)" }} disabled={Boolean(busyId)} onClick={() => reviewPaper(selected.id, "reject")}>
                  Reject as irrelevant
                </button>
                <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.82rem", marginLeft: "auto" }} onClick={() => setSelected(null)}>
                  ← Back to papers
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Discovered Papers List */}
      {view === "discovered" && !selected && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Scientific Literature Monitoring</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            Papers are checked against V8 and AEC-PI V1 to V1.8 literature registers. Abstract-only and metadata-only reviews are clearly labeled; paywalls are never bypassed.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
            {[
              ["all", "All"],
              ["pending", "Pending"],
              ["new", "New Publications"],
              ["already_reviewed", "Already Reviewed"],
              ["accepted", "Accepted"],
              ["needs_research", "Research Requested"],
              ["dismissed", "Rejected"],
            ].map(([k, lbl]) => (
              <button key={k} type="button" className={filter === k ? "btn" : "btn-secondary"} style={{ padding: "5px 10px", fontSize: "0.78rem" }} onClick={() => setFilter(k)}>
                {lbl}
              </button>
            ))}
          </div>

          {!selected && (
            <input
              className="input"
              style={{ marginBottom: 12 }}
              placeholder="Review notes (required before quick row actions)"
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          )}

          {filtered.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>No publications match this filter.</p>
          ) : (
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Publication</th>
                    <th>Access Depth</th>
                    <th>Register Check</th>
                    <th>Relevance / Models</th>
                    <th>Status</th>
                    <th>Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {filtered.map((it) => {
                    const db = DEPTH_BADGE[it.analysis_depth] || DEPTH_BADGE.metadata_only;
                    const paperLink = openUrl(it);
                    return (
                      <tr key={it.id}>
                        <td style={{ maxWidth: 320 }}>
                          <div style={{ fontWeight: 600, lineHeight: 1.35 }}>{it.title}</div>
                          <div className="muted-footnote" style={{ margin: "2px 0 0" }}>
                            {it.authors_text || "Authors unavailable"} · {it.publication_year || "n.d."} · {fmtType(it.publication_type)}
                          </div>
                          <div className="muted-footnote" style={{ margin: "1px 0 0" }}>
                            {PEER_LABEL[it.peer_review_status] || fmtType(it.peer_review_status)}
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <span className={db.cls}>{db.label}</span>
                        </td>
                        <td>
                          {it.is_already_reviewed === 1 ? (
                            <div>
                              <span className="pe-pill pe-pill-warn">Already reviewed</span>
                              <div className="muted-footnote" style={{ margin: "2px 0 0" }}>{it.matched_ref_id}</div>
                            </div>
                          ) : (
                            <span className="pe-pill pe-pill-ok">New</span>
                          )}
                        </td>
                        <td>
                          {it.project_relevance && (
                            <span className={REL_BADGE[it.project_relevance] || "pe-pill pe-pill-info"}>{it.project_relevance}</span>
                          )}
                          <div className="muted-footnote" style={{ margin: "3px 0 0" }}>
                            {(it.applicable_models || []).length > 0 ? it.applicable_models.join(", ") : "None"}
                          </div>
                        </td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <span className={STATUS_BADGE[it.review_status] || "pe-pill pe-pill-info"}>{STATUS_LABEL[it.review_status] || it.review_status}</span>
                          {it.register_code && <div className="muted-footnote" style={{ margin: "2px 0 0" }}>{it.register_code}</div>}
                        </td>
                        <td>
                          <div style={{ display: "flex", gap: 6, flexWrap: "wrap" }}>
                            <button type="button" className="btn-secondary" style={{ padding: "4px 8px", fontSize: "0.75rem" }} onClick={() => setSelected(it)}>
                              View analysis
                            </button>
                            {paperLink && (
                              <a href={paperLink} target="_blank" rel="noreferrer" className="btn-secondary" style={{ padding: "4px 8px", fontSize: "0.75rem", textDecoration: "none" }}>
                                Open paper
                              </a>
                            )}
                            {it.review_status !== "accepted" && (
                              <button type="button" className="btn" style={{ padding: "4px 8px", fontSize: "0.75rem" }} disabled={Boolean(busyId)} onClick={() => reviewPaper(it.id, "accept")}>
                                Accept
                              </button>
                            )}
                          </div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </div>
      )}

      {/* Versioned Accepted Literature Register */}
      {view === "register" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ marginBottom: 10 }}>
            <button type="button" className="btn-secondary" style={{ padding: "6px 12px", fontSize: "0.8rem" }} onClick={() => setView("discovered")}>
              ← Back to discovered papers
            </button>
          </div>
          <h3 style={{ marginTop: 0 }}>Accepted Literature Register (v1.0)</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            Versioned bibliography preserved separately from the authoritative V8 database for future research paper preparation.
          </p>
          {registerItems.length === 0 ? (
            <p className="muted-meta" style={{ marginBottom: 0 }}>
              No new publications have been accepted yet. Review a discovered paper and click Accept into literature register.
            </p>
          ) : (
            <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
              {registerItems.map((r) => (
                <div key={r.id} className="subcard">
                  <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6 }}>
                    <strong>{r.register_code} · {r.title}</strong>
                    <span className={(DEPTH_BADGE[r.analysis_depth] || DEPTH_BADGE.metadata_only).cls}>
                      {(DEPTH_BADGE[r.analysis_depth] || DEPTH_BADGE.metadata_only).label}
                    </span>
                  </div>
                  <div className="muted-footnote" style={{ marginTop: 4 }}>{r.citation_text}</div>
                  <div style={{ fontSize: "0.84rem", marginTop: 6 }}>
                    Models: <strong>{(r.applicable_models || []).join(", ") || "None"}</strong> · Peer review: {PEER_LABEL[r.peer_review_status] || r.peer_review_status} · Accepted: {formatIST(r.accepted_at)}
                  </div>
                  {r.source_url && (
                    <div style={{ marginTop: 4 }}>
                      <a href={r.source_url} target="_blank" rel="noreferrer" className="source-link">Open original paper</a>
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
