import React, { useEffect, useMemo, useState } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  Tooltip,
  ResponsiveContainer,
  CartesianGrid,
} from "recharts";

const UNAVAILABLE = "Unavailable — Not publicly disclosed.";

function getWriCardClass(label, isSpecial) {
  if (isSpecial) return "wri-card wri-special";
  const l = (label || "").toLowerCase();
  if (l.startsWith("extremely high")) return "wri-card wri-extreme";
  if (l.startsWith("high")) return "wri-card wri-high";
  if (l.startsWith("medium - high")) return "wri-card wri-medhigh";
  if (l.startsWith("low - medium")) return "wri-card wri-lowmed";
  if (l.startsWith("low")) return "wri-card wri-low";
  return "wri-card";
}

function getWriBadgeClass(label, isSpecial) {
  if (isSpecial) return "badge badge-info";
  const l = (label || "").toLowerCase();
  if (l.startsWith("extremely high") || l.startsWith("high")) return "badge badge-err";
  if (l.startsWith("medium - high") || l.startsWith("low - medium")) return "badge badge-warn";
  return "badge badge-ok";
}

function buildFacilityProfileRows(entity, provenance) {
  const findProv = (names) => (provenance || []).find((p) => names.includes(p.parameter));
  const pueProv = findProv(["Operational_TTM_PUE", "Operational_Quarterly_PUE"]);
  const designPueProv = findProv(["Design_PUE"]);
  const watProv = findProv(["Annual_Water_Consumption"]);
  const efProv = findProv(["Grid_Carbon_EF"]);
  const capProv = findProv(["IT_Power_Capacity_Rated"]);
  const wueProv = findProv(["Regional_WUE", "Fleet_WUE"]);

  let opPueVal = UNAVAILABLE;
  if (entity.operational_ttm_pue != null) {
    opPueVal = `${entity.operational_ttm_pue} (Operational TTM, Q2 2026)`;
  } else if (entity.operational_quarterly_pue != null) {
    opPueVal = `${entity.operational_quarterly_pue} (Operational Quarterly Only, Q2 2026)`;
  } else if (entity.annual_pue != null) {
    opPueVal = `${entity.annual_pue} (Operational Annual)`;
  }

  let designPueVal = UNAVAILABLE;
  if (entity.design_pue != null) {
    const isCorpTarget =
      (entity.pue_category || "").toLowerCase().includes("corporate") ||
      ((designPueProv?.accounting_boundary || "").toLowerCase().includes("operator design target"));
    designPueVal = isCorpTarget
      ? `${entity.design_pue} (Operator-wide corporate design target — NOT an independently verified facility-specific specification or metered PUE)`
      : `${entity.design_pue} (Operator design specification — NOT metered operational PUE)`;
  }

  let siteWueVal = UNAVAILABLE;
  if (entity.site_wue_l_per_kwh != null) {
    siteWueVal = `${entity.site_wue_l_per_kwh} L/kWh (Site-specific WUE)`;
  } else if (entity.regional_wue_l_per_kwh != null) {
    siteWueVal = `${UNAVAILABLE} (Only Cloud Region proxy disclosed: ${entity.regional_wue_l_per_kwh} L/kWh — not site-specific)`;
  } else if (entity.fleet_wue_l_per_kwh != null) {
    siteWueVal = `${UNAVAILABLE} (Only Global Fleet proxy disclosed: ${entity.fleet_wue_l_per_kwh} L/kWh — not site-specific)`;
  }

  let directWaterVal = UNAVAILABLE;
  if (entity.annual_water_consumption_mgal != null) {
    const parts = [`${Number(entity.annual_water_consumption_mgal).toLocaleString()}M US gal consumed (${entity.reporting_period})`];
    if (entity.annual_water_withdrawal_mgal != null) {
      parts.push(`Withdrawal: ${Number(entity.annual_water_withdrawal_mgal).toLocaleString()}M gal`);
    }
    if (entity.annual_water_discharge_mgal != null) {
      parts.push(`Discharge: ${Number(entity.annual_water_discharge_mgal).toLocaleString()}M gal`);
    }
    directWaterVal = parts.join(" | ");
  }

  const carbonVal = entity.grid_carbon_ef_kg_per_kwh != null
    ? `${UNAVAILABLE} (Annual Scope 2 tCO₂ undisclosed; official location-based Grid Carbon EF = ${entity.grid_carbon_ef_kg_per_kwh} kgCO₂/kWh [${efProv?.reporting_year || "official factor"}])`
    : UNAVAILABLE;

  const serverCountVal = entity.record_id === "IN-MH-01"
    ? `${UNAVAILABLE} (5,555 racks disclosed for CtrlS Mumbai; server count not publicly disclosed)`
    : UNAVAILABLE;

  return [
    { field: "Annual Electricity Consumption", value: entity.annual_electricity_mwh != null ? `${Number(entity.annual_electricity_mwh).toLocaleString()} MWh/yr` : UNAVAILABLE, available: entity.annual_electricity_mwh != null },
    { field: "Rated IT Power Capacity", value: entity.it_power_capacity_mw != null ? `${entity.it_power_capacity_mw} MW (Nameplate capacity; requires explicit Load Factor for energy)` : UNAVAILABLE, available: entity.it_power_capacity_mw != null, source: capProv?.source_url, period: capProv?.reporting_year },
    { field: "Operational PUE", value: opPueVal, available: opPueVal !== UNAVAILABLE, source: pueProv?.source_url, period: pueProv?.reporting_year },
    { field: "Design PUE", value: designPueVal, available: entity.design_pue != null, source: designPueProv?.source_url, period: designPueProv?.reporting_year },
    { field: "Site WUE", value: siteWueVal, available: entity.site_wue_l_per_kwh != null, source: wueProv?.source_url, period: wueProv?.reporting_year },
    { field: "Direct Annual Water Consumption", value: directWaterVal, available: entity.annual_water_consumption_mgal != null, source: watProv?.source_url, period: watProv?.reporting_year },
    { field: "Indirect Annual Water Consumption", value: `${UNAVAILABLE} (Regional measured Grid WCF unavailable; illustrative scenario assumptions excluded from factual disclosures)`, available: false },
    { field: "Carbon Emissions (Annual Scope 2)", value: carbonVal, available: false, source: efProv?.source_url, period: efProv?.reporting_year },
    { field: "Cooling Technology", value: entity.cooling_technology || UNAVAILABLE, available: Boolean(entity.cooling_technology), source: entity.cooling_technology ? entity.original_source_url : null, period: entity.cooling_technology ? entity.reporting_period : null },
    { field: "Water Source", value: entity.water_source || UNAVAILABLE, available: Boolean(entity.water_source), source: entity.water_source ? entity.original_source_url : null, period: entity.water_source ? entity.reporting_period : null },
    { field: "Server Count", value: serverCountVal, available: false },
    { field: "CPU / GPU / TPU / Chip Information", value: UNAVAILABLE, available: false },
    { field: "Infrastructure Classification", value: `${entity.entity_scope} — ${entity.facility_type} (${entity.operational_status})`, available: true, source: entity.original_source_url, period: entity.reporting_period },
  ];
}

