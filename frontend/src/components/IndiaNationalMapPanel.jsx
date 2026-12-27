import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CircleMarker, GeoJSON, MapContainer, Popup, TileLayer, useMap, useMapEvents } from "react-leaflet";

const PRESET_VIEWS = [
  ["Full India", [22.2, 82.0], 4],
  ["NCR / North", [28.55, 77.25], 9],
  ["Mumbai / West", [19.08, 72.95], 10],
  ["Hyd / Blr / Chn", [14.8, 78.8], 6],
  ["Northeast (8 States)", [25.6, 92.9], 6],
  ["Andaman & Nicobar", [11.6, 92.7], 7],
  ["Lakshadweep", [10.6, 72.6], 7],
];

const LIFECYCLE_FILTERS = [
  ["ALL", "All Canonical (654)"],
  ["OPERATING", "Proposed Operating"],
  ["CONDITIONAL", "Conditional Candidates"],
  ["CONSTRUCTION", "Construction Pipeline"],
  ["PROCUREMENT", "Procurement Stage"],
  ["PROPOSAL", "Proposals"],
  ["ACADEMIC", "Academic HPC (Non-Add)"],
  ["GRADE_C", "Grade C Unverified"],
];

function matchLifecycle(props, filter) {
  if (filter === "ALL") return true;
  if (filter === "OPERATING") return Number(props.proposed_additive_operating_flag) === 1;
  if (filter === "CONDITIONAL") return props.primary_lifecycle_class === "Conditional_Physical_Candidate";
  if (filter === "CONSTRUCTION") return props.primary_lifecycle_class === "Verified_Construction_Pipeline";
  if (filter === "PROCUREMENT") return props.primary_lifecycle_class === "Procurement_Stage_Project";
  if (filter === "PROPOSAL") return props.primary_lifecycle_class === "Pre_Construction_or_Uncommitted_Proposal";
  if (filter === "ACADEMIC") return Number(props.is_academic_hpc_subset) === 1;
  if (filter === "GRADE_C") return String(props.primary_lifecycle_class || "").startsWith("Grade_C");
  return true;
}

function getChoroplethStyle(feature, selectedJid) {
  const p = feature?.properties || {};
  const isSel = selectedJid && p.jurisdiction_id === selectedJid;
  const cat = p.coverage_category;
  let fillColor = "#cbd5e1";
  if (cat === "VERIFIED_OPERATING_IDENTIFIED") fillColor = "#0d9488";
  else if (cat === "OTHER_TRACKED_ONLY") fillColor = "#60a5fa";
  return {
    color: isSel ? "#0f172a" : "#475569",
    weight: isSel ? 2.8 : 0.9,
    fillColor,
    fillOpacity: isSel ? 0.58 : 0.34,
  };
}

// Pure deterministic zoom-aware grid clustering (NO random coordinate jitter; 100% conservation!)
function computeDeterministicClusters(features, zoom) {
  if (zoom >= 13) {
    // At high zoom, group only genuinely identical rounded coordinate pairs so overlapping sites remain inspectable
    const exactBuckets = new Map();
    features.forEach((f) => {
      const [lon, lat] = f.geometry.coordinates;
      const key = `${lat.toFixed(5)},${lon.toFixed(5)}`;
      if (!exactBuckets.has(key)) exactBuckets.set(key, { lat, lon, items: [] });
      exactBuckets.get(key).items.push(f);
    });
    return Array.from(exactBuckets.values());
  }
  const cellDeg = zoom <= 4 ? 2.2 : zoom <= 6 ? 1.0 : zoom <= 8 ? 0.45 : zoom <= 10 ? 0.18 : 0.06;
  const buckets = new Map();
  features.forEach((f) => {
    const [lon, lat] = f.geometry.coordinates;
    const gx = Math.floor(lat / cellDeg);
    const gy = Math.floor(lon / cellDeg);
    const key = `${gx}:${gy}`;
    if (!buckets.has(key)) buckets.set(key, { sumLat: 0, sumLon: 0, items: [] });
    const b = buckets.get(key);
    b.sumLat += lat;
    b.sumLon += lon;
    b.items.push(f);
  });
  return Array.from(buckets.values()).map((b) => ({
    lat: b.sumLat / b.items.length,
    lon: b.sumLon / b.items.length,
    items: b.items,
  }));
}

