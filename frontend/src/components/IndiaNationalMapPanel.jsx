import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import { GeoJSON, MapContainer, Marker, Pane, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";
import FacilityDetailDrawer from "./FacilityDetailDrawer.jsx";
import { friendlyLifecycle, friendlyPrecision, InfoTip } from "../utils/plainEnglish.jsx";

// Simple, easy-to-read pin categories & colors (preserving all 7 authorized categories)
const PIN_CATEGORIES = [
  { key: "operating_commercial", label: "Operating data centers", color: "#16a34a" },
  { key: "operating_other", label: "Government & private facilities", color: "#2563eb" },
  { key: "construction", label: "Under construction", color: "#7c3aed" },
  { key: "proposal", label: "Upcoming / planned projects", color: "#ea580c" },
  { key: "conditional", label: "Possible facilities", color: "#ca8a04" },
  { key: "academic", label: "University & research centers", color: "#0d9488" },
  { key: "context", label: "Other research locations", color: "#64748b" },
];
const PIN_COLOR_MAP = Object.fromEntries(PIN_CATEGORIES.map((c) => [c.key, c.color]));

const PRESET_VIEWS = [
  ["All India", [22.2, 82.0], 5],
  ["Mumbai", [19.09, 72.97], 11],
  ["Hyderabad", [17.42, 78.42], 11],
  ["Bengaluru", [12.97, 77.61], 11],
  ["Chennai", [13.00, 80.22], 11],
  ["Delhi NCR", [28.54, 77.26], 10],
  ["Northeast", [25.8, 92.9], 7],
  ["Islands", [11.65, 92.73], 7],
];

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
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}" viewBox="0 0 24 32" style="filter:drop-shadow(0 2px 3px rgba(15,23,42,0.32));display:block;">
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

