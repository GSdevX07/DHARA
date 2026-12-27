import React, { useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid } from "recharts";
import { InfoTip } from "../utils/plainEnglish.jsx";

const PARAM_LABELS = {
  load_factor: { name: "Average usage", unit: "0 to 1" },
  pue: { name: "Energy efficiency (PUE)", unit: "ratio" },
  wue_site_l_per_kwh: { name: "On-site water use (WUE)", unit: "liters per kWh" },
  grid_wcf_l_per_kwh: { name: "Power plant water use", unit: "liters per kWh" },
};

const INPUT_GUIDE = [
  { key: "rated_it_power_mw", label: "IT power size (MW)", step: 1, tip: "it_capacity", hint: "Maximum power for servers. Example: 10 MW is a mid-sized site." },
  { key: "load_factor", label: "Average usage (0 to 1)", step: 0.05, tip: "load_factor", hint: "How busy the servers are on average (0.8 = 80% used)." },
  { key: "pue", label: "Energy efficiency (PUE)", step: 0.02, tip: "pue", hint: "Extra electricity for cooling. Typical modern sites range from 1.15 to 1.6." },
  { key: "wue_site_l_per_kwh", label: "On-site water use (L/kWh)", step: 0.1, tip: "wue", hint: "Liters of water evaporated at the building per kWh of IT electricity." },
  { key: "grid_wcf_l_per_kwh", label: "Power plant water (L/kWh)", step: 0.05, tip: "grid_wcf", hint: "Estimated water used by power plants generating electricity." },
  { key: "grid_ef_kg_co2_per_kwh", label: "Grid carbon (kg CO₂/kWh)", step: 0.01, tip: "scope2", hint: "CO₂ released per kWh on the local power grid." },
  { key: "hours_per_year", label: "Operating hours per year", step: 24, customTip: "Standard years have 8,760 hours. Leap years have 8,784 hours.", hint: "8,760 for a normal year, 8,784 for a leap year." },
];

function fmtNum(val, decimals = 1) {
  if (val === null || val === undefined || !Number.isFinite(Number(val))) return "Not available";
  const num = Number(val);
  return num.toLocaleString(undefined, {
    minimumFractionDigits: Number.isInteger(num) ? 0 : decimals,
    maximumFractionDigits: decimals,
  });
}

