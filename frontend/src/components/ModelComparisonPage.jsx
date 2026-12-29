import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

export default function ModelComparisonPage() {
  const [registry, setRegistry] = useState(null);
  const [cityHub, setCityHub] = useState("Navi Mumbai");
  const [archKey, setArchKey] = useState("adiabatic_air_chiller");
  const [itMw, setItMw] = useState(20);
  const [loadFrac, setLoadFrac] = useState(0.65);
  const [cmp, setCmp] = useState(null);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch("/api/v8/aecpi/models").then((r) => (r.ok ? r.json() : null)).then(setRegistry).catch(() => {});
  }, []);

  const runCompare = (hub = cityHub, arch = archKey, mw = itMw, lf = loadFrac) => {
    setLoading(true);
    fetch("/api/v8/aecpi/compare-models", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ city_hub: hub, arch_key: arch, it_mw: Number(mw), load_frac: Number(lf) }),
    })
      .then((r) => (r.ok ? r.json() : null))
      .then(setCmp)
      .finally(() => setLoading(false));
  };

  useEffect(() => {
    runCompare();
  }, []);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <h3 style={{ margin: 0 }}>Interactive Cooling &amp; Model Comparison</h3>
          <span className="pe-pill pe-pill-purple">Research only — not default predictions</span>
        </div>
        <p className="muted-meta" style={{ marginTop: 4 }}>
          Compare experimental dynamic cooling transition models against the simple fixed 0.35 L/kWh baseline using identical weather and electrical inputs.
        </p>

        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 9, marginBottom: 12 }}>
          <label className="calc-lbl">Climate hub
            <select className="input" value={cityHub} onChange={(e) => setCityHub(e.target.value)}>
              {(registry?.climate_hubs || ["Navi Mumbai", "Mumbai", "Chennai", "Hyderabad", "Bengaluru", "Delhi NCR"]).map((h) => (
                <option key={h} value={h}>{h}</option>
              ))}
            </select>
          </label>
          <label className="calc-lbl">Cooling architecture
            <select className="input" value={archKey} onChange={(e) => setArchKey(e.target.value)}>
              {(registry?.cooling_architectures || [{ key: "adiabatic_air_chiller", name: "Air-Cooled + Adiabatic" }]).map((a) => (
                <option key={a.key} value={a.key}>{a.name}</option>
              ))}
            </select>
          </label>
          <label className="calc-lbl">IT capacity (MW)
            <input className="input" type="number" step="5" min="1" max="500" value={itMw} onChange={(e) => setItMw(e.target.value)} />
          </label>
          <label className="calc-lbl">Load fraction
            <input className="input" type="number" step="0.05" min="0.1" max="0.95" value={loadFrac} onChange={(e) => setLoadFrac(e.target.value)} />
          </label>
        </div>
        <button type="button" className="btn" onClick={() => runCompare()} disabled={loading}>
          {loading ? "Comparing..." : "Compare Models"}
        </button>

        {cmp?.rows && (
          <div style={{ marginTop: 16 }}>
            {cmp.weather_provenance && (
              <div
                className={cmp.weather_provenance.is_synthetic ? "banner-warn" : "banner-info"}
                style={{ fontSize: "0.8rem", marginBottom: 10 }}
              >
                <strong>Weather source:</strong>{" "}
                {cmp.weather_provenance.is_synthetic
                  ? "Synthetic hourly profile from monthly NASA POWER climatology (NOT actual hourly ERA5 reanalysis)"
                  : `Actual cached hourly ERA5 reanalysis (${cmp.weather_provenance.n_hours} hrs, ${cmp.weather_provenance.hub_used})`}
                {cmp.weather_provenance.warning ? ` — ${cmp.weather_provenance.warning}` : ""}
              </div>
            )}
            <div style={{ height: 260, marginBottom: 12 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={cmp.rows} margin={{ top: 8, right: 16, left: 6, bottom: 32 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="label" angle={-12} textAnchor="end" interval={0} tick={{ fontSize: 10 }} />
                  <YAxis unit=" L" />
                  <Tooltip formatter={(v) => [`${v} L/kWh`, "Net site WUE"]} />
                  <Bar dataKey="wue_total_net_l_per_kwh" fill="#7c3aed" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
            <div className="table-scroll">
              <table style={{ fontSize: "0.81rem" }}>
                <thead>
                  <tr>
                    <th>Model</th>
                    <th>Status</th>
                    <th>Annual PUE</th>
                    <th>Cooling WUE</th>
                    <th>Net Site WUE</th>
                    <th>Withdrawal (ML/yr)</th>
                  </tr>
                </thead>
                <tbody>
                  {cmp.rows.map((r) => (
                    <tr key={r.model_type}>
                      <td><strong>{r.label}</strong></td>
                      <td><span className={r.model_type === "fixed_baseline_0_35" ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-purple"}>{r.status}</span></td>
                      <td>{r.pue_annual}</td>
                      <td>{r.wue_cooling_l_per_kwh} L/kWh</td>
                      <td><strong>{r.wue_total_net_l_per_kwh} L/kWh</strong></td>
                      <td>{r.total_withdrawal_ml_yr}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}
      </div>

      {registry?.models && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Complete Model Registry (All 8 Models + Experimental)</h3>
          <div className="table-scroll">
            <table style={{ fontSize: "0.81rem" }}>
              <thead>
                  <tr>
                    <th>Model</th>
                    <th>Original Package &amp; Function</th>
                    <th>Status</th>
                    <th>Output Unit</th>
                    <th>Key Limitation</th>
                  </tr>
                </thead>
                <tbody>
                  {registry.models.map((m) => (
                    <tr key={m.model_id}>
                      <td><strong>{m.model_id}: {m.plain_name}</strong></td>
                      <td style={{ fontSize: "0.73rem", color: "#334155" }}>
                        <div><strong>{m.original_package}</strong></div>
                        <div>{m.original_function}</div>
                      </td>
                      <td><span className={m.recommended_default ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-purple"}>{m.status}</span></td>
                      <td>{m.output_unit}</td>
                      <td style={{ maxWidth: 290 }}>{m.limitations}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {registry.research_only_modules?.length > 0 && (
              <details className="adv-details" style={{ marginTop: 12 }}>
                <summary>Research-only &amp; audit-only Python modules (not used as defaults)</summary>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.8rem", color: "#475569" }}>
                  {registry.research_only_modules.map((rm) => (
                    <li key={rm.module} style={{ marginBottom: 4 }}>
                      <strong>{rm.module}:</strong> {rm.components} — <em>{rm.status}</em>
                    </li>
                  ))}
                </ul>
              </details>
            )}
          </div>
      )}
    </div>
  );
}
