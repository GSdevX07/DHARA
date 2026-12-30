import React, { useEffect, useState } from "react";

export default function ContributorsPage({ mode = "contributors", embedded = false, onNavigate }) {
  const [contributors, setContributors] = useState([]);
  const [updates, setUpdates] = useState([]);
  const [improvements, setImprovements] = useState([]);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    setLoading(true);
    Promise.all([
      fetch("/api/v1/contributions/contributors").then((r) => (r.ok ? r.json() : { contributors: [] })),
      fetch("/api/v1/contributions/updates").then((r) => (r.ok ? r.json() : { research_updates: [], implemented_improvements: [] })),
    ])
      .then(([c, u]) => {
        setContributors(c.contributors || []);
        setUpdates(u.research_updates || []);
        setImprovements(u.implemented_improvements || []);
      })
      .catch(() => {})
      .finally(() => setLoading(false));
  }, []);

  return (
    <div style={{ width: "100%", maxWidth: 960, margin: "0 auto", display: "flex", flexDirection: "column", gap: 20 }}>
      {!embedded && (
        <div style={{ textAlign: "center", padding: "18px 12px 6px" }}>
          <div className="apple-feature-kicker">{mode === "updates" ? "Research Transparency" : "Research Contributors"}</div>
          <h2 style={{ margin: "0 0 10px", fontSize: "clamp(1.8rem, 3.6vw, 2.5rem)", fontWeight: 700, letterSpacing: "-0.03em", color: "var(--text)" }}>
            {mode === "updates" ? "Research updates." : "Research is better together."}
          </h2>
          <p className="muted-meta" style={{ maxWidth: 620, margin: "0 auto", fontSize: "1rem" }}>
            {mode === "updates"
              ? "A public log of approved, published data corrections and implemented platform improvements."
              : "Recognizing the people who help improve the accuracy, transparency and usefulness of our research."}
          </p>

          <div className="subnav-pills" style={{ marginTop: 18, marginBottom: 0 }}>
            <button type="button" className={mode === "contributors" ? "btn" : "btn-secondary"} onClick={() => onNavigate?.("contributors")}>
              Contributors
            </button>
            <button type="button" className={mode === "updates" ? "btn" : "btn-secondary"} onClick={() => onNavigate?.("updates")}>
              Research Updates
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigate?.("contribute")}>
              Contribute
            </button>
          </div>
        </div>
      )}

      {loading ? (
        <div className="card" style={{ textAlign: "center", color: "var(--text-muted)" }}>Loading…</div>
      ) : mode === "contributors" ? (
        <div className="card">
          {contributors.length === 0 ? (
            <div style={{ textAlign: "center", padding: "36px 16px" }}>
              <p style={{ fontSize: "1.08rem", fontWeight: 600, color: "var(--text)", margin: "0 0 8px" }}>
                Be among the first to contribute to our research.
              </p>
              <p className="muted-meta" style={{ margin: "0 0 18px" }}>
                Only contributors with accepted submissions who explicitly opt into public recognition are listed here.
              </p>
              <button type="button" className="btn" onClick={() => onNavigate?.("contribute")}>
                Submit a contribution
              </button>
            </div>
          ) : (
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 14 }}>
              {contributors.map((c, idx) => (
                <div key={idx} className="subcard">
                  <div style={{ fontWeight: 700, fontSize: "1rem", color: "var(--text)" }}>
                    {c.public_profile_url ? (
                      <a href={c.public_profile_url} target="_blank" rel="noreferrer" className="source-link" style={{ fontSize: "1rem" }}>
                        {c.display_name}
                      </a>
                    ) : (
                      c.display_name
                    )}
                  </div>
                  {c.organization && (
                    <div className="muted-footnote" style={{ marginTop: 2 }}>
                      {c.organization} ({c.organization_note})
                    </div>
                  )}
                  <div style={{ marginTop: 8 }}>
                    <span className="pe-pill pe-pill-info">{c.recognition_category}</span>
                  </div>
                  <div className="muted-meta" style={{ marginTop: 8, fontSize: "0.82rem" }}>
                    {c.accepted_contributions > 0 && <span>{c.accepted_contributions} accepted research {c.accepted_contributions === 1 ? "contribution" : "contributions"}</span>}
                    {c.accepted_contributions > 0 && c.implemented_suggestions > 0 && " • "}
                    {c.implemented_suggestions > 0 && <span>{c.implemented_suggestions} implemented {c.implemented_suggestions === 1 ? "suggestion" : "suggestions"}</span>}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>Published Research Updates</h3>
            {updates.length === 0 ? (
              <p className="muted-meta" style={{ marginBottom: 0 }}>
                No community-submitted corrections have been published yet. Independently researched records remain unchanged.
              </p>
            ) : (
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>Published</th>
                      <th>Facility</th>
                      <th>Parameter</th>
                      <th>Previous</th>
                      <th>Published Update</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {updates.map((u) => (
                      <tr key={u.id}>
                        <td>{String(u.published_at || "").slice(0, 10)}</td>
                        <td><strong>{u.facility_name || u.canonical_entity_id || "N/A"}</strong></td>
                        <td>{String(u.parameter_key || "").replace(/_/g, " ")}</td>
                        <td>{u.original_value || <span className="text-unavail">Unavailable</span>}</td>
                        <td>
                          <strong>{u.new_value} {u.new_unit || ""}</strong>
                          {u.reporting_period && <div className="muted-footnote" style={{ margin: 0 }}>{u.reporting_period}</div>}
                          {u.conflict_flag === 1 && <span className="pe-pill pe-pill-warn" style={{ marginTop: 4 }}>Conflicting evidence noted</span>}
                        </td>
                        <td>
                          {u.new_source_url ? (
                            <a href={u.new_source_url} target="_blank" rel="noreferrer" className="source-link">
                              View source ↗
                            </a>
                          ) : "N/A"}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>

          {improvements.length > 0 && (
            <div className="card" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0 }}>Implemented Website Improvements</h3>
              <ul style={{ margin: 0, paddingLeft: 18, color: "var(--text-secondary)", fontSize: "0.9rem" }}>
                {improvements.map((imp) => (
                  <li key={imp.reference_code}>
                    <strong>{imp.title || "Improvement"}</strong> ({imp.feature_category}) · {String(imp.updated_at || "").slice(0, 10)}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
