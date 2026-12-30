import React, { useEffect, useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { InfoTip } from "../utils/plainEnglish.jsx";

const DEFAULTS = {
  racks: "",
  gross_mw: "",
  hall_sqft: "",
  building_sqft: "",
  it_mw: 20,
  load_factor: 0.65,
  pue: 1.5,
  hours: 8760,
  months_active: 12,
  elec_mode: "conventional",
  city_hub: "Mumbai",
  cooling_mode: "open_cooling_tower",
  coc: 4.5,
  ro_rated_kld: 0,
  ro_operating_factor: 0,
  stp_reuse_ml_yr: 0,
  zld_enabled: false,
  domestic_ml_yr: 3.65,
  grid_wcf_cons_l_per_kwh: 1.25,
  grid_wcf_withdraw_l_per_kwh: 2.4,
  td_loss_pct: 15,
  renewable_share_pct: 0,
  ef_choice: "weighted_avg",
  state_ut: "Maharashtra",
  district_extractable_mcm: "",
  district_existing_mcm: "",
  gw_share_pct: 0,
  planned_it_mw: 0,
};

function numOrNull(v) {
  if (v === "" || v === null || v === undefined) return null;
  const n = Number(v);
  return Number.isFinite(n) ? n : null;
}

export default function ResourceCalculatorPage({ entities = [], climateHubs = [], states = [] }) {
  const [form, setForm] = useState(DEFAULTS);
  const [selectedFacility, setSelectedFacility] = useState("");
  const [output, setOutput] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const hubOptions = climateHubs.length
    ? climateHubs
    : ["Mumbai", "Navi Mumbai", "Pune", "Chennai", "Hyderabad", "Bengaluru", "Delhi NCR", "Noida", "Gurugram", "Ahmedabad", "Kolkata", "Kochi"];
  const stateOptions = useMemo(
    () =>
      states.length
        ? states.map((s) => s.state_ut)
        : ["Maharashtra", "Tamil Nadu", "Telangana", "Karnataka", "Uttar Pradesh", "Andaman and Nicobar Islands", "Lakshadweep"],
    [states]
  );

  const [calcMode, setCalcMode] = useState("scenario"); // "scenario" | "facility"
  const [facilityNote, setFacilityNote] = useState("");
  const [copiedLink, setCopiedLink] = useState(false);

  const STATE_TO_HUB = {
    Maharashtra: "Mumbai",
    "Tamil Nadu": "Chennai",
    Telangana: "Hyderabad",
    "Andhra Pradesh": "Hyderabad",
    Karnataka: "Bengaluru",
    Delhi: "Delhi NCR",
    Haryana: "Gurugram",
    "Uttar Pradesh": "Noida",
    Gujarat: "Ahmedabad",
    "West Bengal": "Kolkata",
    Kerala: "Kochi",
  };

  const handleLoadFacility = (cid) => {
    setSelectedFacility(cid);
    if (!cid) {
      setCalcMode("scenario");
      setFacilityNote("");
      setForm(DEFAULTS);
      return;
    }
    const e = entities.find((x) => x.canonical_entity_id === cid);
    if (!e) return;
    setCalcMode("facility");
    const resolvedHub = STATE_TO_HUB[e.state_ut] || "Mumbai";
    const missing = [];
    if (!(e.operational_it_mw && e.operational_it_mw > 0)) missing.push("operational IT MW");
    if (!e.cooling_technology) missing.push("verified cooling technology");
    missing.push("actual load factor (scenario assumption only)");
    missing.push("metered operational PUE (scenario assumption only)");
    // Part B5: Reset ALL unrelated fields from any previously selected facility!
    setForm({
      ...DEFAULTS,
      it_mw: e.operational_it_mw && e.operational_it_mw > 0 ? e.operational_it_mw : "",
      planned_it_mw: e.planned_or_uc_mw && e.planned_or_uc_mw > 0 ? e.planned_or_uc_mw : 0,
      racks: e.rack_count && e.rack_count > 0 ? e.rack_count : "",
      gross_mw: e.gross_electrical_mw && e.gross_electrical_mw > 0 ? e.gross_electrical_mw : "",
      hall_sqft: "",
      building_sqft: e.floor_area_sqft && e.floor_area_sqft > 0 ? e.floor_area_sqft : "",
      state_ut: e.state_ut || "Maharashtra",
      city_hub: hubOptions.includes(resolvedHub) ? resolvedHub : hubOptions[0],
      load_factor: 0.50, // Shared blind V1.6 midpoint (0.30-0.70) — labeled explicitly as assumption!
      pue: 1.50,
      renewable_share_pct: 0,
    });
    setFacilityNote(
      `Loaded verified fields for ${e.entity_name} (${e.canonical_entity_id}) in ${e.state_ut || "India"} (hub: ${resolvedHub}). Previous facility assumptions were reset. Missing / assumed inputs: ${missing.join(", ")}.`
    );
  };

  const copyShareLink = () => {
    const params = new URLSearchParams();
    params.set("tab", "calculator");
    if (selectedFacility) params.set("facility", selectedFacility);
    if (form.it_mw !== "" && form.it_mw != null) params.set("it_mw", String(form.it_mw));
    if (form.pue !== "" && form.pue != null) params.set("pue", String(form.pue));
    if (form.load_factor !== "" && form.load_factor != null) params.set("lf", String(form.load_factor));
    if (form.city_hub) params.set("city_hub", form.city_hub);
    if (form.cooling_mode) params.set("cooling_mode", form.cooling_mode);
    if (form.state_ut) params.set("state_ut", form.state_ut);
    if (Number(form.renewable_share_pct) > 0) params.set("ren", String(form.renewable_share_pct));
    const shareUrl = `${window.location.origin}${window.location.pathname}?${params.toString()}`;
    try {
      window.history.replaceState({}, "", `?${params.toString()}`);
    } catch {
      // ignore history errors
    }
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(shareUrl).catch(() => {});
    }
    setCopiedLink(true);
    setTimeout(() => setCopiedLink(false), 2400);
  };

  const downloadMarkdownSummary = () => {
    if (!output) return;
    const lines = [
      `# DHARA — Resource Scenario Summary`,
      ``,
      `- **Generated:** ${new Date().toISOString()}`,
      `- **Mode:** ${calcMode === "facility" ? `Facility evidence assessment (${selectedFacility})` : "Hypothetical user-defined scenario"}`,
      `- **Classification:** \`CONDITIONAL_SCENARIO_NOT_MEASUREMENT\` (not metered facility data)`,
      ``,
      `## Inputs`,
      `- Operating IT capacity: ${form.it_mw || "Estimated from proxy"} MW`,
      `- Assumed load factor: ${Math.round(Number(form.load_factor) * 100)}%`,
      `- Assumed baseline PUE: ${form.pue}`,
      `- Weather hub: ${form.city_hub} (${form.state_ut})`,
      `- Cooling method: ${form.cooling_mode}`,
      `- Contractual renewable share (sensitivity only): ${form.renewable_share_pct}%`,
      ``,
      `## Outputs (AEC-PI M1–M8)`,
      `- **Annual Facility Electricity (M2):** ${output.m2_electricity?.result?.facility_electricity_mwh != null ? `${output.m2_electricity.result.facility_electricity_mwh.toLocaleString()} MWh/yr` : "Unavailable"}`,
      `- **Climate-Adjusted PUE (M3):** ${output.m3_pue?.result?.climate_adjusted_pue ?? "Unavailable"}`,
      `- **On-Site Direct Cooling Water Consumption (M4):** ${output.m4_water?.result?.total_consumption_ml_yr != null ? `${output.m4_water.result.total_consumption_ml_yr} ML/yr (WUE ${output.m4_water.result.wue_l_per_kwh} L/kWh)` : "Unavailable"}`,
      `- **Indirect Power-Plant Water (M5):** ${output.m5_indirect_water?.indirect_water_consumption_ml_yr ?? "N/A"} ML/yr consumed / ${output.m5_indirect_water?.indirect_water_withdrawal_ml_yr ?? "N/A"} ML/yr withdrawn`,
      `- **Location-Based Scope 2 Carbon (M6):** ${output.m6_carbon?.scope2_tonnes_co2_yr != null ? `${output.m6_carbon.scope2_tonnes_co2_yr.toLocaleString()} tCO₂/yr (${output.m6_carbon.factor_name || "CEA"})` : "Not applicable"}`,
      `- **District Groundwater Context (M7):** ${output.m7_groundwater?.additional_pct_of_extractable != null ? `+${output.m7_groundwater.additional_pct_of_extractable}% of extractable resource` : (output.m7_groundwater?.message || "N/A")}`,
      `- **Future Planned Demand (M8):** ${output.m8_future_demand?.future_facility_electricity_mwh_yr != null ? `${output.m8_future_demand.future_facility_electricity_mwh_yr.toLocaleString()} MWh/yr (separate scenario)` : (output.m8_future_demand?.message || "N/A")}`,
      ``,
      `## Electricity Supply Boundary & Assumptions`,
      `- Assumption tag: ${output.electricity_supply_boundaries?.assumption_tag || "GRID_ONLY_ASSUMPTION"}`,
      `- Contractual renewable PPAs/RECs are **not subtracted** from location-based Scope 2 emissions.`,
      `- Scenario envelopes reflect conditional assumption ranges, **not empirically calibrated prediction intervals**.`,
      ``,
      `## Sources & Governance`,
      `- Emissions factor: CEA CO₂ Baseline Database v22.0 (mainland grid; island territories excluded).`,
      `- Disclaimer: Calculated values are conditional scenarios for research exploration only — never metered facility disclosures.`,
    ];
    const blob = new Blob([lines.join("\n")], { type: "text/markdown;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `dhara_scenario_summary_${selectedFacility || "custom"}_${new Date().toISOString().slice(0, 10)}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const downloadCalculationExplanation = () => {
    if (!output) return;
    const payload = {
      exported_at: new Date().toISOString(),
      mode: calcMode,
      selected_facility: selectedFacility || null,
      classification: "CONDITIONAL_SCENARIO_NOT_MEASUREMENT",
      inputs: form,
      outputs: output,
      disclaimer: "Calculated values are conditional scenarios based on user or default assumptions, NOT metered facility measurements.",
    };
    const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `aecpi_calculation_explanation_${selectedFacility || "scenario"}_${new Date().toISOString().slice(0, 10)}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const runCalc = async (override) => {
    const f = override || form;
    setLoading(true);
    setError("");
    const payload = {
      racks: numOrNull(f.racks),
      gross_mw: numOrNull(f.gross_mw),
      hall_sqft: numOrNull(f.hall_sqft),
      building_sqft: numOrNull(f.building_sqft),
      it_mw: numOrNull(f.it_mw),
      load_factor: Number(f.load_factor),
      pue: Number(f.pue),
      hours: Number(f.hours),
      months_active: Number(f.months_active),
      elec_mode: f.elec_mode,
      city_hub: f.city_hub,
      cooling_mode: f.cooling_mode,
      coc: Number(f.coc),
      ro_rated_kld: Number(f.ro_rated_kld),
      ro_operating_factor: Number(f.ro_operating_factor),
      stp_reuse_ml_yr: Number(f.stp_reuse_ml_yr),
      zld_enabled: Boolean(f.zld_enabled),
      domestic_ml_yr: Number(f.domestic_ml_yr),
      grid_wcf_cons_l_per_kwh: Number(f.grid_wcf_cons_l_per_kwh),
      grid_wcf_withdraw_l_per_kwh: Number(f.grid_wcf_withdraw_l_per_kwh),
      td_loss_pct: Number(f.td_loss_pct),
      renewable_share_pct: Number(f.renewable_share_pct),
      ef_choice: f.ef_choice,
      state_ut: f.state_ut,
      district_extractable_mcm: numOrNull(f.district_extractable_mcm),
      district_existing_mcm: numOrNull(f.district_existing_mcm),
      gw_share_pct: Number(f.gw_share_pct),
      planned_it_mw: Number(f.planned_it_mw || 0),
    };
    try {
      const r = await fetch("/api/v8/aecpi/calculate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Please check your inputs.");
      setOutput(d);
    } catch (e) {
      setError(e.message || "Could not run calculation.");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    const sp = new URLSearchParams(window.location.search);
    const initial = { ...DEFAULTS };
    let hasCustom = false;
    for (const [qp, key] of [
      ["it_mw", "it_mw"],
      ["pue", "pue"],
      ["lf", "load_factor"],
      ["city_hub", "city_hub"],
      ["cooling_mode", "cooling_mode"],
      ["state_ut", "state_ut"],
      ["ren", "renewable_share_pct"],
    ]) {
      const v = sp.get(qp);
      if (v !== null && v !== "") {
        initial[key] = ["it_mw", "pue", "lf", "ren"].includes(qp) ? Number(v) : v;
        hasCustom = true;
      }
    }
    const fac = sp.get("facility");
    if (fac) setSelectedFacility(fac);
    if (hasCustom) setForm(initial);
    runCalc(initial);
  }, []);

  const waterChartData = useMemo(() => {
    if (!output) return [];
    const direct = output.m4_water?.result?.total_consumption_ml_yr ?? 0;
    const indirect = output.m5_indirect_water?.indirect_water_consumption_ml_yr ?? 0;
    return [
      { label: "On-site cooling", ml: Number(direct) },
      { label: "Power-plant water", ml: Number(indirect) },
    ];
  }, [output]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      {/* Clean Page Header */}
      <div style={{ padding: "4px 2px 2px" }}>
        <div className="apple-feature-kicker">Interactive Scenario Tool</div>
        <h2 style={{ margin: "0 0 6px", fontSize: "clamp(1.6rem, 3vw, 2.2rem)", fontWeight: 700, letterSpacing: "-0.03em", color: "var(--text)" }}>
          Understand resource requirements.
        </h2>
        <p className="muted-meta" style={{ maxWidth: 680, fontSize: "0.96rem", margin: 0 }}>
          Adjust power capacity, load, cooling, and recycling to see estimated electricity, water, and carbon needs. Scenarios are temporary and never overwrite real research records.
        </p>
      </div>

      {/* Two-Column Apple-Inspired Layout */}
      <div className="calc-layout-grid">
        {/* Left Column: Inputs */}
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 14, flexWrap: "wrap" }}>
            <h3 style={{ margin: 0, fontSize: "1.06rem" }}>{calcMode === "facility" ? "Facility Evidence Assessment" : "Scenario Inputs"}</h3>
            <div style={{ display: "flex", gap: 6, alignItems: "center", flexWrap: "wrap" }}>
              <span className={calcMode === "facility" ? "pe-pill pe-pill-info" : "pe-pill pe-pill-warn"}>
                {calcMode === "facility" ? "Facility + Assumptions" : "Hypothetical"}
              </span>
              <button type="button" className="btn-secondary" style={{ padding: "3px 8px", fontSize: "0.74rem" }} onClick={copyShareLink}>
                {copiedLink ? "Copied link" : "Copy share link"}
              </button>
              {output && (
                <>
                  <button type="button" className="btn-secondary" style={{ padding: "3px 8px", fontSize: "0.74rem" }} onClick={downloadMarkdownSummary}>
                    Download (.md)
                  </button>
                  <button type="button" className="btn-secondary" style={{ padding: "3px 8px", fontSize: "0.74rem" }} onClick={downloadCalculationExplanation}>
                    JSON
                  </button>
                </>
              )}
            </div>
          </div>

          {facilityNote && (
            <div className="subcard" style={{ marginBottom: 12, fontSize: "0.8rem", background: "var(--surface-soft)" }}>
              {facilityNote}
            </div>
          )}

          <label className="calc-lbl" style={{ marginBottom: 14 }}>
            Start from a documented facility (optional)
            <select
              className="input"
              value={selectedFacility}
              onChange={(e) => handleLoadFacility(e.target.value)}
              aria-label="Load facility inputs"
            >
              <option value="">Custom numbers</option>
              {entities.filter((e) => !e.is_sensitive_withheld).slice(0, 220).map((e) => (
                <option key={e.canonical_entity_id} value={e.canonical_entity_id}>
                  {e.entity_name} ({e.state_ut}){e.operational_it_mw ? ` · ${e.operational_it_mw} MW` : " · IT MW unavailable"}
                </option>
              ))}
            </select>
          </label>

          <div className="subcard" style={{ marginBottom: 12 }}>
            <h4 style={{ marginTop: 0 }}>Power &amp; Efficiency</h4>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <label className="calc-lbl">
                Operating IT (MW)<InfoTip termKey="it_capacity" />
                <input className="input" type="number" step="0.5" value={form.it_mw} placeholder="Blank to estimate" onChange={(e) => setForm({ ...form, it_mw: e.target.value })} />
              </label>
              <label className="calc-lbl">
                Assumed PUE<InfoTip termKey="pue" />
                <input className="input" type="number" step="0.02" min="1" max="5" value={form.pue} onChange={(e) => setForm({ ...form, pue: e.target.value })} />
              </label>
            </div>
            <label className="calc-lbl" style={{ marginTop: 10 }}>
              Average load factor: <strong>{Math.round(Number(form.load_factor) * 100)}%</strong><InfoTip termKey="load_factor" />
              <input
                type="range"
                min="0.05"
                max="0.95"
                step="0.05"
                value={form.load_factor}
                onChange={(e) => setForm({ ...form, load_factor: e.target.value })}
                style={{ accentColor: "var(--accent)", width: "100%" }}
              />
            </label>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10, marginTop: 10 }}>
              <label className="calc-lbl">
                Weather city
                <select className="input" value={form.city_hub} onChange={(e) => setForm({ ...form, city_hub: e.target.value })}>
                  {hubOptions.map((h) => <option key={h} value={h}>{h}</option>)}
                </select>
              </label>
              <label className="calc-lbl">
                State / UT (grid)
                <select className="input" value={form.state_ut} onChange={(e) => setForm({ ...form, state_ut: e.target.value })}>
                  {stateOptions.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
              <label className="calc-lbl">
                Active months/yr
                <input className="input" type="number" step="0.5" min="0.5" max="12" value={form.months_active} onChange={(e) => setForm({ ...form, months_active: e.target.value })} />
              </label>
              <label className="calc-lbl">
                Renewable share (%)
                <input className="input" type="number" step="5" min="0" max="100" value={form.renewable_share_pct} onChange={(e) => setForm({ ...form, renewable_share_pct: e.target.value })} />
              </label>
            </div>
          </div>

          <div className="subcard" style={{ marginBottom: 12 }}>
            <h4 style={{ marginTop: 0 }}>Cooling &amp; Water</h4>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 10 }}>
              <label className="calc-lbl" style={{ gridColumn: "1 / -1" }}>
                Cooling method
                <select className="input" value={form.cooling_mode} onChange={(e) => setForm({ ...form, cooling_mode: e.target.value })}>
                  <option value="open_cooling_tower">Evaporative cooling tower</option>
                  <option value="adiabatic_assist_air_cooled">Water-assisted air cooling</option>
                  <option value="pure_dry_air_cooled">Dry air cooling (no cooling water)</option>
                </select>
              </label>
              <label className="calc-lbl">
                Cycles of conc.
                <input className="input" type="number" step="0.5" min="1.5" max="15" value={form.coc} onChange={(e) => setForm({ ...form, coc: e.target.value })} />
              </label>
              <label className="calc-lbl">
                Domestic water (ML/yr)
                <input className="input" type="number" step="0.5" min="0" value={form.domestic_ml_yr} onChange={(e) => setForm({ ...form, domestic_ml_yr: e.target.value })} />
              </label>
              <label className="calc-lbl">
                Recycled STP (ML/yr)
                <input className="input" type="number" step="0.5" min="0" value={form.stp_reuse_ml_yr} onChange={(e) => setForm({ ...form, stp_reuse_ml_yr: e.target.value })} />
              </label>
              <label className="calc-lbl">
                Planned future IT (MW)
                <input className="input" type="number" step="5" min="0" value={form.planned_it_mw} onChange={(e) => setForm({ ...form, planned_it_mw: e.target.value })} />
              </label>
            </div>
            <label className="checkbox-label" style={{ marginTop: 10 }}>
              <input type="checkbox" checked={form.zld_enabled} onChange={(e) => setForm({ ...form, zld_enabled: e.target.checked })} />
              Zero Liquid Discharge (ZLD)
            </label>
          </div>

          <details className="adv-details" style={{ marginBottom: 14 }}>
            <summary>Advanced options (building proxies, RO, power-plant water, groundwater)</summary>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 8, marginTop: 10 }}>
              <label className="calc-lbl">Electricity method
                <select className="input" value={form.elec_mode} onChange={(e) => setForm({ ...form, elec_mode: e.target.value })}>
                  <option value="conventional">Standard (IT × load × PUE)</option>
                  <option value="affine">Affine part-load</option>
                  <option value="quadratic">Quadratic part-load</option>
                </select>
              </label>
              <label className="calc-lbl">Rack count<input className="input" type="number" value={form.racks} onChange={(e) => setForm({ ...form, racks: e.target.value })} /></label>
              <label className="calc-lbl">Gross power (MW)<input className="input" type="number" value={form.gross_mw} onChange={(e) => setForm({ ...form, gross_mw: e.target.value })} /></label>
              <label className="calc-lbl">Data hall (sq ft)<input className="input" type="number" value={form.hall_sqft} onChange={(e) => setForm({ ...form, hall_sqft: e.target.value })} /></label>
              <label className="calc-lbl">Building (sq ft)<input className="input" type="number" value={form.building_sqft} onChange={(e) => setForm({ ...form, building_sqft: e.target.value })} /></label>
              <label className="calc-lbl">RO capacity (KLD)<input className="input" type="number" step="20" min="0" value={form.ro_rated_kld} onChange={(e) => setForm({ ...form, ro_rated_kld: e.target.value })} /></label>
              <label className="calc-lbl">RO usage (0–1)<input className="input" type="number" step="0.1" min="0" max="1" value={form.ro_operating_factor} onChange={(e) => setForm({ ...form, ro_operating_factor: e.target.value })} /></label>
              <label className="calc-lbl">Grid water (L/kWh)<input className="input" type="number" step="0.1" value={form.grid_wcf_cons_l_per_kwh} onChange={(e) => setForm({ ...form, grid_wcf_cons_l_per_kwh: e.target.value })} /></label>
              <label className="calc-lbl">T&amp;D loss (%)<input className="input" type="number" step="1" value={form.td_loss_pct} onChange={(e) => setForm({ ...form, td_loss_pct: e.target.value })} /></label>
              <label className="calc-lbl">District water (MCM)<input className="input" type="number" value={form.district_extractable_mcm} onChange={(e) => setForm({ ...form, district_extractable_mcm: e.target.value })} /></label>
              <label className="calc-lbl">Groundwater share (%)<input className="input" type="number" min="0" max="100" value={form.gw_share_pct} onChange={(e) => setForm({ ...form, gw_share_pct: e.target.value })} /></label>
            </div>
          </details>

          <div style={{ display: "flex", gap: 10, flexWrap: "wrap" }}>
            <button type="button" className="btn" onClick={() => runCalc()} disabled={loading} style={{ flex: 1 }}>
              {loading ? "Calculating…" : "Calculate"}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => {
                setSelectedFacility("");
                setForm(DEFAULTS);
                runCalc(DEFAULTS);
              }}
            >
              Reset
            </button>
          </div>
          {error && <div className="banner-err" style={{ marginTop: 12, marginBottom: 0 }}>{error}</div>}
        </div>

        {/* Right Column: Sticky Results & Visualizations */}
        <div className="calc-sticky-results">
          {!output ? (
            <div className="card" style={{ textAlign: "center", padding: "56px 24px", color: "var(--text-muted)" }}>
              Adjust inputs and click <strong>Calculate</strong> to see estimated resource needs.
            </div>
          ) : (
            <div className="card" style={{ marginBottom: 0 }}>
              <h3 style={{ marginTop: 0 }}>Estimated Results</h3>

              {output.m3_pue?.weather_provenance && (
                <div
                  className={output.m3_pue.weather_provenance.is_synthetic ? "banner-warn" : "banner-info"}
                  style={{ fontSize: "0.82rem" }}
                >
                  <strong>Weather data ({output.m3_pue.weather_provenance.hub_used}):</strong>{" "}
                  {output.m3_pue.weather_provenance.is_synthetic
                    ? "Monthly-derived profile (not actual hourly weather records)."
                    : `Full-year hourly weather record (${output.m3_pue.weather_provenance.n_hours} hours).`}
                </div>
              )}

              <div className="grid-2" style={{ gap: 12, marginBottom: 16 }}>
                <div className="kpi kpi-blue">
                  <div className="label">Annual Electricity</div>
                  <div className="val">{output.m2_electricity?.result ? `${output.m2_electricity.result.facility_electricity_mwh.toLocaleString()} MWh` : "Unavailable"}</div>
                  <div className="kpi-sub">{output.m2_electricity?.result ? `IT load: ${output.m2_electricity.result.it_energy_mwh.toLocaleString()} MWh` : output.m2_electricity?.message}</div>
                </div>
                <div className="kpi kpi-teal">
                  <div className="label">Weather-Adjusted Efficiency (PUE)</div>
                  <div className="val">{output.m3_pue?.result ? output.m3_pue.result.climate_adjusted_pue : "Unavailable"}</div>
                  <div className="kpi-sub">{output.m3_pue?.city_hub} • Baseline: 1.50</div>
                </div>
                <div className="kpi kpi-water-direct">
                  <div className="label">On-Site Cooling Water</div>
                  <div className="val">{output.m4_water?.result ? `${output.m4_water.result.total_consumption_ml_yr} ML/yr` : "Unavailable"}</div>
                  <div className="kpi-sub">{output.m4_water?.result ? `WUE: ${output.m4_water.result.wue_l_per_kwh} L/kWh` : output.m4_water?.message}</div>
                </div>
                <div className="kpi kpi-orange">
                  <div className="label">Carbon Emissions</div>
                  <div className="val">{output.m6_carbon?.scope2_tonnes_co2_yr != null ? `${output.m6_carbon.scope2_tonnes_co2_yr.toLocaleString()} tCO₂` : "Not applicable"}</div>
                  <div className="kpi-sub">{output.m6_carbon?.factor_name || output.m6_carbon?.message}</div>
                </div>
              </div>

              <div className="subcard" style={{ marginBottom: 14 }}>
                <h4 style={{ marginTop: 0 }}>On-Site Cooling vs. Power-Plant Water (ML/year)</h4>
                <div style={{ height: 220 }}>
                  <ResponsiveContainer width="100%" height="100%">
                    <BarChart data={waterChartData} margin={{ top: 8, right: 16, left: 6, bottom: 8 }}>
                      <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" />
                      <XAxis dataKey="label" stroke="var(--text-secondary)" fontSize={12} />
                      <YAxis stroke="var(--text-secondary)" fontSize={12} />
                      <Tooltip formatter={(v) => [`${v} ML/yr`, "Estimated water"]} />
                      <Bar dataKey="ml" fill="var(--accent)" radius={[8, 8, 0, 0]} />
                    </BarChart>
                  </ResponsiveContainer>
                </div>
                <p className="muted-footnote" style={{ marginBottom: 0 }}>
                  Power-plant water is kept strictly separate from on-site cooling water so nothing is counted twice.
                </p>
              </div>

              <div className="subcard">
                <h4 style={{ marginTop: 0 }}>Plain-Language Summary</h4>
                <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.86rem", color: "var(--text-secondary)", display: "flex", flexDirection: "column", gap: 6 }}>
                  <li><strong>IT capacity range:</strong> {output.m1_capacity?.result ? `${output.m1_capacity.result.low_mw} – ${output.m1_capacity.result.high_mw} MW (estimated from building details)` : output.m1_capacity?.message}</li>
                  <li><strong>Water balance check:</strong> {output.m4_water?.result?.mass_balance_residual_ml != null ? `Conserved cleanly (residual ${output.m4_water.result.mass_balance_residual_ml} ML)` : "Add IT capacity to calculate"}</li>
                  <li><strong>Power-plant water:</strong> {output.m5_indirect_water?.indirect_water_consumption_ml_yr} ML/year consumed ({output.m5_indirect_water?.indirect_water_withdrawal_ml_yr} ML/year withdrawn)</li>
                  <li><strong>Groundwater context:</strong> {output.m7_groundwater?.additional_pct_of_extractable != null ? `+${output.m7_groundwater.additional_pct_of_extractable}% of district extractable water` : output.m7_groundwater?.message}</li>
                  <li><strong>Future demand:</strong> {output.m8_future_demand?.future_facility_electricity_mwh_yr != null ? `${output.m8_future_demand.future_facility_electricity_mwh_yr.toLocaleString()} MWh/year (separate planned scenario)` : output.m8_future_demand?.message}</li>
                </ul>
              </div>

              <details className="adv-details" style={{ marginTop: 12 }}>
                <summary>Scientific model references (M1–M8)</summary>
                <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.78rem", color: "var(--text-muted)" }}>
                  <li><strong>M1 (IT capacity):</strong> {output.m1_capacity?.original_source}</li>
                  <li><strong>M2 (Electricity):</strong> {output.m2_electricity?.original_source}</li>
                  <li><strong>M3 (Efficiency):</strong> {output.m3_pue?.original_source}</li>
                  <li><strong>M4 (Cooling water):</strong> {output.m4_water?.original_source}</li>
                  <li><strong>M5 (Power-plant water):</strong> {output.m5_indirect_water?.original_source}</li>
                  <li><strong>M6 (Carbon):</strong> {output.m6_carbon?.original_source}</li>
                  <li><strong>M7 (Groundwater):</strong> {output.m7_groundwater?.original_source}</li>
                  <li><strong>M8 (Future demand):</strong> {output.m8_future_demand?.original_source}</li>
                </ul>
              </details>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
