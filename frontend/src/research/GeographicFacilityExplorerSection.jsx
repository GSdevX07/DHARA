import React, { useEffect, useMemo, useRef, useState } from "react";
import { MapContainer, TileLayer, CircleMarker, Popup } from "react-leaflet";
import { researchApi } from "./researchApi";
import {
  LoadingState,
  ErrorRetryBox,
  StaleDataWarning,
  EmptyState,
  GovernanceBanner,
  PaginationControls,
  StatusBadge,
  formatNullableNumber,
  formatCoordinate,
  classifyNumericDisplay,
} from "./ResearchCommon";

const INITIAL_FILTERS = {
  country: "",
  state_ut: "",
  operational_status: "",
  master_segment: "",
  evidence_grade: "",
  coordinate_precision: "",
  has_coordinates: "",
  rooftop_verified_only: false,
  company_id: "",
  search: "",
  sort_by: "facility_id",
  sort_order: "asc",
  page: 1,
  page_size: 25,
};

async function fetchAllMatchingCoordinateIds(filters, signal) {
  const baseParams = {
    country: filters.country || undefined,
    state_ut: filters.state_ut.trim() || undefined,
    operational_status: filters.operational_status || undefined,
    master_segment: filters.master_segment || undefined,
    evidence_grade: filters.evidence_grade || undefined,
    coordinate_precision: filters.coordinate_precision || undefined,
    has_coordinates: "true",
    rooftop_verified_only: filters.rooftop_verified_only ? true : undefined,
    company_id: filters.company_id || undefined,
    search: filters.search.trim() || undefined,
    sort_by: "facility_id",
    sort_order: "asc",
    page_size: 200,
  };

  const first = await researchApi.listFacilities({ ...baseParams, page: 1 }, { signal });
  const ids = new Set((first.items || []).map((r) => r.facility_id));
  const totalPages = first.pagination?.total_pages || 1;
  for (let p = 2; p <= totalPages; p += 1) {
    const next = await researchApi.listFacilities({ ...baseParams, page: p }, { signal });
    for (const r of next.items || []) {
      ids.add(r.facility_id);
    }
  }
  return ids;
}

