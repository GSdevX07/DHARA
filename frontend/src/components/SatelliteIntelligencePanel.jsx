import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatIST } from "../utils/formatIST.js";

const SECTIONS = [
  ["overview", "Overview"],
  ["air_quality", "Air Quality"],
  ["water_portal", "Water Resources"],
  ["terrain", "Terrain & Hubs"],
  ["methodology", "Sources & Licensing"],
];

export default function SatelliteIntelligencePanel() {
  const [section, setSection] = useState("overview");
  const [overview, setOverview] = useState(null);
  const [hubs, setHubs] = useState([]);
  const [selectedCity, setSelectedCity] = useState("Hyderabad");
  const [aqiData, setAqiData] = useState(null);
  const [aqiLoading, setAqiLoading] = useState(false);
  const [aqiError, setAqiError] = useState("");
  const [nwdpData, setNwdpData] = useState(null);
  const [nwdpSamples, setNwdpSamples] = useState([]);
  const [nwdpParam, setNwdpParam] = useState("Groundwater Depth");
  const [nwdpLoading, setNwdpLoading] = useState(false);
  const [nwdpError, setNwdpError] = useState("");

  useEffect(() => {
    fetch("/api/v1/satellite/overview")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not load satellite overview."))))
      .then(setOverview)
      .catch(() => {});
    fetch("/api/v1/satellite/hubs")
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("Could not load regional hubs."))))
      .then((d) => setHubs(d.hubs || []))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (section !== "air_quality") return;
    setAqiLoading(true);
    setAqiError("");
    fetch(`/api/v1/satellite/air-quality?city=${encodeURIComponent(selectedCity)}&limit=20`)
      .then((r) => (r.ok ? r.json() : r.json().then((d) => Promise.reject(new Error(d.detail || "CPCB feed unavailable")))))
      .then(setAqiData)
      .catch((e) => setAqiError(e.message))
      .finally(() => setAqiLoading(false));
  }, [section, selectedCity]);

  useEffect(() => {
    if (section !== "water_portal") return;
    setNwdpLoading(true);
    setNwdpError("");
    Promise.all([
      fetch("/api/v1/satellite/water-portal/packages?q=Ground+Water+Level&rows=8").then((r) => (r.ok ? r.json() : Promise.reject(new Error("NWDP packages unavailable")))),
      fetch(`/api/v1/satellite/water-portal/samples?parameter=${encodeURIComponent(nwdpParam)}&limit=20`).then((r) => (r.ok ? r.json() : { records: [] })),
    ])
      .then(([pkgRes, smpRes]) => {
        setNwdpData(pkgRes);
        setNwdpSamples(smpRes.records || []);
      })
      .catch((e) => setNwdpError(e.message))
      .finally(() => setNwdpLoading(false));
  }, [section, nwdpParam]);

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <div className="apple-feature-kicker">DHARA Satellite &amp; Environmental Intelligence (Phase 23)</div>
        <h3 style={{ margin: "2px 0 6px" }}>Regional Environmental Context</h3>
        <p className="muted-meta" style={{ margin: "0 0 12px" }}>
          Verified zero-cost satellite metadata and open government station observations across 12 Indian data center hubs.
          Regional observations never replace metered facility IT load, electricity, water consumption, PUE, or WUE.
        </p>
        <div className="subnav-pills" style={{ marginBottom: 0 }}>
          {SECTIONS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={section === key ? "btn" : "btn-secondary"}
              style={{ fontSize: "0.82rem", padding: "6px 12px" }}
              onClick={() => setSection(key)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {section === "overview" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div className="grid-4" style={{ marginBottom: 14 }}>
            <div className="kpi kpi-teal">
              <div className="label">Cost Policy</div>
              <div className="val">₹0.00</div>
              <div className="kpi-sub">Strict zero-cost mode active</div>
            </div>
            <div className="kpi kpi-blue">
              <div className="label">Priority Hubs</div>
              <div className="val">{overview?.hubs_count ?? 12}</div>
              <div className="kpi-sub">Geodesic AEQD buffers</div>
            </div>
            <div className="kpi kpi-water-direct">
              <div className="label">Satellite Items Indexed</div>
              <div className="val">{overview?.catalogue_items_indexed ?? 0}</div>
              <div className="kpi-sub">Bhoonidhi metadata only</div>
            </div>
            <div className="kpi kpi-orange">
              <div className="label">Published Observations</div>
              <div className="val">{overview?.published_observations_count ?? 0}</div>
              <div className="kpi-sub">Admin-approved &amp; licensed</div>
            </div>
          </div>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Active &amp; Restricted Capabilities</h4>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.86rem", color: "var(--text-secondary)", display: "flex", flexDirection: "column", gap: 6 }}>
              <li><strong>Air Quality (CPCB / data.gov.in):</strong> Active — GODL-India live authorized public feed (raw values preserved verbatim; <em>unit unverified</em> because OGD resource omits inline units).</li>
              <li><strong>Water Resources (NWDP CKAN):</strong> Active — Open-license (<code>other-open</code>) catalogue discovery; numerical station charts display <em>only explicitly approved &amp; published</em> observations (staged rows stay admin-only).</li>
              <li><strong>Terrain &amp; Optical Metadata (ISRO Bhoonidhi):</strong> Authenticated metadata discovery &amp; private circular-buffer CartoDEM 30m processing (<code>LOCAL_RESEARCH_ONLY</code>; never exposed publicly).</li>
              <li><strong>Vegetation (NDVI/NDMI) &amp; Solar (VEDAS VAPI v0.3):</strong> Official SDK verified (<code>vapi-0.3.js</code>; public observation-date metadata live; API authentication succeeded previously). Authenticated numerical retrieval is blocked strictly pending official free-entitlement and redistribution confirmation.</li>
              <li><strong>Surface Heat (MOSDAC INSAT-3DR LST):</strong> Not shown publicly — pending official account approval.</li>
            </ul>
          </div>
        </div>
      )}

      {section === "air_quality" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
            <div>
              <h4 style={{ margin: 0 }}>CPCB Real-Time Air Quality Feed (GODL-India · Live Authorized Feed)</h4>
              <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
                Raw reported readings with <strong>unverified measurement conventions</strong> — neither confirmed physical pollutant concentrations nor confirmed AQI sub-indices or composite AQI.
              </p>
            </div>
            <select className="input" style={{ maxWidth: 200 }} value={selectedCity} onChange={(e) => setSelectedCity(e.target.value)} aria-label="Select city for CPCB air quality">
              {(hubs.length ? hubs.map((h) => h.hub) : ["Hyderabad", "Mumbai", "Chennai", "Bengaluru", "Delhi", "Pune", "Ahmedabad", "Kolkata"]).map((c) => (
                <option key={c} value={c}>{c === "Delhi NCR" ? "Delhi" : c}</option>
              ))}
            </select>
          </div>
          {aqiLoading && <p className="muted-meta">Loading live CPCB readings…</p>}
          {aqiError && <div className="banner-warn">{aqiError}</div>}
          {!aqiLoading && aqiData && (
            <>
              <p className="muted-footnote" style={{ marginTop: 0 }}>
                Showing {aqiData.records_returned} readings (offline/NA coerced to missing: {aqiData.na_avg_count}; stale: {aqiData.stale_count ?? 0}; future-dated rejected: {aqiData.future_timestamp_rejected_count ?? 0}; retrieved {formatIST(aqiData.retrieved_at)}{aqiData.from_cache ? " · cached (freshness recalculated)" : ""}).
              </p>
              <div className="table-scroll">
                <table style={{ fontSize: "0.82rem", minWidth: 640 }}>
                  <thead>
                    <tr>
                      <th>Station</th>
                      <th>Pollutant</th>
                      <th>Unit</th>
                      <th>Min</th>
                      <th>Avg</th>
                      <th>Max</th>
                      <th>Obs. Time</th>
                      <th>Freshness</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(aqiData.records || []).map((r, i) => (
                      <tr key={i}>
                        <td>{r.station}</td>
                        <td><strong>{r.pollutant_id}</strong></td>
                        <td style={{ whiteSpace: "nowrap" }}><span className="pe-pill pe-pill-warn">{r.unit_display || "Unit unverified"}</span></td>
                        <td>{r.min_value ?? "NA"}</td>
                        <td>{r.avg_value ?? "NA"}</td>
                        <td>{r.max_value ?? "NA"}</td>
                        <td style={{ whiteSpace: "nowrap" }}>{r.station_observation_time || r.last_update}</td>
                        <td style={{ whiteSpace: "nowrap" }}>
                          <span className={r.is_stale || !r.timestamp_valid ? "pe-pill pe-pill-warn" : "pe-pill pe-pill-ok"}>
                            {r.freshness_label || (r.is_stale ? "Stale" : "Recent")}
                          </span>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted-footnote" style={{ marginTop: 10, marginBottom: 0 }}>
                {aqiData.attribution}. <strong>Unit unverified:</strong> OGD resource <code>3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69</code> omits inline unit metadata. Raw API values are preserved verbatim — neither confirmed physical concentrations nor confirmed AQI sub-indices. Composite AQI is not computed.
              </p>
            </>
          )}
        </div>
      )}

      {section === "water_portal" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 8 }}>
            <div>
              <h4 style={{ margin: 0 }}>NWDP Open-License Numerical Station Observations &amp; Catalogue</h4>
              <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
                Groundwater depth (m bgl) is strictly distinct from CGWB extraction-stage classifications and reservoir surface elevation (m MSL).
              </p>
            </div>
            <select className="input" style={{ minWidth: 250, maxWidth: 290 }} value={nwdpParam} onChange={(e) => setNwdpParam(e.target.value)} aria-label="Select NWDP parameter">
              <option value="Groundwater Depth">Groundwater Depth (m bgl)</option>
              <option value="Reservoir Water Level">Reservoir Level (m MSL)</option>
              <option value="Daily Rainfall">Daily Rainfall (mm/day)</option>
              <option value="River Discharge">River Discharge (m³/s)</option>
            </select>
          </div>
          {nwdpLoading && <p className="muted-meta">Loading verified NWDP observations…</p>}
          {nwdpError && <div className="banner-warn">{nwdpError}</div>}
          {!nwdpLoading && !nwdpError && nwdpSamples.length === 0 && (
            <div className="subcard" style={{ marginBottom: 14 }}>
              <p className="muted-footnote" style={{ margin: 0 }}>
                No explicitly approved and published public observations are currently available for <strong>{nwdpParam}</strong>. Unpublished staged research records remain administrator-only until scientific validation, administrator approval, and explicit publication.
              </p>
            </div>
          )}
          {!nwdpLoading && nwdpSamples.length > 0 && (
            <div className="subcard" style={{ marginBottom: 14 }}>
              <h5 style={{ marginTop: 0, marginBottom: 2 }}>
                Actual Verified Station Readings ({nwdpSamples.length}) — {nwdpParam}
              </h5>
              <p className="muted-footnote" style={{ marginTop: 0, marginBottom: 8 }}>
                First station shown: <strong>{nwdpSamples[0]?.station || nwdpSamples[0]?.district || "Station"}</strong>
                {nwdpSamples[0]?.district ? ` (${nwdpSamples[0].district})` : ""} · Dates plotted across sample sequence
              </p>
              <div style={{ height: 225 }}>
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={nwdpSamples.slice(0, 12).map((r, idx) => ({
                      label: String(r.observation_period || `#${idx + 1}`).split(" ")[0].slice(0, 10),
                      station: r.station || r.district || "Station",
                      val: Number(r.normalized_value),
                    }))}
                    margin={{ top: 8, right: 12, left: 0, bottom: 26 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="var(--border-subtle)" />
                    <XAxis dataKey="label" fontSize={10} angle={-30} textAnchor="end" interval="preserveStartEnd" />
                    <YAxis fontSize={11} />
                    <Tooltip
                      formatter={(v) => [v, nwdpSamples[0]?.unit || ""]}
                      labelFormatter={(lbl, payload) => payload?.[0]?.payload?.station ? `${payload[0].payload.station} · ${lbl}` : lbl}
                    />
                    <Bar dataKey="val" fill="var(--accent)" radius={[5, 5, 0, 0]} />
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <p className="muted-footnote" style={{ marginBottom: 0 }}>
                Unit: <strong>{nwdpSamples[0]?.unit}</strong> · Source: NWIC CKAN <code>other-open</code> verified Phase 23B numerical CSV samples. Unresolved sign conventions and missing/uncorroborated coordinates are excluded from charts.
              </p>
            </div>
          )}
          {!nwdpLoading && nwdpData && (
            <>
              <p className="muted-footnote" style={{ marginTop: 0 }}>
                Open-license groundwater catalogue count (separate from station measurements above): <strong>{nwdpData.total_open_count}</strong>.
              </p>
              <div className="table-scroll">
                <table style={{ fontSize: "0.82rem", minWidth: 540 }}>
                  <thead>
                    <tr>
                      <th>Package Title</th>
                      <th>Organization</th>
                      <th>License</th>
                      <th>CSV Resources</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(nwdpData.packages || []).map((p) => (
                      <tr key={p.name}>
                        <td><strong>{p.title}</strong></td>
                        <td>{p.organization}</td>
                        <td><span className="pe-pill pe-pill-ok">{p.license_id}</span></td>
                        <td>{p.csv_count}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </div>
      )}

      {section === "terrain" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h4 style={{ marginTop: 0 }}>12 Priority Regional Hubs (Geodesic 10 km Contextual Buffers)</h4>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            Public regional reference coordinates only — computed in local Azimuthal Equidistant CRS (WGS84, meters). Never exact facility boundaries.
          </p>
          <div className="table-scroll">
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>Hub</th>
                  <th>State / UT</th>
                  <th>Ref. Lat / Lon</th>
                  <th>10 km Buffer Area</th>
                  <th>IMD Grid Note</th>
                </tr>
              </thead>
              <tbody>
                {hubs.map((h) => (
                  <tr key={h.hub}>
                    <td><strong>{h.hub}</strong></td>
                    <td>{h.state_ut}</td>
                    <td style={{ whiteSpace: "nowrap" }}>{h.lat.toFixed(3)}, {h.lon.toFixed(3)}</td>
                    <td>{h.buffer_10km_area_sq_km} km²</td>
                    <td style={{ fontSize: "0.78rem" }}>
                      {h.coastal_fallback ? "1-cell coastal land fallback · " : ""}
                      Local research only
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {section === "methodology" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h4 style={{ marginTop: 0 }}>Dataset Licensing &amp; Redistribution Register (Phase 23A/23B)</h4>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            Licensing restrictions are enforced in backend routes, exports, map layers, and AI tools. Raw Bhuvan tiles, IMD GeoServer warnings, and Assam-only Flood Hazard Zonation are excluded from public display.
          </p>
          <div className="table-scroll">
            <table style={{ fontSize: "0.78rem" }}>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Dataset</th>
                  <th>Provider</th>
                  <th>Public Display</th>
                  <th>Export</th>
                  <th>States</th>
                </tr>
              </thead>
              <tbody>
                {(overview?.datasets || []).map((d) => (
                  <tr key={d.dataset_id}>
                    <td style={{ whiteSpace: "nowrap" }}><strong>{d.dataset_id}</strong></td>
                    <td>{d.dataset_name}</td>
                    <td>{d.provider}</td>
                    <td style={{ whiteSpace: "nowrap" }}><span className={d.public_display ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-warn"}>{d.public_display ? "Permitted" : "Restricted"}</span></td>
                    <td style={{ whiteSpace: "nowrap" }}>{d.export_permitted ? "Yes" : "Blocked"}</td>
                    <td>{(d.states || []).join(", ")}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
