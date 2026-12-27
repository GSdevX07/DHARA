import React, { useEffect, useState } from "react";

export default function CommunityConcerns() {
  const [concerns, setConcerns] = useState([]);

  useEffect(() => {
    fetch("/api/concerns")
      .then((r) => r.json())
      .then((d) => setConcerns(d.concerns || []))
      .catch(() => {});
  }, []);

  return (
    <div className="card">
      <h3>Community &amp; Water Concerns ({concerns.length} documented cases)</h3>
      <p className="muted-meta" style={{ marginTop: 0 }}>
        Real examples from public city records, company disclosures, and investigative news where residents or local governments raised questions about data center water or power use.
      </p>
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(300px, 1fr))", gap: 12 }}>
        {concerns.map((c) => (
          <div key={c.concern_id} className="subcard" style={{ display: "flex", flexDirection: "column", gap: 6 }}>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, flexWrap: "wrap" }}>
              <strong style={{ fontSize: "0.95rem", color: "#142c4c" }}>{c.location}</strong>
              <span className="pe-pill pe-pill-warn">{c.category}</span>
            </div>
            <p style={{ margin: 0, fontSize: "0.86rem", color: "#334155" }}>{c.summary}</p>
            <div style={{ fontSize: "0.78rem", color: "#5b6b7f" }}>
              <strong>Local water source:</strong> {c.water_context}
            </div>
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "auto", paddingTop: 6, fontSize: "0.78rem" }}>
              <span style={{ color: "#64748b" }}>{c.reporting_period}</span>
              <a href={c.source_url} target="_blank" rel="noreferrer" className="source-link">Read source →</a>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
