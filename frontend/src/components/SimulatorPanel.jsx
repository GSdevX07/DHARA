import React, { useState } from "react";
import { BarChart, Bar, XAxis, YAxis, Tooltip, ResponsiveContainer, CartesianGrid, Legend } from "recharts";

const PARAM_LABELS = {
  load_factor: { name: "Load Factor", unit: "ratio (0–1)" },
  pue: { name: "PUE", unit: "dimensionless" },
  wue_site_l_per_kwh: { name: "Site WUE", unit: "L/kWh" },
  grid_wcf_l_per_kwh: { name: "Grid WCF (Illustrative)", unit: "L/kWh" },
};

function fmtNum(val, decimals = 1) {
  if (val === null || val === undefined || Number.isNaN(Number(val))) return "—";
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

  const runSim = async (overrideForm) => {
    const payload = overrideForm || form;
    setError("");
    try {
      const res = await fetch("/api/simulate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Simulation error");
      setOutput(data);
    } catch (e) {
      setError(e.message);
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
        {
          scenario: "Low Bound (Joint Min)",
          direct_water_m3: Number(joint.low_bound.direct_water_m3.toFixed(1)),
          indirect_water_m3: Number(joint.low_bound.indirect_water_m3.toFixed(1)),
          combined_water_m3: Number(joint.low_bound.combined_water_m3.toFixed(1)),
          scope2_tonnes_co2: Number(joint.low_bound.scope2_tonnes_co2.toFixed(1)),
        },
        {
          scenario: "Baseline Scenario",
          direct_water_m3: Number(baseline.direct_water_m3.toFixed(1)),
          indirect_water_m3: Number(baseline.indirect_water_m3.toFixed(1)),
          combined_water_m3: Number(baseline.combined_water_m3.toFixed(1)),
          scope2_tonnes_co2: Number(baseline.scope2_tonnes_co2.toFixed(1)),
        },
        {
          scenario: "High Bound (Joint Max)",
          direct_water_m3: Number(joint.high_bound.direct_water_m3.toFixed(1)),
          indirect_water_m3: Number(joint.high_bound.indirect_water_m3.toFixed(1)),
          combined_water_m3: Number(joint.high_bound.combined_water_m3.toFixed(1)),
          scope2_tonnes_co2: Number(joint.high_bound.scope2_tonnes_co2.toFixed(1)),
        },
      ]
    : [];

  const exportCsv = () => {
    if (!output || !baseline) return;
    const lines = [
      ["Classification", output.classification],
      ["Range Disclaimer", "Deterministic OAT & Joint Min-Max Scenario Bounds ONLY (NOT statistical confidence intervals or reported site measurements)."],
      [],
      ["Section", "Parameter / Metric", "Value", "Unit"],
      ["Input", "Rated IT Power", form.rated_it_power_mw, "MW"],
      ["Input", "Load Factor", form.load_factor, "ratio (0-1)"],
      ["Input", "PUE", form.pue, "dimensionless"],
      ["Input", "Site WUE", form.wue_site_l_per_kwh, "L/kWh"],
      ["Input", "Grid WCF (Illustrative)", form.grid_wcf_l_per_kwh, "L/kWh"],
      ["Input", "Grid Carbon EF", form.grid_ef_kg_co2_per_kwh, "kgCO2/kWh"],
      ["Input", "Hours per Year", form.hours_per_year, "hours"],
      [],
      ["Baseline Output", "Annual IT Electricity", baseline.annual_it_energy_mwh, "MWh"],
      ["Baseline Output", "Annual Facility Electricity", baseline.annual_facility_electricity_mwh, "MWh"],
      ["Baseline Output", "Direct Water Consumption (On-Site)", baseline.direct_water_m3, "m3"],
      ["Baseline Output", "Indirect Water Consumption (Grid)", baseline.indirect_water_m3, "m3"],
      ["Baseline Output", "Combined Water Consumption", baseline.combined_water_m3, "m3"],
      ["Baseline Output", "Combined Source WUE", baseline.wue_source_l_per_kwh, "L/kWh"],
      ["Baseline Output", "Scope 2 Carbon Emissions", baseline.scope2_tonnes_co2, "tCO2"],
      [],
      ["OAT Assumptions & Sensitivity", "Parameter", "Low Input", "Base Input", "High Input", "Low Combined Water (m3)", "High Combined Water (m3)", "Water Swing (m3)", "Carbon Swing (tCO2)"],
      ...oatRows.map((r) => [
        "OAT",
        `${r.label} (${r.unit})`,
        r.lowInput,
        r.baseInput,
        r.highInput,
        r.lowWater,
        r.highWater,
        r.waterSwing,
        r.carbonSwing,
      ]),
      [],
      ["Joint Scenario Bounds", "Scenario", "Direct Water (m3)", "Indirect Water (m3)", "Combined Water (m3)", "Scope 2 Carbon (tCO2)"],
      ...jointChartData.map((j) => [
        "Joint Bound",
        j.scenario,
        j.direct_water_m3,
        j.indirect_water_m3,
        j.combined_water_m3,
        j.scope2_tonnes_co2,
      ]),
    ];

    const csvText = lines.map((row) => row.map(csvEscape).join(",")).join("\n");
    const blob = new Blob([csvText], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dc_scenario_simulation_${form.rated_it_power_mw}MW.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 10 }}>
        <h3 style={{ margin: 0 }}>Hypothetical Scenario &amp; Sensitivity Simulator (calculation_engine_v4.py)</h3>
        <span className="badge badge-warn">Hypothetical Modelling — NOT Reported Observations</span>
      </div>

      <div className="banner-warn" style={{ marginTop: 12 }}>
        <strong>Separation of Hypothetical Simulations vs. Reported Observations:</strong> All outputs below are <strong>hypothetical illustrative scenario calculations</strong> generated from user inputs — NOT verified site measurements. Sensitivity ranges represent <strong>deterministic OAT &amp; joint min–max parameter bounds</strong>, NOT statistical confidence intervals. Grid WCF carries wide literature uncertainty (0.00–4.4 L/kWh thermoelectric, Mytton 2021; 0.18–2.0 thermoelectric / 0.67–1,194 L/kWh hydro, Lei et al. 2025).
      </div>

      <div className="grid-4" style={{ marginBottom: 14 }}>
        {[
          ["rated_it_power_mw", "Rated IT Power (MW)", 1],
          ["load_factor", "Explicit Load Factor (0–1)", 0.05],
          ["pue", "PUE (>= 1.0)", 0.02],
          ["wue_site_l_per_kwh", "Site WUE (L/kWh)", 0.1],
          ["grid_wcf_l_per_kwh", "Illustrative Grid WCF (L/kWh)", 0.05],
          ["grid_ef_kg_co2_per_kwh", "Grid Carbon EF (kgCO2/kWh)", 0.01],
          ["hours_per_year", "Hours/Yr (8760 or 8784)", 24],
        ].map(([k, label, step]) => (
          <div key={k}>
            <label style={{ fontSize: "0.82rem", fontWeight: 600 }}>{label}</label>
            <input
              className="input"
              type="number"
              step={step}
              value={form[k]}
              onChange={(e) => setForm({ ...form, [k]: Number(e.target.value) })}
            />
          </div>
        ))}
      </div>

      <div className="filter-bar">
        <button className="btn" onClick={() => runSim()}>Run OAT Sensitivity Simulation</button>
        <button
          className="btn-secondary"
          onClick={() =>
            loadPreset({
              rated_it_power_mw: 10,
              load_factor: 0.8,
              pue: 1.3,
              wue_site_l_per_kwh: 0.5,
              grid_wcf_l_per_kwh: 1.25,
              grid_ef_kg_co2_per_kwh: 0.675,
              hours_per_year: 8760,
            })
          }
        >
          10 MW Hypothetical Benchmark
        </button>
        <button
          className="btn-secondary"
          onClick={() =>
            loadPreset({
              rated_it_power_mw: 40,
              load_factor: 0.65,
              pue: 1.35,
              wue_site_l_per_kwh: 1.8,
              grid_wcf_l_per_kwh: 1.25,
              grid_ef_kg_co2_per_kwh: 0.675,
              hours_per_year: 8760,
            })
          }
        >
          40 MW India Scenario Preset
        </button>
        {output && (
          <button className="btn-secondary" onClick={exportCsv}>
            Export CSV
          </button>
        )}
      </div>

      {error && <div className="banner-warn" style={{ marginTop: 12 }}>{error}</div>}

      {output && baseline && (
        <div style={{ marginTop: 18 }}>
          <h4>Hypothetical Baseline Outputs ({output.classification})</h4>
          <div className="grid-4" style={{ marginBottom: 16 }}>
            <div className="kpi"><div className="label">Annual IT Electricity</div><div className="val">{fmtNum(baseline.annual_it_energy_mwh, 1)} MWh</div></div>
            <div className="kpi"><div className="label">Facility Electricity</div><div className="val">{fmtNum(baseline.annual_facility_electricity_mwh, 1)} MWh</div></div>
            <div className="kpi kpi-water-direct"><div className="label">Direct Water (On-Site)</div><div className="val">{fmtNum(baseline.direct_water_m3, 1)} m³</div></div>
            <div className="kpi kpi-water-indirect"><div className="label">Indirect Water (Grid)</div><div className="val">{fmtNum(baseline.indirect_water_m3, 1)} m³</div></div>
            <div className="kpi"><div className="label">Combined Water (Dir + Ind)</div><div className="val">{fmtNum(baseline.combined_water_m3, 1)} m³</div></div>
            <div className="kpi"><div className="label">Combined Source WUE</div><div className="val">{fmtNum(baseline.wue_source_l_per_kwh, 3)} L/kWh</div></div>
            <div className="kpi"><div className="label">Scope 2 Carbon Emissions</div><div className="val">{fmtNum(baseline.scope2_tonnes_co2, 1)} tCO₂</div></div>
          </div>

          <div className="subcard" style={{ marginBottom: 16 }}>
            <h4 style={{ marginTop: 0, marginBottom: 8 }}>Visible Low / Base / High Parameter Assumptions (Deterministic Scenario Bounds)</h4>
            <p className="muted-meta" style={{ marginTop: 0 }}>
              One-at-a-time (OAT) parameter variations around your baseline. These are deterministic low/base/high scenario assumptions — <strong>not</strong> statistical confidence intervals.
            </p>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Parameter</th>
                    <th>Low Assumption</th>
                    <th>Base Input</th>
                    <th>High Assumption</th>
                    <th>Low Combined Water</th>
                    <th>High Combined Water</th>
                    <th>Water Swing</th>
                    <th>Carbon Swing</th>
                  </tr>
                </thead>
                <tbody>
                  {oatRows.map((r) => (
                    <tr key={r.key}>
                      <td><strong>{r.label}</strong><br /><small>{r.unit}</small></td>
                      <td>{r.lowInput}</td>
                      <td><strong>{r.baseInput}</strong></td>
                      <td>{r.highInput}</td>
                      <td>{r.lowWater.toLocaleString()} m³</td>
                      <td>{r.highWater.toLocaleString()} m³</td>
                      <td><strong>{r.waterSwing.toLocaleString()} m³</strong></td>
                      <td>{r.carbonSwing.toLocaleString()} tCO₂</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>

          <div className="grid-2">
            <div className="subcard">
              <h4 style={{ marginTop: 0, marginBottom: 4 }}>OAT Sensitivity Chart — Combined Water Swing (m³)</h4>
              <p className="muted-meta" style={{ marginTop: 0 }}>
                Change in combined water (High minus Low input) holding all other inputs at baseline.
              </p>
              <div style={{ height: 270 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={oatRows} margin={{ top: 10, right: 16, left: 10, bottom: 25 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="label" />
                    <YAxis />
                    <Tooltip formatter={(val) => `${Number(val).toLocaleString()} m³`} />
                    <Legend />
                    <Bar dataKey="lowWater" fill="#64748b" name="Low Assumption (m³)" />
                    <Bar dataKey="highWater" fill="#0e7490" name="High Assumption (m³)" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>

            <div className="subcard">
              <h4 style={{ marginTop: 0, marginBottom: 4 }}>Joint Scenario Range Chart — Direct vs. Indirect Water (m³)</h4>
              <p className="muted-meta" style={{ marginTop: 0 }}>
                Deterministic joint min–max bounds when all varied inputs take low vs. high values simultaneously (NOT a statistical confidence interval).
              </p>
              <div style={{ height: 270 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={jointChartData} margin={{ top: 10, right: 16, left: 10, bottom: 25 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="scenario" />
                    <YAxis />
                    <Tooltip formatter={(val) => `${Number(val).toLocaleString()} m³`} />
                    <Legend />
                    <Bar dataKey="direct_water_m3" stackId="water" fill="#0284c7" name="Direct Water (m³)" />
                    <Bar dataKey="indirect_water_m3" stackId="water" fill="#1b365d" name="Indirect Water (m³)" />
                  </BarChart>
                </ResponsiveContainer>
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
