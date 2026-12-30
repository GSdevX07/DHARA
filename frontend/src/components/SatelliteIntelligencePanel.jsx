import React, { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { formatIST } from "../utils/formatIST.js";

const STATE_LABELS = {
  APPROVED_FOR_PUBLIC_DISPLAY: "Public",
  APPROVED_FOR_NUMERICAL_ANALYSIS: "Analysis approved",
  LOCAL_RESEARCH_ONLY: "Private research only",
  REQUIRES_REGISTRATION: "Account required",
  LICENSE_UNCONFIRMED: "Sharing permission pending",
  EXTERNALLY_RESTRICTED: "Restricted by source",
  SCIENTIFICALLY_UNSUITABLE: "Coverage not suitable",
  PRICING_UNCONFIRMED: "Free usage unconfirmed",
  PAID_SERVICE_BLOCKED: "Paid access blocked",
};
const fmtState = (s) => STATE_LABELS[s] || String(s).replace(/_/g, " ").toLowerCase();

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
        <div className="apple-feature-kicker">DHARA Satellite &amp; Environmental Context</div>
        <h3 style={{ margin: "2px 0 6px" }}>Regional Environmental Context</h3>
        <p className="muted-meta" style={{ margin: "0 0 12px" }}>
          Free satellite information and open government station readings across 12 major Indian data center hubs.
          Regional readings never replace actual metered facility electricity, water, or efficiency data.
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
              <div className="kpi-sub">10 km study areas</div>
            </div>
            <div className="kpi kpi-water-direct">
              <div className="label">Satellite Items Indexed</div>
              <div className="val">{overview?.catalogue_items_indexed ?? 0}</div>
              <div className="kpi-sub">ISRO catalogue listings</div>
            </div>
            <div className="kpi kpi-orange">
              <div className="label">Published Observations</div>
              <div className="val">{overview?.published_observations_count ?? 0}</div>
              <div className="kpi-sub">Reviewed &amp; approved</div>
            </div>
          </div>
          <div className="subcard">
            <h4 style={{ marginTop: 0 }}>Active &amp; Restricted Capabilities</h4>
            <ul style={{ margin: 0, paddingLeft: 18, fontSize: "0.86rem", color: "var(--text-secondary)", display: "flex", flexDirection: "column", gap: 6 }}>
              <li><strong>Air Quality (CPCB / data.gov.in):</strong> Active live public feed. Raw numbers are shown as reported; <em>units are unverified</em> because the government feed does not list them.</li>
              <li><strong>Water Resources (National Water Data Portal):</strong> Open-license dataset listings are live. Station charts show <em>only reviewed and published</em> readings (unpublished drafts remain private).</li>
              <li><strong>Terrain &amp; Elevation (ISRO Bhoonidhi):</strong> Metadata discovery works. Processed elevation stats are kept private until public sharing permission is confirmed.</li>
              <li><strong>Vegetation &amp; Solar Forecasts (ISRO VEDAS):</strong> Connection worked previously. New data pulls are paused until free usage and public sharing rules are confirmed.</li>
              <li><strong>Surface Heat (ISRO MOSDAC):</strong> Not shown yet because account approval is still pending.</li>
            </ul>
          </div>
        </div>
      )}

      {section === "air_quality" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
            <div>
              <h4 style={{ margin: 0 }}>CPCB Live Air Quality Feed (Open Government Data)</h4>
              <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
                Raw reported readings with <strong>unverified units</strong>: not confirmed pollutant concentrations or official Air Quality Index (AQI) scores.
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
                Source: Open Government Data Platform India (CPCB). <strong>Unit unverified:</strong> this public feed does not include unit labels, so numbers are shown exactly as received. Official composite AQI is not calculated here.
              </p>
            </>
          )}
        </div>
      )}

      {section === "water_portal" && (
        <div className="card" style={{ marginBottom: 0 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 8 }}>
            <div>
              <h4 style={{ margin: 0 }}>Water Data &amp; Dataset Listings</h4>
              <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
                Groundwater depth is separate from regional extraction ratings and reservoir water level.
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
                Published Station Readings ({nwdpSamples.length}): {nwdpParam}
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
                Unit: <strong>{nwdpSamples[0]?.unit}</strong> · Source: National Water Data Portal open-license records. Readings with unclear signs or unverified locations are excluded.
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
                        <td><span className="pe-pill pe-pill-ok">{p.license_id === "other-open" ? "Open Data" : (p.license_id || "Open")}</span></td>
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
          <h4 style={{ marginTop: 0 }}>12 Priority Regional Hubs (10 km Study Areas)</h4>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            General city reference points used to measure 10 km circular study areas. These are not exact data center property boundaries.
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
          <h4 style={{ marginTop: 0 }}>Data Sources &amp; Sharing Rules</h4>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            Data sharing rules are enforced automatically by the server. Restricted maps, unverified warnings, and Assam-only flood layers are kept off public pages.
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
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {(overview?.datasets || []).map((d) => (
                  <tr key={d.dataset_id}>
                    <td style={{ whiteSpace: "nowrap" }}><strong>{d.dataset_id}</strong></td>
                    <td>{d.dataset_name}</td>
                    <td>{d.provider}</td>
                    <td style={{ whiteSpace: "nowrap" }}><span className={d.public_display ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-warn"}>{d.public_display ? "Allowed" : "Restricted"}</span></td>
                    <td style={{ whiteSpace: "nowrap" }}>{d.export_permitted ? "Yes" : "Blocked"}</td>
                    <td>{(d.states || []).map(fmtState).join(", ")}</td>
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
