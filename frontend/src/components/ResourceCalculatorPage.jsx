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

  const hubOptions = climateHubs.length ? climateHubs : ["Mumbai", "Navi Mumbai", "Pune", "Chennai", "Hyderabad", "Bengaluru", "Delhi NCR", "Noida", "Gurugram", "Ahmedabad", "Kolkata", "Kochi"];
  const stateOptions = useMemo(() => (states.length ? states.map((s) => s.state_ut) : ["Maharashtra", "Tamil Nadu", "Telangana", "Karnataka", "Uttar Pradesh", "Andaman and Nicobar Islands", "Lakshadweep"]), [states]);

  const handleLoadFacility = (cid) => {
    setSelectedFacility(cid);
    const e = entities.find((x) => x.canonical_entity_id === cid);
    if (!e) return;
    setForm((prev) => ({
      ...prev,
      it_mw: e.operational_it_mw && e.operational_it_mw > 0 ? e.operational_it_mw : "",
      planned_it_mw: e.planned_or_uc_mw && e.planned_or_uc_mw > 0 ? e.planned_or_uc_mw : 0,
      racks: e.rack_count && e.rack_count > 0 ? e.rack_count : "",
      gross_mw: e.gross_electrical_mw && e.gross_electrical_mw > 0 ? e.gross_electrical_mw : "",
      building_sqft: e.floor_area_sqft && e.floor_area_sqft > 0 ? e.floor_area_sqft : "",
      state_ut: e.state_ut || prev.state_ut,
    }));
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
    runCalc(DEFAULTS);
  }, []);

  const waterChartData = useMemo(() => {
    if (!output) return [];
    const direct = output.m4_water?.result?.total_consumption_ml_yr ?? 0;
    const indirect = output.m5_indirect_water?.indirect_water_consumption_ml_yr ?? 0;
    return [
      { label: "On-site water", ml: Number(direct) },
      { label: "Power plant water", ml: Number(indirect) },
    ];
  }, [output]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <div>
            <h3 style={{ margin: 0 }}>Resource Calculator</h3>
            <p className="muted-meta" style={{ margin: "3px 0 0" }}>
              Explore how IT capacity, electricity, cooling, water recycling, carbon, groundwater, and future plans connect. All calculations run on our verified backend models — temporary scenarios are never saved to the research database.
            </p>
          </div>
          <span className="pe-pill pe-pill-warn">User-selected scenario</span>
        </div>

        {/* Optional Facility Auto-Load */}
        <div className="subcard" style={{ marginTop: 12, marginBottom: 14, display: "flex", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <strong style={{ fontSize: "0.86rem" }}>Start from an existing facility (optional):</strong>
          <select
            className="input"
            style={{ maxWidth: 380 }}
            value={selectedFacility}
            onChange={(e) => handleLoadFacility(e.target.value)}
            aria-label="Load facility inputs"
          >
            <option value="">— Enter custom numbers —</option>
            {entities.filter((e) => !e.is_sensitive_withheld).slice(0, 220).map((e) => (
              <option key={e.canonical_entity_id} value={e.canonical_entity_id}>
                {e.entity_name} ({e.state_ut}){e.operational_it_mw ? ` — ${e.operational_it_mw} MW` : " — missing IT MW"}
              </option>
            ))}
          </select>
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

        {/* Input Groups */}
        <div className="grid-2" style={{ gap: 14 }}>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Capacity, Electricity &amp; Efficiency</h4>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))", gap: 9 }}>
              <label className="calc-lbl">Operational IT (MW)<InfoTip termKey="it_capacity" />
                <input className="input" type="number" step="0.5" value={form.it_mw} placeholder="Leave blank to test M1" onChange={(e) => setForm({ ...form, it_mw: e.target.value })} />
              </label>
              <label className="calc-lbl">Average load (0–1)<InfoTip termKey="load_factor" />
                <input className="input" type="number" step="0.05" min="0" max="1" value={form.load_factor} onChange={(e) => setForm({ ...form, load_factor: e.target.value })} />
              </label>
              <label className="calc-lbl">Assumed PUE<InfoTip termKey="pue" />
                <input className="input" type="number" step="0.02" min="1" max="5" value={form.pue} onChange={(e) => setForm({ ...form, pue: e.target.value })} />
              </label>
              <label className="calc-lbl">Active months / yr
                <input className="input" type="number" step="0.5" min="0.5" max="12" value={form.months_active} onChange={(e) => setForm({ ...form, months_active: e.target.value })} />
              </label>
              <label className="calc-lbl">Electricity model
                <select className="input" value={form.elec_mode} onChange={(e) => setForm({ ...form, elec_mode: e.target.value })}>
                  <option value="conventional">Standard (C × load × PUE)</option>
                  <option value="affine">Affine part-load</option>
                  <option value="quadratic">Quadratic part-load</option>
                </select>
              </label>
              <label className="calc-lbl">Climate hub
                <select className="input" value={form.city_hub} onChange={(e) => setForm({ ...form, city_hub: e.target.value })}>
                  {hubOptions.map((h) => <option key={h} value={h}>{h}</option>)}
                </select>
              </label>
              <label className="calc-lbl">State / UT (carbon grid)
                <select className="input" value={form.state_ut} onChange={(e) => setForm({ ...form, state_ut: e.target.value })}>
                  {stateOptions.map((s) => <option key={s} value={s}>{s}</option>)}
                </select>
              </label>
              <label className="calc-lbl">Renewable share (%)
                <input className="input" type="number" step="5" min="0" max="100" value={form.renewable_share_pct} onChange={(e) => setForm({ ...form, renewable_share_pct: e.target.value })} />
              </label>
            </div>
            <details className="adv-details" style={{ marginTop: 10 }}>
              <summary>Optional: estimate IT capacity from proxies (racks, gross MW, floor area)</summary>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 8 }}>
                <label className="calc-lbl">Rack count<input className="input" type="number" value={form.racks} onChange={(e) => setForm({ ...form, racks: e.target.value })} /></label>
                <label className="calc-lbl">Gross power (MW)<input className="input" type="number" value={form.gross_mw} onChange={(e) => setForm({ ...form, gross_mw: e.target.value })} /></label>
                <label className="calc-lbl">Data hall (sq ft)<input className="input" type="number" value={form.hall_sqft} onChange={(e) => setForm({ ...form, hall_sqft: e.target.value })} /></label>
                <label className="calc-lbl">Building (sq ft)<input className="input" type="number" value={form.building_sqft} onChange={(e) => setForm({ ...form, building_sqft: e.target.value })} /></label>
              </div>
            </details>
          </div>

          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Cooling, Water Recycling &amp; Future Capacity</h4>
            <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))", gap: 9 }}>
              <label className="calc-lbl">Cooling scenario
                <select className="input" value={form.cooling_mode} onChange={(e) => setForm({ ...form, cooling_mode: e.target.value })}>
                  <option value="open_cooling_tower">Evaporative cooling tower</option>
                  <option value="adiabatic_assist_air_cooled">Adiabatic water-assisted air</option>
                  <option value="pure_dry_air_cooled">Dry air-cooled (zero cooling water)</option>
                </select>
              </label>
              <label className="calc-lbl">Cycles of concentration
                <input className="input" type="number" step="0.5" min="1.5" max="15" value={form.coc} onChange={(e) => setForm({ ...form, coc: e.target.value })} />
              </label>
              <label className="calc-lbl">Domestic water (ML/yr)
                <input className="input" type="number" step="0.5" min="0" value={form.domestic_ml_yr} onChange={(e) => setForm({ ...form, domestic_ml_yr: e.target.value })} />
              </label>
              <label className="calc-lbl">RO capacity (KLD)
                <input className="input" type="number" step="20" min="0" value={form.ro_rated_kld} onChange={(e) => setForm({ ...form, ro_rated_kld: e.target.value })} />
              </label>
              <label className="calc-lbl">RO usage (0–1)
                <input className="input" type="number" step="0.1" min="0" max="1" value={form.ro_operating_factor} onChange={(e) => setForm({ ...form, ro_operating_factor: e.target.value })} />
              </label>
              <label className="calc-lbl">STP reuse (ML/yr)
                <input className="input" type="number" step="0.5" min="0" value={form.stp_reuse_ml_yr} onChange={(e) => setForm({ ...form, stp_reuse_ml_yr: e.target.value })} />
              </label>
              <label className="calc-lbl">Planned future IT (MW)
                <input className="input" type="number" step="5" min="0" value={form.planned_it_mw} onChange={(e) => setForm({ ...form, planned_it_mw: e.target.value })} />
              </label>
              <label className="checkbox-label" style={{ alignSelf: "end", paddingBottom: 8 }}>
                <input type="checkbox" checked={form.zld_enabled} onChange={(e) => setForm({ ...form, zld_enabled: e.target.checked })} />
                Zero Liquid Discharge (ZLD)
              </label>
            </div>
            <details className="adv-details" style={{ marginTop: 10 }}>
              <summary>Optional: indirect power-plant water &amp; groundwater check</summary>
              <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(160px, 1fr))", gap: 8 }}>
                <label className="calc-lbl">Grid water cons. (L/kWh)<input className="input" type="number" step="0.1" value={form.grid_wcf_cons_l_per_kwh} onChange={(e) => setForm({ ...form, grid_wcf_cons_l_per_kwh: e.target.value })} /></label>
                <label className="calc-lbl">T&amp;D loss (%)<input className="input" type="number" step="1" value={form.td_loss_pct} onChange={(e) => setForm({ ...form, td_loss_pct: e.target.value })} /></label>
                <label className="calc-lbl">District extractable (MCM)<input className="input" type="number" value={form.district_extractable_mcm} onChange={(e) => setForm({ ...form, district_extractable_mcm: e.target.value })} /></label>
                <label className="calc-lbl">Assumed GW share (%)<input className="input" type="number" min="0" max="100" value={form.gw_share_pct} onChange={(e) => setForm({ ...form, gw_share_pct: e.target.value })} /></label>
              </div>
            </details>
          </div>
        </div>

        <div style={{ marginTop: 14, display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap" }}>
          <button type="button" className="btn" onClick={() => runCalc()} disabled={loading}>
            {loading ? "Calculating..." : "Calculate Scenarios"}
          </button>
          <span className="muted-footnote" style={{ margin: 0 }}>
            Every number below is a temporary scenario estimate based on your inputs — not a metered facility measurement.
          </span>
        </div>

        {error && <div className="banner-err" style={{ marginTop: 12 }}>{error}</div>}
      </div>

      {/* Results */}
      {output && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h3 style={{ marginTop: 0 }}>Calculated Scenario Results</h3>
          {output.m3_pue?.weather_provenance && (
            <div
              className={output.m3_pue.weather_provenance.is_synthetic ? "banner-warn" : "banner-info"}
              style={{ fontSize: "0.82rem", marginBottom: 12 }}
            >
              <strong>Weather data source ({output.m3_pue.weather_provenance.hub_used}):</strong>{" "}
              {output.m3_pue.weather_provenance.is_synthetic
                ? "Synthetic hourly profile expanded from monthly NASA POWER climatology (NOT actual hourly ERA5 reanalysis)."
                : `Genuine cached CY2025 hourly ERA5 reanalysis (${output.m3_pue.weather_provenance.n_hours} hrs).`}
              {output.m3_pue.weather_provenance.warning ? ` ${output.m3_pue.weather_provenance.warning}` : ""}
            </div>
          )}
          <div className="grid-4" style={{ marginBottom: 14 }}>
            <div className="kpi">
              <div className="label">Annual Electricity</div>
              <div className="val">{output.m2_electricity?.result ? `${output.m2_electricity.result.facility_electricity_mwh.toLocaleString()} MWh` : "No estimate"}</div>
              <div className="kpi-sub">{output.m2_electricity?.result ? `IT: ${output.m2_electricity.result.it_energy_mwh.toLocaleString()} MWh` : output.m2_electricity?.message}</div>
            </div>
            <div className="kpi kpi-teal">
              <div className="label">Climate-Adjusted PUE</div>
              <div className="val">{output.m3_pue?.result ? output.m3_pue.result.climate_adjusted_pue : "No estimate"}</div>
              <div className="kpi-sub">{output.m3_pue?.city_hub} • Baseline: 1.50</div>
            </div>
            <div className="kpi kpi-water-direct">
              <div className="label">On-Site Water</div>
              <div className="val">{output.m4_water?.result ? `${output.m4_water.result.total_consumption_ml_yr} ML/yr` : "No estimate"}</div>
              <div className="kpi-sub">{output.m4_water?.result ? `WUE: ${output.m4_water.result.wue_l_per_kwh} L/kWh` : output.m4_water?.message}</div>
            </div>
            <div className="kpi kpi-orange">
              <div className="label">Carbon Emissions</div>
              <div className="val">{output.m6_carbon?.scope2_tonnes_co2_yr != null ? `${output.m6_carbon.scope2_tonnes_co2_yr.toLocaleString()} tCO₂` : "Refused"}</div>
              <div className="kpi-sub">{output.m6_carbon?.factor_name || output.m6_carbon?.message}</div>
            </div>
          </div>

          <div className="grid-2">
            <div className="subcard">
              <h4 style={{ marginTop: 0 }}>On-Site vs. Power-Plant Water (ML/year)</h4>
              <div style={{ height: 220 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart data={waterChartData} margin={{ top: 8, right: 16, left: 6, bottom: 8 }}>
                    <CartesianGrid strokeDasharray="3 3" />
                    <XAxis dataKey="label" />
                    <YAxis />
                    <Tooltip formatter={(v) => [`${v} ML/yr`, "Estimated water"]} />
                    <Bar dataKey="ml" fill="#0284c7" radius={[5, 5, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="muted-footnote" style={{ marginBottom: 0 }}>
                Indirect power-plant water is always kept separate from on-site cooling water so nothing is double-counted.
              </p>
            </div>

            <div className="subcard">
              <h4 style={{ marginTop: 0 }}>All 8 Models Summary</h4>
              <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.84rem", display: "flex", flexDirection: "column", gap: 6 }}>
                <li><strong>IT Capacity (M1):</strong> {output.m1_capacity?.result ? `${output.m1_capacity.result.low_mw} – ${output.m1_capacity.result.high_mw} MW (proxy range)` : output.m1_capacity?.message}</li>
                <li><strong>Water Recycling &amp; Mass Balance (M4):</strong> {output.m4_water?.result?.mass_balance_residual_ml != null ? `Residual ${output.m4_water.result.mass_balance_residual_ml} ML (conserved)` : "Add IT capacity to compute"}</li>
                <li><strong>Indirect Grid Water (M5):</strong> {output.m5_indirect_water?.indirect_water_consumption_ml_yr} ML/yr consumed ({output.m5_indirect_water?.indirect_water_withdrawal_ml_yr} ML/yr withdrawn)</li>
                <li><strong>Groundwater Check (M7):</strong> {output.m7_groundwater?.additional_pct_of_extractable != null ? `+${output.m7_groundwater.additional_pct_of_extractable}% of district extractable water` : output.m7_groundwater?.message}</li>
                <li><strong>Future Demand (M8):</strong> {output.m8_future_demand?.future_facility_electricity_mwh_yr != null ? `${output.m8_future_demand.future_facility_electricity_mwh_yr.toLocaleString()} MWh/yr (planned scenario)` : output.m8_future_demand?.message}</li>
              </ul>
            </div>
          </div>

          <div className="banner-info" style={{ marginTop: 12, marginBottom: 0, fontSize: "0.84rem" }}>
            <strong>How to make this estimate more reliable:</strong> Knowing a facility&apos;s actual operating electrical load and verified external cooling system would dramatically narrow uncertainty.
          </div>
          <details className="adv-details" style={{ marginTop: 10, marginBottom: 0 }}>
            <summary>Original scientific package &amp; function provenance</summary>
            <ul style={{ margin: "6px 0 0", paddingLeft: 18, fontSize: "0.78rem", color: "#475569" }}>
              <li><strong>M1:</strong> {output.m1_capacity?.original_source}</li>
              <li><strong>M2:</strong> {output.m2_electricity?.original_source}</li>
              <li><strong>M3:</strong> {output.m3_pue?.original_source}</li>
              <li><strong>M4:</strong> {output.m4_water?.original_source}</li>
              <li><strong>M5:</strong> {output.m5_indirect_water?.original_source}</li>
              <li><strong>M6:</strong> {output.m6_carbon?.original_source}</li>
              <li><strong>M7:</strong> {output.m7_groundwater?.original_source}</li>
              <li><strong>M8:</strong> {output.m8_future_demand?.original_source}</li>
            </ul>
          </details>
        </div>
      )}
    </div>
  );
}
