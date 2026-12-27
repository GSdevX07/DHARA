import React, { useEffect, useMemo, useState } from "react";
import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip, useMapEvents } from "react-leaflet";
import { friendlyLifecycle, friendlyPrecision, hasRealValue, InfoTip } from "../utils/plainEnglish.jsx";

const RADII = [5, 10, 25, 50, 100, 250];

function PointPicker({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(Number(e.latlng.lat.toFixed(4)), Number(e.latlng.lng.toFixed(4)));
    },
  });
  return null;
}

export default function NearbyFinderPage({ entities = [], onOpenFacility, initialOriginId = "" }) {
  const eligible = useMemo(
    () => entities.filter((e) => e.public_marker === 1 && e.display_lat != null && e.display_lon != null),
    [entities]
  );

  const [mode, setMode] = useState("facility"); // "facility" | "point"
  const [originId, setOriginId] = useState(initialOriginId || "");
  const [radius, setRadius] = useState(25);
  const [includeCrossState, setIncludeCrossState] = useState(true);
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [companyFilter, setCompanyFilter] = useState("ALL");

  const [pickedPoint, setPickedPoint] = useState([19.11, 73.01]); // Navi Mumbai starting example
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    if (initialOriginId) {
      setOriginId(initialOriginId);
      setMode("facility");
    } else if (!originId && eligible.length > 0) {
      const def = eligible.find((e) => e.canonical_entity_id === "NAT-DC-0412") || eligible[0];
      setOriginId(def.canonical_entity_id);
    }
  }, [initialOriginId, eligible, originId]);

  const companies = useMemo(() => {
    const s = new Set();
    eligible.forEach((e) => {
      const v = (e.operator_label || "").trim();
      if (v && !/^[\d.,\s%-]+$/.test(v) && !/^\d+(st|nd|rd|th)\s+floor\b/i.test(v)) s.add(v);
    });
    return Array.from(s).sort((a, b) => a.localeCompare(b));
  }, [eligible]);

  useEffect(() => {
    const ctrl = new AbortController();
    let url = "";
    if (mode === "facility") {
      if (!originId) return;
      const sp = new URLSearchParams({
        radius_km: String(radius),
        include_cross_state: String(includeCrossState),
      });
      if (statusFilter !== "ALL") sp.set("status_group", statusFilter);
      if (companyFilter !== "ALL") sp.set("company", companyFilter);
      url = `/api/v6/facilities/${encodeURIComponent(originId)}/nearby?${sp.toString()}`;
    } else {
      const sp = new URLSearchParams({
        lat: String(pickedPoint[0]),
        lon: String(pickedPoint[1]),
        radius_km: String(radius),
      });
      if (statusFilter !== "ALL") sp.set("status_group", statusFilter);
      if (companyFilter !== "ALL") sp.set("company", companyFilter);
      url = `/api/v6/india-map/nearby-point?${sp.toString()}`;
    }
    setLoading(true);
    setError("");
    fetch(url, { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error("Unable to load nearby facilities.");
        return r.json();
      })
      .then(setData)
      .catch((e) => {
        if (e.name !== "AbortError") setError("We couldn't load nearby facilities right now.");
      })
      .finally(() => {
        if (!ctrl.signal.aborted) setLoading(false);
      });
    return () => ctrl.abort();
  }, [mode, originId, pickedPoint, radius, includeCrossState, statusFilter, companyFilter]);

  const originEntity = useMemo(() => {
    if (mode === "point") return null;
    return eligible.find((e) => e.canonical_entity_id === originId) || null;
  }, [mode, eligible, originId]);

  const mapCenter = mode === "point"
    ? pickedPoint
    : originEntity
    ? [originEntity.display_lat, originEntity.display_lon]
    : [19.11, 73.01];

  const results = data?.results || [];

  const resultCoordsMap = useMemo(() => {
    const m = new Map();
    eligible.forEach((e) => m.set(e.canonical_entity_id, [e.display_lat, e.display_lon]));
    return m;
  }, [eligible]);

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 10 }}>
        <div>
          <h3 style={{ margin: 0 }}>Nearby Data Centers</h3>
          <p className="muted-meta" style={{ margin: "3px 0 0" }}>
            Discover public commercial data centers near another facility — or click any spot on the map to explore what is nearby.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8 }}>
          <button type="button" className={mode === "facility" ? "btn" : "btn-secondary"} onClick={() => setMode("facility")}>
            Near a data center
          </button>
          <button type="button" className={mode === "point" ? "btn" : "btn-secondary"} onClick={() => setMode("point")}>
            Click a map spot
          </button>
        </div>
      </div>

      {/* Controls */}
      <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(195px, 1fr))", gap: 9, marginBottom: 10 }}>
        {mode === "facility" ? (
          <select className="input" value={originId} onChange={(e) => setOriginId(e.target.value)} aria-label="Choose starting data center">
            {eligible.map((e) => (
              <option key={e.canonical_entity_id} value={e.canonical_entity_id}>
                {e.entity_name} ({e.state_ut})
              </option>
            ))}
          </select>
        ) : (
          <div className="subcard" style={{ padding: "8px 10px", fontSize: "0.82rem" }}>
            Selected map spot: <strong>{pickedPoint[0]}, {pickedPoint[1]}</strong><br />
            <small style={{ color: "#5b6b7f" }}>Not saved anywhere • Click map to move</small>
          </div>
        )}

        <select className="input" value={radius} onChange={(e) => setRadius(Number(e.target.value))} aria-label="Search radius">
          {RADII.map((r) => (
            <option key={r} value={r}>Within {r} km</option>
          ))}
        </select>

        <select className="input" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)} aria-label="Operating status filter">
          <option value="ALL">All statuses</option>
          <option value="operating">Operating</option>
          <option value="construction">Under construction</option>
          <option value="proposed">Proposed / planned</option>
        </select>

        <select className="input" value={companyFilter} onChange={(e) => setCompanyFilter(e.target.value)} aria-label="Company filter">
          <option value="ALL">All companies</option>
          {companies.map((c) => <option key={c} value={c}>{c}</option>)}
        </select>
      </div>

      {mode === "facility" && (
        <label style={{ fontSize: "0.84rem", display: "inline-flex", alignItems: "center", gap: 6, marginBottom: 10 }}>
          <input type="checkbox" checked={includeCrossState} onChange={(e) => setIncludeCrossState(e.target.checked)} />
          Include nearby facilities in neighboring states
        </label>
      )}

      <div className="banner-info" style={{ fontSize: "0.83rem", marginBottom: 12 }}>
        <strong>Good to know:</strong> Distances are <strong>approximate straight-line distances</strong>, not road driving distances.
        When two facilities share a city or park area coordinate (shown as &ldquo;Shared area&rdquo;), it does <strong>not</strong> mean they are inside the same building. Restricted facilities are never shown here.
      </div>

      {error && <div className="banner-err">{error}</div>}

      <div className="grid-2" style={{ alignItems: "start" }}>
        {/* Interactive Radius Map */}
        <div style={{ height: 420, borderRadius: 10, overflow: "hidden", border: "1px solid #cbd5e1" }}>
          <MapContainer key={`${mode}-${mapCenter[0]}-${mapCenter[1]}-${radius}`} center={mapCenter} zoom={radius <= 10 ? 11 : radius <= 25 ? 10 : radius <= 50 ? 9 : radius <= 100 ? 8 : 6} style={{ height: "100%", width: "100%" }}>
            <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
            {mode === "point" && <PointPicker onPick={(lat, lon) => setPickedPoint([lat, lon])} />}
            <Circle center={mapCenter} radius={radius * 1000} pathOptions={{ color: "#0284c7", fillColor: "#38bdf8", fillOpacity: 0.1, weight: 1.5 }} />
            <CircleMarker center={mapCenter} radius={8} pathOptions={{ color: "#0f172a", fillColor: "#f59e0b", fillOpacity: 0.95, weight: 2 }}>
              <Tooltip permanent direction="top" offset={[0, -8]}>
                {mode === "point" ? "Your selected spot" : (originEntity?.entity_name || "Start")}
              </Tooltip>
            </CircleMarker>
            {results.map((r) => {
              const coord = resultCoordsMap.get(r.nearby_facility_id);
              if (!coord) return null;
              return (
                <CircleMarker
                  key={r.nearby_facility_id}
                  center={coord}
                  radius={6}
                  pathOptions={{ color: "#15803d", fillColor: "#22c55e", fillOpacity: 0.9, weight: 1.5 }}
                  eventHandlers={{ click: () => onOpenFacility && onOpenFacility(r.nearby_facility_id) }}
                >
                  <Tooltip direction="top" offset={[0, -6]}>
                    <strong>{r.nearby_facility_name}</strong><br />
                    {r.shared_generalized_coords_flag ? "Shared area coordinate" : `~${r.distance_km} km away`}
                  </Tooltip>
                </CircleMarker>
              );
            })}
          </MapContainer>
        </div>

        {/* Results Table */}
        <div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <h4 style={{ margin: 0 }}>
              {loading ? "Searching..." : `${results.length} nearby facilities within ${radius} km`}
            </h4>
          </div>
          <div className="table-scroll" style={{ maxHeight: 388 }}>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>Data center</th>
                  <th>Status &amp; capacity</th>
                  <th>Approx. distance <InfoTip customText="Straight-line geodesic estimate between public area coordinates, not driving distance." /></th>
                </tr>
              </thead>
              <tbody>
                {!loading && results.length === 0 ? (
                  <tr>
                    <td colSpan={3} style={{ textAlign: "center", color: "#64748b", padding: 18 }}>
                      No eligible public facilities found within {radius} km. Try choosing a larger radius.
                    </td>
                  </tr>
                ) : (
                  results.map((r) => (
                    <tr
                      key={r.nearby_facility_id}
                      className="row-clickable"
                      onClick={() => onOpenFacility && onOpenFacility(r.nearby_facility_id)}
                    >
                      <td>
                        <strong>{r.nearby_facility_name}</strong><br />
                        <small style={{ color: "#5b6b7f" }}>{r.nearby_operator || "Company not listed"} • {r.nearby_district ? `${r.nearby_district}, ` : ""}{r.nearby_state_ut}</small>
                      </td>
                      <td>
                        <span>{friendlyLifecycle(r.nearby_operational_status)}</span><br />
                        <small style={{ color: "#475569" }}>
                          {hasRealValue(r.nearby_available_it_capacity) ? r.nearby_available_it_capacity : "Capacity not publicly available"}
                        </small>
                      </td>
                      <td style={{ whiteSpace: "nowrap" }}>
                        {r.shared_generalized_coords_flag ? (
                          <span className="pe-pill pe-pill-warn">Same area (approx.)</span>
                        ) : (
                          <strong>~{Number(r.distance_km).toFixed(1)} km</strong>
                        )}
                        {r.is_cross_state ? <div style={{ fontSize: "0.7rem", color: "#0369a1", marginTop: 2 }}>Other state</div> : null}
                        {!r.is_cross_state && r.is_cross_district ? <div style={{ fontSize: "0.7rem", color: "#5b6b7f", marginTop: 2 }}>Other district</div> : null}
                      </td>
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      </div>
    </div>
  );
}