function computeSpiderPosition(baseLat, baseLon, idx, total, zoom) {
  if (total <= 1) return [baseLat, baseLon];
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

export default function IndiaNationalMapPanel({ v6Boot, onFindNearby, initialFacilityId = "" }) {
  const [boot, setBoot] = useState(v6Boot || null);
  const [loading, setLoading] = useState(!v6Boot);
  const [error, setError] = useState("");

  const [selectedState, setSelectedState] = useState("ALL");
  const [selectedDistrict, setSelectedDistrict] = useState("ALL");
  const [selectedCity, setSelectedCity] = useState("ALL");
  const [selectedCompany, setSelectedCompany] = useState("ALL");
  const [searchQ, setSearchQ] = useState("");
  const [activeCategories, setActiveCategories] = useState(() => new Set(PIN_CATEGORIES.map((c) => c.key)));
  const [showBoundaries, setShowBoundaries] = useState(true);
  const [fullscreen, setFullscreen] = useState(false);

  const [zoom, setZoom] = useState(5);
  const [targetView, setTargetView] = useState(null);
  const [expandedStackKey, setExpandedStackKey] = useState(null);
  const [selectedEntityId, setSelectedEntityId] = useState(null);

  const [drawerDetail, setDrawerDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");
  const [page, setPage] = useState(1);
  const PAGE_SIZE = 15;
  const boundaryKeyRef = useRef(0);

  useEffect(() => {
    if (v6Boot) {
      setBoot(v6Boot);
      setLoading(false);
      return;
    }
    const ctrl = new AbortController();
    setLoading(true);
    setError("");
    fetch("/api/v8/india-map/bootstrap", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error("Could not load map locations.");
        return r.json();
      })
      .then(setBoot)
      .catch((e) => {
        if (e.name !== "AbortError") setError("We couldn't load the India map right now. Please try refreshing.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [v6Boot]);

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
      const r = await fetch(`/api/v8/india-map/facilities/${encodeURIComponent(entityId)}`);
      if (!r.ok) throw new Error("Could not load details.");
      setDrawerDetail(await r.json());
    } catch {
      setDrawerError("We couldn't load details for this location.");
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

  const companiesList = useMemo(() => {
    const names = new Set();
    allEntities.forEach((e) => {
      const raw = (e.operator_label || "").trim();
      if (!raw || raw.length < 2) return;
      // Exclude stray numeric capacity strings or street-address labels from the company dropdown
      if (/^[\d.,\s%-]+$/.test(raw)) return;
      if (/^\d+(st|nd|rd|th)\s+floor\b/i.test(raw)) return;
      if (/^(null|none|n\/a|unavailable|unknown|tbd)$/i.test(raw)) return;
      names.add(raw);
    });
    return Array.from(names).sort((a, b) => a.localeCompare(b));
  }, [allEntities]);

  const selectedBoundaryFeature = useMemo(() => {
    if (selectedState === "ALL" || !boot?.boundaries?.features) return null;
    return boot.boundaries.features.find((f) => f.properties?.jurisdiction_id === selectedState) || null;
  }, [boot, selectedState]);

  const citiesList = useMemo(() => {
    const s = new Set();
    allEntities.forEach((e) => {
      if (selectedState !== "ALL" && e.jurisdiction_id !== selectedState) return;
      const c = (e.web_place || e.district || "").trim();
      if (c && c.length <= 45) s.add(c);
    });
    return Array.from(s).sort((a, b) => a.localeCompare(b));
  }, [allEntities, selectedState]);

  const filteredEntities = useMemo(() => {
    const ql = searchQ.trim().toLowerCase();
    return allEntities.filter((e) => {
      if (selectedState !== "ALL" && e.jurisdiction_id !== selectedState) return false;
      if (selectedDistrict !== "ALL" && (e.district || "").toLowerCase() !== selectedDistrict.toLowerCase()) return false;
      if (selectedCity !== "ALL" && ((e.web_place || e.district || "").trim().toLowerCase() !== selectedCity.toLowerCase())) return false;
      if (selectedCompany !== "ALL" && (e.operator_label || "").trim() !== selectedCompany) return false;
      if (e.display_lat != null && !activeCategories.has(e.pin_category)) return false;
      if (ql) {
        const hay = `${e.entity_name} ${e.operator_label || ""} ${e.state_ut} ${e.district || ""} ${e.canonical_entity_id} ${e.historical_facility_id}`.toLowerCase();
        if (!hay.includes(ql)) return false;
      }
      return true;
    });
  }, [allEntities, selectedState, selectedDistrict, selectedCity, selectedCompany, activeCategories, searchQ]);

  const displayedPins = useMemo(
    () => filteredEntities.filter((e) => e.display_lat != null && e.display_lon != null),
    [filteredEntities]
  );

  const inventoryOnlyRows = useMemo(
    () => filteredEntities.filter((e) => e.display_lat == null || e.display_lon == null),
    [filteredEntities]
  );

  // Simple separated counts (matching Home page totals cleanly — never mixing operating with other records!)
  const simpleCounts = useMemo(() => {
    const operatingAll = filteredEntities.filter((e) => e.pin_category === "operating_commercial" || e.pin_category === "operating_other").length;
    const operatingMapped = displayedPins.filter((e) => e.pin_category === "operating_commercial" || e.pin_category === "operating_other").length;
    const upcoming = filteredEntities.filter((e) => e.pin_category === "construction" || e.pin_category === "proposal").length;
    const academic = filteredEntities.filter((e) => e.pin_category === "academic").length;
    const otherTotal = Math.max(0, filteredEntities.length - operatingAll - upcoming - academic);
    return { operatingAll, operatingMapped, upcoming, academic, otherTotal };
  }, [filteredEntities, displayedPins]);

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

  const resetAll = () => {
    setSelectedState("ALL");
    setSelectedDistrict("ALL");
    setSelectedCity("ALL");
    setSelectedCompany("ALL");
    setSearchQ("");
    setExpandedStackKey(null);
    setPage(1);
    setActiveCategories(new Set(PIN_CATEGORIES.map((c) => c.key)));
    boundaryKeyRef.current += 1;
    setTargetView({ center: [22.2, 82.0], zoom: 5 });
  };

  const panelStyle = fullscreen
    ? { position: "fixed", inset: 0, zIndex: 2000, background: "#fff", padding: 14, overflowY: "auto" }
    : { marginBottom: 16 };

  return (
    <div className={fullscreen ? "" : "card"} style={panelStyle}>
      {/* Friendly Header */}
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "flex-start", marginBottom: 12 }}>
        <div>
          <h3 style={{ margin: 0, fontSize: "1.2rem" }}>India Data Center Map</h3>
          <p className="muted-meta" style={{ margin: "3px 0 0" }}>
            Click any pin to see what we know about its size, electricity, water, and owner.
            When several sites share the same area, click the pin to spread them out.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button type="button" className="btn-secondary" onClick={resetAll}>Reset view</button>
          <button type="button" className="btn-secondary" onClick={() => setFullscreen((f) => !f)}>
            {fullscreen ? "Exit full screen" : "Full screen"}
          </button>
        </div>
      </div>

      {error && <div className="banner-err" role="alert">{error}</div>}
      {loading && <p className="muted-meta">Loading India map locations...</p>}

      {/* Simple Separated Summary Counts */}
      {summary && (
        <div className="grid-4" style={{ marginBottom: 14 }}>
          <div className="kpi kpi-green">
            <div className="label">Operating Data Centers</div>
            <div className="val">{simpleCounts.operatingAll}</div>
            <div className="kpi-sub">{simpleCounts.operatingMapped} shown with a map pin</div>
          </div>
          <div className="kpi kpi-orange">
            <div className="label">Upcoming Projects</div>
            <div className="val">{simpleCounts.upcoming}</div>
            <div className="kpi-sub">Under construction or planned</div>
          </div>
          <div className="kpi kpi-teal">
            <div className="label">University &amp; Research</div>
            <div className="val">{simpleCounts.academic}</div>
            <div className="kpi-sub">Academic computing centers</div>
          </div>
          <div className="kpi">
            <div className="label">Other Records <InfoTip customText="Includes possible facilities, cloud region references, and background entries." /></div>
            <div className="val">{simpleCounts.otherTotal}</div>
            <div className="kpi-sub">{inventoryOnlyRows.length} total items have no map pin</div>
          </div>
        </div>
      )}

      {/* Easy State, District, Company & Search Filters */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(185px, 1fr))", gap: 9, marginBottom: 10 }}>
        <select className="input" value={selectedState} onChange={(e) => handleSelectState(e.target.value)} aria-label="Filter by state">
          <option value="ALL">All states &amp; UTs (36)</option>
          {statesList.map((s) => (
            <option key={s.jurisdiction_id} value={s.jurisdiction_id}>
              {s.state_ut}
            </option>
          ))}
        </select>

        <select className="input" value={selectedDistrict} onChange={(e) => { setSelectedDistrict(e.target.value); setPage(1); }} aria-label="Filter by district">
          <option value="ALL">All districts</option>
          {stateDistricts.map((d) => (
            <option key={d.district_key} value={d.district}>
              {d.district}
            </option>
          ))}
        </select>

        <select className="input" value={selectedCity} onChange={(e) => { setSelectedCity(e.target.value); setPage(1); }} aria-label="Filter by city">
          <option value="ALL">All cities / areas</option>
          {citiesList.map((city) => (
            <option key={city} value={city}>{city}</option>
          ))}
        </select>

        <select className="input" value={selectedCompany} onChange={(e) => { setSelectedCompany(e.target.value); setPage(1); }} aria-label="Filter by company">
          <option value="ALL">All companies &amp; owners</option>
          {companiesList.map((name) => (
            <option key={name} value={name}>{name}</option>
          ))}
        </select>

        <input
          className="input"
          placeholder="Search name, city, or company"
          value={searchQ}
          onChange={(e) => { setSearchQ(e.target.value); setPage(1); }}
        />
      </div>

      {/* Clear Color Legend (click to show/hide) */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10, alignItems: "center" }}>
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
                gap: 6,
                padding: "4px 10px",
                borderRadius: 999,
                fontSize: "0.78rem",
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

      {/* Quick City Buttons */}
      <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 10, alignItems: "center" }}>
        <span style={{ fontSize: "0.78rem", color: "#5b6b7f", marginRight: 2 }}>Jump to:</span>
        {PRESET_VIEWS.map(([lbl, center, z]) => (
          <button
            key={lbl}
            type="button"
            className="btn-secondary"
            style={{ padding: "4px 10px", fontSize: "0.78rem" }}
            onClick={() => setTargetView({ center, zoom: z })}
          >
            {lbl}
          </button>
        ))}
        <label style={{ fontSize: "0.8rem", display: "inline-flex", alignItems: "center", gap: 5, marginLeft: "auto" }}>
          <input type="checkbox" checked={showBoundaries} onChange={(e) => setShowBoundaries(e.target.checked)} />
          Show state borders
        </label>
      </div>

      {/* Interactive Individual-Pin Map */}
      <div style={{ height: fullscreen ? "68vh" : 520, borderRadius: 10, overflow: "hidden", border: "1px solid #cbd5e1", position: "relative" }}>
        <MapContainer center={[22.2, 82.0]} zoom={5} style={{ height: "100%", width: "100%" }}>
          <TileLayer
            attribution="&copy; OpenStreetMap contributors | Borders: geoBoundaries"
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <MapViewportController targetView={targetView} fitFeature={selectedBoundaryFeature} onZoom={setZoom} />
          <MapSizeInvalidator trigger={`${fullscreen}-${selectedEntityId}`} />

          <Pane name="indiaBoundariesV2" style={{ zIndex: 310 }}>
            {showBoundaries && boot?.boundaries && (
              <GeoJSON
                key={`bnd-v3-${selectedState}-${boundaryKeyRef.current}`}
                data={boot.boundaries}
                style={(feat) => {
                  const isSel = selectedState !== "ALL" && feat.properties?.jurisdiction_id === selectedState;
                  return {
                    color: isSel ? "#142c4c" : "#64748b",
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

          <Pane name="spiderLegs" style={{ zIndex: 550 }}>
            {expandedStackKey &&
              expandedItems.map((item, idx) => {
                const pos = computeSpiderPosition(item.display_lat, item.display_lon, idx, expandedItems.length, zoom);
                return (
                  <Polyline
                    key={`leg-${item.canonical_entity_id}`}
                    positions={[[item.display_lat, item.display_lon], pos]}
                    pathOptions={{ color: "#334155", weight: 1.3, dashArray: "3 3", opacity: 0.85 }}
                  />
                );
              })}
          </Pane>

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
                      if (isStacked && !isExpanded) setExpandedStackKey(e.coord_group_key);
                      setTargetView({ center: pos, zoom: Math.max(zoom, isStacked ? 12 : 10) });
                      openDrawer(e.canonical_entity_id);
                    },
                  }}
                >
                  <Tooltip direction="top" offset={[0, -24]} opacity={0.96}>
                    <div style={{ fontSize: "0.78rem", lineHeight: 1.35 }}>
                      <strong>{e.entity_name}</strong><br />
                      {e.district ? `${e.district}, ` : ""}{e.state_ut}<br />
                      <span>{friendlyLifecycle(e.national_lifecycle)}</span><br />
                      <em style={{ color: "#475569" }}>{friendlyPrecision(e.precision_class)}</em>
                      {isStacked && !isExpanded && <div style={{ color: "#b45309", fontWeight: 600 }}>Click to see {group.length} locations here</div>}
                    </div>
                  </Tooltip>
                </Marker>
              );
            })}
          </Pane>
        </MapContainer>

        {expandedStackKey && expandedItems.length > 1 && (
          <div
            style={{
              position: "absolute",
              bottom: 12,
              left: 12,
              zIndex: 1200,
              maxWidth: 330,
              maxHeight: 220,
              overflowY: "auto",
              background: "rgba(255,255,255,0.97)",
              border: "1px solid #cbd5e1",
              borderRadius: 10,
              padding: 10,
              boxShadow: "0 6px 18px rgba(15,23,42,0.18)",
              fontSize: "0.8rem",
            }}
          >
            <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 6 }}>
              <strong>{expandedItems.length} locations in this area</strong>
              <button type="button" onClick={() => setExpandedStackKey(null)} style={{ border: "none", background: "transparent", cursor: "pointer", fontWeight: 700 }}>✕</button>
            </div>
            {expandedItems.map((it) => (
              <div
                key={it.canonical_entity_id}
                onClick={() => openDrawer(it.canonical_entity_id)}
                style={{
                  padding: "6px 6px",
                  borderTop: "1px solid #eef2f6",
                  cursor: "pointer",
                  borderRadius: 5,
                  background: selectedEntityId === it.canonical_entity_id ? "#e0f2fe" : "transparent",
                }}
              >
                <span style={{ width: 8, height: 8, borderRadius: "50%", background: PIN_COLOR_MAP[it.pin_category], display: "inline-block", marginRight: 6 }} />
                <strong>{it.entity_name}</strong>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Note about approximate locations */}
      <p className="muted-footnote" style={{ marginTop: 8 }}>
        Most map pins show the <strong>approximate city, park, or district area</strong> based on public sources. Exact building locations are only used when verified publicly.
      </p>

      {/* Clean Searchable List */}
      <div style={{ marginTop: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 8 }}>
          <h4 style={{ margin: 0 }}>
            Matching locations ({filteredEntities.length})
          </h4>
          <div style={{ display: "flex", gap: 8, alignItems: "center", fontSize: "0.82rem" }}>
            <button type="button" className="btn-secondary" style={{ padding: "4px 10px" }} disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>Previous</button>
            <span>Page {page} of {totalPages}</span>
            <button type="button" className="btn-secondary" style={{ padding: "4px 10px" }} disabled={page >= totalPages} onClick={() => setPage((p) => p + 1)}>Next</button>
          </div>
        </div>
        <div className="table-scroll" style={{ maxHeight: 300 }}>
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Owner / Company</th>
                <th>Location</th>
                <th>Status</th>
                <th>Map Pin</th>
              </tr>
            </thead>
            <tbody>
              {pagedRows.length === 0 ? (
                <tr><td colSpan={5} style={{ textAlign: "center", color: "#64748b", padding: 16 }}>No matching locations found. Try clearing your filters.</td></tr>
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
                      className={isSel ? "row-selected" : "row-clickable"}
                    >
                      <td><strong>{e.entity_name}</strong></td>
                      <td>{e.operator_label || <span style={{ color: "#64748b" }}>Not publicly available</span>}</td>
                      <td>{e.district ? `${e.district}, ` : ""}{e.state_ut}</td>
                      <td>{friendlyLifecycle(e.national_lifecycle)}</td>
                      <td>
                        <span className={hasPin ? "pe-pill pe-pill-ok" : "pe-pill pe-pill-muted"}>
                          {e.exact_distance_eligible === 1
                            ? "Exact location"
                            : hasPin
                            ? "Approximate area"
                            : "No map pin"}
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

      {/* Expandable Research Details (keeps ALL technical stats & 14-domain completeness accessible!) */}
      {summary && (
        <details className="adv-details" style={{ marginTop: 16 }}>
          <summary>Research Details &amp; Data Coverage Statistics</summary>
          <p className="muted-footnote" style={{ marginTop: 0 }}>
            These technical figures show how complete our underlying research records are across India.
          </p>
          <div className="grid-4" style={{ marginBottom: 12 }}>
            <div className="subcard"><strong>{summary.total_records}</strong> total records ({summary.inventory_only_records} without map pin)</div>
            <div className="subcard"><strong>{summary.displayed_locations_total}</strong> mapped ({summary.public_facility_markers} public, {summary.research_context_markers} context)</div>
            <div className="subcard"><strong>{summary.distinct_coordinate_positions}</strong> distinct map spots ({summary.overlapping_coordinate_groups} shared areas)</div>
            <div className="subcard"><strong>{summary.nearby_unique_pairs?.toLocaleString()}</strong> unique nearby pairs (≤250 km)</div>
            <div className="subcard"><strong>{summary.states_and_uts}</strong> states/UTs • <strong>{summary.revenue_districts}</strong> districts</div>
            <div className="subcard"><strong>{summary.verified_operational_it_facilities ?? "—"}</strong> reconciled op. IT sites ({summary.verified_operational_it_mw != null ? `${Number(summary.verified_operational_it_mw).toLocaleString()} MW` : "—"} vs raw V8 {summary.raw_v8_operational_it_mw != null ? `${Number(summary.raw_v8_operational_it_mw).toLocaleString()} MW` : "—"})</div>
            <div className="subcard"><strong>{summary.total_quarantined_mw != null ? `${Number(summary.total_quarantined_mw).toLocaleString()} MW` : "—"}</strong> quarantined (V1.1 + Recovery V1) • <strong>{summary.verified_planned_uc_projects ?? "—"}</strong> planned ({summary.verified_planned_uc_mw != null ? `${Number(summary.verified_planned_uc_mw).toLocaleString()} MW` : "—"})</div>
            <div className="subcard"><strong>{summary.era5_hourly_hubs_count ?? 0}</strong> ERA5 hourly hubs (2025) • <strong>{summary.synthetic_monthly_hubs_count ?? 0}</strong> synthetic monthly hubs</div>
            <div className="subcard"><strong>{summary.cgwb_2025_recovered ?? 0}</strong> CGWB 2025 district updates</div>
          </div>
          {summary.per_model_eligibility && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 12 }}>
              <strong style={{ fontSize: "0.78rem", color: "#334155", marginRight: 4, alignSelf: "center" }}>Eligible facilities by model:</strong>
              {Object.entries(summary.per_model_eligibility).map(([k, cnt]) => (
                <span key={k} className="pe-pill pe-pill-info" style={{ fontSize: "0.74rem" }}>
                  {k.replace("_", " ")}: <strong>{cnt}</strong>
                </span>
              ))}
            </div>
          )}
          {boot?.domain_completeness_summary && (
            <div className="table-scroll" style={{ maxHeight: 280 }}>
              <table style={{ fontSize: "0.78rem" }}>
                <thead>
                  <tr>
                    <th>Topic</th>
                    <th>Applies To</th>
                    <th>Information Available</th>
                    <th>Company/Regional Only</th>
                    <th>Not Public</th>
                    <th>Restricted</th>
                    <th>Coverage</th>
                  </tr>
                </thead>
                <tbody>
                  {boot.domain_completeness_summary.map((d) => (
                    <tr key={d.parameter_id}>
                      <td><strong>{d.parameter_name}</strong></td>
                      <td>{d.applicable_facility_population}</td>
                      <td>{d.final_disclosed_facility_count}</td>
                      <td>{d.context_only_count}</td>
                      <td>{d.remaining_unavailable_count}</td>
                      <td>{d.withheld_sensitive_count}</td>
                      <td><strong>{d.post_v3_completeness_pct}%</strong></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </details>
      )}

      <FacilityDetailDrawer
        detail={drawerDetail}
        loading={drawerLoading}
        error={drawerError}
        onClose={() => { setDrawerDetail(null); setSelectedEntityId(null); }}
        onZoomTo={(lat, lon) => setTargetView({ center: [lat, lon], zoom: 13 })}
        onFindNearby={onFindNearby}
      />
    </div>
  );
}
