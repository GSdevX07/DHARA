import React, { useEffect, useState } from "react";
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
    if (section !== "water_portal" || nwdpData) return;
    setNwdpLoading(true);
    setNwdpError("");
    fetch("/api/v1/satellite/water-portal/packages?q=Ground+Water+Level&rows=8")
      .then((r) => (r.ok ? r.json() : r.json().then((d) => Promise.reject(new Error(d.detail || "NWDP unavailable")))))
      .then(setNwdpData)
      .catch((e) => setNwdpError(e.message))
      .finally(() => setNwdpLoading(false));
  }, [section, nwdpData]);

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
              <li><strong>Air Quality (CPCB / data.gov.in):</strong> Active — GODL-India licensed live ground-station pollutant concentrations.</li>
              <li><strong>Water Resources (NWDP CKAN):</strong> Active — Open-license (<code>other-open</code>) groundwater &amp; reservoir catalogues.</li>
              <li><strong>Terrain &amp; Optical Metadata (ISRO Bhoonidhi):</strong> Authenticated metadata discovery (<code>LOCAL_RESEARCH_ONLY</code>; raw scenes never redistributed).</li>
              <li><strong>Vegetation (NDVI/NDMI) &amp; Solar (VEDAS):</strong> Temporarily unavailable — host connection reset / pricing unconfirmed.</li>
              <li><strong>Surface Heat (MOSDAC INSAT-3DR LST):</strong> Not shown publicly — pending official account approval.</li>
            </ul>
          </div>
        </div>
      )}

      {section === "air_quality" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
            <div>
              <h4 style={{ margin: 0 }}>CPCB Real-Time Ground-Station Pollutants (GODL-India)</h4>
              <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
                Raw pollutant concentrations reflect urban station air quality — <strong>not composite AQI</strong> and not facility emissions.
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
                Showing {aqiData.records_returned} readings (offline/NA sensors coerced to missing: {aqiData.na_avg_count}; retrieved {formatIST(aqiData.retrieved_at)}{aqiData.from_cache ? " · cached" : ""}).
              </p>
              <div className="table-scroll">
                <table style={{ fontSize: "0.82rem" }}>
                  <thead>
                    <tr>
                      <th>Station</th>
                      <th>Pollutant</th>
                      <th>Min</th>
                      <th>Avg</th>
                      <th>Max</th>
                      <th>Updated</th>
                    </tr>
                  </thead>
                  <tbody>
                    {(aqiData.records || []).map((r, i) => (
                      <tr key={i}>
                        <td>{r.station}</td>
                        <td><strong>{r.pollutant_id}</strong></td>
                        <td>{r.min_value ?? "NA"}</td>
                        <td>{r.avg_value ?? "NA"}</td>
                        <td>{r.max_value ?? "NA"}</td>
                        <td style={{ whiteSpace: "nowrap" }}>{r.last_update}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <p className="muted-footnote" style={{ marginTop: 10, marginBottom: 0 }}>{aqiData.attribution}</p>
            </>
          )}
        </div>
      )}

      {section === "water_portal" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <h4 style={{ marginTop: 0 }}>NWDP Open-License Water Data Packages (<code>license_id: other-open</code>)</h4>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            Ground-station groundwater depth (m below ground level) is distinct from CGWB extraction-stage classifications and reservoir surface elevation (m MSL).
          </p>
          {nwdpLoading && <p className="muted-meta">Querying NWIC CKAN open packages…</p>}
          {nwdpError && <div className="banner-warn">{nwdpError}</div>}
          {!nwdpLoading && nwdpData && (
            <>
              <p className="muted-footnote" style={{ marginTop: 0 }}>
                Total open-license groundwater packages available: <strong>{nwdpData.total_open_count}</strong>.
              </p>
              <div className="table-scroll">
                <table style={{ fontSize: "0.82rem" }}>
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
