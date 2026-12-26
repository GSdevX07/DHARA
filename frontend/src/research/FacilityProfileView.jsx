import React, { useEffect, useRef, useState } from "react";
import { researchApi } from "./researchApi";
import {
  LoadingState,
  ErrorRetryBox,
  StaleDataWarning,
  EmptyState,
  GovernanceBanner,
  StatusBadge,
  MetricContractCell,
  SourceLink,
  formatNullableNumber,
  formatCoordinate,
} from "./ResearchCommon";

export default function FacilityProfileView({ facilityId, onSelectFacility, onSelectCompany, onBack }) {
  const [searchId, setSearchId] = useState(facilityId || "IN-MH-014");
  const activeId = facilityId || "IN-MH-014";

  const [bundle, setBundle] = useState(null);
  const [bundleId, setBundleId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    setSearchId(activeId);
  }, [activeId]);

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);
    Promise.all([
      researchApi.getFacilityDetail(activeId, { signal: ctrl.signal }),
      researchApi.getFacilityEnergy(activeId, { signal: ctrl.signal }),
      researchApi.getFacilityWater(activeId, { signal: ctrl.signal }),
      researchApi.getFacilityHardware(activeId, { signal: ctrl.signal }),
      researchApi.getFacilitySources(activeId, { signal: ctrl.signal }),
    ])
      .then(([detail, energy, water, hardware, sources]) => {
        if (mySeq !== reqSeq.current) return;
        setBundle({ detail, energy, water, hardware, sources });
        setBundleId(activeId);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === reqSeq.current) {
          setError(err);
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [activeId, reloadKey]);

  const handleQuickJump = (e) => {
    e.preventDefault();
    if (searchId.trim() && onSelectFacility) {
      onSelectFacility(searchId.trim());
    }
  };

  if (loading && !bundle) return <LoadingState label={`Loading facility profile ${activeId}...`} />;
  if (error && !bundle) {
    return (
      <div>
        <ErrorRetryBox error={error} contextLabel={`Facility Profile ${activeId} Failed`} onRetry={() => setReloadKey((k) => k + 1)} />
        {onBack && (
          <button type="button" className="btn-secondary" onClick={onBack}>
            Back to Explorer
          </button>
        )}
      </div>
    );
  }
  if (!bundle) return <EmptyState message={`No facility profile found for ${activeId}.`} />;

  const { detail, energy, water, hardware, sources } = bundle;
  const f = detail.facility;
  const cool = detail.cooling_and_water_source;
  const latTxt = formatCoordinate(f.latitude, 5);
  const lonTxt = formatCoordinate(f.longitude, 5);
  const availRows = Array.isArray(detail.data_availability)
    ? detail.data_availability
    : detail.data_availability
    ? [detail.data_availability]
    : [];

  return (
    <div>
      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel={`Failed loading ${activeId}`} onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning
            visible={true}
            onRetry={() => setReloadKey((k) => k + 1)}
            message={`Displaying previous profile (${bundleId}) because loading ${activeId} failed.`}
          />
        </>
      )}

      <div className="card" style={{ marginBottom: 16 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 10, alignItems: "center" }}>
          <div>
            {onBack && (
              <button type="button" className="btn-secondary" style={{ marginBottom: 8 }} onClick={onBack}>
                ← Back to Geography &amp; Facility Explorer
              </button>
            )}
            <h2 style={{ margin: "2px 0" }}>
              {f.facility_name} <code style={{ fontSize: "0.95rem" }}>({f.facility_id})</code>
            </h2>
            <div className="muted-meta">
              {f.city ? `${f.city}, ` : ""}
              {f.jurisdiction_name} ({f.iso_3166_2_code}), <strong>{f.country}</strong> •{" "}
              <StatusBadge status={f.master_segment} /> <StatusBadge status={`Grade ${f.evidence_grade}`} />
            </div>
          </div>

          <form onSubmit={handleQuickJump} style={{ display: "flex", gap: 8, alignItems: "center", flexWrap: "wrap" }}>
            <input
              aria-label="Facility ID Input"
              className="input"
              style={{ width: 170 }}
              value={searchId}
              onChange={(e) => setSearchId(e.target.value)}
              placeholder="Facility ID"
            />
            <button type="submit" className="btn">Load ID</button>
            <select
              aria-label="Sample Facility Quick Switch"
              className="select"
              style={{ width: 230 }}
              value={activeId}
              onChange={(e) => onSelectFacility && onSelectFacility(e.target.value)}
            >
              {!["IN-MH-014", "IN-MH-039", "US-OK-DC-001", "US-IA-DC-004", "US-OR-DC-013", "US-AZ-DC-023", "SG-DC-001"].includes(activeId) && (
                <option value={activeId}>{activeId} — {f.facility_name}</option>
              )}
              <option value="IN-MH-014">IN-MH-014 — Yotta NM1 (Panvel)</option>
              <option value="IN-MH-039">IN-MH-039 — Verified Rooftop (India)</option>
              <option value="US-OK-DC-001">US-OK-DC-001 — Google Mayes County</option>
              <option value="US-IA-DC-004">US-IA-DC-004 — Microsoft Des Moines</option>
              <option value="US-OR-DC-013">US-OR-DC-013 — Verified Rooftop (OR)</option>
              <option value="US-AZ-DC-023">US-AZ-DC-023 — Verified Rooftop (AZ)</option>
              <option value="SG-DC-001">SG-DC-001 — Singapore Example</option>
            </select>
          </form>
        </div>
      </div>

      <GovernanceBanner
        title="Facility Boundary & Attribution Rules"
        notices={[
          ...(detail.governance_notices || []),
          ...(hardware.governance_notices || []),
        ]}
      />

      <div className="grid-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <h3>Identity &amp; Spatial Coordinate Precision</h3>
          <div className="table-scroll">
            <table>
              <tbody>
                <tr><th>Facility ID / Boundary</th><td><code>{f.facility_id}</code> ({f.entity_boundary})</td></tr>
                <tr><th>Operational Status</th><td>{f.operational_status} (Phase {f.source_phase})</td></tr>
                <tr><th>IT Load / Commissioning</th><td>{formatNullableNumber(f.it_load_mw, { suffix: "MW" })} / {f.commissioning_year || "Unavailable"}</td></tr>
                <tr>
                  <th>Coordinates (WGS84)</th>
                  <td>
                    {latTxt !== null && lonTxt !== null ? (
                      <>
                        <code>{latTxt}, {lonTxt}</code>{" "}
                        {Number(f.facility_rooftop_verified) === 1 ? (
                          <span className="badge badge-ok">Verified Exact Rooftop</span>
                        ) : (
                          <span className="badge badge-warn">{f.coordinate_precision}</span>
                        )}
                      </>
                    ) : (
                      <span className="text-unavail">Unavailable (NULL — never fabricated)</span>
                    )}
                  </td>
                </tr>
                <tr><th>Nearest DC Tier</th><td><code>{f.canonical_nearest_dc_tier || "UNAVAILABLE"}</code></td></tr>
                <tr><th>GW Spatial Tier</th><td><code>{f.canonical_gw_spatial_tier || "UNAVAILABLE"}</code></td></tr>
                <tr><th>Coordinate Warning</th><td className="muted-footnote">{f.coordinate_accuracy_warning || "Standard"}</td></tr>
              </tbody>
            </table>
          </div>
        </div>

        <div className="card">
          <h3>Canonical Operator &amp; Cooling Source Context</h3>
          {f.canonical_company_id ? (
            <div className="subcard" style={{ marginBottom: 12 }}>
              <div>
                <strong>Canonical Operator:</strong>{" "}
                {onSelectCompany ? (
                  <button type="button" className="btn-link" onClick={() => onSelectCompany(f.canonical_company_id)}>
                    {f.canonical_company_name} ({f.canonical_company_id})
                  </button>
                ) : (
                  <span>{f.canonical_company_name}</span>
                )}
              </div>
              <div className="muted-footnote">
                Legal Operating Entity: {f.operating_entity_legal_name || "Same / Unavailable"} • Ultimate Parent:{" "}
                {f.ultimate_parent_name || "Unavailable"} • Mapping Confidence:{" "}
                <code>{f.operator_mapping_confidence || "N/A"}</code>
              </div>
            </div>
          ) : (
            <div className="subcard" style={{ marginBottom: 12 }}>
              No mapped canonical corporate operator in facility-company links.
            </div>
          )}

          {cool ? (
            <div className="subcard">
              <div><strong>Cooling &amp; Water Source Context:</strong></div>
              <div>Technology Class: <strong>{cool.cooling_technology_class || "Unavailable"}</strong></div>
              <div>Primary Water Source: <strong>{cool.primary_water_source || "Unavailable"}</strong></div>
              <div className="muted-footnote">
                Recycled/ZLD Flag: <code>{String(cool.recycled_or_zld_flag ?? "N/A")}</code> • Groundwater Dependency:{" "}
                <code>{String(cool.groundwater_dependency_flag ?? "N/A")}</code> •{" "}
                <SourceLink sourceId={cool.global_source_id} sourceUrl={cool.source_url} evidenceGrade={cool.source_evidence_grade} />
              </div>
            </div>
          ) : (
            <div className="muted-meta">No separate cooling_and_water_source context record linked.</div>
          )}
        </div>
      </div>

      {/* Energy Observations */}
      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Electricity, PUE/Carbon &amp; Renewable Energy Disclosures</h3>
        <h4 style={{ marginTop: 8 }}>Electricity Observations ({energy.electricity_observations?.length ?? 0})</h4>
        {energy.electricity_observations?.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID / Scope</th>
                  <th>Year &amp; Boundary</th>
                  <th>Standardized Value &amp; Classification</th>
                  <th>Governance / Source</th>
                </tr>
              </thead>
              <tbody>
                {energy.electricity_observations.map((e) => (
                  <tr key={e.elec_obs_id}>
                    <td><code>{e.elec_obs_id}</code><div className="muted-footnote">{e.entity_scope_class}</div></td>
                    <td>{e.reporting_year} • {e.disclosure_boundary}</td>
                    <td><MetricContractCell metric={e.standardized_metric} /></td>
                    <td>
                      <div className="muted-footnote">{e.measurement_governance}</div>
                      <SourceLink sourceId={e.global_source_id} sourceUrl={e.source_url} evidenceGrade={e.source_evidence_grade} />
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted-meta">No facility-level electricity MWh records linked.</p>
        )}

        <h4 style={{ marginTop: 14 }}>PUE &amp; Carbon ({energy.pue_and_carbon_observations?.length ?? 0})</h4>
        {energy.pue_and_carbon_observations?.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr>
                  <th>ID / Class</th>
                  <th>Operational vs Design Basis</th>
                  <th>Standardized Metric</th>
                  <th>Source</th>
                </tr>
              </thead>
              <tbody>
                {energy.pue_and_carbon_observations.map((p) => (
                  <tr key={p.pue_carb_id}>
                    <td><code>{p.pue_carb_id}</code><div>{p.metric_class}</div></td>
                    <td><StatusBadge status={p.measurement_basis} /> ({p.reporting_year})</td>
                    <td><MetricContractCell metric={p.standardized_metric} /></td>
                    <td><SourceLink sourceId={p.global_source_id} sourceUrl={p.source_url} evidenceGrade={p.source_evidence_grade} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted-meta">No PUE/carbon rows linked.</p>
        )}

        <h4 style={{ marginTop: 14 }}>Renewables ({energy.renewable_energy_disclosures?.length ?? 0})</h4>
        {energy.renewable_energy_disclosures?.length ? (
          <div className="table-scroll">
            <table>
              <thead>
                <tr><th>ID</th><th>Boundary &amp; Mechanism</th><th>Standardized Metric</th><th>Source</th></tr>
              </thead>
              <tbody>
                {energy.renewable_energy_disclosures.map((r) => (
                  <tr key={r.re_obs_id}>
                    <td><code>{r.re_obs_id}</code></td>
                    <td>{r.disclosure_boundary} • {r.procurement_mechanism || "Unspecified"} ({r.reporting_year})</td>
                    <td><MetricContractCell metric={r.standardized_metric} /></td>
                    <td><SourceLink sourceId={r.global_source_id} sourceUrl={r.source_url} evidenceGrade={r.source_evidence_grade} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="muted-meta">No facility-level renewable disclosures linked.</p>
        )}
      </div>

      {/* Water & Hardware */}
      <div className="grid-2" style={{ marginBottom: 16 }}>
        <div className="card">
          <h3>Water Disclosures ({water.water_observations?.length ?? 0})</h3>
          {water.water_observations?.length ? (
            <div className="table-scroll">
              <table>
                <thead><tr><th>ID / Flow</th><th>Boundary / Year</th><th>Standardized Metric</th><th>Source</th></tr></thead>
                <tbody>
                  {water.water_observations.map((w) => (
                    <tr key={w.water_obs_id}>
                      <td><code>{w.water_obs_id}</code><div>{w.water_flow_or_ratio_type}</div></td>
                      <td>{w.measurement_boundary} ({w.reporting_year})</td>
                      <td><MetricContractCell metric={w.standardized_metric} /></td>
                      <td><SourceLink sourceId={w.global_source_id} sourceUrl={w.source_url} evidenceGrade={w.source_evidence_grade} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted-meta">No facility-level water observations linked.</p>
          )}
        </div>

        <div className="card">
          <h3>Hardware &amp; AI Accelerators ({hardware.hardware_records?.length ?? 0})</h3>
          {hardware.hardware_records?.length ? (
            <div className="table-scroll">
              <table>
                <thead><tr><th>ID / Type</th><th>Temporal Status</th><th>Model / Count / Rack kW</th><th>Synthetic kWh</th></tr></thead>
                <tbody>
                  {hardware.hardware_records.map((h) => (
                    <tr key={h.hw_obs_id}>
                      <td><code>{h.hw_obs_id}</code><div className="muted-footnote">{h.hardware_record_type}</div></td>
                      <td><StatusBadge status={h.inventory_temporal_status} /></td>
                      <td>
                        <strong>{h.accelerator_model || "Rack Spec"}</strong>
                        <div className="muted-footnote">
                          Units: {formatNullableNumber(h.disclosed_unit_count, { decimals: 0 })} • Max Rack:{" "}
                          {formatNullableNumber(h.max_rack_density_kw, { suffix: "kW" })}
                        </div>
                        <SourceLink sourceId={h.global_source_id} sourceUrl={h.source_url} evidenceGrade={h.source_evidence_grade} />
                      </td>
                      <td>
                        <span className="text-unavail">Prohibited (NULL)</span>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted-meta">No facility-level hardware rows linked.</p>
          )}
        </div>
      </div>

      {/* Audit Availability & Provenance */}
      <div className="card">
        <h3>Data Availability Matrix &amp; Registered Provenance ({sources.registered_sources_count} sources)</h3>
        <div className="grid-2">
          <div>
            <h4>Facility Audit Status Rows ({availRows.length})</h4>
            {availRows.length ? (
              <div className="table-scroll" style={{ maxHeight: 240 }}>
                <table>
                  <thead><tr><th>Metric Group</th><th>Availability</th><th>UI Display</th></tr></thead>
                  <tbody>
                    {availRows.map((a) => (
                      <tr key={a.audit_row_id}>
                        <td>{a.domain_metric_group}</td>
                        <td><StatusBadge status={a.availability_status} /></td>
                        <td className="muted-footnote">{a.ui_display_badge}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ) : (
              <p className="muted-meta">No facility-level audit status row recorded.</p>
            )}
          </div>
          <div>
            <h4>Registered Global Sources</h4>
            <div className="table-scroll" style={{ maxHeight: 240 }}>
              <table>
                <thead><tr><th>Source ID</th><th>Title &amp; Publisher</th><th>Grade &amp; Link</th></tr></thead>
                <tbody>
                  {(sources.registered_sources || []).map((s) => (
                    <tr key={s.global_source_id}>
                      <td><code>{s.global_source_id}</code></td>
                      <td>
                        <strong>{s.source_title}</strong>
                        <div className="muted-footnote">{s.publisher_or_authority} • Verified: {s.verified_as_of_date}</div>
                      </td>
                      <td><SourceLink sourceId={s.global_source_id} sourceUrl={s.source_url} evidenceGrade={s.evidence_grade} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
}