function csvEscape(v) {
  const s = String(v ?? "");
  return /[",\n]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
}

export default function SimulatorPanel() {
  const [form, setForm] = useState({
    rated_it_power_mw: 10,
    load_factor: 0.8,
    pue: 1.3,
    wue_site_l_per_kwh: 0.5,
    grid_wcf_l_per_kwh: 1.25,
    grid_ef_kg_co2_per_kwh: 0.675,
    hours_per_year: 8760,
  });
  const [output, setOutput] = useState(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  const runSim = async (overrideForm) => {
    const payload = overrideForm || form;
    setError("");
    setLoading(true);
    try {
      const res = await fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Please check your numbers and try again.");
      setOutput(data);
    } catch (e) {
      setError(e.message);
    } finally {
      setLoading(false);
    }
  };

  const loadPreset = (preset) => {
    setForm(preset);
    runSim(preset);
  };

  const baseline = output?.result?.baseline;
  const oat = output?.result?.oat_results || {};
  const joint = output?.result?.joint_scenarios || {};

  const oatRows = Object.entries(oat).map(([key, v]) => ({
    key,
    label: PARAM_LABELS[key]?.name || key,
    unit: PARAM_LABELS[key]?.unit || "",
    lowInput: v.low_input,
    baseInput: form[key],
    highInput: v.high_input,
    lowWater: Math.round(v.low_combined_water_m3),
    highWater: Math.round(v.high_combined_water_m3),
    waterSwing: Math.round(v.water_swing_m3),
    lowCarbon: Number(v.low_scope2_tonnes_co2.toFixed(1)),
    highCarbon: Number(v.high_scope2_tonnes_co2.toFixed(1)),
    carbonSwing: Number(v.carbon_swing_tonnes_co2.toFixed(1)),
  }));

  const jointChartData = output
    ? [
        { scenario: "Low estimate", total_water: Math.round(joint.low_bound.combined_water_m3), direct: Math.round(joint.low_bound.direct_water_m3), indirect: Math.round(joint.low_bound.indirect_water_m3) },
        { scenario: "Your scenario", total_water: Math.round(baseline.combined_water_m3), direct: Math.round(baseline.direct_water_m3), indirect: Math.round(baseline.indirect_water_m3) },
        { scenario: "High estimate", total_water: Math.round(joint.high_bound.combined_water_m3), direct: Math.round(joint.high_bound.direct_water_m3), indirect: Math.round(joint.high_bound.indirect_water_m3) },
      ]
    : [];

  const exportCsv = () => {
    if (!output || !baseline) return;
    const lines = [
      ["Note", "Calculated estimate — NOT a reported measurement from an actual building."],
      [],
      ["Type", "Item", "Value", "Unit"],
      ["Input", "IT power size", form.rated_it_power_mw, "MW"],
      ["Input", "Average usage", form.load_factor, "0-1"],
      ["Input", "Energy efficiency (PUE)", form.pue, "ratio"],
      ["Input", "On-site water use (WUE)", form.wue_site_l_per_kwh, "L/kWh"],
      ["Input", "Power plant water use", form.grid_wcf_l_per_kwh, "L/kWh"],
      ["Input", "Grid carbon factor", form.grid_ef_kg_co2_per_kwh, "kgCO2/kWh"],
      ["Input", "Hours per year", form.hours_per_year, "hours"],
      [],
      ["Estimate", "IT electricity used", baseline.annual_it_energy_mwh, "MWh/year"],
      ["Estimate", "Total facility electricity", baseline.annual_facility_electricity_mwh, "MWh/year"],
      ["Estimate", "Direct water (on-site)", baseline.direct_water_m3, "cubic meters/year"],
      ["Estimate", "Indirect water (power plants)", baseline.indirect_water_m3, "cubic meters/year"],
      ["Estimate", "Combined water total", baseline.combined_water_m3, "cubic meters/year"],
      ["Estimate", "Combined water efficiency", baseline.wue_source_l_per_kwh, "L/kWh"],
      ["Estimate", "Electricity carbon emissions", baseline.scope2_tonnes_co2, "tonnes CO2/year"],
    ];
    const csvText = lines.map((row) => row.map(csvEscape).join(",")).join("\n");
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `data_center_estimate_${form.rated_it_power_mw}MW.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <h3 style={{ margin: 0 }}>Simple Energy &amp; Water Calculator</h3>
        <span className="pe-pill pe-pill-warn">Calculated estimate — not a real site report</span>
      </div>
      <p className="muted-meta" style={{ marginTop: 6 }}>
        Enter basic numbers below to estimate how much electricity, water, and carbon a hypothetical data center would use in one year.
        Try one of the example buttons if you are not sure where to start.
      </p>

      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 12, margin: "14px 0" }}>
        {INPUT_GUIDE.map((f) => (
          <div key={f.key} className="subcard" style={{ padding: "11px 12px" }}>
            <label style={{ fontSize: "0.86rem", fontWeight: 700, color: "#142c4c", display: "block", marginBottom: 5 }}>
              {f.label}
              <InfoTip termKey={f.tip} customText={f.customTip} />
            </label>
            <input
              className="input"
              type="number"
              step={f.step}
              value={form[f.key]}
              onChange={(e) => setForm({ ...form, [f.key]: Number(e.target.value) })}
            />
            <div style={{ fontSize: "0.75rem", color: "#5b6b7f", marginTop: 4 }}>{f.hint}</div>
          </div>
        ))}
      </div>

      <div className="filter-bar">
        <button type="button" className="btn" onClick={() => runSim()} disabled={loading}>
          {loading ? "Calculating..." : "Calculate Estimate"}
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={() =>
            loadPreset({ rated_it_power_mw: 10, load_factor: 0.8, pue: 1.3, wue_site_l_per_kwh: 0.5, grid_wcf_l_per_kwh: 1.25, grid_ef_kg_co2_per_kwh: 0.675, hours_per_year: 8760 })
          }
        >
          Example: 10 MW mid-sized site
        </button>
        <button
          type="button"
          className="btn-secondary"
          onClick={() =>
            loadPreset({ rated_it_power_mw: 40, load_factor: 0.65, pue: 1.35, wue_site_l_per_kwh: 1.8, grid_wcf_l_per_kwh: 1.25, grid_ef_kg_co2_per_kwh: 0.675, hours_per_year: 8760 })
          }
        >
          Example: 40 MW large site
        </button>
        {output && (
          <button type="button" className="btn-secondary" onClick={exportCsv}>
            Download results (CSV)
          </button>
        )}
      </div>

      {error && <div className="banner-err" style={{ marginTop: 10 }}>{error}</div>}

      {output && baseline && (
        <div style={{ marginTop: 18 }}>
          <h4 style={{ marginTop: 0 }}>Estimated Yearly Use (Hypothetical Scenario)</h4>
          <div className="grid-4" style={{ marginBottom: 16 }}>
            <div className="kpi">
              <div className="label">Total Electricity</div>
              <div className="val">{fmtNum(baseline.annual_facility_electricity_mwh, 0)} MWh</div>
              <div className="kpi-sub">Servers use {fmtNum(baseline.annual_it_energy_mwh, 0)} MWh</div>
            </div>
            <div className="kpi kpi-water-direct">
              <div className="label">On-Site Water</div>
              <div className="val">{fmtNum(baseline.direct_water_m3, 0)} m³</div>
              <div className="kpi-sub">Used directly for cooling</div>
            </div>
            <div className="kpi kpi-water-indirect">
              <div className="label">Power Plant Water</div>
              <div className="val">{fmtNum(baseline.indirect_water_m3, 0)} m³</div>
              <div className="kpi-sub">Estimated upstream electricity water</div>
            </div>
            <div className="kpi kpi-orange">
              <div className="label">Carbon Emissions</div>
              <div className="val">{fmtNum(baseline.scope2_tonnes_co2, 0)} tonnes</div>
              <div className="kpi-sub">CO₂ from grid electricity per year</div>
            </div>
          </div>

          <div className="grid-2">
            <div className="subcard">
              <h4 style={{ marginTop: 0 }}>Low vs. Your Scenario vs. High Water Estimate</h4>
              <p className="muted-footnote" style={{ marginTop: 0 }}>
                Total water (in cubic meters per year) if efficiency and usage move lower or higher.
              </p>
              <div style={{ height: 250 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={jointChartData} margin={{ top: 10, right: 16, left: 12, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="scenario" />
                    <YAxis />
                    <Tooltip formatter={(val) => [`${Number(val).toLocaleString()} m³`, "Water per year"]} />
                    <Bar dataKey="total_water" fill="#0284c7" name="Combined water (m³)" radius={[4, 4, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="subcard">
              <h4 style={{ marginTop: 0 }}>Which Input Changes Water Most?</h4>
              <p className="muted-footnote" style={{ marginTop: 0 }}>
                Shows the water difference when changing one assumption from low to high while keeping the rest fixed.
              </p>
              <div style={{ height: 250 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={oatRows} layout="vertical" margin={{ top: 10, right: 18, left: 20, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis type="number" />
                    <YAxis type="category" dataKey="label" width={135} tick={{ fontSize: 11 }} />
                    <Tooltip formatter={(val) => [`${Number(val).toLocaleString()} m³`, "Water swing"]} />
                    <Bar dataKey="waterSwing" fill="#0f766e" name="Water swing (m³)" radius={[0, 4, 4, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>

          <details className="adv-details" style={{ marginTop: 14 }}>
            <summary>Advanced formulas, methodology &amp; exact sensitivity table</summary>
            <p className="muted-meta" style={{ marginTop: 0 }}>
              <strong>Formulas used (unchanged scientific engine):</strong><br />
              • IT Energy (MWh/yr) = IT Power (MW) × Average Usage × Hours/year<br />
              • Total Electricity (MWh/yr) = IT Energy × PUE<br />
              • On-site Water (m³/yr) = IT Energy (MWh) × Site WUE (L/kWh)<br />
              • Indirect Grid Water (m³/yr) = Total Electricity (MWh) × Grid Water Factor (L/kWh)<br />
              • Combined Source WUE (L/kWh) = (On-site + Indirect Water) ÷ IT Energy<br />
              • Electricity Carbon (tonnes CO₂/yr) = Total Electricity (MWh) × Grid Carbon Factor (kg CO₂/kWh)
            </p>
            <p className="muted-footnote">
              These ranges are simple low/high scenario tests — not statistical confidence intervals or verified facility reports.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Input</th>
                    <th>Low</th>
                    <th>Base</th>
                    <th>High</th>
                    <th>Water Swing (m³)</th>
                    <th>Carbon Swing (tCO₂)</th>
                  </tr>
                </thead>
                <tbody>
                  {oatRows.map((r) => (
                    <tr key={r.key}>
                      <td><strong>{r.label}</strong></td>
                      <td>{r.lowInput}</td>
                      <td><strong>{r.baseInput}</strong></td>
                      <td>{r.highInput}</td>
                      <td>{r.waterSwing.toLocaleString()} m³</td>
                      <td>{r.carbonSwing.toLocaleString()} tCO₂</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </details>
        </div>
      )}
    </div>
  );
}
