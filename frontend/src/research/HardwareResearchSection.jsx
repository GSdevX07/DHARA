import React, { useEffect, useRef, useState } from "react";
import { researchApi } from "./researchApi";
import {
  LoadingState,
  ErrorRetryBox,
  StaleDataWarning,
  EmptyState,
  GovernanceBanner,
  PaginationControls,
  StatusBadge,
  SourceLink,
  formatNullableNumber,
} from "./ResearchCommon";

export default function HardwareResearchSection({ onSelectFacility, onSelectCompany }) {
  const [filters, setFilters] = useState({
    country: "",
    hq_country: "",
    inventory_temporal_status: "",
    hardware_record_type: "",
    accelerator_model: "",
    page: 1,
    page_size: 25,
  });

  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [reloadKey, setReloadKey] = useState(0);
  const reqSeq = useRef(0);

  useEffect(() => {
    const ctrl = new AbortController();
    const mySeq = ++reqSeq.current;
    setLoading(true);
    setError(null);
    const params = {
      country: filters.country || undefined,
      hq_country: filters.hq_country || undefined,
      inventory_temporal_status: filters.inventory_temporal_status || undefined,
      hardware_record_type: filters.hardware_record_type || undefined,
      accelerator_model: filters.accelerator_model.trim() || undefined,
      page: filters.page,
      page_size: filters.page_size,
    };
    researchApi
      .listHardware(params, { signal: ctrl.signal })
      .then((res) => {
        if (mySeq !== reqSeq.current) return;
        setData(res);
        setLoading(false);
      })
      .catch((err) => {
        if (err.name !== "AbortError" && mySeq === reqSeq.current) {
          setError(err);
          setLoading(false);
        }
      });
    return () => ctrl.abort();
  }, [filters, reloadKey]);

  const cohort = data?.filtered_cohort_summary || {};

  return (
    <div>
      <GovernanceBanner
        title="Hardware, AI Accelerators & No-TDP-to-kWh Rules"
        notices={
          data?.governance_notices || [
            "Hardware GPU/TPU counts, rack densities (kW), and liquid-cooling specifications must NEVER be converted into synthetic electricity consumption (kWh/MWh).",
            "Preserve temporal status strictly: Yotta NM1 (IN-MH-014) historical active count and delivered count remain distinct measures; 4,096 TPU chips per pod is a pod specification, never Google campus total inventory.",
            "Liquid-cooling readiness or rack density does NOT prove installed GPUs; undisclosed current GPU/server counts remain Unavailable (NULL).",
          ]
        }
      />

      <div className="card" style={{ marginBottom: 16 }}>
        <h3>Hardware &amp; AI Infrastructure Filter Bar</h3>
        <div className="grid-4" style={{ marginBottom: 12 }}>
          <div className="subcard">
            <div className="muted-meta">Matching Hardware Records</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.total_matching_rows ?? data?.pagination?.total_items, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">{cohort.scope || "Filtered research group"}</div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Facility-Allocated Records</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.facility_allocated_rows, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">
              Distinct facilities:{" "}
              {formatNullableNumber(cohort.distinct_physical_facilities, { decimals: 0, verifiedZero: true })}
            </div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Fleet / Regional / HPC Spec</div>
            <div className="val-lg">
              {formatNullableNumber(cohort.unallocated_global_or_fleet_rows, { decimals: 0, verifiedZero: true })}
            </div>
            <div className="muted-footnote">Physical country filter strictly enforced</div>
          </div>
          <div className="subcard">
            <div className="muted-meta">Synthetic kWh Conversion</div>
            <div className="val-lg" style={{ color: "var(--err)" }}>Prohibited (Policy Lock)</div>
            <div className="muted-footnote">synthetic_electricity_estimate_kwh = NULL</div>
          </div>
        </div>

        <div className="research-filter-grid">
          <div>
            <label className="filter-label" htmlFor="hw-country">Physical Facility Country</label>
            <select
              id="hw-country"
              className="select"
              value={filters.country}
              onChange={(e) => setFilters((p) => ({ ...p, country: e.target.value, page: 1 }))}
            >
              <option value="">All Physical + Fleet</option>
              <option value="India">India (Physical)</option>
              <option value="Singapore">Singapore (Physical)</option>
              <option value="United States">United States (6 States Physical)</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="hw-hq">Corporate HQ Country (Separate)</label>
            <select
              id="hw-hq"
              className="select"
              value={filters.hq_country}
              onChange={(e) => setFilters((p) => ({ ...p, hq_country: e.target.value, page: 1 }))}
            >
              <option value="">Any HQ</option>
              <option value="India">India HQ</option>
              <option value="Singapore">Singapore HQ</option>
              <option value="United States">United States HQ</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="hw-type">Record Type</label>
            <select
              id="hw-type"
              className="select"
              value={filters.hardware_record_type}
              onChange={(e) => setFilters((p) => ({ ...p, hardware_record_type: e.target.value, page: 1 }))}
            >
              <option value="">All Hardware Types</option>
              <option value="NVIDIA_GPU_Deployment">NVIDIA GPU Deployment</option>
              <option value="TPU_Custom_AI_Accel">TPU / Custom AI Accelerator</option>
              <option value="Rack_Power_Density">Rack Power Density Spec</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="hw-temporal">Temporal Inventory Status</label>
            <select
              id="hw-temporal"
              className="select"
              value={filters.inventory_temporal_status}
              onChange={(e) => setFilters((p) => ({ ...p, inventory_temporal_status: e.target.value, page: 1 }))}
            >
              <option value="">All Temporal Statuses</option>
              <option value="CURRENT_INSTALLED">Current Installed</option>
              <option value="HISTORICAL_OR_CUMULATIVE">Historical or Cumulative</option>
              <option value="ANNOUNCED_OR_PLANNED">Announced or Planned</option>
              <option value="SPECIFICATION_ONLY">Specification Only</option>
            </select>
          </div>
          <div>
            <label className="filter-label" htmlFor="hw-model">Accelerator / Hardware Model</label>
            <input
              id="hw-model"
              className="input"
              placeholder="e.g. H100, B200, TPU, GB200"
              value={filters.accelerator_model}
              onChange={(e) => setFilters((p) => ({ ...p, accelerator_model: e.target.value, page: 1 }))}
            />
          </div>
        </div>
      </div>

      {error && (
        <>
          <ErrorRetryBox error={error} contextLabel="Hardware Request Failed" onRetry={() => setReloadKey((k) => k + 1)} />
          <StaleDataWarning visible={Boolean(data)} onRetry={() => setReloadKey((k) => k + 1)} />
        </>
      )}

      <div className="card">
        {loading && !data ? (
          <LoadingState label="Loading hardware & AI infrastructure records..." />
        ) : !data?.items?.length ? (
          <EmptyState suggestion="Try clearing physical country or accelerator model filters." />
        ) : (
          <>
            {loading && <div className="muted-meta" style={{ marginBottom: 6 }}>Refreshing filtered results...</div>}
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    <th>HW Obs ID &amp; Type</th>
                    <th>Facility / Operator</th>
                    <th>Physical vs HQ Country</th>
                    <th>Temporal Status</th>
                    <th>Model / Disclosed Count / Rack kW</th>
                    <th>TDP-kWh Lock &amp; Source</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((h) => (
                    <tr key={h.hw_obs_id}>
                      <td>
                        <code>{h.hw_obs_id}</code>
                        <div className="muted-footnote">{h.hardware_record_type}</div>
                      </td>
                      <td>
                        {h.facility_id && onSelectFacility ? (
                          <button type="button" className="btn-link" onClick={() => onSelectFacility(h.facility_id)}>
                            {h.facility_name || h.facility_id}
                          </button>
                        ) : (
                          <span>Cloud / Fleet / Gov Programme</span>
                        )}
                        <div>
                          {h.canonical_company_id && onSelectCompany ? (
                            <button
                              type="button"
                              className="btn-link muted-footnote"
                              onClick={() => onSelectCompany(h.canonical_company_id)}
                            >
                              {h.canonical_company_name}
                            </button>
                          ) : (
                            <span className="muted-footnote">{h.canonical_company_name || "Unmapped"}</span>
                          )}
                        </div>
                      </td>
                      <td>
                        <div>Physical: <strong>{h.physical_country || "Unallocated"}</strong></div>
                        <div className="muted-footnote">HQ: {h.hq_country || "N/A"}</div>
                        <StatusBadge status={h.geographic_allocation_status} />
                      </td>
                      <td>
                        <StatusBadge status={h.inventory_temporal_status} />
                      </td>
                      <td>
                        <strong>{h.accelerator_model || "Rack Density Specification"}</strong>
                        <div className="muted-footnote">
                          Disclosed Units: {formatNullableNumber(h.disclosed_unit_count, { decimals: 0 })} • Max Rack:{" "}
                          {formatNullableNumber(h.max_rack_density_kw, { suffix: "kW" })}
                        </div>
                      </td>
                      <td>
                        <StatusBadge status={h.standardized_metric?.classification || "HARDWARE_SPECIFICATION_NO_KWH_CONVERSION"} />
                        <div className="muted-footnote">
                          Synthetic kWh: <span className="text-unavail">Prohibited (NULL)</span>
                        </div>
                        <SourceLink
                          sourceId={h.global_source_id}
                          sourceUrl={h.source_url}
                          evidenceGrade={h.source_evidence_grade}
                        />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <PaginationControls
              pagination={data.pagination}
              onPageChange={(newPage) => setFilters((p) => ({ ...p, page: newPage }))}
            />
          </>
        )}
      </div>
    </div>
  );
}
