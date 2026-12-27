import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { GeoJSON, MapContainer, Marker, Pane, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import FacilityDetailDrawer from "./FacilityDetailDrawer.jsx";

// Exact Phase 16D color palette
const PIN_CATEGORIES = [
  { key: "operating_commercial", label: "Verified Operating Commercial DC", color: "#16a34a" },
  { key: "operating_other", label: "Other Operating Physical", color: "#2563eb" },
  { key: "construction", label: "Under Construction", color: "#7c3aed" },
  { key: "proposal", label: "Announced / Proposed / Procurement", color: "#ea580c" },
  { key: "conditional", label: "Conditional Physical Candidate", color: "#ca8a04" },
  { key: "academic", label: "Academic Research Infrastructure", color: "#0d9488" },
  { key: "context", label: "Other Research Context", color: "#64748b" },
];
const PIN_COLOR_MAP = Object.fromEntries(PIN_CATEGORIES.map((c) => [c.key, c.color]));

const PRESET_VIEWS = [
  ["Full India", [22.2, 82.0], 5],
  ["Mumbai / Navi Mumbai", [19.09, 72.97], 11],
  ["Hyderabad", [17.42, 78.42], 11],
  ["Bengaluru", [12.97, 77.61], 11],
  ["Chennai", [13.00, 80.22], 11],
  ["Delhi NCR", [28.54, 77.26], 10],
  ["Northeast India", [25.8, 92.9], 7],
  ["Andaman & Nicobar", [11.65, 92.73], 8],
  ["Lakshadweep", [10.6, 72.65], 8],
];

// Build crisp Google-Maps-style SVG teardrop pin icon (18–24px, NO clusters/bubbles)
const _iconCache = new Map();
function getTeardropIcon(color, isApprox, isSelected, isExact, hasStack) {
  const key = `${color}|${isApprox}|${isSelected}|${isExact}|${hasStack}`;
  if (_iconCache.has(key)) return _iconCache.get(key);
  const w = isSelected ? 26 : 20;
  const h = isSelected ? 34 : 26;
  const stroke = isSelected ? "#0f172a" : isExact ? "#052e16" : "#ffffff";
  const sw = isSelected ? 2.6 : isExact ? 2.2 : 1.6;
  const dash = isApprox && !isExact ? 'stroke-dasharray="2.5,1.5"' : "";
  const inner = isExact
    ? `<circle cx="12" cy="11" r="4.2" fill="#ffffff"/><circle cx="12" cy="11" r="2.1" fill="${color}"/>`
    : `<circle cx="12" cy="11" r="3.4" fill="#ffffff" ${isApprox ? 'fill-opacity="0.88"' : ""}/>`;
  const stackBadge = hasStack
    ? `<circle cx="19" cy="5" r="3.5" fill="#0f172a" stroke="#ffffff" stroke-width="1"/>`
    : "";
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 24 32" style="filter:drop-shadow(0 2px 3px rgba(15,23,42,0.35));display:block;">
    <path d="M12 1C6.2 1 1.5 5.6 1.5 11.4c0 7.3 10.5 19.3 10.5 19.3s10.5-12 10.5-19.3C22.5 5.6 17.8 1 12 1z" fill="${color}" stroke="${stroke}" stroke-width="${sw}" ${dash}/>
    ${inner}${stackBadge}
  </svg>`;
  const icon = L.divIcon({
    className: "dc-v2-pin",
    html: svg,
    iconSize: [w, h],
    iconAnchor: [w / 2, h - 1],
  });
  _iconCache.set(key, icon);
  return icon;
}

// Deterministic circular fan-out / spiderification around EXACT original anchor coordinate (NO random jitter!)
function computeSpiderPosition(baseLat, baseLon, idx, total, zoom) {
  if (total <= 1) return [baseLat, baseLon];
  // Scale fan-out radius cleanly with current zoom so pins separate visually at any zoom!
  const degRadius = Math.max(0.0022, 0.22 / Math.pow(2, Math.max(0, zoom - 6)));
  const angle = (2 * Math.PI * idx) / total - Math.PI / 2;
  const latOff = degRadius * Math.sin(angle);
  const lonOff = (degRadius * Math.cos(angle)) / Math.max(0.35, Math.cos((baseLat * Math.PI) / 180));
  return [baseLat + latOff, baseLon + lonOff];
}

function MapViewportController({ targetView, fitFeature, onZoom }) {
  const map = useMap();
  useEffect(() => {
    const onZ = () => onZoom(map.getZoom());
    map.on("zoomend", onZ);
    return () => map.off("zoomend", onZ);
  }, [map, onZoom]);
  useEffect(() => {
    if (targetView) map.setView(targetView.center, targetView.zoom, { animate: true });
  }, [map, targetView]);
  useEffect(() => {
    if (!fitFeature) return;
    try {
      const layer = L.geoJSON(fitFeature);
      const b = layer.getBounds();
      if (b && b.isValid()) map.fitBounds(b, { padding: [24, 24], maxZoom: 10 });
    } catch {
      // safe no-op
    }
  }, [map, fitFeature]);
  return null;
}

function MapSizeInvalidator({ trigger }) {
  const map = useMap();
  useEffect(() => {
    const t = setTimeout(() => map.invalidateSize(), 120);
    return () => clearTimeout(t);
  }, [map, trigger]);
  return null;
}

export default function IndiaNationalMapPanel() {
  const [boot, setBoot] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const [selectedState, setSelectedState] = useState("ALL");
  const [selectedDistrict, setSelectedDistrict] = useState("ALL");
  const [searchQ, setSearchQ] = useState("");
  const [activeCategories, setActiveCategories] = useState(() => new Set(PIN_CATEGORIES.map((c) => c.key)));
  const [showBoundaries, setShowBoundaries] = useState(true);
  const [showCompleteness, setShowCompleteness] = useState(false);
  const [fullscreen, setFullscreen] = useState(false);

  const [zoom, setZoom] = useState(5);
  const [targetView, setTargetView] = useState(null);
  const [expandedStackKey, setExpandedStackKey] = useState(null);
  const [selectedEntityId, setSelectedEntityId] = useState(null);

  const [drawerDetail, setDrawerDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 20;
  const boundaryKeyRef = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    fetch("/api/v3/india-map/bootstrap", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`India Map V3 Bootstrap HTTP ${r.status}`);
        return r.json();
      })
      .then(setBoot)
      .catch((e) => {
        if (e.name !== "AbortError") setError(e.message || "Failed to load India Map V3 dataset.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, []);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === "Escape") {
        if (drawerDetail) {
          setDrawerDetail(null);
          setSelectedEntityId(null);
        } else if (expandedStackKey) {
          setExpandedStackKey(null);
        } else if (fullscreen) {
          setFullscreen(false);
        }
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [drawerDetail, expandedStackKey, fullscreen]);

  const openDrawer = useCallback(async (entityId) => {
    setSelectedEntityId(entityId);
    setDrawerLoading(true);
    setDrawerError("");
    setDrawerDetail(null);
    try {
      const r = await fetch(`/api/v3/india-map/facilities/${encodeURIComponent(entityId)}`);
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      setDrawerDetail(await r.json());
    } catch (e) {
      setDrawerError(e.message || "Failed to load facility details.");
    } finally {
      setDrawerLoading(false);
    }
  }, []);

  const handleSelectState = useCallback((jid) => {
    setSelectedState(jid);
    setSelectedDistrict("ALL");
    setExpandedStackKey(null);
    setPage(1);
    boundaryKeyRef.current += 1;
    if (jid === "ALL") setTargetView({ center: [22.2, 82.0], zoom: 5 });
  }, []);

  const toggleCategory = useCallback((catKey) => {
    setActiveCategories((prev) => {
      const next = new Set(prev);
      if (next.has(catKey)) next.delete(catKey);
      else next.add(catKey);
      return next;
    });
    setPage(1);
  }, []);

  const statesList = boot?.states || [];
  const allDistricts = boot?.districts || [];
  const allEntities = boot?.entities || [];
  const summary = boot?.summary;

  const stateDistricts = useMemo(() => {
    if (selectedState === "ALL") return allDistricts;
    return allDistricts.filter((d) => d.jurisdiction_id === selectedState);
  }, [allDistricts, selectedState]);

  const selectedBoundaryFeature = useMemo(() => {
    if (selectedState === "ALL" || !boot?.boundaries?.features) return null;
    return boot.boundaries.features.find((f) => f.properties?.jurisdiction_id === selectedState) || null;
  }, [boot, selectedState]);

  const filteredEntities = useMemo(() => {
    const ql = searchQ.trim().toLowerCase();
    return allEntities.filter((e) => {
      if (selectedState !== "ALL" && e.jurisdiction_id !== selectedState) return false;
      if (selectedDistrict !== "ALL" && (e.district || "").toLowerCase() !== selectedDistrict.toLowerCase()) return false;
      if (e.display_lat != null && !activeCategories.has(e.pin_category)) return false;
      if (ql) {
        const hay = `${e.entity_name} ${e.operator_label || ""} ${e.state_ut} ${e.district || ""} ${e.canonical_entity_id} ${e.historical_facility_id}`.toLowerCase();
        if (!hay.includes(ql)) return false;
      }
      return true;
    });
  }, [allEntities, selectedState, selectedDistrict, activeCategories, searchQ]);

  const displayedPins = useMemo(
    () => filteredEntities.filter((e) => e.display_lat != null && e.display_lon != null),
    [filteredEntities]
  );

  const inventoryOnlyRows = useMemo(
    () => filteredEntities.filter((e) => e.display_lat == null || e.display_lon == null),
    [filteredEntities]
  );

  // Group strictly identical coordinates ONLY to drive deterministic fan-out spiderification (NO cluster bubbles!)
  const coordGroups = useMemo(() => {
    const map = new Map();
    displayedPins.forEach((e) => {
      const k = e.coord_group_key;
      if (!map.has(k)) map.set(k, []);
      map.get(k).push(e);
    });
    return map;
  }, [displayedPins]);

  const expandedItems = useMemo(
    () => (expandedStackKey ? coordGroups.get(expandedStackKey) || [] : []),
    [expandedStackKey, coordGroups]
  );

  const totalPages = Math.max(1, Math.ceil(filteredEntities.length / PAGE_SIZE));
  const pagedRows = useMemo(
    () => filteredEntities.slice((page - 1) * PAGE_SIZE, page * PAGE_SIZE),
    [filteredEntities, page]
  );

  const panelStyle = fullscreen
    ? { position: "fixed", inset: 0, zIndex: 2000, background: "#fff", padding: 14, overflowY: "auto" }
    : { marginBottom: 16, borderTop: "4px solid #16a34a" };

  return (
    <div className={fullscreen ? "" : "card"} style={panelStyle}>
      {/* Header */}
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 10 }}>
        <div>
          <h3 style={{ margin: 0, color: "var(--navy)" }}>
            India Data Center Research Map V3 — Individual Location Pins &amp; Complete 6-Tab Sustainability Profiles
          </h3>
          <p className="muted-meta" style={{ margin: "2px 0 0" }}>
            Phase 16C V3 Read-Only DB • <strong>Zero automatic clustering or bubbles</strong> •
            Click any pin for V3 6-tab details across 14 domains; click overlapping stacks to fan out individually •
            Nearest-DC: <strong>{summary?.nearest_dc_service_status || "LIMITED_COVERAGE_UNAVAILABLE"}</strong> ({summary?.exact_nearest_dc_coverage_pct ?? "—"}% exact)
          </p>
        </div>
        <div style={{ display: "flex", gap: 6, flexWrap: "wrap", alignItems: "center" }}>
          <span style={{ background: "#fef3c7", color: "#92400e", padding: "3px 8px", borderRadius: 999, fontSize: "0.72rem", fontWeight: 600 }}>
            actual_production_eligibility: NULL
          </span>
          <button
            type="button"
            className="btn-secondary"
            style={{ fontSize: "0.75rem", padding: "4px 9px" }}
            onClick={() => setShowCompleteness((v) => !v)}
          >
            {showCompleteness ? "Hide V3 Completeness" : "V3 Domain Completeness (14)"}
          </button>
          <button
            type="button"
            className="btn-secondary"
            style={{ fontSize: "0.75rem", padding: "4px 9px" }}
            onClick={() => {
              setSelectedState("ALL");
              setSelectedDistrict("ALL");
              setSearchQ("");
              setExpandedStackKey(null);
              setPage(1);
              setActiveCategories(new Set(PIN_CATEGORIES.map((c) => c.key)));
              boundaryKeyRef.current += 1;
              setTargetView({ center: [22.2, 82.0], zoom: 5 });
            }}
          >
            Reset India View
          </button>
          <button type="button" className="btn-secondary" style={{ fontSize: "0.75rem", padding: "4px 9px" }} onClick={() => setFullscreen((f) => !f)}>
            {fullscreen ? "Exit Fullscreen" : "Fullscreen"}
          </button>
        </div>
      </div>

      {error && <div className="banner-err" role="alert">{error}</div>}
      {loading && <p className="muted-meta">Loading 654 V3 records, 357 individual pins, 9,156 matrix cells, 36 states, and 792 districts...</p>}

      {/* Live API-Derived V3 KPI Strip (Zero Hardcoded Counts!) */}
      {summary && (
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(120px, 1fr))", gap: 7, marginBottom: 10 }}>
          <Kpi label="Historical Records" value={summary.total_historical_records} sub={`Dedup: ${summary.deduplicated_tracked_entities}`} />
          <Kpi label="Displayed Pins" value={summary.displayed_locations_total} sub={`Pub: ${summary.public_facility_markers} | Ctx: ${summary.research_context_markers}`} />
          <Kpi label="Distinct Coords" value={summary.distinct_coordinate_positions} sub={`${summary.overlapping_coordinate_groups} overlap groups`} />
          <Kpi label="Physical Eligible" value={summary.physical_facility_eligible} sub={`Op: ${summary.proposed_operating_physical}`} />
          <Kpi label="Inventory-Only" value={summary.inventory_only_records} sub="NULL display geom" />
          <Kpi label="Approx / Exact" value={`${summary.approximate_displayed_locations} / ${summary.exact_distance_eligible_markers}`} sub="Exact: IN-MH-039 only" />
          <Kpi label="States / Districts" value={`${summary.states_and_uts} / ${summary.revenue_districts}`} sub="ADM2 poly: UNAVAILABLE" />
          <Kpi label="V3 Matrix Cells" value={summary.v3_matrix_rows} sub={`Rec: ${summary.v3_recovered_existing_observations} | Web: ${summary.v3_web_verified_observations}`} />
          <Kpi label="Web Sources" value={`${summary.v3_web_sources} V3 / ${summary.v2_web_sources} V2`} sub={`Withheld: ${summary.sensitive_withheld_entities}`} />
        </div>
      )}

      {/* Collapsible Live 14-Domain V3 Completeness Summary */}
      {showCompleteness && boot?.domain_completeness_summary && (
        <div className="table-scroll" style={{ marginBottom: 10, border: "1px solid #cbd5e1", borderRadius: 6, maxHeight: 280, overflowY: "auto" }}>
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "0.73rem" }}>
            <thead>
              <tr style={{ background: "#f1f5f9" }}>
                <th>Parameter</th>
                <th>Applicable</th>
                <th>Pre-V3</th>
                <th>Recovered</th>
                <th>Web-Verified</th>
                <th>Final Disclosed</th>
                <th>Context Only</th>
                <th>Unavailable</th>
                <th>Withheld</th>
                <th>Pre → Post %</th>
              </tr>
            </thead>
            <tbody>
              {boot.domain_completeness_summary.map((d) => (
                <tr key={d.parameter_id}>
                  <td><strong>{d.parameter_name}</strong><br /><small>{d.parameter_id}</small></td>
                  <td>{d.applicable_facility_population}</td>
                  <td>{d.previously_disclosed_count}</td>
                  <td>{d.recovered_existing_obs_count}</td>
                  <td>{d.newly_web_verified_obs_count}</td>
                  <td><strong>{d.final_disclosed_facility_count}</strong></td>
                  <td>{d.context_only_count}</td>
                  <td>{d.remaining_unavailable_count}</td>
                  <td>{d.withheld_sensitive_count}</td>
                  <td>{d.pre_v3_completeness_pct}% → <strong>{d.post_v3_completeness_pct}%</strong></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {/* Search & Dependent State -> District Controls */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 8, alignItems: "center" }}>
        <select className="input" style={{ maxWidth: 225 }} value={selectedState} onChange={(e) => handleSelectState(e.target.value)} aria-label="Select State or UT">
          <option value="ALL">All 36 States / UTs</option>
          {statesList.map((s) => (
            <option key={s.jurisdiction_id} value={s.jurisdiction_id}>
              {s.state_ut} ({s.v3_total ?? s.records} rec | {s.v3_displayed ?? 0} pins)
            </option>
          ))}
        </select>

        <select className="input" style={{ maxWidth: 225 }} value={selectedDistrict} onChange={(e) => { setSelectedDistrict(e.target.value); setPage(1); }} aria-label="Select District">
          <option value="ALL">All {stateDistricts.length} Districts</option>
          {stateDistricts.map((d) => (
            <option key={d.district_key} value={d.district}>
              {d.district} ({d.state_ut})
            </option>
          ))}
        </select>

        <input
          className="input"
          style={{ maxWidth: 260 }}
          placeholder="Search name, operator, ID, city, district..."
          value={searchQ}
          onChange={(e) => { setSearchQ(e.target.value); setPage(1); }}
        />

        <label style={{ fontSize: "0.8rem", display: "inline-flex", alignItems: "center", gap: 4 }}>
          <input type="checkbox" checked={showBoundaries} onChange={(e) => setShowBoundaries(e.target.checked)} />
          Subtle State Boundaries (36)
        </label>
        <span className="muted-meta" style={{ fontSize: "0.78rem" }}>
          Showing <strong>{displayedPins.length}</strong> individual pins • <strong>{inventoryOnlyRows.length}</strong> inventory-only
        </span>
      </div>

      {/* Interactive Pin Category Legend & Toggles */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
        {PIN_CATEGORIES.map((c) => {
          const active = activeCategories.has(c.key);
          const cnt = summary?.pin_category_counts?.[c.key] || 0;
          return (
            <button
              key={c.key}
              type="button"
              onClick={() => toggleCategory(c.key)}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 5,
                padding: "3px 8px",
                borderRadius: 999,
                fontSize: "0.72rem",
                cursor: "pointer",
                border: active ? `1.5px solid ${c.color}` : "1px solid #cbd5e1",
                background: active ? "#ffffff" : "#f1f5f9",
                color: active ? "#0f172a" : "#64748b",
                fontWeight: active ? 600 : 400,
              }}
            >
              <span style={{ width: 9, height: 9, borderRadius: "50%", background: c.color, display: "inline-block" }} />
              {c.label} ({cnt})
            </button>
          );
        })}
      </div>

      {/* Quick Regional Presets */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 5, marginBottom: 8 }}>
        {PRESET_VIEWS.map(([lbl, center, z]) => (
          <button
            key={lbl}
            type="button"
            className="btn-secondary"
            style={{ padding: "2px 8px", fontSize: "0.73rem" }}
            onClick={() => setTargetView({ center, zoom: z })}
          >
            {lbl}
          </button>
        ))}
      </div>

      {/* Main Individual-Pin Leaflet Map */}
      <div style={{ height: fullscreen ? "68vh" : 530, borderRadius: 6, overflow: "hidden", border: "1px solid #cbd5e1", position: "relative" }}>
        <MapContainer center={[22.2, 82.0]} zoom={5} style={{ height: "100%", width: "100%" }}>
          <TileLayer
            attribution="&copy; OpenStreetMap contributors | Boundaries: geoBoundaries (CC BY 4.0)"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <MapViewportController targetView={targetView} fitFeature={selectedBoundaryFeature} onZoom={setZoom} />
          <MapSizeInvalidator trigger={`${fullscreen}-${selectedEntityId}`} />

          <Pane name="indiaBoundariesV2" style={{ zIndex: 310 }}>
            {showBoundaries && boot?.boundaries && (
              <GeoJSON
                key={`bnd-v2-${selectedState}-${boundaryKeyRef.current}`}
                data={boot.boundaries}
                style={(feat) => {
                  const isSel = selectedState !== "ALL" && feat.properties?.jurisdiction_id === selectedState;
                  return {
                    color: isSel ? "#0f172a" : "#64748b",
                    weight: isSel ? 2.4 : 0.9,
                    fillColor: isSel ? "#0d9488" : "#cbd5e1",
                    fillOpacity: isSel ? 0.14 : 0.05,
                  };
                }}
                onEachFeature={(feat, layer) => {
                  layer.on("click", () => handleSelectState(feat.properties.jurisdiction_id));
                }}
              />
            )}
          </Pane>

          {/* Connecting lines when an overlapping group is fanned out */}
          <Pane name="spiderLegs" style={{ zIndex: 550 }}>
            {expandedStackKey &&
              expandedItems.map((item, idx) => {
                const pos = computeSpiderPosition(item.display_lat, item.display_lon, idx, expandedItems.length, zoom);
                return (
                  <Polyline
                    key={`leg-${item.canonical_entity_id}`}
                    positions={[
                      [item.display_lat, item.display_lon],
                      pos,
                    ]}
                    pathOptions={{ color: "#334155", weight: 1.3, dashArray: "3 3", opacity: 0.85 }}
                  />
                );
              })}
          </Pane>

          {/* Individual Teardrop Markers — ONE per eligible canonical entity (NO clustering!) */}
          <Pane name="individualPins" style={{ zIndex: 620 }}>
            {displayedPins.map((e) => {
              const group = coordGroups.get(e.coord_group_key) || [e];
              const isStacked = group.length > 1;
              const isExpanded = isStacked && expandedStackKey === e.coord_group_key;
              const idx = isExpanded ? group.indexOf(e) : 0;
              const pos = isExpanded
                ? computeSpiderPosition(e.display_lat, e.display_lon, idx, group.length, zoom)
                : [e.display_lat, e.display_lon];
              const color = PIN_COLOR_MAP[e.pin_category] || "#64748b";
              const isSelected = selectedEntityId === e.canonical_entity_id;
              const icon = getTeardropIcon(
                color,
                e.approximate_location_flag === 1,
                isSelected,
                e.exact_distance_eligible === 1,
                isStacked && !isExpanded
              );
              return (
                <Marker
                  key={e.canonical_entity_id}
                  position={pos}
                  icon={icon}
                  zIndexOffset={isSelected ? 1000 : isExpanded ? 500 : e.exact_distance_eligible === 1 ? 400 : 0}
                  eventHandlers={{
                    click: () => {
                      if (isStacked && !isExpanded) {
                        setExpandedStackKey(e.coord_group_key);
                      }
                      setTargetView({ center: pos, zoom: Math.max(zoom, isStacked ? 12 : 10) });
                      openDrawer(e.canonical_entity_id);
                    },
                  }}
                >
                  <Tooltip direction="top" offset={[0, -24]} opacity={0.96}>
                    <div style={{ fontSize: "0.73rem", lineHeight: 1.3 }}>
                      <strong>{e.entity_name}</strong><br />
                      {e.historical_facility_id} • {e.state_ut}<br />
                      <em>{e.exact_distance_eligible === 1 ? "Exact public building" : `${e.precision_class} (Approx)`}</em>
                      {isStacked && !isExpanded && <div style={{ color: "#b45309", fontWeight: 700 }}>Click to fan out {group.length} co-located pins</div>}
                    </div>
                  </Tooltip>
                </Marker>
              );
            })}
          </Pane>
        </MapContainer>

        {/* Expandable Overlapping-Location List Overlay */}
        {expandedStackKey && expandedItems.length > 1 && (
          <div
            style={{
              position: "absolute",
              bottom: 12,
              left: 12,
              zIndex: 1200,
              maxWidth: 330,
              maxHeight: 210,
              overflowY: "auto",
              background: "rgba(255,255,255,0.97)",
              border: "1px solid #0f172a",
              borderRadius: 6,
              padding: 8,
              boxShadow: "0 4px 16px rgba(15,23,42,0.22)",
              fontSize: "0.74rem",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 4 }}>
              <strong>{expandedItems.length} Co-located Entities (Original: {expandedStackKey})</strong>
              <button type="button" onClick={() => setExpandedStackKey(null)} style={{ border: "none", background: "transparent", cursor: "pointer", fontWeight: 700 }}>✕</button>
            </div>
            {expandedItems.map((it) => (
              <div
                key={it.canonical_entity_id}
                onClick={() => openDrawer(it.canonical_entity_id)}
                style={{
                  padding: "4px 5px",
                  borderTop: "1px solid #e2e8f0",
                  cursor: "pointer",
                  background: selectedEntityId === it.canonical_entity_id ? "#e0f2fe" : "transparent",
                }}
              >
                <span style={{ width: 8, height: 8, borderRadius: "50%", background: PIN_COLOR_MAP[it.pin_category], display: "inline-block", marginRight: 5 }} />
                <strong>{it.entity_name}</strong> ({it.historical_facility_id})
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Synchronized Searchable Inventory (ALL 654 incl. 297 Inventory-Only!) */}
      <div style={{ marginTop: 12 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 6 }}>
          <h4 style={{ margin: 0, fontSize: "0.9rem" }}>
            Synchronized V3 Research Inventory ({filteredEntities.length} total — {displayedPins.length} mapped pins, {inventoryOnlyRows.length} inventory-only)
          </h4>
          <div style={{ display: "flex", gap: 6, alignItems: "center", fontSize: "0.78rem" }}>
            <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Prev</button>
            <span>Page {page} / {totalPages}</span>
            <button type="button" className="btn-secondary" disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </div>
        <div className="table-scroll" style={{ maxHeight: 280, overflowY: "auto" }}>
          <table>
            <thead>
              <tr>
                <th>Facility / Canonical ID</th>
                <th>Entity Name</th>
                <th>Operator</th>
                <th>State / District</th>
                <th>Lifecycle</th>
                <th>Map Status</th>
              </tr>
            </thead>
            <tbody>
              {pagedRows.length === 0 ? (
                <tr><td colSpan={6} style={{ textAlign: "center", color: "#64748b" }}>No records match current filter.</td></tr>
              ) : (
                pagedRows.map((e) => {
                  const hasPin = e.display_lat != null && e.display_lon != null;
                  const isSel = selectedEntityId === e.canonical_entity_id;
                  return (
                    <tr
                      key={e.canonical_entity_id}
                      onClick={() => {
                        if (hasPin) setTargetView({ center: [e.display_lat, e.display_lon], zoom: Math.max(zoom, 11) });
                        openDrawer(e.canonical_entity_id);
                      }}
                      style={{ cursor: "pointer", background: isSel ? "#e0f2fe" : undefined }}
                    >
                      <td><code>{e.historical_facility_id}</code><br /><small>{e.canonical_entity_id}</small></td>
                      <td><strong>{e.entity_name}</strong></td>
                      <td><small>{e.operator_label || "Data unavailable"}</small></td>
                      <td>{e.state_ut}<br /><small>{e.district || "Unavailable"}</small></td>
                      <td><small>{e.national_lifecycle}</small></td>
                      <td>
                        <span
                          className="badge"
                          style={{
                            background: hasPin ? "#dcfce7" : "#f1f5f9",
                            color: hasPin ? "#166534" : "#475569",
                          }}
                        >
                          {e.exact_distance_eligible === 1
                            ? "EXACT PIN"
                            : hasPin
                            ? (e.public_marker === 1 ? "PUBLIC PIN (APPROX)" : "CONTEXT PIN (APPROX)")
                            : "INVENTORY-ONLY (NO COORDS)"}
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

      {/* Complete 6-Tab Scrollable Right-Side Facility Details Drawer */}
      <FacilityDetailDrawer
        detail={drawerDetail}
        loading={drawerLoading}
        error={drawerError}
        onClose={() => { setDrawerDetail(null); setSelectedEntityId(null); }}
        onZoomTo={(lat, lon) => setTargetView({ center: [lat, lon], zoom: 13 })}
      />
    </div>
  );
}

function Kpi({ label, value, sub }) {
  return (
    <div style={{ background: "#f8fafc", border: "1px solid #e2e8f0", borderRadius: 6, padding: "5px 8px" }}>
      <div style={{ fontSize: "0.68rem", color: "#475569" }}>{label}</div>
      <div style={{ fontSize: "1.02rem", fontWeight: 700, color: "#0f172a" }}>{value}</div>
      <div style={{ fontSize: "0.64rem", color: "#64748b" }}>{sub}</div>
    </div>
  );
}
