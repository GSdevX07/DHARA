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

  if (score != null && score < 0) {
    return { color: "#475569", fillColor: "#94a3b8", fillOpacity: 0.35, weight: 1.5, dashArray: "4 4" };
  }
  if (label.startsWith("extremely high")) return { color: "#450a0a", fillColor: "#7f1d1d", fillOpacity: 0.38, weight: 1.8 };
  if (label.startsWith("high")) return { color: "#991b1b", fillColor: "#dc2626", fillOpacity: 0.34, weight: 1.6 };
  if (label.startsWith("medium - high")) return { color: "#c2410c", fillColor: "#f97316", fillOpacity: 0.32, weight: 1.6 };
  if (label.startsWith("low - medium")) return { color: "#b45309", fillColor: "#fbbf24", fillOpacity: 0.30, weight: 1.5 };
  if (label.startsWith("low")) return { color: "#ca8a04", fillColor: "#fde68a", fillOpacity: 0.30, weight: 1.4 };
  return { color: "#475569", fillColor: "#94a3b8", fillOpacity: 0.30, weight: 1.4, dashArray: "4 4" };
}

function parseWriRange(label) {
  const m = (label || "").match(/\(([^)]+)\)/);
  return m ? m[1] : "Special WRI Category";
}

function buildWriPopupHtml(p) {
  const scoreTxt = p.bws_score != null && p.bws_score < 0
    ? `Special WRI Code (${p.bws_score})`
    : (p.bws_score != null ? `${Number(p.bws_score).toFixed(2)}/5` : "Unavailable");
  const pctRange = parseWriRange(p.bws_label);
  const gtdNote = p.gtd_score != null && p.gtd_score < 0
    ? `${p.gtd_label} (WRI special code ${p.gtd_score}; excluded from averages)`
    : `${p.gtd_label || "N/A"}`;
  const sgCaveat = p.pfaf_id === 444055
    ? `<div style="margin-top:6px;padding:5px 7px;background:#fffbeb;border:1px solid #f59e0b;border-radius:4px;font-size:11px;color:#78350f;">
         <strong>Singapore Model Limitation (pfaf_id=444055):</strong> Aggregates Singapore with southern Johor, Malaysia; does not capture Singapore's Four National Taps or island-level municipal water constraints.
       </div>`
    : "";

  return `
    <div style="font-size:12px;line-height:1.4;max-width:290px;">
      <strong>WRI Aqueduct 4.0 Sub-Basin (pfaf_id=${p.pfaf_id})</strong><br/>
      Region: ${p.name_1 || "—"}, ${p.name_0 || "—"}<br/>
      <strong>Water-Stress Category:</strong> ${p.bws_label || "Unavailable"}<br/>
      <strong>Water-Stress Score:</strong> ${scoreTxt}<br/>
      <strong>Percentage Range:</strong> ${pctRange}<br/>
      <strong>Water Depletion (BWD):</strong> ${p.bwd_label || "N/A"}<br/>
      <strong>Groundwater Trend (GTD):</strong> ${gtdNote}<br/>
      <strong>Classification:</strong> Modelled environmental indicator<br/>
      <strong>Baseline Period:</strong> 1979–2019 (PCR-GLOBWB 2 baseline; July 2023 release)<br/>
      <strong>Official Source:</strong> <a href="https://files.wri.org/aqueduct/aqueduct-4-0-water-risk-data.zip" target="_blank" rel="noreferrer">WRI Aqueduct 4.0</a>
      ${sgCaveat}
    </div>
  `;
}

