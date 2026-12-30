import React, { useEffect, useMemo, useState } from "react";
import { MapContainer, TileLayer, WMSTileLayer, CircleMarker, GeoJSON, Popup, Pane, useMapEvents } from "react-leaflet";
import IndiaNationalMapPanel from "./IndiaNationalMapPanel.jsx";

function ClickLocator({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}

const ENV_COLORS = {
  groundwater_depth_below_lsd: { color: "#1d4ed8", fill: "#3b82f6" },
  cgwb_groundwater_depth_mbgl: { color: "#1e40af", fill: "#2563eb" },
  surface_water_discharge: { color: "#0369a1", fill: "#0ea5e9" },
  rainfall: { color: "#0f766e", fill: "#14b8a6" },
  climatology_precipitation: { color: "#0f766e", fill: "#2dd4bf" },
  air_temperature: { color: "#c2410c", fill: "#f97316" },
  climatology_temperature: { color: "#c2410c", fill: "#fb923c" },
  relative_humidity: { color: "#6d28d9", fill: "#8b5cf6" },
  climatology_relative_humidity: { color: "#6d28d9", fill: "#a78bfa" },
};

const WRI_LEGEND_CATEGORIES = [
  { label: "Low (<10%)", color: "#fde68a", border: "#ca8a04" },
  { label: "Low - Medium (10-20%)", color: "#fbbf24", border: "#b45309" },
  { label: "Medium - High (20-40%)", color: "#f97316", border: "#c2410c" },
  { label: "High (40-80%)", color: "#dc2626", border: "#991b1b" },
  { label: "Extremely High (>80%)", color: "#7f1d1d", border: "#450a0a" },
  { label: "Special WRI Code / Arid / No Data (-9999)", color: "#94a3b8", border: "#475569" },
];

function getWriPolygonStyle(feature) {
  const p = feature?.properties || {};
  const label = (p.bws_label || "").toLowerCase();
  const score = p.bws_score;
  if (score != null && score < 0) return { color: "#475569", fillColor: "#94a3b8", fillOpacity: 0.35, weight: 1.5, dashArray: "4 4" };
  if (label.startsWith("extremely high")) return { color: "#450a0a", fillColor: "#7f1d1d", fillOpacity: 0.38, weight: 1.8 };
  if (label.startsWith("high")) return { color: "#991b1b", fillColor: "#dc2626", fillOpacity: 0.34, weight: 1.6 };
  if (label.startsWith("medium - high")) return { color: "#c2410c", fillColor: "#f97316", fillOpacity: 0.32, weight: 1.6 };
  if (label.startsWith("low - medium")) return { color: "#b45309", fillColor: "#fbbf24", fillOpacity: 0.30, weight: 1.5 };
  if (label.startsWith("low")) return { color: "#ca8a04", fillColor: "#fde68a", fillOpacity: 0.30, weight: 1.4 };
  return { color: "#475569", fillColor: "#94a3b8", fillOpacity: 0.30, weight: 1.4, dashArray: "4 4" };
}

function buildWriPopupHtml(p) {
  const scoreTxt = p.bws_score != null && p.bws_score < 0
    ? `Special WRI Code (${p.bws_score})`
    : (p.bws_score != null ? `${Number(p.bws_score).toFixed(2)}/5` : "Unavailable");
  return `
    <div style="font-size:12px;line-height:1.4;max-width:290px;">
      <strong>River Basin Water Stress Area</strong><br/>
      Region: ${p.name_1 || "N/A"}, ${p.name_0 || "N/A"}<br/>
      <strong>Water-Stress Category:</strong> ${p.bws_label || "Unavailable"}<br/>
      <strong>Water-Stress Score:</strong> ${scoreTxt}<br/>
      <strong>Water Depletion (BWD):</strong> ${p.bwd_label || "N/A"}<br/>
      <strong>Groundwater Trend (GTD):</strong> ${p.gtd_label || "N/A"}<br/>
      <strong>Baseline Period:</strong> 1979–2019 (PCR-GLOBWB 2)<br/>
      <a href="https://files.wri.org/aqueduct/aqueduct-4-0-water-risk-data.zip" target="_blank" rel="noreferrer">WRI Aqueduct 4.0</a>
    </div>
  `;
}

export default function MapExplorer({ v6Boot, onSelectEntity, onOpenResearchFacility, onFindNearby }) {
  // Single coherent map mode — mutually exclusive so India never renders twice!
  const [mapMode, setMapMode] = useState("india"); // "india" | "global"

  const [verified, setVerified] = useState([]);
  const [approx, setApprox] = useState([]);
  const [envObs, setEnvObs] = useState([]);
  const [wriBasins, setWriBasins] = useState(null);
  const [imdPoints, setImdPoints] = useState([]);
  const [cgwbWells, setCgwbWells] = useState([]);
  const [researchPins, setResearchPins] = useState([]);
  const [layerErrors, setLayerErrors] = useState([]);
  const [layerReloadKey, setLayerReloadKey] = useState(0);
  const [showWriBasins, setShowWriBasins] = useState(true);
  const [showImd, setShowImd] = useState(true);
  const [showCgwb, setShowCgwb] = useState(false);
  const [showBhuvanWms, setShowBhuvanWms] = useState(false);
  const [showApprox, setShowApprox] = useState(true);
  const [showEnv, setShowEnv] = useState(true);
  const [showResearchPins, setShowResearchPins] = useState(false);
  const [countryFilter, setCountryFilter] = useState("ALL");
  const [cityFilter, setCityFilter] = useState("ALL");
  const [searchText, setSearchText] = useState("");
  const [searchLat, setSearchLat] = useState("19.0760");
  const [searchLon, setSearchLon] = useState("72.8777");
  const [nearest, setNearest] = useState([]);
  const [nearestError, setNearestError] = useState("");

  useEffect(() => {
    const ctrl = new AbortController();
    const errs = [];
    const fetchLayer = (url, label, apply) =>
      fetch(url, { signal: ctrl.signal })
        .then((r) => {
          if (!r.ok) throw new Error(`HTTP ${r.status}`);
          return r.json();
        })
        .then(apply)
        .catch((e) => {
          if (e.name !== "AbortError") {
            errs.push(`${label} (${e.message || "network error"})`);
            setLayerErrors([...errs]);
          }
        });

    setLayerErrors([]);
    fetchLayer("/api/geojson/verified_facilities", "Verified Facilities", (d) => setVerified(d.features || []));
    fetchLayer("/api/geojson/approximate_regions", "Approximate Regions", (d) => setApprox(d.features || []));
    fetchLayer("/api/geojson/environmental_observations", "Environmental Stations", (d) => setEnvObs(d.features || []));
    fetchLayer("/api/geojson/wri_aqueduct40_basins", "WRI Aqueduct 4.0 Basins", setWriBasins);
    fetchLayer("/api/geojson/imd_rainfall_grid_points", "IMD Rainfall Points", (d) => setImdPoints(d.features || []));
    fetchLayer("/api/geojson/cgwb_groundwater_observations", "CGWB Groundwater Wells", (d) => setCgwbWells(d.features || []));
    fetchLayer("/api/research/map/facilities", "Research Pins", (d) => setResearchPins(d.features || []));
    runNearest("19.0760", "72.8777");
    return () => ctrl.abort();
  }, [layerReloadKey]);

  const cities = useMemo(() => {
    const all = [...verified, ...approx].map((f) => f.properties?.city).filter(Boolean);
    return Array.from(new Set(all)).sort();
  }, [verified, approx]);

  const matchGlobalFilters = (f) => {
    const p = f.properties || {};
    // Keep India legacy baseline separate when exploring national view; Global shows USA, Singapore & v4 India explicitly
    if (countryFilter !== "ALL" && p.country !== countryFilter) return false;
    if (cityFilter !== "ALL" && p.city !== cityFilter) return false;
    if (searchText.trim()) {
      const q = searchText.trim().toLowerCase();
      const hay = `${p.name || ""} ${p.record_id || ""} ${p.city || ""} ${p.country || ""} ${p.operator || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  };

  const filteredVerified = useMemo(() => verified.filter(matchGlobalFilters), [verified, countryFilter, cityFilter, searchText]);
  const filteredApprox = useMemo(() => approx.filter(matchGlobalFilters), [approx, countryFilter, cityFilter, searchText]);
  const filteredResearchPins = useMemo(() => {
    if (!showResearchPins) return [];
    const targetCountry = countryFilter === "USA" ? "United States" : countryFilter;
    return researchPins.filter((f) => {
      const p = f.properties || {};
      if (p.country === "India") return false; // Never duplicate India inventory against Phase 16C national map
      if (countryFilter !== "ALL" && p.country !== targetCountry) return false;
      if (cityFilter !== "ALL" && p.city !== cityFilter) return false;
      if (searchText.trim()) {
        const q = searchText.trim().toLowerCase();
        const hay = `${p.facility_name || ""} ${p.facility_id || ""} ${p.city || ""} ${p.country || ""} ${p.canonical_company_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [researchPins, showResearchPins, countryFilter, cityFilter, searchText]);

  const filteredEnv = useMemo(
    () => (countryFilter === "ALL" ? envObs : envObs.filter((f) => f.properties?.country === countryFilter)),
    [envObs, countryFilter]
  );
  const filteredWriGeoJson = useMemo(() => {
    if (!wriBasins || !wriBasins.features) return null;
    if (countryFilter === "ALL") return wriBasins;
    const targetMap = { USA: "United States", India: "India", Singapore: "Malaysia" };
    const target = targetMap[countryFilter] || countryFilter;
    return { ...wriBasins, features: wriBasins.features.filter((f) => f.properties?.name_0 === target) };
  }, [wriBasins, countryFilter]);

  const runNearest = async (latVal, lonVal) => {
    setNearestError("");
    try {
      const res = await fetch(`/api/nearest?lat=${encodeURIComponent(latVal)}&lon=${encodeURIComponent(lonVal)}&limit=5`);
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.detail || "Nearest lookup failed");
      }
      const data = await res.json();
      setNearest(data.nearest || []);
    } catch (e) {
      setNearestError(e.message);
    }
  };

  return (
    <div>
      {/* Unified Mode Switcher */}
      <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 12 }}>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className={mapMode === "india" ? "btn" : "btn-secondary"}
            onClick={() => setMapMode("india")}
          >
            India Map
          </button>
          <button
            type="button"
            className={mapMode === "global" ? "btn" : "btn-secondary"}
            onClick={() => setMapMode("global")}
          >
            Global Map (US, Singapore &amp; Water Stress)
          </button>
        </div>
        <span style={{ fontSize: "0.82rem", color: "#5b6b7f" }}>
          Switch between India's detailed map and global reference sites
        </span>
      </div>

      {mapMode === "india" ? (
        <IndiaNationalMapPanel
          v6Boot={v6Boot}
          onFindNearby={onFindNearby}
          externalEnvLayers={{ wriBasins, cgwbWells, imdPoints }}
        />
      ) : (
        <div className="grid-2">
          <div className="card">
            <h3>Global Map &amp; Water Stress</h3>
            <p className="muted-meta" style={{ marginTop: 0 }}>
              Green pins show verified facility or campus locations ({filteredVerified.length}). Dashed amber circles show approximate city areas ({filteredApprox.length}). Background colors show regional water stress; they do not prove a data center caused water shortages.
            </p>

            <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
              <select className="input" style={{ maxWidth: 160 }} value={countryFilter} onChange={(e) => setCountryFilter(e.target.value)} aria-label="Country filter">
                <option value="ALL">All countries</option>
                <option value="USA">United States</option>
                <option value="Singapore">Singapore</option>
                <option value="India">India (reference sites)</option>
              </select>
              <select className="input" style={{ maxWidth: 165 }} value={cityFilter} onChange={(e) => setCityFilter(e.target.value)} aria-label="City filter">
                <option value="ALL">All cities</option>
                {cities.map((c) => <option key={c} value={c}>{c}</option>)}
              </select>
              <input className="input" style={{ maxWidth: 215 }} value={searchText} onChange={(e) => setSearchText(e.target.value)} placeholder="Search by name or city..." />
            </div>

            <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginBottom: 10, fontSize: "0.82rem" }}>
              <label><input type="checkbox" checked={showWriBasins} onChange={(e) => setShowWriBasins(e.target.checked)} /> Water stress areas ({filteredWriGeoJson?.features?.length || 0})</label>
              <label><input type="checkbox" checked={showImd} onChange={(e) => setShowImd(e.target.checked)} /> Rainfall stations ({imdPoints.length})</label>
              <label><input type="checkbox" checked={showCgwb} onChange={(e) => setShowCgwb(e.target.checked)} /> Groundwater wells ({cgwbWells.length})</label>
              <label><input type="checkbox" checked={showApprox} onChange={(e) => setShowApprox(e.target.checked)} /> Approximate areas ({filteredApprox.length})</label>
              <label><input type="checkbox" checked={showEnv} onChange={(e) => setShowEnv(e.target.checked)} /> Weather stations ({filteredEnv.length})</label>
              <label><input type="checkbox" checked={showBhuvanWms} onChange={(e) => setShowBhuvanWms(e.target.checked)} /> Land-use overlay</label>
              <label><input type="checkbox" checked={showResearchPins} onChange={(e) => setShowResearchPins(e.target.checked)} /> Extra global sites</label>
            </div>

            {layerErrors.length > 0 && (
              <div className="banner-err" role="alert" style={{ marginBottom: 10 }}>
                Failed to load {layerErrors.join(", ")}.{" "}
                <button type="button" className="btn-secondary" onClick={() => setLayerReloadKey((k) => k + 1)}>Retry</button>
              </div>
            )}

            <div style={{ height: 470, borderRadius: 6, overflow: "hidden", border: "1px solid #cbd5e1" }}>
              <MapContainer center={[20.5, 40.0]} zoom={2} style={{ height: "100%", width: "100%" }}>
                <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                {showBhuvanWms && (
                  <WMSTileLayer
                    url="https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms"
                    layers="lulc:MH_LULC50K_1516,lulc:TS_LULC50K_1516,lulc:TN_LULC50K_1516"
                    format="image/png"
                    transparent={true}
                    opacity={0.55}
                    attribution="&copy; ISRO / NRSC Bhuvan 1:50k LULC"
                  />
                )}
                <ClickLocator onPick={(lat, lon) => { setSearchLat(lat.toFixed(4)); setSearchLon(lon.toFixed(4)); runNearest(lat, lon); }} />
                <Pane name="wriBasinPane" style={{ zIndex: 350 }}>
                  {showWriBasins && filteredWriGeoJson && filteredWriGeoJson.features.length > 0 && (
                    <GeoJSON
                      key={`wri-${countryFilter}-${filteredWriGeoJson.features.length}`}
                      data={filteredWriGeoJson}
                      style={getWriPolygonStyle}
                      onEachFeature={(feature, layer) => layer.bindPopup(buildWriPopupHtml(feature.properties || {}))}
                    />
                  )}
                </Pane>
                {showImd && imdPoints.map((f) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  return (
                    <CircleMarker key={p.station_id} center={[lat, lon]} radius={7} pathOptions={{ color: "#312e81", fillColor: "#6366f1", fillOpacity: 0.72, weight: 2 }}>
                      <Popup><strong>{p.location_name}</strong><br />2025 Annual: {p.latest_annual_mm} mm</Popup>
                    </CircleMarker>
                  );
                })}
                {showCgwb && cgwbWells.map((f) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  return (
                    <CircleMarker key={p.candidate_location_id} center={[lat, lon]} radius={4.5} pathOptions={{ color: "#0f766e", fillColor: "#14b8a6", fillOpacity: 0.82, weight: 1.4 }}>
                      <Popup><strong>{p.village}</strong> ({p.district}, {p.state})<br />Depth: {p.latest_depth_m_bgl} m bgl</Popup>
                    </CircleMarker>
                  );
                })}
                {showEnv && filteredEnv.map((f, idx) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  const style = ENV_COLORS[p.parameter] || { color: "#0284c7", fill: "#38bdf8" };
                  return (
                    <CircleMarker key={`env-${p.station_id}-${idx}`} center={[lat, lon]} radius={4.5} pathOptions={{ color: style.color, fillColor: style.fill, fillOpacity: 0.78, weight: 1.5 }}>
                      <Popup><strong>{p.station_name}</strong> ({p.source_system})<br />{p.parameter}: {p.value} {p.unit}</Popup>
                    </CircleMarker>
                  );
                })}
                {filteredVerified.map((f) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  return (
                    <CircleMarker key={p.record_id} center={[lat, lon]} radius={7} pathOptions={{ color: "#15803d", fillColor: "#22c55e", fillOpacity: 0.92 }}>
                      <Popup>
                        <strong>{p.name}</strong> ({p.record_id})<br />
                        Scope: {p.entity_scope}<br />
                        <button className="btn" style={{ marginTop: 6, padding: "4px 8px" }} onClick={() => onSelectEntity(p.record_id)}>Inspect Provenance</button>
                      </Popup>
                    </CircleMarker>
                  );
                })}
                {showApprox && filteredApprox.map((f) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  return (
                    <CircleMarker key={p.record_id} center={[lat, lon]} radius={9} pathOptions={{ color: "#b45309", dashArray: "4 4", fillColor: "#f59e0b", fillOpacity: 0.3 }}>
                      <Popup>
                        <strong>{p.name}</strong> ({p.record_id})<br />
                        <em>{p.coordinate_classification}</em><br />
                        <button className="btn-secondary" style={{ marginTop: 6, padding: "4px 8px" }} onClick={() => onSelectEntity(p.record_id)}>Inspect Provenance</button>
                      </Popup>
                    </CircleMarker>
                  );
                })}
                {showResearchPins && filteredResearchPins.map((f) => {
                  const [lon, lat] = f.geometry.coordinates;
                  const p = f.properties;
                  return (
                    <CircleMarker key={`res-${p.facility_id}`} center={[lat, lon]} radius={6} pathOptions={{ color: "#0369a1", weight: 1.5, fillColor: "#38bdf8", fillOpacity: 0.55 }}>
                      <Popup>
                        <strong>{p.facility_name}</strong> ({p.facility_id})<br />
                        {onOpenResearchFacility && <button className="btn-secondary" style={{ marginTop: 6, padding: "3px 7px" }} onClick={() => onOpenResearchFacility(p.facility_id)}>Open Research Profile</button>}
                      </Popup>
                    </CircleMarker>
                  );
                })}
              </MapContainer>
            </div>

            <div className="wri-legend">
              <strong>Regional Water Stress Levels</strong>
              <div className="wri-legend-items">
                {WRI_LEGEND_CATEGORIES.map((item) => (
                  <span key={item.label} className="wri-legend-item">
                    <span className="wri-swatch" style={{ backgroundColor: item.color, borderColor: item.border }} />
                    <span>{item.label}</span>
                  </span>
                ))}
              </div>
            </div>
          </div>

          <div className="card">
            <h3>Find the Nearest Verified Site</h3>
            <p style={{ fontSize: "0.86rem", color: "#5b6b7f" }}>
              Click anywhere on the map (or enter coordinates below) to find the closest verified global reference data centers.
            </p>
            <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
              <input className="input" value={searchLat} onChange={(e) => setSearchLat(e.target.value)} placeholder="Latitude" />
              <input className="input" value={searchLon} onChange={(e) => setSearchLon(e.target.value)} placeholder="Longitude" />
              <button className="btn" onClick={() => runNearest(searchLat, searchLon)}>Find</button>
            </div>
            {nearestError && <div className="banner-warn">{nearestError}</div>}
            {nearest.length > 0 && (
              <div className="table-scroll">
                <table>
                  <thead><tr><th>ID</th><th>Verified Site</th><th>Classification</th><th>Distance (km)</th></tr></thead>
                  <tbody>
                    {nearest.map((n) => (
                      <tr key={n.record_id}>
                        <td><button className="btn-secondary" style={{ padding: "2px 6px" }} onClick={() => onSelectEntity(n.record_id)}>{n.record_id}</button></td>
                        <td>{n.facility_name} ({n.city}, {n.country})</td>
                        <td><span className="badge badge-ok">{n.coordinate_classification}</span></td>
                        <td><strong>{n.distance_km.toLocaleString()} km</strong></td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