function MapController({ targetView, fitGeoJsonFeature, onZoomChange }) {
  const map = useMap();
  useMapEvents({
    zoomend() {
      onZoomChange(map.getZoom());
    },
  });
  useEffect(() => {
    if (targetView) {
      map.setView(targetView.center, targetView.zoom, { animate: true });
    }
  }, [map, targetView]);
  useEffect(() => {
    if (!fitGeoJsonFeature) return;
    try {
      const layer = window.L?.geoJSON ? window.L.geoJSON(fitGeoJsonFeature) : null;
      if (layer) {
        const b = layer.getBounds();
        if (b && b.isValid()) map.fitBounds(b, { padding: [22, 22], maxZoom: 9 });
      }
    } catch {
      // safe no-op if bounds invalid
    }
  }, [map, fitGeoJsonFeature]);
  return null;
}

export default function IndiaNationalMapPanel() {
  const [boundaries, setBoundaries] = useState(null);
  const [geojsonData, setGeojsonData] = useState(null);
  const [statesList, setStatesList] = useState([]);
  const [districtsList, setDistrictsList] = useState([]);
  const [stateDetail, setStateDetail] = useState(null);
  const [gwYear, setGwYear] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(true);

  const [selectedState, setSelectedState] = useState("ALL");
  const [selectedDistrict, setSelectedDistrict] = useState("ALL");
  const [lifecycle, setLifecycle] = useState("ALL");
  const [searchQ, setSearchQ] = useState("");
  const [showChoropleth, setShowChoropleth] = useState(true);
  const [showMarkers, setShowMarkers] = useState(true);
  const [page, setPage] = useState(1);
  const [zoom, setZoom] = useState(4);
  const [targetView, setTargetView] = useState(null);
  const [detailTab, setDetailTab] = useState("groundwater");
  const PAGE_SIZE = 15;
  const geoJsonKeyRef = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    Promise.all([
      fetch("/api/v2/national/boundaries/india-states", { signal: ctrl.signal }).then((r) => {
        if (!r.ok) throw new Error(`Boundaries HTTP ${r.status}`);
        return r.json();
      }),
      fetch("/api/v2/national/map/geojson", { signal: ctrl.signal }).then((r) => {
        if (!r.ok) throw new Error(`GeoJSON HTTP ${r.status}`);
        return r.json();
      }),
      fetch("/api/v2/national/states", { signal: ctrl.signal }).then((r) => {
        if (!r.ok) throw new Error(`States HTTP ${r.status}`);
        return r.json();
      }),
      fetch("/api/v2/national/districts?page=1&page_size=1000", { signal: ctrl.signal }).then((r) => {
        if (!r.ok) throw new Error(`Districts HTTP ${r.status}`);
        return r.json();
      }),
    ])
      .then(([b, g, s, d]) => {
        setBoundaries(b);
        setGeojsonData(g);
        setStatesList(s.items || []);
        setDistrictsList(d.items || []);
      })
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message || "Failed to load national India map data.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    if (selectedState === "ALL") {
      setStateDetail(null);
      return undefined;
    }
    const ctrl = new AbortController();
    const qs = gwYear ? `?assessment_year=${encodeURIComponent(gwYear)}` : "";
    fetch(`/api/v2/national/state-detail/${encodeURIComponent(selectedState)}${qs}`, { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`State detail HTTP ${r.status}`);
        return r.json();
      })
      .then(setStateDetail)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message || "Failed to load state profile.");
      });
    return () => ctrl.abort();
  }, [selectedState, gwYear]);

  const handleSelectState = useCallback((jid) => {
    setSelectedState(jid);
    setSelectedDistrict("ALL");
    setGwYear("");
    setPage(1);
    geoJsonKeyRef.current += 1;
    if (jid === "ALL") {
      setTargetView({ center: [22.2, 82.0], zoom: 4 });
    }
  }, []);

  const stateDistricts = useMemo(() => {
    if (selectedState === "ALL") return districtsList;
    return districtsList.filter((d) => d.jurisdiction_id === selectedState);
  }, [districtsList, selectedState]);

  const selectedBoundaryFeature = useMemo(() => {
    if (selectedState === "ALL" || !boundaries?.features) return null;
    return boundaries.features.find((f) => f.properties?.jurisdiction_id === selectedState) || null;
  }, [boundaries, selectedState]);

  const filteredFeatures = useMemo(() => {
    const all = geojsonData?.features || [];
    const ql = searchQ.trim().toLowerCase();
    return all.filter((f) => {
      const p = f.properties || {};
      if (selectedState !== "ALL" && p.jurisdiction_id !== selectedState) return false;
      if (selectedDistrict !== "ALL") {
        const dName = (p.district || "").toLowerCase();
        if (!dName.includes(selectedDistrict.toLowerCase())) return false;
      }
      if (!matchLifecycle(p, lifecycle)) return false;
      if (ql) {
        const hay = `${p.entity_name || ""} ${p.canonical_entity_id || ""} ${p.historical_facility_id || ""} ${p.district || ""} ${p.jurisdiction_name || ""}`.toLowerCase();
        if (!hay.includes(ql)) return false;
      }
      return true;
    });
  }, [geojsonData, selectedState, selectedDistrict, lifecycle, searchQ]);

  const eligibleMarkers = useMemo(
    () => filteredFeatures.filter((f) => f.geometry && Array.isArray(f.geometry.coordinates)),
    [filteredFeatures]
  );

  const nullGeomCount = filteredFeatures.length - eligibleMarkers.length;

  const clusters = useMemo(
    () => (showMarkers ? computeDeterministicClusters(eligibleMarkers, zoom) : []),
    [showMarkers, eligibleMarkers, zoom]
  );

  const conservedTotal = useMemo(() => clusters.reduce((s, c) => s + c.items.length, 0), [clusters]);

  const totalPages = Math.max(1, Math.ceil(filteredFeatures.length / PAGE_SIZE));
  const pagedInventory = useMemo(
    () => filteredFeatures.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
    [filteredFeatures, page]
  );

  const summary = useMemo(() => {
    return {
      totalStates: statesList.length,
      totalDistricts: districtsList.length,
      matchingCanonical: filteredFeatures.length,
      matchingProposedOp: filteredFeatures.filter((f) => Number(f.properties?.proposed_additive_operating_flag) === 1).length,
      matchingMarkers: eligibleMarkers.length,
      matchingExact: eligibleMarkers.filter((f) => Number(f.properties?.exact_distance_calculation_eligibility) === 1).length,
      matchingNull: nullGeomCount,
    };
  }, [statesList, districtsList, filteredFeatures, eligibleMarkers, nullGeomCount]);

  return (
    <div className="card" style={{ marginBottom: 16, borderTop: "4px solid #0d9488" }}>
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 10 }}>
        <div>
          <h3 style={{ margin: 0, color: "var(--navy)" }}>
            Complete India National Research Map — All 28 States &amp; 8 Union Territories
          </h3>
          <p className="muted-meta" style={{ margin: "2px 0 0" }}>
            Phase 15C V1.1 Read-Only Candidate • State Boundaries: <strong>geoBoundaries IND ADM1 (CC BY 4.0, 36/36)</strong> •
            Districts: <strong>{summary.totalDistricts} Revenue Districts</strong> (ADM2 polygons UNAVAILABLE — not fabricated) •
            Nearest-DC Status: <strong>{geojsonData?.nearest_dc_service_status || "LIMITED_COVERAGE_UNAVAILABLE"}</strong>
          </p>
        </div>
        <span style={{ background: "#fef3c7", color: "#92400e", padding: "4px 10px", borderRadius: 999, fontSize: "0.75rem", fontWeight: 600 }}>
          actual_production_eligibility: NULL
        </span>
      </div>

      {error && <div className="banner-err" role="alert" style={{ marginBottom: 10 }}>{error}</div>}
      {loading && <p className="muted-meta">Loading 36 Indian States/UTs, 792 districts, and 654 canonical records...</p>}

      {/* KPI Strip (Live API-derived) */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(135px, 1fr))", gap: 8, marginBottom: 10 }}>
        <MiniKpi label="States / UTs" value={summary.totalStates} sub="28 States + 8 UTs" />
        <MiniKpi label="Revenue Districts" value={stateDistricts.length} sub={selectedState === "ALL" ? "All India ADM2 names" : "Selected state"} />
        <MiniKpi label="Matching Records" value={summary.matchingCanonical} sub="In synchronized inventory" />
        <MiniKpi label="Proposed Operating" value={summary.matchingProposedOp} sub="Research proposal only" />
        <MiniKpi label="Public Map Pins" value={summary.matchingMarkers} sub={`Exact: ${summary.matchingExact} | Gen: ${summary.matchingMarkers - summary.matchingExact}`} />
        <MiniKpi label="NULL / Withheld" value={summary.matchingNull} sub="Retained in table below" />
      </div>

      {/* Filters & Regional Zoom Bar */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 8, alignItems: "center" }}>
        <select
          className="input"
          style={{ maxWidth: 230 }}
          value={selectedState}
          onChange={(e) => handleSelectState(e.target.value)}
          aria-label="Select Indian State or Union Territory"
        >
          <option value="ALL">All 36 States / UTs</option>
          {statesList.map((st) => (
            <option key={st.jurisdiction_id} value={st.jurisdiction_id}>
              {st.jurisdiction_name} ({st.canonical_entity_count} rec | {st.public_markers_count} pins)
            </option>
          ))}
        </select>

        <select
          className="input"
          style={{ maxWidth: 230 }}
          value={selectedDistrict}
          onChange={(e) => {
            setSelectedDistrict(e.target.value);
            setPage(1);
          }}
          aria-label="Select Revenue District"
        >
          <option value="ALL">All {stateDistricts.length} Revenue Districts</option>
          {stateDistricts.map((d) => (
            <option key={d.district_obs_id} value={d.district_name}>
              {d.district_name} ({d.jurisdiction_name})
            </option>
          ))}
        </select>

        <input
          className="input"
          style={{ maxWidth: 220 }}
          placeholder="Search name, ID, district..."
          value={searchQ}
          onChange={(e) => {
            setSearchQ(e.target.value);
            setPage(1);
          }}
        />

        <label style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: 4 }}>
          <input type="checkbox" checked={showChoropleth} onChange={(e) => setShowChoropleth(e.target.checked)} />
          State Coverage Choropleth (36)
        </label>
        <label style={{ fontSize: "0.82rem", display: "inline-flex", alignItems: "center", gap: 4 }}>
          <input type="checkbox" checked={showMarkers} onChange={(e) => setShowMarkers(e.target.checked)} />
          Clustered Markers ({conservedTotal}/{eligibleMarkers.length})
        </label>
      </div>

      {/* Lifecycle Pills */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
        {LIFECYCLE_FILTERS.map(([k, lbl]) => (
          <button
            key={k}
            type="button"
            className={`research-pill-btn ${lifecycle === k ? "active" : ""}`}
            onClick={() => {
              setLifecycle(k);
              setPage(1);
            }}
          >
            {lbl}
          </button>
        ))}
      </div>

      {/* Regional Jump Buttons */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10 }}>
        {PRESET_VIEWS.map(([lbl, center, z]) => (
          <button
            key={lbl}
            type="button"
            className="btn-secondary"
            style={{ padding: "3px 8px", fontSize: "0.75rem" }}
            onClick={() => setTargetView({ center, zoom: z })}
          >
            {lbl}
          </button>
        ))}
      </div>

      {/* Main National Leaflet Map */}
      <div style={{ height: 470, borderRadius: 6, overflow: "hidden", border: "1px solid #cbd5e1", marginBottom: 10 }}>
        <MapContainer center={[22.2, 82.0]} zoom={4} style={{ height: "100%", width: "100%" }}>
          <TileLayer
            attribution="&copy; OpenStreetMap contributors | Boundaries: geoBoundaries (CC BY 4.0)"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <MapController
            targetView={targetView}
            fitGeoJsonFeature={selectedBoundaryFeature}
            onZoomChange={setZoom}
          />

          {showChoropleth && boundaries && (
            <GeoJSON
              key={`ind-choropleth-${selectedState}-${geoJsonKeyRef.current}`}
              data={boundaries}
              style={(feat) => getChoroplethStyle(feat, selectedState === "ALL" ? null : selectedState)}
              onEachFeature={(feat, layer) => {
                const p = feat.properties || {};
                layer.on("click", () => handleSelectState(p.jurisdiction_id));
                layer.bindTooltip(
                  `<strong>${p.jurisdiction_name}</strong><br/>Canonical: ${p.canonical_entity_count ?? 0} | Proposed Op: ${p.proposed_operating_count ?? 0}<br/>Public Pins: ${p.public_markers_count ?? 0} | NULL Geom: ${p.null_geometry_count ?? 0}<br/>Districts: ${p.revenue_districts_count ?? 0} (ADM2 poly: UNAVAILABLE)`,
                  { sticky: true }
                );
              }}
            />
          )}

          {showMarkers &&
            clusters.map((cl, idx) => {
              const count = cl.items.length;
              if (count > 1) {
                const hasExact = cl.items.some((x) => Number(x.properties?.exact_distance_calculation_eligibility) === 1);
                return (
                  <CircleMarker
                    key={`cl-${idx}-${count}-${zoom}`}
                    center={[cl.lat, cl.lon]}
                    radius={Math.min(20, 10 + Math.sqrt(count) * 2.2)}
                    pathOptions={{
                      color: hasExact ? "#064e3b" : "#9a3412",
                      weight: 2.5,
                      fillColor: hasExact ? "#10b981" : "#f59e0b",
                      fillOpacity: 0.78,
                    }}
                  >
                    <Popup>
                      <strong>Cluster: {count} Public-Safe Markers</strong><br />
                      <small>No random jitter applied; exact coords preserved. Zoom in to separate distinct sites.</small>
                      <div style={{ maxHeight: 160, overflowY: "auto", marginTop: 6, fontSize: "0.78rem" }}>
                        {cl.items.map((it) => (
                          <div key={it.properties.canonical_entity_id} style={{ borderBottom: "1px solid #e2e8f0", padding: "3px 0" }}>
                            <strong>{it.properties.entity_name}</strong><br />
                            <span>{it.properties.canonical_entity_id} • {it.properties.historical_facility_id}</span>
                          </div>
                        ))}
                      </div>
                    </Popup>
                  </CircleMarker>
                );
              }
              const f = cl.items[0];
              const p = f.properties || {};
              const isExact = Number(p.exact_distance_calculation_eligibility) === 1;
              return (
                <CircleMarker
                  key={`mk-${p.canonical_entity_id}`}
                  center={[cl.lat, cl.lon]}
                  radius={isExact ? 9 : 6.5}
                  pathOptions={
                    isExact
                      ? { color: "#064e3b", weight: 3, fillColor: "#10b981", fillOpacity: 0.95 }
                      : { color: "#92400e", weight: 2, dashArray: "3 3", fillColor: "#f59e0b", fillOpacity: 0.72 }
                  }
                >
                  <Popup>
                    <strong>{p.entity_name}</strong><br />
                    IDs: <code>{p.canonical_entity_id}</code> / <code>{p.historical_facility_id}</code><br />
                    State/UT: {p.jurisdiction_name} • District: {p.district || "Unavailable"}<br />
                    Lifecycle: <strong>{p.primary_lifecycle_class}</strong><br />
                    Spatial Class: <strong>{isExact ? "EXACT PUBLIC BUILDING (Distance Eligible)" : "GENERALIZED MARKER (Exact Distance Prohibited)"}</strong><br />
                    <small>{p.coordinate_status}</small><br />
                    <small>actual_production_eligibility: <strong>NULL</strong></small>
                  </Popup>
                </CircleMarker>
              );
            })}
        </MapContainer>
      </div>

      {/* Choropleth & Marker Legend */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 12, fontSize: "0.78rem", color: "#334155", marginBottom: 12 }}>
        <LegendItem color="#0d9488" label="Proposed Operating Facility Identified (State)" />
        <LegendItem color="#60a5fa" label="Other Tracked Research Entities Only (State)" />
        <LegendItem color="#cbd5e1" label="No Verified Facility Identified (not proof of absence)" />
        <LegendItem color="#10b981" label="Exact Public Commercial Marker (1: IN-MH-039)" round />
        <LegendItem color="#f59e0b" label="Generalized Marker / Cluster (64; Distance Prohibited)" round />
      </div>

      {/* Selected State Resource Drawer (Groundwater, Tariffs, Emissions, Water, Policies) */}
      {stateDetail && (
        <div style={{ background: "#f8fafc", border: "1px solid #cbd5e1", borderRadius: 8, padding: 12, marginBottom: 12 }}>
          <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 8 }}>
            <div>
              <strong>{stateDetail.state.jurisdiction_name} ({stateDetail.state.jurisdiction_id})</strong> —{" "}
              {stateDetail.state.canonical_entity_count} Canonical • {stateDetail.state.proposed_operating_count} Proposed Op •{" "}
              {stateDetail.state.revenue_districts_count} Revenue Districts (ADM2 polygons: <strong>UNAVAILABLE</strong>)
            </div>
            <button type="button" className="btn-secondary" style={{ padding: "2px 8px" }} onClick={() => handleSelectState("ALL")}>
              Clear State
            </button>
          </div>

          <div style={{ display: "flex", gap: 6, flexWrap: "wrap", marginBottom: 8, alignItems: "center" }}>
            {[
              ["groundwater", `Groundwater (D:${stateDetail.groundwater_district_year.length} | S:${stateDetail.groundwater_statewide_year.length})`],
              ["tariffs", `Tariffs (${stateDetail.tariffs.length})`],
              ["emissions", `Emissions NAT-I33 (${stateDetail.emissions.length})`],
              ["water", `Water (${stateDetail.water_wastewater.length})`],
              ["policies", `Policies (${stateDetail.policies.length})`],
            ].map(([k, lbl]) => (
              <button
                key={k}
                type="button"
                className={`research-pill-btn ${detailTab === k ? "active" : ""}`}
                onClick={() => setDetailTab(k)}
              >
                {lbl}
              </button>
            ))}
            {detailTab === "groundwater" && stateDetail.available_gw_assessment_years?.length > 0 && (
              <select className="input" style={{ maxWidth: 160, padding: "2px 6px" }} value={gwYear} onChange={(e) => setGwYear(e.target.value)}>
                <option value="">All Years</option>
                {stateDetail.available_gw_assessment_years.map((y) => (
                  <option key={y} value={y}>{y}</option>
                ))}
              </select>
            )}
          </div>
          <p className="muted-meta" style={{ marginTop: 0, fontSize: "0.75rem" }}>{stateDetail.boundary_notice}</p>

          <SimplePreviewTable
            rows={
              detailTab === "groundwater"
                ? [...stateDetail.groundwater_district_year.map((r) => ({ scope: "DISTRICT", ...r })), ...stateDetail.groundwater_statewide_year.map((r) => ({ scope: "STATEWIDE", ...r }))].slice(0, 12)
                : detailTab === "tariffs"
                ? stateDetail.tariffs.slice(0, 12)
                : detailTab === "emissions"
                ? stateDetail.emissions.slice(0, 12)
                : detailTab === "water"
                ? stateDetail.water_wastewater.slice(0, 12)
                : stateDetail.policies.slice(0, 12)
            }
          />
        </div>
      )}

      {/* Synchronized Searchable Paginated Facility Inventory (Includes ALL 589 NULL-Geometry Records!) */}
      <div style={{ marginTop: 6 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 6 }}>
          <h4 style={{ margin: 0 }}>
            Synchronized India Research Inventory ({filteredFeatures.length} records — incl. {nullGeomCount} with NULL / withheld location)
          </h4>
          <div style={{ display: "flex", gap: 6, alignItems: "center", fontSize: "0.8rem" }}>
            <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Prev</button>
            <span>Page {page} / {totalPages}</span>
            <button type="button" className="btn-secondary" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </div>
        <div className="table-scroll" style={{ maxHeight: 280, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Canonical / Hist ID</th>
                <th>Facility Name</th>
                <th>State / UT</th>
                <th>District</th>
                <th>Lifecycle</th>
                <th>Public Map Status</th>
              </tr>
            </thead>
            <tbody>
              {pagedInventory.length === 0 ? (
                <tr><td colSpan={6} style={{ textAlign: "center", color: "#64748b" }}>No records match current filter.</td></tr>
              ) : (
                pagedInventory.map((f) => {
                  const p = f.properties || {};
                  const isExact = Number(p.exact_distance_calculation_eligibility) === 1;
                  const isPub = p.is_public_marker;
                  return (
                    <tr key={p.canonical_entity_id}>
                      <td><code>{p.canonical_entity_id}</code><br /><small>{p.historical_facility_id}</small></td>
                      <td>{p.entity_name}</td>
                      <td>{p.jurisdiction_name}</td>
                      <td>{p.district || "Unavailable"}</td>
                      <td><small>{p.primary_lifecycle_class}</small></td>
                      <td>
                        <span
                          className="badge"
                          style={{
                            background: isExact ? "#dcfce7" : isPub ? "#fef3c7" : "#f1f5f9",
                            color: isExact ? "#166534" : isPub ? "#92400e" : "#475569",
                          }}
                        >
                          {isExact ? "EXACT PUBLIC PIN" : isPub ? "GENERALIZED PIN" : "LOCATION UNAVAILABLE / WITHHELD"}
                        </span>
                      </td>
                    </tr>
                  );
                })
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}

function MiniKpi({ label, value, sub }) {
  return (
    <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "6px 8px" }}>
      <div style={{ fontSize: "0.7rem", color: "#475569" }}>{label}</div>
      <div style={{ fontSize: "1.1rem", fontWeight: 700, color: "#0f172a" }}>{value}</div>
      <div style={{ fontSize: "0.66rem", color: "#64748b" }}>{sub}</div>
    </div>
  );
}

function LegendItem({ color, label, round }) {
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 5 }}>
      <span style={{ width: 11, height: 11, borderRadius: round ? "50%" : 2, background: color, border: "1px solid #334155", display: "inline-block" }} />
      {label}
    </span>
  );
}

function SimplePreviewTable({ rows }) {
  if (!rows || rows.length === 0) {
    return <p className="muted-meta" style={{ margin: 0 }}>No records published for this selection (unavailable — not zero).</p>;
  }
  const cols = Object.keys(rows[0]).filter((k) => !k.endsWith("_artifact") && !k.endsWith("_sheet")).slice(0, 7);
  return (
    <div className="table-scroll" style={{ maxHeight: 190, overflowY: "auto" }}>
      <table>
        <thead>
          <tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i}>
              {cols.map((c) => <td key={c}>{r[c] === null || r[c] === undefined || r[c] === "" ? "UNAVAILABLE" : String(r[c])}</td>)}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