export default function MapExplorer({ onSelectEntity, onOpenResearchFacility }) {
  const [verified, setVerified] = useState([]);
  const [approx, setApprox] = useState([]);
  const [envObs, setEnvObs] = useState([]);
  const [wriBasins, setWriBasins] = useState(null);
  const [imdPoints, setImdPoints] = useState([]);
  const [cgwbWells, setCgwbWells] = useState([]);
  const [researchPins, setResearchPins] = useState([]);
  const [researchPinsError, setResearchPinsError] = useState("");
  const [natIndiaData, setNatIndiaData] = useState(null);
  const [natIndiaError, setNatIndiaError] = useState("");
  const [showNationalIndia, setShowNationalIndia] = useState(true);
  const [indiaStateFilter, setIndiaStateFilter] = useState("ALL");
  const [natOperatingOnly, setNatOperatingOnly] = useState(false);
  const [layerErrors, setLayerErrors] = useState([]);
  const [layerReloadKey, setLayerReloadKey] = useState(0);
  const [showWriBasins, setShowWriBasins] = useState(true);
  const [showImd, setShowImd] = useState(true);
  const [showCgwb, setShowCgwb] = useState(true);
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
    setResearchPinsError("");
    setNatIndiaError("");
    fetchLayer("/api/geojson/verified_facilities", "Verified Facilities", (d) => setVerified(d.features || []));
    fetchLayer("/api/geojson/approximate_regions", "Approximate Regions", (d) => setApprox(d.features || []));
    fetchLayer("/api/geojson/environmental_observations", "Environmental Stations", (d) => setEnvObs(d.features || []));
    fetchLayer("/api/geojson/wri_aqueduct40_basins", "WRI Aqueduct 4.0 Basins", setWriBasins);
    fetchLayer("/api/geojson/imd_rainfall_grid_points", "IMD Rainfall Points", (d) => setImdPoints(d.features || []));
    fetchLayer("/api/geojson/cgwb_groundwater_observations", "CGWB Groundwater Wells", (d) => setCgwbWells(d.features || []));
    fetch("/api/research/map/facilities", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => setResearchPins(d.features || []))
      .catch((e) => {
        if (e.name !== "AbortError") setResearchPinsError(e.message || "Research pin layer unavailable");
      });
    fetch("/api/v2/national/map/geojson", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(setNatIndiaData)
      .catch((e) => {
        if (e.name !== "AbortError") setNatIndiaError(e.message || "National India V2 layer unavailable");
      });
    runNearest("19.0760", "72.8777");
    return () => ctrl.abort();
  }, [layerReloadKey]);

  const cities = useMemo(() => {
    const all = [...verified, ...approx].map((f) => f.properties?.city).filter(Boolean);
    return Array.from(new Set(all)).sort();
  }, [verified, approx]);

  const matchFilters = (f) => {
    const p = f.properties || {};
    if (countryFilter !== "ALL" && p.country !== countryFilter) return false;
    if (cityFilter !== "ALL" && p.city !== cityFilter) return false;
    if (searchText.trim()) {
      const q = searchText.trim().toLowerCase();
      const hay = `${p.name || ""} ${p.record_id || ""} ${p.city || ""} ${p.country || ""} ${p.operator || ""}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  };

  const filteredVerified = useMemo(() => verified.filter(matchFilters), [verified, countryFilter, cityFilter, searchText]);
  const filteredApprox = useMemo(() => approx.filter(matchFilters), [approx, countryFilter, cityFilter, searchText]);
  const filteredResearchPins = useMemo(() => {
    if (!showResearchPins) return [];
    const targetCountry = countryFilter === "USA" ? "United States" : countryFilter;
    return researchPins.filter((f) => {
      const p = f.properties || {};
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
  const filteredEnv = useMemo(() => {
    if (countryFilter === "ALL") return envObs;
    return envObs.filter((f) => f.properties?.country === countryFilter);
  }, [envObs, countryFilter]);

  const filteredImd = useMemo(() => {
    if (countryFilter !== "ALL" && countryFilter !== "India") return [];
    return imdPoints;
  }, [imdPoints, countryFilter]);

  const filteredCgwb = useMemo(() => {
    if (countryFilter !== "ALL" && countryFilter !== "India") return [];
    if (!searchText.trim()) return cgwbWells;
    const q = searchText.trim().toLowerCase();
    return cgwbWells.filter((f) => {
      const p = f.properties || {};
      const hay = `${p.candidate_location_id || ""} ${p.village || ""} ${p.block || ""} ${p.district || ""} ${p.state || ""}`.toLowerCase();
      return hay.includes(q);
    });
  }, [cgwbWells, countryFilter, searchText]);

  const natIndiaStates = useMemo(() => natIndiaData?.all_36_india_jurisdictions || [], [natIndiaData]);

  const filteredNatIndiaFeatures = useMemo(() => {
    if (!natIndiaData?.features) return [];
    if (countryFilter !== "ALL" && countryFilter !== "India") return [];
    const q = searchText.trim().toLowerCase();
    return natIndiaData.features.filter((f) => {
      const p = f.properties || {};
      if (indiaStateFilter !== "ALL" && p.jurisdiction_id !== indiaStateFilter) return false;
      if (natOperatingOnly && Number(p.proposed_additive_operating_flag) !== 1) return false;
      if (q) {
        const hay = `${p.entity_name || ""} ${p.canonical_entity_id || ""} ${p.historical_facility_id || ""} ${p.district || ""} ${p.jurisdiction_name || ""}`.toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    });
  }, [natIndiaData, countryFilter, indiaStateFilter, natOperatingOnly, searchText]);

  const filteredNatIndiaMarkers = useMemo(
    () => (showNationalIndia ? filteredNatIndiaFeatures.filter((f) => f.geometry && Array.isArray(f.geometry.coordinates)) : []),
    [showNationalIndia, filteredNatIndiaFeatures]
  );

  const filteredNatIndiaNullCount = useMemo(
    () => filteredNatIndiaFeatures.filter((f) => !f.geometry).length,
    [filteredNatIndiaFeatures]
  );

  const filteredWriGeoJson = useMemo(() => {
    if (!wriBasins || !wriBasins.features) return null;
    if (countryFilter === "ALL") return wriBasins;
    const targetMap = { USA: "United States", India: "India", Singapore: "Malaysia" };
    const target = targetMap[countryFilter] || countryFilter;
    return {
      ...wriBasins,
      features: wriBasins.features.filter((f) => f.properties?.name_0 === target),
    };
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

  const wriCount = filteredWriGeoJson?.features?.length || 0;

  return (
    <div>
      <IndiaNationalMapPanel />
      <div className="grid-2">
      <div className="card">
        <h3>Interactive GIS Map (Facilities + WRI Basins + IMD 0.25° Rainfall + ISRO Bhuvan WMS)</h3>
        <div className="banner-warn">
          <strong>Spatial &amp; Scientific Caution:</strong> Green pins = <em>Exact Facility / Verified Campus</em> ({filteredVerified.length}). Dashed amber = <em>Approximate City / Region</em> ({filteredApprox.length}, excluded from proximity queries). Shaded polygons = <em>WRI Aqueduct 4.0</em> ({wriCount}). Indigo rings = <em>IMD Pune 0.25° Historical Rainfall 2021–2025</em> ({filteredImd.length}, separate from NASA POWER). Regional layers provide spatial context only and do <strong>not</strong> prove data-center-caused groundwater depletion.
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 10 }}>
          <select className="input" style={{ maxWidth: 145 }} value={countryFilter} onChange={(e) => setCountryFilter(e.target.value)}>
            <option value="ALL">All Countries</option>
            <option value="USA">USA</option>
            <option value="Singapore">Singapore</option>
            <option value="India">India</option>
          </select>
          <select className="input" style={{ maxWidth: 165 }} value={cityFilter} onChange={(e) => setCityFilter(e.target.value)}>
            <option value="ALL">All Cities</option>
            {cities.map((c) => <option key={c} value={c}>{c}</option>)}
          </select>
          <select
            className="input"
            style={{ maxWidth: 215 }}
            value={indiaStateFilter}
            onChange={(e) => {
              setIndiaStateFilter(e.target.value);
              if (e.target.value !== "ALL") setCountryFilter("India");
            }}
            aria-label="Filter Indian State or UT"
          >
            <option value="ALL">All 36 India States/UTs</option>
            {natIndiaStates.map((st) => (
              <option key={st.jurisdiction_id} value={st.jurisdiction_id}>
                {st.jurisdiction_name} ({st.canonical_entity_count} | {st.public_markers_count} pins)
              </option>
            ))}
          </select>
          <input
            className="input"
            style={{ maxWidth: 205 }}
            value={searchText}
            onChange={(e) => setSearchText(e.target.value)}
            placeholder="Search facility / city / ID..."
          />
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 12, marginBottom: 10, fontSize: "0.84rem" }}>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showWriBasins} onChange={(e) => setShowWriBasins(e.target.checked)} />
            WRI Aqueduct 4.0 Basins ({wriCount})
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showImd} onChange={(e) => setShowImd(e.target.checked)} />
            IMD 0.25° Historical Rainfall 2021–2025 ({filteredImd.length})
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showCgwb} onChange={(e) => setShowCgwb(e.target.checked)} />
            CGWB Groundwater Wells — India ({filteredCgwb.length})
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showBhuvanWms} onChange={(e) => setShowBhuvanWms(e.target.checked)} />
            ISRO Bhuvan 1:50k LULC WMS (MH / TS / TN)
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showApprox} onChange={(e) => setShowApprox(e.target.checked)} />
            Approximate Centroids ({filteredApprox.length})
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showEnv} onChange={(e) => setShowEnv(e.target.checked)} />
            Environmental Stations ({filteredEnv.length})
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showNationalIndia} onChange={(e) => setShowNationalIndia(e.target.checked)} />
            <strong>Phase 15C V1.1 India Public-Safe</strong> ({filteredNatIndiaMarkers.length} pins, {filteredNatIndiaNullCount} NULL geom)
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={natOperatingOnly} onChange={(e) => setNatOperatingOnly(e.target.checked)} />
            India Proposed Operating Only
          </label>
          <label style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <input type="checkbox" checked={showResearchPins} onChange={(e) => setShowResearchPins(e.target.checked)} />
            Phase 13B Frozen Inventory ({researchPins.length} pins,{" "}
            {researchPins.filter((f) => Number(f.properties?.facility_rooftop_verified) === 1).length} rooftops)
          </label>
        </div>
        {natIndiaError && (
          <div className="banner-warn" style={{ marginBottom: 10 }}>
            <strong>Phase 15C V1.1 India Public-Safe Layer Warning:</strong> {natIndiaError}
          </div>
        )}
        {layerErrors.length > 0 && (
          <div className="banner-err" role="alert" style={{ marginBottom: 10 }}>
            <strong>Map Layer Load Warning:</strong> Failed to load {layerErrors.join(", ")}.
            <button
              type="button"
              className="btn-secondary"
              style={{ marginLeft: 10 }}
              onClick={() => setLayerReloadKey((k) => k + 1)}
            >
              Retry Layers
            </button>
          </div>
        )}
        {showResearchPins && researchPinsError && (
          <div className="banner-warn" style={{ marginBottom: 10 }}>
            <strong>Research Inventory Overlay Warning:</strong> {researchPinsError}
          </div>
        )}

        <div style={{ height: 460, borderRadius: 6, overflow: "hidden", border: "1px solid #cbd5e1" }}>
          <MapContainer center={[20.5, 78.0]} zoom={3} style={{ height: "100%", width: "100%" }}>
            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            {showBhuvanWms && (
              <>
                <WMSTileLayer
                  url="https://bhuvan-vec2.nrsc.gov.in/bhuvan/wms"
                  layers="lulc:MH_LULC50K_1516,lulc:TS_LULC50K_1516,lulc:TN_LULC50K_1516"
                  format="image/png"
                  transparent={true}
                  opacity={0.55}
                  attribution="&copy; ISRO / NRSC Bhuvan 1:50k LULC"
                />
              </>
            )}
            <ClickLocator
              onPick={(lat, lon) => {
                setSearchLat(lat.toFixed(4));
                setSearchLon(lon.toFixed(4));
                runNearest(lat, lon);
              }}
            />

            <Pane name="wriBasinPane" style={{ zIndex: 350 }}>
              {showWriBasins && filteredWriGeoJson && filteredWriGeoJson.features.length > 0 && (
                <GeoJSON
                  key={`wri-${countryFilter}-${filteredWriGeoJson.features.length}`}
                  data={filteredWriGeoJson}
                  style={getWriPolygonStyle}
                  onEachFeature={(feature, layer) => {
                    layer.bindPopup(buildWriPopupHtml(feature.properties || {}));
                  }}
                />
              )}
            </Pane>

            {showImd &&
              filteredImd.map((f) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties;
                return (
                  <CircleMarker
                    key={p.station_id}
                    center={[lat, lon]}
                    radius={7.5}
                    pathOptions={{ color: "#312e81", fillColor: "#6366f1", fillOpacity: 0.72, weight: 2 }}
                  >
                    <Popup>
                      <strong>{p.location_name} ({p.station_id})</strong><br />
                      Source: <strong>{p.source_system}</strong><br />
                      Type: <strong>{p.observation_type}</strong><br />
                      2025 Annual: <strong>{p.latest_annual_mm} mm</strong> (SW Monsoon JJAS: {p.latest_monsoon_mm} mm)<br />
                      5-Yr Mean (2021–2025): <strong>{p.mean_2021_2025_mm} mm/yr</strong><br />
                      <small>Annual Series: {Object.entries(p.annual_series || {}).map(([y, v]) => `${y}: ${v}`).join(" | ")} mm</small><br />
                      <small>Resolution: {p.spatial_resolution} ({p.grid_offset_km} km offset)</small><br />
                      <small><em>{p.separation_note}</em></small><br />
                      <a href={p.source_url} target="_blank" rel="noreferrer">Official IMD Pune Source</a>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {showCgwb &&
              filteredCgwb.map((f) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties;
                return (
                  <CircleMarker
                    key={p.candidate_location_id}
                    center={[lat, lon]}
                    radius={4.5}
                    pathOptions={{ color: "#0f766e", fillColor: "#14b8a6", fillOpacity: 0.82, weight: 1.4 }}
                  >
                    <Popup>
                      <strong>Candidate Location: {p.village} ({p.candidate_location_id})</strong><br />
                      Block / District: {p.block}, {p.district}, {p.state}<br />
                      Coordinates: {lat}, {lon}<br />
                      Latest Reading: <strong>{p.latest_depth_m_bgl} m bgl</strong> ({p.latest_season}, {p.latest_observation_date})<br />
                      Observations: <strong>{p.observation_count}</strong> across {p.unique_years_count} yrs ({p.seasons_available})<br />
                      {p.trend_classification && (
                        <>
                          Candidate-Location Trend: <strong>{p.trend_classification}</strong>
                          {p.ols_slope_m_per_yr != null ? ` (${p.ols_slope_m_per_yr} m/yr)` : ""}<br />
                        </>
                      )}
                      <small>Source PDF: {p.latest_source_file} | Well ID: Missing in PDF (manual confirmation required)</small><br />
                      <small><em>Spatial proximity does not establish aquifer connectivity or data-center-caused depletion.</em></small>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {showEnv &&
              filteredEnv.map((f, idx) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties;
                const style = ENV_COLORS[p.parameter] || { color: "#0284c7", fill: "#38bdf8" };
                return (
                  <CircleMarker
                    key={`env-${p.station_id}-${p.parameter}-${idx}`}
                    center={[lat, lon]}
                    radius={4.5}
                    pathOptions={{ color: style.color, fillColor: style.fill, fillOpacity: 0.78, weight: 1.5 }}
                  >
                    <Popup>
                      <strong>{p.station_name}</strong> ({p.source_system})<br />
                      Type: <strong>{p.observation_type}</strong><br />
                      Parameter: <strong>{p.parameter}</strong> = <strong>{p.value} {p.unit}</strong><br />
                      Period: {p.observation_period}<br />
                      Resolution: {p.spatial_resolution}<br />
                      Retrieved: {p.retrieval_date}<br />
                      <a href={p.source_url} target="_blank" rel="noreferrer">Official API Source</a>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {filteredVerified.map((f) => {
              const [lon, lat] = f.geometry.coordinates;
              const p = f.properties;
              return (
                <CircleMarker
                  key={p.record_id}
                  center={[lat, lon]}
                  radius={7}
                  pathOptions={{ color: "#15803d", fillColor: "#22c55e", fillOpacity: 0.92 }}
                >
                  <Popup>
                    <strong>{p.name}</strong> ({p.record_id})<br />
                    Scope: {p.entity_scope}<br />
                    Precision: {p.coordinate_classification}<br />
                    {p.operational_ttm_pue ? `TTM PUE (Q2 2026): ${p.operational_ttm_pue}` : "TTM PUE: N/A"}<br />
                    <button className="btn" style={{ marginTop: 6, padding: "4px 8px" }} onClick={() => onSelectEntity(p.record_id)}>
                      Inspect Provenance &amp; Regional GIS
                    </button>
                  </Popup>
                </CircleMarker>
              );
            })}

            {showApprox &&
              filteredApprox.map((f) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties;
                return (
                  <CircleMarker
                    key={p.record_id}
                    center={[lat, lon]}
                    radius={9}
                    pathOptions={{ color: "#b45309", dashArray: "4 4", fillColor: "#f59e0b", fillOpacity: 0.3 }}
                  >
                    <Popup>
                      <strong>{p.name}</strong> ({p.record_id})<br />
                      <em>{p.coordinate_classification} — Not an exact building</em><br />
                      Scope: {p.entity_scope}<br />
                      <button className="btn-secondary" style={{ marginTop: 6, padding: "4px 8px" }} onClick={() => onSelectEntity(p.record_id)}>
                        Inspect Provenance
                      </button>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {showNationalIndia &&
              filteredNatIndiaMarkers.map((f) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties || {};
                const isExact = Number(p.exact_distance_calculation_eligibility) === 1;
                return (
                  <CircleMarker
                    key={`nat-${p.canonical_entity_id}`}
                    center={[lat, lon]}
                    radius={isExact ? 8.5 : 6.5}
                    pathOptions={
                      isExact
                        ? { color: "#064e3b", weight: 3, fillColor: "#10b981", fillOpacity: 0.95 }
                        : { color: "#92400e", weight: 2, dashArray: "3 3", fillColor: "#f59e0b", fillOpacity: 0.65 }
                    }
                  >
                    <Popup>
                      <strong>{p.entity_name}</strong> ({p.canonical_entity_id} / {p.historical_facility_id})<br />
                      State/UT: {p.jurisdiction_name || p.jurisdiction_id} • District: {p.district || "Unavailable"}<br />
                      Lifecycle: <strong>{p.primary_lifecycle_class}</strong><br />
                      Spatial Class: <strong>{isExact ? "EXACT PUBLIC BUILDING (Distance Eligible)" : "GENERALIZED MARKER (Exact Distance Prohibited)"}</strong><br />
                      <small>{p.coordinate_status}</small><br />
                      <small>actual_production_eligibility: <strong>NULL</strong> (Research candidate only)</small>
                    </Popup>
                  </CircleMarker>
                );
              })}

            {showResearchPins &&
              filteredResearchPins.map((f) => {
                const [lon, lat] = f.geometry.coordinates;
                const p = f.properties;
                const isRooftop = Number(p.facility_rooftop_verified) === 1;
                return (
                  <CircleMarker
                    key={`res-${p.facility_id}`}
                    center={[lat, lon]}
                    radius={isRooftop ? 7 : 5}
                    pathOptions={
                      isRooftop
                        ? { color: "#052e16", weight: 2, fillColor: "#16a34a", fillOpacity: 0.9 }
                        : { color: "#0369a1", weight: 1.5, dashArray: "3 3", fillColor: "#38bdf8", fillOpacity: 0.45 }
                    }
                  >
                    <Popup>
                      <strong>{p.facility_name}</strong> ({p.facility_id})<br />
                      <em>{isRooftop ? "Verified Exact Rooftop" : `${p.coordinate_precision} (Approx Centroid)`}</em><br />
                      Operator: {p.canonical_company_name || "Unmapped"}<br />
                      {onOpenResearchFacility && (
                        <button
                          className="btn-secondary"
                          style={{ marginTop: 6, padding: "4px 8px" }}
                          onClick={() => onOpenResearchFacility(p.facility_id)}
                        >
                          Open Research Profile
                        </button>
                      )}
                    </Popup>
                  </CircleMarker>
                );
              })}
          </MapContainer>
        </div>

        {/* Official WRI Aqueduct 4.0 Legend */}
        <div className="wri-legend">
          <strong>WRI Aqueduct 4.0 Baseline Water Stress Legend</strong>{" "}
          <span style={{ color: "#64748b" }}>(Modelled indicator; PCR-GLOBWB 2 1979–2019; toggle ISRO Bhuvan 1:50k LULC WMS above when zoomed into India)</span>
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
        <h3>Nearest Verified Data Center Finder</h3>
        <p style={{ fontSize: "0.86rem", color: "#475569" }}>
          Enter any WGS84 latitude/longitude (or click on the map) to compute great-circle Haversine distance strictly against verified physical facilities and campuses (deduplicating parent/child campuses).
        </p>
        <div style={{ display: "flex", gap: 10, marginBottom: 12 }}>
          <input className="input" value={searchLat} onChange={(e) => setSearchLat(e.target.value)} placeholder="Latitude" />
          <input className="input" value={searchLon} onChange={(e) => setSearchLon(e.target.value)} placeholder="Longitude" />
          <button className="btn" onClick={() => runNearest(searchLat, searchLon)}>Find</button>
        </div>
        {nearestError && <div className="banner-warn">{nearestError}</div>}
        {nearest.length > 0 && (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Verified Site</th>
                  <th>Classification</th>
                  <th>Distance (km)</th>
                </tr>
              </thead>
              <tbody>
                {nearest.map((n) => (
                  <tr key={n.record_id}>
                    <td>
                      <button className="btn-secondary" style={{ padding: "2px 6px" }} onClick={() => onSelectEntity(n.record_id)}>
                        {n.record_id}
                      </button>
                    </td>
                    <td>{n.facility_name} ({n.city}, {n.country})</td>
                    <td><span className="badge badge-ok">{n.coordinate_classification}</span></td>
                    <td><strong>{n.distance_km.toLocaleString()} km</strong></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h4 style={{ marginTop: 18 }}>Phase 15C V1.1 India State/UT Coverage ({natIndiaStates.length} Jurisdictions)</h4>
        <p style={{ fontSize: "0.78rem", color: "#475569", marginTop: 0 }}>
          Click any State/UT to filter the map. Nearest-DC nationwide status:{" "}
          <strong>{natIndiaData?.nearest_dc_service_status || "Loading..."}</strong>{" "}
          (only {natIndiaData?.coverage_registry?.exact_public_markers ?? "—"} exact public marker of{" "}
          {natIndiaData?.coverage_registry?.proposed_operating_india ?? "—"} proposed operating India DCs;{" "}
          {natIndiaData?.coverage_registry?.null_geometry_features ?? "—"} NULL/withheld geometries).
        </p>
        {natIndiaStates.length > 0 && (
          <div className="table-scroll" style={{ maxHeight: 260, overflowY: "auto" }}>
            <table>
              <thead>
                <tr>
                  <th>State / UT</th>
                  <th>Canonical</th>
                  <th>Proposed Op</th>
                  <th>Districts</th>
                  <th>Public Pins</th>
                  <th>NULL Geom</th>
                </tr>
              </thead>
              <tbody>
                {natIndiaStates.map((st) => (
                  <tr
                    key={st.jurisdiction_id}
                    style={{
                      cursor: "pointer",
                      background: indiaStateFilter === st.jurisdiction_id ? "#eff6ff" : undefined,
                    }}
                    onClick={() => {
                      setCountryFilter("India");
                      setIndiaStateFilter(indiaStateFilter === st.jurisdiction_id ? "ALL" : st.jurisdiction_id);
                    }}
                  >
                    <td><strong>{st.jurisdiction_name}</strong></td>
                    <td>{st.canonical_entity_count}</td>
                    <td>{st.proposed_operating_count}</td>
                    <td>{st.legally_effective_districts}</td>
                    <td>{st.public_markers_count}</td>
                    <td>{st.null_geometry_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <h4 style={{ marginTop: 18 }}>Phase 6 &amp; Phase 7 Regional GIS Integration Status</h4>
        <p style={{ fontSize: "0.83rem", color: "#475569" }}>
          <strong>Completed &amp; Processed:</strong> WRI Aqueduct 4.0 HydroBASINS (10 basins), IMD Pune 0.25° Historical Rainfall 2021–2025 (5 Indian study locations), ISRO Bhuvan 1:50k LULC WMS (MH/TS/TN + QGIS <code>.qlr</code>), Singapore PUB / SingStat National Water Context (2015–2025), USGS OGC v1, Singapore NEA v2, NASA POWER, and <strong>CGWB India Groundwater Compilations</strong> (358 candidate monitoring locations, 10,943 observations, 1994–2025).<br />
          <strong>Pending Manual / Portal Additions:</strong> India-WRIS reservoir CSVs and ISRO Bhuvan vector water-body shapefiles (import via <code>scripts/import_phase6_manual_portals.py</code>).
        </p>
      </div>
      </div>
    </div>
  );
}
