import React, { useCallback, useEffect, useMemo, useState } from "react";
import { Circle, CircleMarker, MapContainer, TileLayer, Tooltip, useMapEvents } from "react-leaflet";
import { friendlyLifecycle, hasRealValue, InfoTip } from "../utils/plainEnglish.jsx";

const RADII = [5, 10, 25, 50, 100, 250];

function PointPicker({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(Number(e.latlng.lat.toFixed(4)), Number(e.latlng.lng.toFixed(4)));
    },
  });
  return null;
}

function isInsideIndiaBounds(lat, lon) {
  return lat >= 5.0 && lat <= 38.0 && lon >= 67.0 && lon <= 98.0;
}

export default function NearbyFinderPage({ entities = [], onOpenFacility, initialOriginId = "" }) {
  const eligible = useMemo(
    () => entities.filter((e) => e.public_marker === 1 && e.display_lat != null && e.display_lon != null),
    [entities]
  );

  // "facility" | "my-location" | "point"
  const [mode, setMode] = useState("facility");
  const [originId, setOriginId] = useState(initialOriginId || "");
  const [radius, setRadius] = useState(25);
  const [includeCrossState, setIncludeCrossState] = useState(true);
  const [statusFilter, setStatusFilter] = useState("ALL");
  const [companyFilter, setCompanyFilter] = useState("ALL");

  const [pickedPoint, setPickedPoint] = useState([19.11, 73.01]); // Navi Mumbai starting example
  const [userLocation, setUserLocation] = useState(null); // [lat, lon] in memory only — never saved!
  const [geoStatus, setGeoStatus] = useState("idle"); // "idle" | "asking" | "granted" | "denied" | "outside" | "error" | "unsupported"
  const [geoMessage, setGeoMessage] = useState("");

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

  const requestMyLocation = useCallback(() => {
    setMode("my-location");
    setError("");
    setData(null);

    if (typeof navigator === "undefined" || !navigator.geolocation) {
      setGeoStatus("unsupported");
      setGeoMessage("Your browser does not support location sharing. Please click a spot on the map or choose a data center instead.");
      return;
    }

    setGeoStatus("asking");
    setGeoMessage("Waiting for location permission from your browser...");

    navigator.geolocation.getCurrentPosition(
      (pos) => {
        // Round to ~100 m (3 decimal places) for privacy — exact building address is not needed
        const lat = Number(pos.coords.latitude.toFixed(3));
        const lon = Number(pos.coords.longitude.toFixed(3));
        setUserLocation([lat, lon]);
        if (!isInsideIndiaBounds(lat, lon)) {
          setGeoStatus("outside");
          setGeoMessage("Your current location appears to be outside India. Switch to 'Click a map spot' to explore nearby Indian data centers.");
          return;
        }
        setGeoStatus("granted");
        setGeoMessage("Using your approximate location right now to find nearby data centers. It is not saved.");
      },
      (err) => {
        setUserLocation(null);
        if (err.code === 1) {
          setGeoStatus("denied");
          setGeoMessage("Location permission was denied. You can allow it in your browser settings, or use 'Click a map spot' / 'Near a data center' instead.");
        } else if (err.code === 3) {
          setGeoStatus("error");
          setGeoMessage("Location lookup timed out. Please try again or click a spot on the map.");
        } else {
          setGeoStatus("error");
          setGeoMessage("We couldn't determine your location right now. Please click a spot on the map instead.");
        }
      },
      { enableHighAccuracy: false, timeout: 12000, maximumAge: 60000 }
    );
  }, []);

  const clearMyLocation = useCallback(() => {
    setUserLocation(null);
    setGeoStatus("idle");
    setGeoMessage("");
    setData(null);
  }, []);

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
      url = `/api/v7/facilities/${encodeURIComponent(originId)}/nearby?${sp.toString()}`;
    } else if (mode === "my-location") {
      if (!userLocation || !isInsideIndiaBounds(userLocation[0], userLocation[1])) {
        setData(null);
        setLoading(false);
        return;
      }
      const sp = new URLSearchParams({
        lat: String(userLocation[0]),
        lon: String(userLocation[1]),
        radius_km: String(radius),
      });
      if (statusFilter !== "ALL") sp.set("status_group", statusFilter);
      if (companyFilter !== "ALL") sp.set("company", companyFilter);
      url = `/api/v7/india-map/nearby-point?${sp.toString()}`;
    } else {
      const sp = new URLSearchParams({
        lat: String(pickedPoint[0]),
        lon: String(pickedPoint[1]),
        radius_km: String(radius),
      });
      if (statusFilter !== "ALL") sp.set("status_group", statusFilter);
      if (companyFilter !== "ALL") sp.set("company", companyFilter);
      url = `/api/v7/india-map/nearby-point?${sp.toString()}`;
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
  }, [mode, originId, userLocation, pickedPoint, radius, includeCrossState, statusFilter, companyFilter]);

  const originEntity = useMemo(() => {
    if (mode !== "facility") return null;
    return eligible.find((e) => e.canonical_entity_id === originId) || null;
  }, [mode, eligible, originId]);

  const activePoint = mode === "my-location" && userLocation && isInsideIndiaBounds(userLocation[0], userLocation[1])
    ? userLocation
    : mode === "point"
    ? pickedPoint
    : null;

  const mapCenter = activePoint
    ? activePoint
    : originEntity
    ? [originEntity.display_lat, originEntity.display_lon]
    : [19.11, 73.01];

  const results = data?.results || [];

  const resultCoordsMap = useMemo(() => {
    const m = new Map();
    eligible.forEach((e) => m.set(e.canonical_entity_id, [e.display_lat, e.display_lon]));
    return m;
  }, [eligible]);

  const showMapCircle = mode === "facility" || mode === "point" || (mode === "my-location" && activePoint);

  return (
    <div className="card">
      <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center", marginBottom: 12 }}>
        <div>
          <h3 style={{ margin: 0 }}>Nearby Data Centers</h3>
          <p className="muted-meta" style={{ margin: "3px 0 0" }}>
            Find public commercial data centers near your current location, near another data center, or near any spot you click on the map.
          </p>
        </div>
        <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
          <button
            type="button"
            className={mode === "my-location" ? "btn" : "btn-secondary"}
            onClick={requestMyLocation}
          >
            Find near my location
          </button>
          <button
            type="button"
            className={mode === "facility" ? "btn" : "btn-secondary"}
            onClick={() => setMode("facility")}
          >
            Near a data center
          </button>
          <button
            type="button"
            className={mode === "point" ? "btn" : "btn-secondary"}
            onClick={() => setMode("point")}
          >
            Click a map spot
          </button>
        </div>
      </div>

      {/* Clear Location Permission Banner when in "my-location" mode */}
      {mode === "my-location" && (
        <div
          className={
            geoStatus === "granted"
              ? "banner-info"
              : geoStatus === "denied" || geoStatus === "error" || geoStatus === "unsupported" || geoStatus === "outside"
              ? "banner-warn"
              : "banner-info"
          }
          style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 8, marginBottom: 12 }}
        >
          <div style={{ fontSize: "0.86rem" }}>
            {geoStatus === "granted" && userLocation ? (
              <>
                <strong>Location allowed:</strong> Searching near your approximate location (<strong>{userLocation[0]}, {userLocation[1]}</strong>).{" "}
                Your location is rounded for privacy and is <strong>not saved</strong>.
              </>
            ) : (
              geoMessage || "Click 'Allow' when your browser asks for location permission so we can find nearby data centers."
            )}
          </div>
          <div style={{ display: "flex", gap: 6 }}>
            {(geoStatus === "denied" || geoStatus === "error" || geoStatus === "idle") && (
              <button type="button" className="btn" style={{ padding: "4px 10px", fontSize: "0.8rem" }} onClick={requestMyLocation}>
                Try again
              </button>
            )}
            {userLocation && (
              <button type="button" className="btn-secondary" style={{ padding: "4px 10px", fontSize: "0.8rem" }} onClick={clearMyLocation}>
                Clear my location
              </button>
            )}
          </div>
        </div>
      )}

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
        ) : mode === "my-location" ? (
          <div className="subcard" style={{ padding: "8px 10px", fontSize: "0.82rem" }}>
            {userLocation ? (
              <>Your approx. spot: <strong>{userLocation[0]}, {userLocation[1]}</strong><br /><small style={{ color: "#15803d" }}>Rounded for privacy • Not saved</small></>
            ) : (
              <>Waiting for location permission<br /><small style={{ color: "#5b6b7f" }}>Never stored on our server</small></>
            )}
          </div>
        ) : (
          <div className="subcard" style={{ padding: "8px 10px", fontSize: "0.82rem" }}>
            Selected map spot: <strong>{pickedPoint[0]}, {pickedPoint[1]}</strong><br />
            <small style={{ color: "#5b6b7f" }}>Not saved • Click map to move</small>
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
        When two facilities share a city or park area coordinate (shown as &ldquo;Same area (approx.)&rdquo;), it does <strong>not</strong> mean they are inside the same building. Restricted facilities are never shown here.
      </div>

      {error && <div className="banner-err">{error}</div>}

      <div className="grid-2" style={{ alignItems: "start" }}>
        <div style={{ height: 420, borderRadius: 10, overflow: "hidden", border: "1px solid #cbd5e1" }}>
          <MapContainer
            key={`${mode}-${mapCenter[0]}-${mapCenter[1]}-${radius}`}
            center={mapCenter}
            zoom={radius <= 10 ? 11 : radius <= 25 ? 10 : radius <= 50 ? 9 : radius <= 100 ? 8 : 6}
            style={{ height: "100%", width: "100%" }}
          >
            <TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
            {mode === "point" && <PointPicker onPick={(lat, lon) => setPickedPoint([lat, lon])} />}
            {showMapCircle && (
              <>
                <Circle center={mapCenter} radius={radius * 1000} pathOptions={{ color: mode === "my-location" ? "#2563eb" : "#0284c7", fillColor: "#38bdf8", fillOpacity: 0.1, weight: 1.5 }} />
                <CircleMarker
                  center={mapCenter}
                  radius={9}
                  pathOptions={{
                    color: "#ffffff",
                    fillColor: mode === "my-location" ? "#2563eb" : "#f59e0b",
                    fillOpacity: 1,
                    weight: 2.5,
                  }}
                >
                  <Tooltip permanent direction="top" offset={[0, -9]}>
                    {mode === "my-location" ? "You are here (approx.)" : mode === "point" ? "Your selected spot" : (originEntity?.entity_name || "Start")}
                  </Tooltip>
                </CircleMarker>
              </>
            )}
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

        <div>
          <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 8 }}>
            <h4 style={{ margin: 0 }}>
              {loading
                ? "Searching nearby..."
                : mode === "my-location" && !activePoint
                ? "Allow location permission to see nearby results"
                : `${results.length} nearby facilities within ${radius} km`}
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
                {mode === "my-location" && !activePoint ? (
                  <tr>
                    <td colSpan={3} style={{ textAlign: "center", color: "#64748b", padding: 20 }}>
                      Your browser hasn&apos;t shared a location inside India yet. Allow permission above or switch to <strong>Click a map spot</strong>.
                    </td>
                  </tr>
                ) : !loading && results.length === 0 ? (
                  <tr>
                    <td colSpan={3} style={{ textAlign: "center", color: "#64748b", padding: 18 }}>
                      No eligible public facilities found within {radius} km. Try choosing a larger radius (up to 250 km).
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