export default function FacilityDashboard({ entities, selectedId, onSelect }) {
  const [detail, setDetail] = useState(null);
  const [gwSeries, setGwSeries] = useState(null);
  const [cgwbData, setCgwbData] = useState(null);
  const [selectedCgwbCid, setSelectedCgwbCid] = useState("");
  const [cgwbSeasonFilter, setCgwbSeasonFilter] = useState("Pre-monsoon");
  const [sgPub, setSgPub] = useState(null);
  const [filterCountry, setFilterCountry] = useState("ALL");
  const [topLevelOnly, setTopLevelOnly] = useState(false);

  useEffect(() => {
    fetch("/api/regional-water-context?country=Singapore")
      .then((r) => r.json())
      .then(setSgPub)
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (!selectedId) return;
    fetch(`/api/entities/${encodeURIComponent(selectedId)}`)
      .then((r) => r.json())
      .then(setDetail)
      .catch(() => {});
    fetch(`/api/groundwater-timeseries/${encodeURIComponent(selectedId)}`)
      .then((r) => r.json())
      .then(setGwSeries)
      .catch(() => {});
    fetch(`/api/cgwb/spatial-matches/${encodeURIComponent(selectedId)}?max_distance_km=50&limit=15`)
      .then((r) => r.json())
      .then((d) => {
        setCgwbData(d);
        const firstWithObs = (d.matches || []).find((m) => (m.observations || []).length >= 2) || (d.matches || [])[0];
        setSelectedCgwbCid(firstWithObs ? firstWithObs.candidate_location_id : "");
      })
      .catch(() => setCgwbData(null));
  }, [selectedId]);

  const filtered = entities.filter((e) => {
    if (filterCountry !== "ALL" && e.country !== filterCountry) return false;
    if (topLevelOnly && e.parent_entity_id) return false;
    return true;
  });

  const sgSalesLatest = useMemo(() => {
    if (!sgPub?.annual_sales) return [];
    const bySeries = {};
    for (const row of sgPub.annual_sales) {
      if (!bySeries[row.series_name]) bySeries[row.series_name] = {};
      bySeries[row.series_name][row.reporting_year] = row.value_text;
    }
    return Object.entries(bySeries).map(([name, yrs]) => ({
      series: name,
      y2015: yrs["2015"] ?? "—",
      y2023: yrs["2023"] ?? "—",
      y2024: yrs["2024"] ?? "—",
      y2025: yrs["2025"] ?? "—",
    }));
  }, [sgPub]);

  const profileRows = detail ? buildFacilityProfileRows(detail.entity, detail.measurement_provenance) : [];
  const wri = detail?.wri_aqueduct || null;
  const chartWell = gwSeries?.wells?.find((w) => w.observations && w.observations.length >= 2) || null;
  const activeCgwbWell = useMemo(() => {
    const list = cgwbData?.matches || [];
    return list.find((m) => m.candidate_location_id === selectedCgwbCid) || list[0] || null;
  }, [cgwbData, selectedCgwbCid]);
  const activeCgwbObs = useMemo(() => {
    if (!activeCgwbWell?.observations) return [];
    if (cgwbSeasonFilter === "ALL") return activeCgwbWell.observations;
    return activeCgwbWell.observations.filter((o) => o.season === cgwbSeasonFilter);
  }, [activeCgwbWell, cgwbSeasonFilter]);
  const activeCgwbTrend = useMemo(() => {
    if (!activeCgwbWell?.trends_by_season) return null;
    return (
      activeCgwbWell.trends_by_season.find((t) => t.season === cgwbSeasonFilter) ||
      activeCgwbWell.trends_by_season[0] ||
      null
    );
  }, [activeCgwbWell, cgwbSeasonFilter]);

  return (
    <div className="grid-2">
      <div className="card">
        <h3>Entity Inventory ({filtered.length} shown)</h3>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 10, marginBottom: 12, alignItems: "center" }}>
          <select className="input" style={{ maxWidth: 165 }} value={filterCountry} onChange={(e) => setFilterCountry(e.target.value)}>
            <option value="ALL">All Countries</option>
            <option value="USA">USA</option>
            <option value="Singapore">Singapore</option>
            <option value="India">India</option>
          </select>
          <label style={{ fontSize: "0.86rem", display: "inline-flex", gap: 6, alignItems: "center" }}>
            <input type="checkbox" checked={topLevelOnly} onChange={(e) => setTopLevelOnly(e.target.checked)} />
            Top-Level Only (24 unique physical/regional)
          </label>
        </div>
        <div className="table-scroll" style={{ maxHeight: 760, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>ID</th>
                <th>Entity Name</th>
                <th>Scope</th>
                <th>Parent</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((e) => (
                <tr
                  key={e.record_id}
                  style={{ background: e.record_id === selectedId ? "#e0f2fe" : undefined, cursor: "pointer" }}
                  onClick={() => onSelect(e.record_id)}
                >
                  <td><strong>{e.record_id}</strong></td>
                  <td>{e.facility_name}</td>
                  <td><span className="badge badge-warn">{e.entity_scope}</span></td>
                  <td>{e.parent_entity_id || "—"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="card">
        {!detail ? (
          <p>Select an entity to view WRI Aqueduct 4.0 water-stress indicators, complete 13-field disclosures, regional water context, groundwater trends, and measurement-level provenance.</p>
        ) : (
          <>
            <h3>{detail.entity.facility_name} ({detail.entity.record_id})</h3>
            <p style={{ fontSize: "0.86rem", color: "#475569", marginTop: 0 }}>
              <strong>Operator:</strong> {detail.entity.operator} | <strong>Scope:</strong> {detail.entity.entity_scope} | <strong>Coordinates:</strong> {detail.entity.latitude}, {detail.entity.longitude} ({detail.entity.coordinate_classification})
            </p>

            {detail.parent_campus && (
              <div className="banner-warn">
                <strong>Parent Campus Relationship:</strong> Water consumption is reported at the parent campus level:{" "}
                <button className="btn-secondary" style={{ padding: "2px 8px" }} onClick={() => onSelect(detail.parent_campus.record_id)}>
                  {detail.parent_campus.facility_name} ({detail.parent_campus.record_id})
                </button>
              </div>
            )}
            {detail.child_facilities && detail.child_facilities.length > 0 && (
              <div className="banner-warn">
                <strong>Child Facilities ({detail.child_facilities.length}):</strong> Individual operational PUEs are preserved separately:{" "}
                {detail.child_facilities.map((c) => (
                  <button key={c.record_id} className="btn-secondary" style={{ marginRight: 6, marginTop: 4, padding: "2px 8px" }} onClick={() => onSelect(c.record_id)}>
                    {c.record_id} (TTM PUE: {c.operational_ttm_pue})
                  </button>
                ))}
              </div>
            )}

            {/* WRI Aqueduct 4.0 Structured Water-Stress Panel */}
            {wri ? (
              <div className={getWriCardClass(wri.bws_label, wri.bws_is_special_code)}>
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  <strong style={{ fontSize: "0.96rem" }}>WRI Aqueduct 4.0 Baseline Water Stress</strong>
                  <span className="badge badge-info">{wri.observation_type}</span>
                </div>
                <div className="wri-meta-grid">
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Water-Stress Score</div>
                    <strong style={{ fontSize: "1.08rem" }}>{wri.bws_score_display}</strong>
                  </div>
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Water-Stress Category</div>
                    <span className={getWriBadgeClass(wri.bws_label, wri.bws_is_special_code)}>{wri.bws_label}</span>
                  </div>
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Percentage Range</div>
                    <strong>{wri.bws_percentage_range || "Special WRI Category"}</strong>
                  </div>
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Official Source</div>
                    <strong>{wri.official_source}</strong>{" "}
                    (<a href={wri.source_url} target="_blank" rel="noreferrer">Dataset</a>)
                  </div>
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Reporting / Baseline Period</div>
                    <span>{wri.observation_period}</span>
                  </div>
                  <div>
                    <div style={{ fontSize: "0.75rem", color: "#475569", textTransform: "uppercase" }}>Basin Polygon &amp; Secondary Indicators</div>
                    <span>
                      pfaf_id={wri.pfaf_id} ({wri.basin_admin1}, {wri.basin_country}) | BWD: {wri.bwd_label} | GTD: {wri.gtd_label}
                      {wri.gtd_is_special_code ? " (WRI special code -9999; excluded from numeric averages)" : ""}
                    </span>
                  </div>
                </div>
                {wri.singapore_limitation_note && (
                  <div style={{ marginTop: 8, fontSize: "0.8rem", color: "#92400e", background: "#fffbeb", padding: "6px 8px", borderRadius: 4, border: "1px solid #f59e0b" }}>
                    <strong>Singapore Basin Model Caveat:</strong> {wri.singapore_limitation_note}
                  </div>
                )}
              </div>
            ) : (
              <div className="banner-info">
                <strong>WRI Aqueduct 4.0 Water Stress:</strong> Unavailable for this record — entity is an <em>{detail.entity.coordinate_classification}</em> centroid, so sub-basin polygon assignment is restricted to verified physical facilities/campuses only.
              </div>
            )}

            {/* Singapore PUB National Water-Resource Context (ONLY for Singapore entities; strictly non-facility-attributed) */}
            {detail.entity.country === "Singapore" && sgPub && sgPub.count > 0 && (
              <div className="banner-info" style={{ marginTop: 10 }}>
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 6, marginBottom: 6 }}>
                  <strong>Singapore PUB / MSE National Water-Resource Context</strong>
                  <span className="badge badge-warn">National-Level Context — NOT Facility-Specific</span>
                </div>
                <p style={{ margin: "0 0 8px", fontSize: "0.8rem" }}>
                  <em>{sgPub.non_attribution_note}</em>
                </p>
                <ul style={{ margin: "0 0 10px", paddingLeft: 18, fontSize: "0.82rem" }}>
                  {(sgPub.four_national_taps || []).map((t) => (
                    <li key={t.series_name} style={{ marginBottom: 3 }}>
                      <strong>{t.series_name}:</strong> {t.value_text}{" "}
                      (<a href={t.source_url} target="_blank" rel="noreferrer">{t.source_agency}</a>)
                    </li>
                  ))}
                </ul>
                {sgSalesLatest.length > 0 && (
                  <div className="table-scroll" style={{ background: "#fff" }}>
                    <table>
                      <thead>
                        <tr>
                          <th>PUB / SingStat National Series (Million m³/yr)</th>
                          <th>2015</th>
                          <th>2023</th>
                          <th>2024</th>
                          <th>2025</th>
                        </tr>
                      </thead>
                      <tbody>
                        {sgSalesLatest.map((r) => (
                          <tr key={r.series}>
                            <td><strong>{r.series}</strong></td>
                            <td>{r.y2015}</td>
                            <td>{r.y2023}</td>
                            <td>{r.y2024}</td>
                            <td><strong>{r.y2025}</strong></td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* Complete 13-Field Facility Disclosure Profile */}
            <h4>Complete Facility Information Profile (All 13 Core Fields)</h4>
            <div className="table-scroll" style={{ maxHeight: 340, overflowY: "auto", marginBottom: 14 }}>
              <table>
                <thead>
                  <tr>
                    <th style={{ width: "32%" }}>Facility Information Field</th>
                    <th>Reported Value / Disclosure Status</th>
                  </tr>
                </thead>
                <tbody>
                  {profileRows.map((row) => (
                    <tr key={row.field}>
                      <td><strong>{row.field}</strong></td>
                      <td>
                        <span className={row.available ? "" : "unavailable-text"}>{row.value}</span>
                        {(row.source || row.period) && (
                          <div className="prov-inline">
                            {row.period && <span>Period: {row.period}</span>}
                            {row.source && <a href={row.source} target="_blank" rel="noreferrer">Official Source</a>}
                          </div>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            {/* Historical Groundwater Monitoring & Trend Panel */}
            <h4>Historical Groundwater Monitoring Context (50 km Screening Radius)</h4>
            {gwSeries && gwSeries.wells && gwSeries.wells.length > 0 ? (
              <div style={{ border: "1px solid #cbd5e1", borderRadius: 8, padding: 12, marginBottom: 14, background: "#f8fafc" }}>
                <p style={{ fontSize: "0.8rem", color: "#92400e", marginTop: 0 }}>
                  <strong>Non-Causal Caution:</strong> {gwSeries.scientific_caution}
                </p>
                {chartWell ? (
                  <>
                    <div style={{ fontSize: "0.84rem", marginBottom: 6 }}>
                      <strong>Well {chartWell.well_id}</strong> ({chartWell.source_system}, {chartWell.distance_km} km away, n={chartWell.observation_count})
                      {chartWell.ols_slope_per_year != null && (
                        <span className="badge badge-info" style={{ marginLeft: 8 }}>
                          OLS Slope: {chartWell.ols_slope_per_year} {chartWell.unit}/yr
                        </span>
                      )}
                    </div>
                    <div style={{ height: 210, background: "#fff", borderRadius: 6, padding: 6 }}>
                      <ResponsiveContainer width="100%" height="100%">
                        <LineChart data={chartWell.observations} margin={{ top: 8, right: 16, left: 4, bottom: 8 }}>
                          <CartesianGrid strokeDasharray="3 3" />
                          <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                          <YAxis unit={` ${chartWell.unit}`} tick={{ fontSize: 11 }} />
                          <Tooltip />
                          <Line type="monotone" dataKey="depth" stroke="#1d4ed8" strokeWidth={2} name={`Depth (${chartWell.unit})`} />
                        </LineChart>
                      </ResponsiveContainer>
                    </div>
                  </>
                ) : (
                  <p style={{ fontSize: "0.82rem", color: "#475569", marginBottom: 0 }}>
                    Nearest well ({gwSeries.wells[0].well_id}, {gwSeries.wells[0].distance_km} km) currently has {gwSeries.wells[0].observation_count} dated reading ({gwSeries.wells[0].observations[0]?.date}: {gwSeries.wells[0].observations[0]?.depth} {gwSeries.wells[0].unit}). At least 2 dated observations are required to render a trend chart.
                  </p>
                )}
              </div>
            ) : (
              <div className="banner-info" style={{ fontSize: "0.82rem" }}>
                {detail.entity.country === "India" && cgwbData?.matches?.length > 0
                  ? "No Phase 6 India-WRIS CSV imported into groundwater_timeseries; see the Phase 7 CGWB India Groundwater Screening section below for nearby CGWB candidate monitoring locations (staging data pending SQLite approval)."
                  : gwSeries?.status_note || "No historical groundwater well time series available within 50 km screening radius."}
              </div>
            )}

            {/* Phase 7 CGWB Regional Groundwater Screening & Trend Analysis */}
            <h4>CGWB India Groundwater Screening &amp; Candidate-Location Trend Analysis (Phase 7)</h4>
            {detail.entity.country === "India" ? (
              cgwbData?.eligible === false ? (
                <div className="banner-warn" style={{ fontSize: "0.82rem" }}>
                  <strong>Excluded from Point-Level CGWB Proximity Matching:</strong> {cgwbData.status_note}
                </div>
              ) : cgwbData?.matches && cgwbData.matches.length > 0 ? (
                <div style={{ border: "1px solid #cbd5e1", borderRadius: 8, padding: 12, marginBottom: 14, background: "#f8fafc" }}>
                  <div className="banner-warn" style={{ fontSize: "0.8rem", marginTop: 0, marginBottom: 10 }}>
                    <strong>Aquifer Connectivity &amp; Non-Causal Warning:</strong> {cgwbData.scientific_caution}{" "}
                    <span className="badge badge-info" style={{ marginLeft: 4 }}>Staging Source: {cgwbData.storage_source}</span>
                  </div>
                  <div className="table-scroll" style={{ maxHeight: 205, overflowY: "auto", background: "#fff", marginBottom: 10 }}>
                    <table>
                      <thead>
                        <tr>
                          <th>Candidate Location (Missing Well ID)</th>
                          <th>Location &amp; Coords</th>
                          <th>Distance</th>
                          <th>Latest Reading &amp; Source</th>
                          <th>Candidate-Location Trend</th>
                        </tr>
                      </thead>
                      <tbody>
                        {cgwbData.matches.map((m) => (
                          <tr
                            key={m.candidate_location_id}
                            style={{ background: m.candidate_location_id === activeCgwbWell?.candidate_location_id ? "#e0f2fe" : undefined, cursor: "pointer" }}
                            onClick={() => setSelectedCgwbCid(m.candidate_location_id)}
                          >
                            <td>
                              <strong>{m.candidate_location_id}</strong><br />
                              <small style={{ color: "#b45309" }}>No persistent well ID in PDF</small><br />
                              <small>Match: {m.location_matching_confidence}</small>
                            </td>
                            <td>
                              {m.well_village} ({m.well_district})<br />
                              <small>{m.well_latitude}, {m.well_longitude}</small>
                            </td>
                            <td>
                              <strong>{m.distance_km} km</strong><br />
                              <span className={`badge ${m.is_distant_flag ? "badge-warn" : "badge-ok"}`}>
                                {m.is_distant_flag ? "15–50 km Distant" : "<=15 km Screening"}
                              </span>
                            </td>
                            <td>
                              <strong>{m.latest_depth_m_bgl} m bgl</strong><br />
                              <small>{m.latest_season} ({m.latest_observation_date})</small><br />
                              {m.latest_source_file && <small>File: {m.latest_source_file}</small>}
                            </td>
                            <td>
                              <small>{(m.trends_by_season || [])[0]?.trend_classification || "Insufficient observations"}</small><br />
                              <small style={{ color: "#64748b" }}>(Candidate location only)</small>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>

                  {activeCgwbWell && (
                    <>
                      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 6, fontSize: "0.84rem" }}>
                        <strong>Candidate Monitoring Location: {activeCgwbWell.well_village} ({activeCgwbWell.candidate_location_id} — unconfirmed well identity)</strong>
                        <select className="input" style={{ maxWidth: 215 }} value={cgwbSeasonFilter} onChange={(e) => setCgwbSeasonFilter(e.target.value)}>
                          <option value="Pre-monsoon">Pre-monsoon</option>
                          <option value="January">January</option>
                          <option value="August">August (ends 2023)</option>
                          <option value="November_Post-monsoon">November / Post-monsoon (ends 2023)</option>
                          <option value="ALL">All Seasons Combined View</option>
                        </select>
                        {activeCgwbTrend && activeCgwbTrend.ols_slope_m_per_yr != null ? (
                          <span className="badge badge-info">
                            Candidate-Location Trend ({activeCgwbTrend.season}): OLS {activeCgwbTrend.ols_slope_m_per_yr} m/yr | Theil-Sen {activeCgwbTrend.theil_sen_slope_m_per_yr} m/yr | R²={activeCgwbTrend.r_squared} ({activeCgwbTrend.trend_classification})
                          </span>
                        ) : (
                          <span className="badge badge-warn">
                            Candidate-Location Trend: {activeCgwbTrend?.trend_classification || "Insufficient observations"}
                          </span>
                        )}
                      </div>
                      <div style={{ fontSize: "0.78rem", color: "#475569", marginBottom: 8 }}>
                        <strong>Unit:</strong> Depth to water in <code>m bgl</code> (higher = deeper below ground) |{" "}
                        <strong>Dates:</strong> {activeCgwbObs.length > 0 ? `${activeCgwbObs[0].date} to ${activeCgwbObs[activeCgwbObs.length - 1].date}` : "None"} ({activeCgwbObs.length} obs) |{" "}
                        <strong>CGWB Source PDF(s):</strong> {Array.from(new Set(activeCgwbObs.map((o) => o.source_file).filter(Boolean))).join(", ") || activeCgwbWell.latest_source_file || "CGWB Compilation"}
                      </div>
                      {activeCgwbObs.length >= 2 ? (
                        <div style={{ height: 225, background: "#fff", borderRadius: 6, padding: 6 }}>
                          <ResponsiveContainer width="100%" height="100%">
                            <LineChart data={activeCgwbObs} margin={{ top: 8, right: 16, left: 10, bottom: 8 }}>
                              <CartesianGrid strokeDasharray="3 3" />
                              <XAxis dataKey="date" tick={{ fontSize: 11 }} />
                              <YAxis width={74} unit=" m bgl" tick={{ fontSize: 11 }} />
                              <Tooltip
                                formatter={(val) => [`${val} m bgl`, "Depth to Water (m bgl)"]}
                                labelFormatter={(lbl, payload) => {
                                  const row = payload?.[0]?.payload;
                                  return row ? `${lbl} | ${row.season} | Source: ${row.source_file}` : lbl;
                                }}
                              />
                              <Line type="monotone" dataKey="depth_m_bgl" stroke="#0f766e" strokeWidth={2} name="Depth (m bgl)" />
                            </LineChart>
                          </ResponsiveContainer>
                        </div>
                      ) : (
                        <p style={{ fontSize: "0.82rem", color: "#475569", marginBottom: 0 }}>
                          Fewer than 2 observations available for candidate location {activeCgwbWell.candidate_location_id} in the selected season filter ({cgwbSeasonFilter}).
                        </p>
                      )}
                    </>
                  )}
                </div>
              ) : (
                <div className="banner-info" style={{ fontSize: "0.82rem" }}>
                  {cgwbData?.status_note || "No CGWB candidate monitoring wells matched within 50 km."}
                </div>
              )
            ) : (
              <div className="banner-info" style={{ fontSize: "0.82rem" }}>
                CGWB groundwater compilations cover Indian study districts only.
              </div>
            )}

            <h4>Classified Environmental &amp; Water-Stress Context ({(detail.environmental_matches || []).length} eligible matches)</h4>
            {detail.environmental_matches && detail.environmental_matches.length > 0 ? (
              <div className="table-scroll" style={{ maxHeight: 240, overflowY: "auto", marginBottom: 10 }}>
                <table>
                  <thead>
                    <tr>
                      <th>Category &amp; Type</th>
                      <th>Value &amp; Period</th>
                      <th>Spatial Eligibility &amp; Resolution</th>
                      <th>Source &amp; Retrieval</th>
                    </tr>
                  </thead>
                  <tbody>
                    {detail.environmental_matches.map((m, idx) => (
                      <tr key={`${m.station_id}-${m.parameter}-${idx}`}>
                        <td>
                          <strong>{m.category}</strong><br />
                          <span className="badge badge-warn">{m.observation_type}</span>
                        </td>
                        <td>
                          <strong>{m.value} {m.unit}</strong><br />
                          <small>{m.observation_period}</small><br />
                          <small><em>{m.recency_status}</em></small>
                        </td>
                        <td>
                          <span className={`badge ${m.distance_warning ? "badge-warn" : "badge-ok"}`}>
                            {m.spatial_eligibility_status}
                          </span><br />
                          <small>{m.spatial_resolution} ({m.distance_km} km)</small>
                          {m.distance_warning && (
                            <div style={{ color: "#b45309", fontSize: "0.76rem", marginTop: 2 }}>{m.distance_warning}</div>
                          )}
                        </td>
                        <td>
                          <small>{m.source_system}</small><br />
                          <small>Retrieved: {m.retrieval_date}</small><br />
                          <a href={m.source_url} target="_blank" rel="noreferrer">Official Source</a>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p style={{ fontSize: "0.84rem", color: "#64748b" }}>
                No verified building-level spatial environmental matches (entity is an approximate city/region centroid or outside parameter-specific spatial eligibility screening thresholds).
              </p>
            )}
            <p style={{ fontSize: "0.78rem", color: "#64748b", marginTop: 4 }}>
              <em>Regional environmental observations, IMD 0.25° gridded rainfall (2021–2025), NASA POWER climatology (2001–2020), and basin-level modelled water stress provide spatial context only and do NOT prove data-center-caused groundwater depletion.</em>
            </p>

            <h4>Measurement-Level Provenance ({detail.measurement_provenance.length} verified records)</h4>
            <div className="table-scroll" style={{ maxHeight: 260, overflowY: "auto" }}>
              <table>
                <thead>
                  <tr>
                    <th>Parameter</th>
                    <th>Value &amp; Unit</th>
                    <th>Period &amp; Boundary</th>
                    <th>Quality Class &amp; Source</th>
                  </tr>
                </thead>
                <tbody>
                  {detail.measurement_provenance.map((p) => (
                    <tr key={p.id}>
                      <td><strong>{p.parameter}</strong></td>
                      <td>{p.value_display} {p.unit}</td>
                      <td>{p.reporting_year}<br /><small>{p.accounting_boundary}</small></td>
                      <td>
                        <span className="badge badge-ok">{p.quality_class}</span><br />
                        <a href={p.source_url} target="_blank" rel="noreferrer">Primary Source</a>
                        <br /><small>{p.limitations}</small>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
