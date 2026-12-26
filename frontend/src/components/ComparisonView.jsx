import React, { useEffect, useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";

function renderTextWithLinks(text) {
  if (typeof text !== "string") return text;
  const urlRegex = /(https?:\/\/[^\s)]+)/g;
  const parts = text.split(urlRegex);
  return parts.map((part, idx) =>
    part.startsWith("http://") || part.startsWith("https://") ? (
      <a key={idx} href={part} target="_blank" rel="noreferrer" style={{ wordBreak: "break-all" }}>
        {part}
      </a>
    ) : (
      <React.Fragment key={idx}>{part}</React.Fragment>
    )
  );
}

export default function ComparisonView({ entities = [] }) {
  const [mode, setMode] = useState("pair"); // "pair" (Two-DC) | "groups" (Groups A-D)
  const [leftId, setLeftId] = useState("US-IA-01C");
  const [rightId, setRightId] = useState("SG-01");
  const [pairData, setPairData] = useState(null);
  const [pairError, setPairError] = useState("");
  const [cgwbPair, setCgwbPair] = useState({ left: null, right: null });
  const [groupData, setGroupData] = useState(null);

  useEffect(() => {
    fetch("/api/comparisons").then((r) => r.json()).then(setGroupData).catch(() => {});
  }, []);

  useEffect(() => {
    if (!leftId || !rightId) return;
    setPairError("");
    fetch(`/api/compare/pair?left_id=${encodeURIComponent(leftId)}&right_id=${encodeURIComponent(rightId)}`)
      .then(async (r) => {
        const d = await r.json();
        if (!r.ok) throw new Error(d.detail || "Pair comparison failed");
        return d;
      })
      .then(setPairData)
      .catch((e) => setPairError(e.message));
    Promise.all([
      fetch(`/api/cgwb/spatial-matches/${encodeURIComponent(leftId)}?max_distance_km=50&limit=3`).then((r) => r.json()).catch(() => null),
      fetch(`/api/cgwb/spatial-matches/${encodeURIComponent(rightId)}?max_distance_km=50&limit=3`).then((r) => r.json()).catch(() => null),
    ]).then(([left, right]) => setCgwbPair({ left, right }));
  }, [leftId, rightId]);

  const comparableFindings = pairData?.comparable_findings || [];
  const incompatibleList = pairData?.incompatible_or_unavailable || [];
  const comparisonRows = pairData?.comparison_rows || [];

  return (
    <div>
      <div className="filter-bar" style={{ marginBottom: 14 }}>
        <button className={mode === "pair" ? "btn" : "btn-secondary"} onClick={() => setMode("pair")}>
          Two-Data-Center Side-by-Side Comparison
        </button>
        <button className={mode === "groups" ? "btn" : "btn-secondary"} onClick={() => setMode("groups")}>
          Research Comparison Groups (Groups A–D)
        </button>
      </div>

      {mode === "pair" && (
        <div className="card">
          <h3>Two-Data-Center Side-by-Side Comparison (Boundary-Checked)</h3>
          <div className="banner-warn">
            <strong>Scientific Integrity Rule:</strong> Select any two entities independently. Unavailable values are shown explicitly as <em>Unavailable</em> (never fabricated). Incompatible boundaries (e.g., corporate design PUE vs. operational TTM PUE, differing Grid EF reporting years, or campus water vs. undisclosed facility water) are flagged explicitly.
          </div>

          <div className="grid-2" style={{ marginBottom: 14 }}>
            <div>
              <label style={{ fontWeight: 600, fontSize: "0.88rem", display: "block", marginBottom: 4 }}>
                Facility / Entity A (Left):
              </label>
              <select className="input" value={leftId} onChange={(e) => setLeftId(e.target.value)}>
                {entities.map((e) => (
                  <option key={e.record_id} value={e.record_id}>
                    {e.record_id} — {e.facility_name} ({e.country}) [{e.entity_scope}]
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label style={{ fontWeight: 600, fontSize: "0.88rem", display: "block", marginBottom: 4 }}>
                Facility / Entity B (Right):
              </label>
              <select className="input" value={rightId} onChange={(e) => setRightId(e.target.value)}>
                {entities.map((e) => (
                  <option key={e.record_id} value={e.record_id}>
                    {e.record_id} — {e.facility_name} ({e.country}) [{e.entity_scope}]
                  </option>
                ))}
              </select>
            </div>
          </div>

          {pairError && <div className="banner-warn">{pairError}</div>}

          {pairData && (
            <>
              <div className="subcard" style={{ marginBottom: 16 }}>
                <h4 style={{ marginTop: 0, marginBottom: 8 }}>Automated Comparability &amp; Non-Fabrication Summary</h4>
                <div className="grid-2">
                  <div>
                    <strong style={{ color: "#15803d" }}>Directly Comparable Metrics ({comparableFindings.length}):</strong>
                    {comparableFindings.length > 0 ? (
                      <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: "0.86rem" }}>
                        {comparableFindings.map((text, idx) => (
                          <li key={idx} style={{ marginBottom: 4 }}>{text}</li>
                        ))}
                      </ul>
                    ) : (
                      <p className="muted-meta">No directly comparable operational metrics share the same reporting boundary.</p>
                    )}
                  </div>
                  <div>
                    <strong style={{ color: "#b45309" }}>Unavailable / Boundary-Incompatible ({incompatibleList.length}):</strong>
                    <ul style={{ margin: "6px 0", paddingLeft: 18, fontSize: "0.86rem" }}>
                      {incompatibleList.map((item, idx) => (
                        <li key={idx} style={{ marginBottom: 4 }}>{item}</li>
                      ))}
                    </ul>
                  </div>
                </div>
                <p className="muted-footnote" style={{ marginBottom: 0 }}>
                  <em>{pairData.scientific_caution}</em>
                </p>
              </div>

              <div className="table-scroll" style={{ marginBottom: 16 }}>
                <table>
                  <thead>
                    <tr>
                      <th style={{ width: "21%" }}>Comparison Dimension</th>
                      <th style={{ width: "33%" }}>{pairData.left.facility_name} ({pairData.left.record_id})</th>
                      <th style={{ width: "33%" }}>{pairData.right.facility_name} ({pairData.right.record_id})</th>
                      <th style={{ width: "13%" }}>Status</th>
                    </tr>
                  </thead>
                  <tbody>
                    {comparisonRows.map((row, idx) => (
                      <tr key={idx}>
                        <td><strong>{row.metric}</strong></td>
                        <td style={{ whiteSpace: "pre-line", fontSize: "0.85rem" }}>
                          {renderTextWithLinks(row.left)}
                        </td>
                        <td style={{ whiteSpace: "pre-line", fontSize: "0.85rem" }}>
                          {renderTextWithLinks(row.right)}
                        </td>
                        <td>
                          <span className={`badge ${row.status.startsWith("Comparable") || row.status === "Live Environmental Context" || row.status === "Provenance" ? "badge-ok" : "badge-warn"}`}>
                            {row.status}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {(pairData.left?.country === "India" || pairData.right?.country === "India") && (
                <div className="subcard" style={{ marginBottom: 16 }}>
                  <h4 style={{ marginTop: 0, marginBottom: 8 }}>CGWB Regional Groundwater Screening Context (Phase 7)</h4>
                  <p className="muted-footnote" style={{ marginTop: 0 }}>
                    <em>15 km preliminary local-screening threshold; spatial proximity does NOT establish aquifer connectivity or data-center-caused depletion, and regional well readings (m bgl) are not facility water consumption.</em>
                  </p>
                  <div className="grid-2">
                    {[
                      { label: pairData.left?.facility_name, side: cgwbPair.left },
                      { label: pairData.right?.facility_name, side: cgwbPair.right },
                    ].map((item, idx) => {
                      const top = item.side?.matches?.[0];
                      return (
                        <div key={idx} style={{ background: "#fff", padding: 10, borderRadius: 6, border: "1px solid #e2e8f0", fontSize: "0.84rem" }}>
                          <strong>{item.label}</strong>
                          {item.side?.eligible === false ? (
                            <div style={{ color: "#b45309", marginTop: 4 }}>{item.side.status_note}</div>
                          ) : top ? (
                            <div style={{ marginTop: 4 }}>
                              Nearest Candidate Monitoring Location: <strong>{top.well_village} ({top.candidate_location_id})</strong> — <strong>{top.distance_km} km</strong> ({top.screening_band})<br />
                              Latest Depth: <strong>{top.latest_depth_m_bgl} m bgl</strong> ({top.latest_season}, {top.latest_observation_date})<br />
                              <small>Source PDF: {top.latest_source_file || "CGWB Compilation"} | Well ID missing in PDF ({top.location_matching_confidence}; manual confirmation required)</small>
                            </div>
                          ) : (
                            <div style={{ color: "#64748b", marginTop: 4 }}>
                              {item.side?.status_note || "No CGWB monitoring wells within 50 km."}
                            </div>
                          )}
                        </div>
                      );
                    })}
                  </div>
                </div>
              )}

              {(pairData.left?.measurement_sources || pairData.right?.measurement_sources) && (
                <div className="subcard">
                  <h4 style={{ marginTop: 0, marginBottom: 10 }}>Measurement-Level Source Links &amp; Reporting Periods</h4>
                  <div className="grid-2">
                    {[pairData.left, pairData.right].map((side) => (
                      <div key={side.record_id}>
                        <strong style={{ display: "block", marginBottom: 6 }}>
                          {side.facility_name} ({side.record_id})
                        </strong>
                        <div className="table-scroll" style={{ maxHeight: 240 }}>
                          <table>
                            <thead>
                              <tr>
                                <th>Metric / Context</th>
                                <th>Reporting Period</th>
                                <th>Source</th>
                              </tr>
                            </thead>
                            <tbody>
                              {(side.measurement_sources || []).map((s, sIdx) => (
                                <tr key={sIdx}>
                                  <td>
                                    <strong>{s.label}</strong><br />
                                    <small>{s.quality_class}</small>
                                  </td>
                                  <td><small>{s.reporting_period}</small></td>
                                  <td>
                                    <a href={s.source_url} target="_blank" rel="noreferrer">Open Source</a>
                                  </td>
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    ))}
                  </div>
                </div>
              )}
            </>
          )}
        </div>
      )}

      {mode === "groups" && groupData && (
        <div>
          <div className="banner-warn">
            <strong>Metric Compatibility Policy:</strong> {groupData.policy}
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Group A: Operational TTM PUE (Q2 2026, n = {groupData.group_a_operational_ttm_pue_q2_2026.count})</h3>
              <p className="muted-meta">
                Homogeneous Mean = <strong>{groupData.group_a_operational_ttm_pue_q2_2026.homogeneous_mean_ttm_pue}</strong> | Range: {groupData.group_a_operational_ttm_pue_q2_2026.min_ttm_pue}–{groupData.group_a_operational_ttm_pue_q2_2026.max_ttm_pue}.
              </p>
              <div style={{ height: 280 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={groupData.group_a_operational_ttm_pue_q2_2026.items} margin={{ top: 10, right: 16, left: 0, bottom: 55 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="record_id" angle={-30} textAnchor="end" interval={0} />
                    <YAxis domain={[1.0, 1.2]} />
                    <Tooltip />
                    <Bar dataKey="operational_ttm_pue" fill="#1b365d" name="Q2 2026 TTM PUE" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3>Group B: CY 2025 Direct Campus Water Consumption (n = {groupData.group_b_cy2025_direct_campus_water.count})</h3>
              <p className="muted-meta">
                Combined CY 2025 Total = <strong>{groupData.group_b_cy2025_direct_campus_water.total_consumption_mgal.toLocaleString()} M US gal ({groupData.group_b_cy2025_direct_campus_water.total_consumption_m3.toLocaleString()} m³)</strong>. {groupData.group_b_cy2025_direct_campus_water.excluded_note}
              </p>
              <div style={{ height: 280 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={groupData.group_b_cy2025_direct_campus_water.items} margin={{ top: 10, right: 16, left: 10, bottom: 45 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="record_id" />
                    <YAxis />
                    <Tooltip />
                    <Bar dataKey="annual_water_consumption_mgal" fill="#0e7490" name="Consumption (M US gal)" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <div className="grid-2">
            <div className="card">
              <h3>Group C: Official Location-Based Grid Carbon EF (kgCO₂/kWh)</h3>
              <div style={{ height: 260 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={groupData.group_c_location_based_grid_carbon_ef.items} margin={{ top: 10, right: 16, left: 0, bottom: 55 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="state_region" angle={-25} textAnchor="end" interval={0} />
                    <YAxis />
                    <Tooltip />
                    <Bar dataKey="grid_carbon_ef_kg_per_kwh" fill="#475569" name="Grid EF (kgCO2/kWh)" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="card">
              <h3>Group D: Explicitly Excluded Proxies, Design Specs &amp; Temporal Mismatches</h3>
              <div className="table-scroll">
                <table>
                  <thead>
                    <tr>
                      <th>ID</th>
                      <th>Entity</th>
                      <th>Metric / Proxy</th>
                      <th>Exclusion Reason</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groupData.group_d_excluded_proxies_and_design_specs.items.map((item) => (
                      <tr key={item.record_id}>
                        <td><strong>{item.record_id}</strong></td>
                        <td>{item.facility_name}</td>
                        <td>
                          {item.design_pue ? `Design PUE ${item.design_pue}` : ""}
                          {item.regional_wue_l_per_kwh ? `Regional WUE ${item.regional_wue_l_per_kwh} L/kWh` : ""}
                          {item.fleet_wue_l_per_kwh ? `Fleet WUE ${item.fleet_wue_l_per_kwh} L/kWh` : ""}
                          {item.operational_quarterly_pue && item.record_id === "US-AZ-01" ? `Q2 Qtr PUE ${item.operational_quarterly_pue}` : ""}
                          {item.record_id === "US-OK-01" ? "CY 2023 Water 815M gal" : ""}
                        </td>
                        <td><small>{item.pue_category} / {item.wue_boundary_class}</small></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
