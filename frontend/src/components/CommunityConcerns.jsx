import React, { useEffect, useState } from "react";

export default function CommunityConcerns() {
  const [concerns, setConcerns] = useState([]);

  useEffect(() => {
    fetch("/api/concerns").then((r) => r.json()).then((d) => setConcerns(d.concerns || []));
  }, []);

  return (
    <div className="card">
      <h3>Documented US Community & Environmental Concerns ({concerns.length} verified cases)</h3>
      <p style={{ fontSize: "0.88rem", color: "#475569" }}>
        Every entry below is grounded in public municipal records, operator environmental disclosures, or documented investigative reporting.
      </p>
      <div className="table-scroll">
        <table>
          <thead>
            <tr>
              <th>Location</th>
              <th>Category</th>
              <th>Documented Concern &amp; Water Context</th>
              <th>Period &amp; Source</th>
            </tr>
          </thead>
          <tbody>
            {concerns.map((c) => (
              <tr key={c.concern_id}>
                <td><strong>{c.location}</strong><br /><small>Linked Entity: {c.entity_id}</small></td>
                <td><span className="badge badge-warn">{c.category}</span></td>
                <td>{c.summary}<br /><small><strong>Watershed / Supply:</strong> {c.water_context}</small></td>
                <td>
                  {c.reporting_period}<br />
                  <a href={c.source_url} target="_blank" rel="noreferrer">Verified Source</a>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
