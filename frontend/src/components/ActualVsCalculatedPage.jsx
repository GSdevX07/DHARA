import React, { useEffect, useState } from "react";
import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";

export default function ActualVsCalculatedPage() {
  const [data, setData] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    fetch("/api/v8/validation/actual-vs-calculated")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not load validation results."))))
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error) return <div className="banner-err">{error}</div>;
  if (!data) return <div className="card"><p className="muted-meta">Loading validation evidence...</p></div>;

  const scatterPts = (data.purged_holdout_points || []).map((p) => ({
    name: p.facility_name,
    actual: Number(p.actual_wue),
    logistic: Number(p.v1_8_logistic),
    fixed: Number(p.fixed_0_35),
  }));

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>How We Tested Our Models (Actual vs. Calculated)</h3>
        <p className="muted-meta" style={{ marginTop: 0 }}>
          We show <strong>both successful and unsuccessful tests</strong> transparently. No false accuracy claims are made for Indian data centers: international validation checks physics consistency only.
        </p>

        <div className="banner-warn" style={{ fontSize: "0.84rem" }}>
          <ul style={{ margin: 0, paddingLeft: 18 }}>
            {(data.disclaimers || []).map((d, i) => <li key={i}>{d}</li>)}
          </ul>
        </div>

        <div className="grid-2" style={{ marginTop: 14 }}>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Independent Site Test (OVHcloud)</h4>
            <p className="muted-footnote" style={{ marginTop: 0 }}>
              Points closer to the dashed 1:1 line indicate better agreement. Dynamic cooling models tended to under-predict higher-WUE sites.
            </p>
            <div style={{ height: 260 }}>
              <ResponsiveContainer width="100%" height="100%">
                <ScatterChart margin={{ top: 10, right: 16, left: 6, bottom: 10 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis type="number" dataKey="actual" name="Actual WUE" domain={[0, 1.4]} unit=" L" />
                  <YAxis type="number" dataKey="logistic" name="Model WUE" domain={[0, 1.4]} unit=" L" />
                  <Tooltip cursor={{ strokeDasharray: "3 3" }} />
                  <ReferenceLine segment={[{ x: 0, y: 0 }, { x: 1.4, y: 1.4 }]} stroke="#64748b" strokeDasharray="4 4" />
                  <Scatter name="Model estimate" data={scatterPts} fill="#7c3aed" />
                </ScatterChart>
              </ResponsiveContainer>
            </div>
          </div>

          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>AWS India Regional Check (CY 2025)</h4>
            <p className="muted-footnote" style={{ marginTop: 0 }}>
              Cooling WUE agreement (0 vs 0 L/kWh) is a boundary-consistency check, not percentage error.
            </p>
            <div className="table-scroll">
              <table style={{ fontSize: "0.78rem", width: "100%", minWidth: 500, tableLayout: "fixed" }}>
                <thead>
                  <tr>
                    <th style={{ width: "30%", padding: "6px 8px" }}>Region</th>
                    <th style={{ width: "16%", padding: "6px 8px" }}>Actual PUE</th>
                    <th style={{ width: "16%", padding: "6px 8px" }}>Model PUE</th>
                    <th style={{ width: "16%", padding: "6px 8px" }}>Error %</th>
                    <th style={{ width: "22%", padding: "6px 8px" }}>Cooling WUE</th>
                  </tr>
                </thead>
                <tbody>
                  {(data.aws_india_validation || []).map((r, i) => (
                    <tr key={i}>
                      <td style={{ padding: "6px 8px" }}><strong>{String(r["Region (CY2025 Untouched)"] || "").replace(/_/g, " ")}</strong></td>
                      <td style={{ padding: "6px 8px" }}>{r["Actual PUE"]}</td>
                      <td style={{ padding: "6px 8px" }}>{r["Frozen V1.8 PUE (Mid)"]}</td>
                      <td style={{ padding: "6px 8px" }}>{r["PUE Error (%)"]}%</td>
                      <td style={{ padding: "6px 8px" }}>{r["Actual Cooling WUE"]} / {r["Frozen V1.8 Cooling WUE"]}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {data.ovh_pue_metrics?.mae != null && (
              <p className="muted-footnote" style={{ marginBottom: 0 }}>
                <strong>Untouched OVHcloud PUE check (n={data.ovh_pue_metrics.n_eval}):</strong> MAE {data.ovh_pue_metrics.mae}, MAPE {data.ovh_pue_metrics.mape_pct}%, Coverage {data.ovh_pue_metrics.coverage_pct}%.
              </p>
            )}
          </div>
        </div>

        <h4 style={{ marginTop: 16 }}>Test Results Summary</h4>
        <div className="table-scroll">
          <table style={{ fontSize: "0.79rem" }}>
            <thead>
              <tr>
                <th>Subset</th>
                <th>Model</th>
                <th>n</th>
                <th>MAE (L/kWh)</th>
                <th>RMSE</th>
                <th>MAPE %</th>
                <th>Coverage %</th>
              </tr>
            </thead>
            <tbody>
              {(data.purged_holdout_summary || []).map((r, i) => (
                <tr key={i}>
                  <td>{r["Subset (NREL ESIF Purged)"]}</td>
                  <td><strong>{r["Model"]}</strong></td>
                  <td>{r["N_Eval"]}</td>
                  <td>{r["MAE (L/kWh)"]}</td>
                  <td>{r["RMSE (L/kWh)"]}</td>
                  <td>{r["MAPE (%)"]}%</td>
                  <td>{r["Coverage (%)"]}%</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {data.forensic_evidence_resolution?.length > 0 && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Data Quality &amp; Boundary Checks</h3>
          <p className="muted-meta" style={{ marginTop: 0 }}>
            How we resolved conflicting public reports and kept company-wide numbers separate from individual buildings.
          </p>
          <div className="grid-2" style={{ gap: 10 }}>
            {data.forensic_evidence_resolution.map((ev) => (
              <div key={ev.id} className="subcard">
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6, flexWrap: "wrap", marginBottom: 4 }}>
                  <strong style={{ fontSize: "0.84rem", color: "#142c4c" }}>{ev.topic}</strong>
                  <span className={`pe-pill ${ev.status === "QUARANTINED_CONFLICT" ? "pe-pill-warn" : "pe-pill-info"}`}>{ev.status.replace(/_/g, " ")}</span>
                </div>
                <div style={{ fontSize: "0.75rem", color: "#64748b", marginBottom: 4 }}>Boundary: {ev.boundary}</div>
                <p style={{ fontSize: "0.8rem", color: "#334155", margin: "0 0 4px" }}>{ev.finding}</p>
                <p style={{ fontSize: "0.78rem", color: "#0f766e", margin: 0 }}><strong>Action:</strong> {ev.governance_action}</p>
              </div>
            ))}
          </div>
        </div>
      )}

      <div className="card" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>Data Corrections Made</h3>
        <div className="table-scroll" style={{ maxHeight: 340 }}>
          <table style={{ fontSize: "0.8rem" }}>
            <thead>
              <tr>
                <th>ID</th>
                <th>Finding</th>
                <th>Verdict</th>
                <th>Correction Applied</th>
              </tr>
            </thead>
            <tbody>
              {(data.audit_corrections || []).map((c) => (
                <tr key={c.audit_id}>
                  <td><strong>{c.audit_id}</strong></td>
                  <td>{c.finding_summary}</td>
                  <td><span className="pe-pill pe-pill-info">{c.independent_verdict}</span></td>
                  <td>{c.v8_corrective_action}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