export default function GeographicFacilityExplorerSection({ onSelectFacility, onSelectCompany }) {
  const [filters, setFilters] = useState(INITIAL_FILTERS);
  const [facilitiesResp, setFacilitiesResp] = useState(null);
  const [mapGeo, setMapGeo] = useState(null);
  const [matchingCoordIds, setMatchingCoordIds] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const mainReqSeq = useRef(0);

  // Operator dropdown state (with explicit error/retry, never swallowed)
  const [companies, setCompanies] = useState([]);
  const [companiesError, setCompaniesError] = useState(null);
  const [compReloadKey, setCompReloadKey] = useState(0);
  const compSeq = useRef(0);

  // Jurisdictions table state (with explicit loading, error, stale & retry)
  const [jurisResp, setJurisResp] = useState(null);
  const [jurCountry, setJurCountry] = useState("");
  const [jurLoading, setJurLoading] = useState(true);
  const [jurError, setJurError] = useState(null);
  const [jurReloadKey, setJurReloadKey] = useState(0);
  const jurSeq = useRef(0);

  // Load canonical companies list for operator filter
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++compSeq.current;
    setCompaniesError(null);
    researchApi
      .listCompanies({ page_size: 100, sort_by: "canonical_company_name", sort_order: "asc" }, { signal: ctrl.signal })
      .then((res) => {
        if (mySeq !== compSeq.current) return;
        setCompanies(res.items || []);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === compSeq.current) {
          setCompaniesError(err);
        }
      });
    return () => ctrl.abort();
  }, [compReloadKey]);

  // Synchronized facilities table + map GeoJSON + full matching ID intersection
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++mainReqSeq.current;
    setLoading(true);
    setError(null);

    const listParams = {
      country: filters.country || undefined,
      state_ut: filters.state_ut.trim() || undefined,
      operational_status: filters.operational_status || undefined,
      master_segment: filters.master_segment || undefined,
      evidence_grade: filters.evidence_grade || undefined,
      coordinate_precision: filters.coordinate_precision || undefined,
      has_coordinates: filters.has_coordinates || undefined,
      rooftop_verified_only: filters.rooftop_verified_only ? true : undefined,
      company_id: filters.company_id || undefined,
      search: filters.search.trim() || undefined,
      sort_by: filters.sort_by,
      sort_order: filters.sort_order,
      page: filters.page,
      page_size: filters.page_size,
    };

    const mapParams = {
      country: filters.country || undefined,
      master_segment: filters.master_segment || undefined,
      rooftop_verified_only: filters.rooftop_verified_only ? true : undefined,
      company_id: filters.company_id || undefined,
    };

    const hasMapExcludedFilters = Boolean(
      filters.state_ut.trim() ||
        filters.operational_status ||
        filters.evidence_grade ||
        filters.coordinate_precision ||
        filters.search.trim()
    );

    const coordSyncPromise =
      filters.has_coordinates === "false"
        ? Promise.resolve(new Set())
        : hasMapExcludedFilters
        ? fetchAllMatchingCoordinateIds(filters, ctrl.signal)
        : Promise.resolve(null);

    Promise.all([
      researchApi.listFacilities(listParams, { signal: ctrl.signal }),
      researchApi.getMapFacilities(mapParams, { signal: ctrl.signal }),
      coordSyncPromise,
    ])
      .then(([facData, geoData, idSet]) => {
        if (mySeq !== mainReqSeq.current) return;
        setFacilitiesResp(facData);
        setMapGeo(geoData);
        setMatchingCoordIds(idSet);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === mainReqSeq.current) {
          setError(err);
          setLoading(false);
        }
      });

    return () => ctrl.abort();
  }, [filters, reloadKey]);

  // Jurisdiction summary table with explicit loading/error/stale handling
  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++jurSeq.current;
    setJurLoading(true);
    setJurError(null);
    researchApi
      .getMapJurisdictions(jurCountry ? { country: jurCountry } : {}, { signal: ctrl.signal })
      .then((res) => {
        if (mySeq !== jurSeq.current) return;
        setJurisResp(res);
        setJurLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === jurSeq.current) {
          setJurError(err);
          setJurLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [jurCountry, jurReloadKey]);

  const updateFilter = (patch) => {
    setFilters((prev) => ({ ...prev, ...patch, page: 1 }));
  };

  const synchronizedFeatures = useMemo(() => {
    const rawFeatures = mapGeo?.features || [];
    if (matchingCoordIds === null) return rawFeatures;
    return rawFeatures.filter((f) => matchingCoordIds.has(f.properties?.facility_id));
  }, [mapGeo, matchingCoordIds]);

  const synchronizedRooftopsCount = useMemo(
    () => synchronizedFeatures.filter((f) => Number(f.properties?.facility_rooftop_verified) === 1).length,
    [synchronizedFeatures]
  );

  const mapMeta = mapGeo?.metadata;
  const totalMatchingInventory = facilitiesResp?.pagination?.total_items;
  const recon = jurisResp?.totals_reconciliation;
  const jurisdictions = jurisResp?.jurisdictions || [];

  return (
    <div>
      <GovernanceBanner
        title="Spatial Precision & Filter Synchronization Guarantees"
        notices={[
          ...(facilitiesResp?.governance_notices || []),
          ...(mapGeo?.governance_notices || []),
          "All 10 filter controls (Country, Jurisdiction, Operating Status, Segment, Evidence Grade, Precision, Coordinate Availability, Rooftop, Operator, Search) are deterministically synchronized across BOTH the Leaflet map and the full paginated inventory table (across all pages, never just the current 25-row slice).",
        ]}
      />

      {/* Synchronized Filter Bar */}
      <div className="card" style={{ marginBottom: 16 }}>
        <h3>
          Filter Research Inventory{" "}
          {totalMatchingInventory !== undefined
            ? `(${totalMatchingInventory.toLocaleString("en-US")} matching entities)`
            : "(Loading count...)"}
        </h3>

        {companiesError && (
          <ErrorRetryBox
            error={companiesError}
            contextLabel="Operator filter list failed to load"
            onRetry={() => setCompReloadKey((k) => k + 1)}
          />
        )}

        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="geo-country">Physical Country</label>
            <select
              id="geo-country"
              className="select"
              value={filters.country}
              onChange={(e) => updateFilter({ country: e.target.value })}
            >
              <option value="">All Covered Countries</option>
              <option value="India">India</option>
              <option value="Singapore">Singapore</option>
              <option value="United States">United States (6 Selected States Only)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-state">State / UT / Jurisdiction</label>
            <input
              id="geo-state"
              className="input"
              placeholder="e.g. Maharashtra, Lakshadweep, Iowa"
              value={filters.state_ut}
              onChange={(e) => updateFilter({ state_ut: e.target.value })}
            />
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-op-status">Operating Status</label>
            <select
              id="geo-op-status"
              className="select"
              value={filters.operational_status}
              onChange={(e) => updateFilter({ operational_status: e.target.value })}
            >
              <option value="">All Operating Statuses</option>
              <option value="Operational">Operational</option>
              <option value="Announced / planned">Announced / planned</option>
              <option value="Under construction">Under construction</option>
              <option value="Temporarily inactive">Temporarily inactive</option>
              <option value="Status unknown">Status unknown</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-segment">Master Segment</label>
            <select
              id="geo-segment"
              className="select"
              value={filters.master_segment}
              onChange={(e) => updateFilter({ master_segment: e.target.value })}
            >
              <option value="">All Segments</option>
              <option value="VERIFIED_OPERATING_PHYSICAL">Verified Operating Physical</option>
              <option value="PIPELINE_OR_INACTIVE_CANDIDATE">Pipeline or Inactive Candidate</option>
              <option value="GRADE_C_OR_UNVERIFIED_CANDIDATE">Grade C / Unverified Candidate</option>
              <option value="GOVERNMENT_PROGRAMME_CONTEXT">Government Programme Context</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-grade">Evidence Grade</label>
            <select
              id="geo-grade"
              className="select"
              value={filters.evidence_grade}
              onChange={(e) => updateFilter({ evidence_grade: e.target.value })}
            >
              <option value="">All Grades</option>
              <option value="A">Grade A</option>
              <option value="B">Grade B</option>
              <option value="C">Grade C</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-precision">Coordinate Precision</label>
            <select
              id="geo-precision"
              className="select"
              value={filters.coordinate_precision}
              onChange={(e) => updateFilter({ coordinate_precision: e.target.value })}
            >
              <option value="">All Precisions</option>
              <option value="Exact published building rooftop">Exact published building rooftop</option>
              <option value="Exact published building">Exact published building</option>
              <option value="Verified facility address geocode">Verified facility address geocode</option>
              <option value="Industrial park / campus centroid">Industrial park / campus centroid</option>
              <option value="Locality centroid">Locality centroid</option>
              <option value="Street / locality centroid">Street / locality centroid</option>
              <option value="City / district centroid">City / district centroid</option>
              <option value="Unavailable">Unavailable</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-has-coords">Coordinate Availability</label>
            <select
              id="geo-has-coords"
              className="select"
              value={filters.has_coordinates}
              onChange={(e) => updateFilter({ has_coordinates: e.target.value })}
            >
              <option value="">All (Numeric + Unavailable NULL)</option>
              <option value="true">Has Numeric Coordinates Only</option>
              <option value="false">Unavailable Coordinates Only (NULL)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-operator">Canonical Operator</label>
            <select
              id="geo-operator"
              className="select"
              value={filters.company_id}
              onChange={(e) => updateFilter({ company_id: e.target.value })}
            >
              <option value="">All Canonical Operators</option>
              {companies.map((c) => (
                <option key={c.canonical_company_id} value={c.canonical_company_id}>
                  {c.canonical_company_name} ({c.canonical_company_id})
                </option>
              ))}
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-search">Search Name or Facility ID</label>
            <input
              id="geo-search"
              className="input"
              placeholder="e.g. IN-MH-014, Yotta, Google, Microsoft"
              value={filters.search}
              onChange={(e) => updateFilter({ search: e.target.value })}
            />
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-sort-by">Sort Table By</label>
            <select
              id="geo-sort-by"
              className="select"
              value={filters.sort_by}
              onChange={(e) => updateFilter({ sort_by: e.target.value })}
            >
              <option value="facility_id">Facility ID</option>
              <option value="facility_name">Facility Name</option>
              <option value="country">Country</option>
              <option value="city">City</option>
              <option value="master_segment">Master Segment</option>
              <option value="evidence_grade">Evidence Grade</option>
              <option value="it_load_mw">IT Load (MW)</option>
              <option value="commissioning_year">Commissioning Year</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="geo-sort-order">Sort Direction</label>
            <select
              id="geo-sort-order"
              className="select"
              value={filters.sort_order}
              onChange={(e) => updateFilter({ sort_order: e.target.value })}
            >
              <option value="asc">Ascending (ASC)</option>
              <option value="desc">Descending (DESC)</option>
            </select>
          </div>
        </div>

        <div style={{ display: "flex", flexWrap: "wrap", gap: 14, alignItems: "center", marginTop: 10 }}>
          <label className="toggle-pill">
            <input
              type="checkbox"
              checked={filters.rooftop_verified_only}
              onChange={(e) => updateFilter({ rooftop_verified_only: e.target.checked })}
            />
            <span>Verified Exact Rooftops Only</span>
          </label>
          <button type="button" className="btn-secondary" onClick={() => setFilters(INITIAL_FILTERS)}>
            Reset All Filters
          </button>
        </div>
      </div>

      {error && (
        <>
          <ErrorRetryBox
            error={error}
            contextLabel="Facility & Map Request Failed"
            onRetry={() => setReloadKey((k) => k + 1)}
          />
          <StaleDataWarning
            visible={Boolean(facilitiesResp || mapGeo)}
            onRetry={() => setReloadKey((k) => k + 1)}
            message="Showing previous facility table and map markers while the latest request failed."
          />
        </>
      )}

      {/* Synchronized Leaflet Map */}
      <div className="card" style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, marginBottom: 8 }}>
          <h3 style={{ margin: 0 }}>
            Synchronized Research Map ({loading && !mapGeo ? "Loading..." : `${synchronizedFeatures.length} plotted markers`}
            {mapMeta && totalMatchingInventory !== undefined
              ? `; ${(totalMatchingInventory - synchronizedFeatures.length).toLocaleString("en-US")} matching rows without plotted coordinates`
              : mapMeta
              ? `; ${classifyNumericDisplay(mapMeta.excluded_null_coordinate_pairs, { decimals: 0 }).text} cohort NULLs excluded`
              : ""})
          </h3>
          <div className="legend-grid">
            <span className="legend-item">
              <span className="legend-swatch" style={{ background: "#15803d", border: "2px solid #052e16", borderRadius: "50%" }} />
              Verified Exact Rooftop ({mapGeo ? synchronizedRooftopsCount : "N/A"})
            </span>
            <span className="legend-item">
              <span className="legend-swatch" style={{ background: "#f59e0b", border: "2px dashed #b45309", borderRadius: "50%" }} />
              Approximate Campus / Locality / City Centroid (NOT exact building)
            </span>
          </div>
        </div>
        {filters.has_coordinates === "false" && (
          <div className="banner-info" style={{ marginBottom: 8 }}>
            Map shows 0 markers because filter <strong>Coordinate Availability = Unavailable Coordinates Only (NULL)</strong> is active. Inspect matching records in the inventory table below.
          </div>
        )}
        <div style={{ height: 390, borderRadius: 8, overflow: "hidden", border: "1px solid var(--border)" }}>
          <MapContainer center={[21.5, 42.0]} zoom={2} style={{ height: "100%", width: "100%" }}>
            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
            {synchronizedFeatures.map((feat) => {
              const [lon, lat] = feat.geometry.coordinates;
              const p = feat.properties;
              const isRooftop = Number(p.facility_rooftop_verified) === 1;
              return (
                <CircleMarker
                  key={p.facility_id}
                  center={[lat, lon]}
                  radius={isRooftop ? 8 : 6}
                  pathOptions={
                    isRooftop
                      ? { color: "#052e16", weight: 2, fillColor: "#15803d", fillOpacity: 0.9 }
                      : { color: "#b45309", weight: 1.5, dashArray: "3 3", fillColor: "#f59e0b", fillOpacity: 0.55 }
                  }
                >
                  <Popup>
                    <div style={{ maxWidth: 260 }}>
                      <strong>{p.facility_name}</strong> (<code>{p.facility_id}</code>)
                      <br />
                      {p.city ? `${p.city}, ` : ""}
                      {p.jurisdiction_name}, {p.country}
                      <br />
                      Operator: {p.canonical_company_name || "Unmapped / Non-operating"}
                      <br />
                      Precision:{" "}
                      <strong>
                        {isRooftop ? "Verified Exact Rooftop" : `${p.coordinate_precision} (Approximate Centroid)`}
                      </strong>
                      <br />
                      {p.coordinate_accuracy_warning && (
                        <div style={{ color: "#92400e", fontSize: "0.78rem", marginTop: 4 }}>
                          {p.coordinate_accuracy_warning}
                        </div>
                      )}
                      {onSelectFacility && (
                        <button
                          type="button"
                          className="btn"
                          style={{ marginTop: 6, padding: "4px 10px", fontSize: "0.78rem" }}
                          onClick={() => onSelectFacility(p.facility_id)}
                        >
                          Open Facility Profile
                        </button>
                      )}
                    </div>
                  </Popup>
                </CircleMarker>
              );
            })}
          </MapContainer>
        </div>
      </div>

      {/* Paginated Facility Inventory Table */}
      <div className="card" style={{ marginBottom: 16 }}>
        <h3>
          Facility &amp; Entity Inventory Table (Discoverable even when Coordinates are Unavailable/NULL)
        </h3>
        {loading && !facilitiesResp ? (
          <LoadingState label="Querying /api/research/facilities..." />
        ) : !facilitiesResp?.items?.length ? (
          <EmptyState suggestion="Try clearing search text or resetting the segment/jurisdiction/coordinate filters." />
        ) : (
          <>
            {loading && <div className="muted-meta" style={{ marginBottom: 6 }}>Refreshing filtered results...</div>}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>Facility ID</th>
                    <th>Entity / Campus Name</th>
                    <th>Country &amp; Jurisdiction</th>
                    <th>Segment / Status</th>
                    <th>Operator</th>
                    <th>IT Load</th>
                    <th>Coordinates &amp; Precision</th>
                    <th>Profile</th>
                  </tr>
                </thead>
                <tbody>
                  {facilitiesResp.items.map((row) => {
                    const latTxt = formatCoordinate(row.latitude, 4);
                    const lonTxt = formatCoordinate(row.longitude, 4);
                    const hasCoords = latTxt !== null && lonTxt !== null;
                    const isRooftop = Number(row.facility_rooftop_verified) === 1;
                    return (
                      <tr key={row.facility_id}>
                        <td>
                          <code>{row.facility_id}</code>
                          <div>
                            <StatusBadge status={`Grade ${row.evidence_grade || "?"}`} />
                          </div>
                        </td>
                        <td>
                          <strong>{row.facility_name}</strong>
                          <div className="muted-footnote">{row.entity_boundary}</div>
                        </td>
                        <td>
                          <strong>{row.country}</strong>
                          <div className="muted-footnote">
                            {row.jurisdiction_name}
                            {row.city ? ` • ${row.city}` : ""}
                          </div>
                        </td>
                        <td>
                          <StatusBadge status={row.master_segment} />
                          <div className="muted-footnote">{row.operational_status}</div>
                        </td>
                        <td>
                          {row.canonical_company_id && onSelectCompany ? (
                            <button
                              type="button"
                              className="btn-link"
                              onClick={() => onSelectCompany(row.canonical_company_id)}
                            >
                              {row.canonical_company_name || row.canonical_company_id}
                            </button>
                          ) : (
                            <span className="muted-footnote">{row.canonical_company_name || "Unmapped"}</span>
                          )}
                        </td>
                        <td>{formatNullableNumber(row.it_load_mw, { suffix: "MW" })}</td>
                        <td>
                          {hasCoords ? (
                            <div>
                              <code>
                                {latTxt}, {lonTxt}
                              </code>
                              <div className="muted-footnote">
                                {isRooftop ? (
                                  <span className="badge badge-ok">Verified Rooftop</span>
                                ) : (
                                  <span className="badge badge-warn">{row.coordinate_precision}</span>
                                )}
                              </div>
                            </div>
                          ) : (
                            <span className="text-unavail">Unavailable (NULL)</span>
                          )}
                        </td>
                        <td>
                          {onSelectFacility && (
                            <button
                              type="button"
                              className="btn-secondary"
                              onClick={() => onSelectFacility(row.facility_id)}
                            >
                              Inspect
                            </button>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
            <PaginationControls
              pagination={facilitiesResp.pagination}
              onPageChange={(newPage) => setFilters((prev) => ({ ...prev, page: newPage }))}
            />
          </>
        )}
      </div>

      {/* Subnational Jurisdiction Coverage Table with Full Loading/Error/Retry/Empty States */}
      <div className="card">
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, marginBottom: 8 }}>
          <div>
            <h3 style={{ margin: 0 }}>
              Subnational Jurisdictions ({jurisResp ? `${jurisdictions.length} returned` : "Loading..."})
            </h3>
            <p className="muted-meta" style={{ margin: "4px 0 0" }}>
              Cohort reconciliation:{" "}
              <strong>{formatNullableNumber(recon?.total_tracked_entities, { decimals: 0, verifiedZero: true })}</strong> tracked ={" "}
              <strong>{formatNullableNumber(recon?.numeric_coordinates_count, { decimals: 0, verifiedZero: true })}</strong> numeric +{" "}
              <strong>{formatNullableNumber(recon?.null_coordinates_count, { decimals: 0, verifiedZero: true })}</strong> missing coordinates (verified rooftops:{" "}
              <strong>{formatNullableNumber(recon?.verified_rooftops_count, { decimals: 0, verifiedZero: true })}</strong>). Genuine zero-facility jurisdictions such as Lakshadweep strictly report 0 numeric and 0 missing.
            </p>
          </div>
          <select
            aria-label="Jurisdiction Country Filter"
            className="select"
            style={{ maxWidth: 260 }}
            value={jurCountry}
            onChange={(e) => setJurCountry(e.target.value)}
          >
            <option value="">All Covered Jurisdictions</option>
            <option value="India">India</option>
            <option value="Singapore">Singapore</option>
            <option value="United States">United States (6 Selected States)</option>
          </select>
        </div>

        {jurError && (
          <>
            <ErrorRetryBox
              error={jurError}
              contextLabel="Jurisdiction Coverage Request Failed"
              onRetry={() => setJurReloadKey((k) => k + 1)}
            />
            <StaleDataWarning
              visible={Boolean(jurisResp)}
              onRetry={() => setJurReloadKey((k) => k + 1)}
              message="Showing stale jurisdiction table because the latest refresh failed."
            />
          </>
        )}

        {jurLoading && !jurisResp ? (
          <LoadingState label="Loading /api/research/map/jurisdictions..." />
        ) : !jurisdictions.length ? (
          <EmptyState message="No jurisdictions matched the selected filter." />
        ) : (
          <div className="table-scroll" style={{ maxHeight: 340 }}>
            <table>
              <thead>
                <tr>
                  <th>ID</th>
                  <th>Country</th>
                  <th>Jurisdiction</th>
                  <th>Coverage Scope</th>
                  <th>Tracked</th>
                  <th>Operating</th>
                  <th>Numeric Coords</th>
                  <th>Missing (NULL)</th>
                  <th>Verified Rooftops</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {jurisdictions.map((j) => (
                  <tr key={j.jurisdiction_id}>
                    <td><code>{j.jurisdiction_id}</code></td>
                    <td>{j.country}</td>
                    <td>
                      <strong>{j.jurisdiction_name}</strong>{" "}
                      <span className="muted-footnote">({j.iso_3166_2_code})</span>
                    </td>
                    <td className="muted-footnote">{j.coverage_scope}</td>
                    <td><strong>{formatNullableNumber(j.total_tracked_entities, { decimals: 0, verifiedZero: true })}</strong></td>
                    <td>{formatNullableNumber(j.verified_operating_count, { decimals: 0, verifiedZero: true })}</td>
                    <td>{formatNullableNumber(j.numeric_coordinates_count, { decimals: 0, verifiedZero: true })}</td>
                    <td>{formatNullableNumber(j.null_coordinates_count, { decimals: 0, verifiedZero: true })}</td>
                    <td>{formatNullableNumber(j.verified_rooftops_count, { decimals: 0, verifiedZero: true })}</td>
                    <td><StatusBadge status={j.operating_coverage_status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
