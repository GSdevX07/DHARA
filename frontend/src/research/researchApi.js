/**
 * Phase 13C.4 Read-Only Research API Client
 * Covers all 30 `/api/research/*` endpoints exposed in Phase 13C.3 V1.2.
 */

function buildQuery(params = {}) {
  const sp = new URLSearchParams();
  Object.entries(params).forEach(([k, v]) => {
    if (v !== undefined && v !== null && v !== "") {
      sp.set(k, String(v));
    }
  });
  const qs = sp.toString();
  return qs ? `?${qs}` : "";
}

async function fetchJson(url, options = {}) {
  const resp = await fetch(url, {
    method: "GET",
    headers: { Accept: "application/json" },
    signal: options.signal,
  });
  if (!resp.ok) {
    let msg = `HTTP ${resp.status}`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        msg = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // Fallback to status string
    }
    const err = new Error(msg);
    err.status = resp.status;
    err.url = url;
    throw err;
  }
  return resp.json();
}

export const researchApi = {
  // Group A: Overview, Jurisdictions & Data Availability
  getOverview: (opts) => fetchJson("/api/research/overview", opts),
  listJurisdictions: (params, opts) => fetchJson(`/api/research/jurisdictions${buildQuery(params)}`, opts),
  listDataAvailability: (params, opts) => fetchJson(`/api/research/data-availability${buildQuery(params)}`, opts),

  // Group B: Facilities & Facility Profiles
  listFacilities: (params, opts) => fetchJson(`/api/research/facilities${buildQuery(params)}`, opts),
  getFacilityDetail: (facilityId, opts) => fetchJson(`/api/research/facilities/${encodeURIComponent(facilityId)}`, opts),
  getFacilityEnergy: (facilityId, opts) => fetchJson(`/api/research/facilities/${encodeURIComponent(facilityId)}/energy`, opts),
  getFacilityWater: (facilityId, opts) => fetchJson(`/api/research/facilities/${encodeURIComponent(facilityId)}/water`, opts),
  getFacilityHardware: (facilityId, opts) => fetchJson(`/api/research/facilities/${encodeURIComponent(facilityId)}/hardware`, opts),
  getFacilitySources: (facilityId, opts) => fetchJson(`/api/research/facilities/${encodeURIComponent(facilityId)}/sources`, opts),

  // Group C: Companies, Financials, CapEx/OpEx, Debt & Government Funding
  listCompanies: (params, opts) => fetchJson(`/api/research/companies${buildQuery(params)}`, opts),
  getCompanyDetail: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}`, opts),
  getCompanyFacilities: (companyId, params, opts) =>
    fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/facilities${buildQuery(params)}`, opts),
  getCompanyOwnership: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/ownership`, opts),
  getCompanyFinancials: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/financials`, opts),
  getCompanyFinancialHistory: (companyId, opts) =>
    fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/financial-history`, opts),
  getCompanyCapexOpex: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/capex-opex`, opts),
  getCompanyDebt: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/debt`, opts),
  getCompanyDebtInstruments: (companyId, opts) =>
    fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/debt-instruments`, opts),
  getCompanyDebtHistory: (companyId, opts) => fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/debt-history`, opts),
  getCompanyGovernmentFunding: (companyId, opts) =>
    fetchJson(`/api/research/companies/${encodeURIComponent(companyId)}/government-funding`, opts),
  getGovernmentBudgets: (opts) => fetchJson("/api/research/government-budgets", opts),

  // Group D: Domain Lists (Energy, Water, Hardware)
  listEnergy: (params, opts) => fetchJson(`/api/research/energy${buildQuery(params)}`, opts),
  listWater: (params, opts) => fetchJson(`/api/research/water${buildQuery(params)}`, opts),
  listHardware: (params, opts) => fetchJson(`/api/research/hardware${buildQuery(params)}`, opts),

  // Group E: Geographic & Map Integration
  getMapFacilities: (params, opts) => fetchJson(`/api/research/map/facilities${buildQuery(params)}`, opts),
  getMapJurisdictions: (params, opts) => fetchJson(`/api/research/map/jurisdictions${buildQuery(params)}`, opts),

  // Group F: Provenance, Limitations & Methodology
  listSources: (params, opts) => fetchJson(`/api/research/sources${buildQuery(params)}`, opts),
  getSourceDetail: (sourceId, opts) => fetchJson(`/api/research/sources/${encodeURIComponent(sourceId)}`, opts),
  getLimitations: (opts) => fetchJson("/api/research/limitations", opts),
  getMethodology: (opts) => fetchJson("/api/research/methodology", opts),
};
