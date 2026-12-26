/**
 * Phase 13C.4 V1 Automated Frontend API Client & Governance Integration Tests
 * Runs against the live Vite dev proxy (http://127.0.0.1:5173/api/research/* -> FastAPI :8000).
 * Usage: node --test tests/test_frontend_research_integration.mjs
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const BASE_URL = process.env.FRONTEND_BASE_URL || "http://127.0.0.1:5173";

// Polyfill fetch prefix so relative `/api/...` URLs inside researchApi.js resolve against Vite dev server
const origFetch = globalThis.fetch;
globalThis.fetch = (input, init) => {
  const url = typeof input === "string" && input.startsWith("/") ? `${BASE_URL}${input}` : input;
  return origFetch(url, init);
};

const apiModulePath = pathToFileURL(path.resolve("frontend/src/research/researchApi.js")).href;
const { researchApi } = await import(apiModulePath);

test("1. All 30 researchApi methods exist", () => {
  const expectedMethods = [
    "getOverview",
    "listJurisdictions",
    "listDataAvailability",
    "listFacilities",
    "getFacilityDetail",
    "getFacilityEnergy",
    "getFacilityWater",
    "getFacilityHardware",
    "getFacilitySources",
    "listCompanies",
    "getCompanyDetail",
    "getCompanyFacilities",
    "getCompanyOwnership",
    "getCompanyFinancials",
    "getCompanyFinancialHistory",
    "getCompanyCapexOpex",
    "getCompanyDebt",
    "getCompanyDebtInstruments",
    "getCompanyDebtHistory",
    "getCompanyGovernmentFunding",
    "getGovernmentBudgets",
    "listEnergy",
    "listWater",
    "listHardware",
    "getMapFacilities",
    "getMapJurisdictions",
    "listSources",
    "getSourceDetail",
    "getLimitations",
    "getMethodology",
  ];
  assert.equal(expectedMethods.length, 30);
  for (const name of expectedMethods) {
    assert.equal(typeof researchApi[name], "function", `Missing method: ${name}`);
  }
});

test("2. Overview & Map GeoJSON preserve exact Phase 13B baseline totals", async () => {
  const ov = await researchApi.getOverview();
  assert.equal(ov.tracked_entities_total, 508);
  assert.equal(ov.verified_operating_entities, 291);
  assert.equal(ov.non_operating_or_context_entities, 217);
  assert.equal(ov.canonical_operators_total, 75);
  assert.equal(ov.jurisdictions_total, 43);
  assert.deepEqual([...ov.us_covered_states_only].sort(), [
    "Arizona",
    "Georgia",
    "Iowa",
    "Oklahoma",
    "Oregon",
    "Virginia",
  ]);
  assert.equal(ov.electricity_observation_rows_total, 51);
  const elecCovMap = Object.fromEntries(
    ov.electricity_unique_entity_coverage.map((r) => [r.entity_scope_class, r.unique_disclosure_entities])
  );
  assert.equal(elecCovMap.SINGLE_CAMPUS, 8);
  assert.equal(elecCovMap.OWNED_METRO_CLUSTER, 6);
  assert.equal(ov.coordinates_summary.numeric_coordinate_pairs, 305);
  assert.equal(ov.coordinates_summary.null_coordinate_pairs, 203);
  assert.equal(ov.coordinates_summary.verified_rooftop_coordinates, 3);
  assert.equal(ov.country_coverage.length, 3);
  assert.equal(ov.debt_instruments_total, 65);
  assert.equal(ov.debt_instrument_operators_count, 38);
  assert.equal(ov.global_sources_total, 656);

  const geo = await researchApi.getMapFacilities();
  assert.equal(geo.features.length, 305);
  assert.equal(geo.metadata.excluded_null_coordinate_pairs, 203);
  assert.equal(geo.metadata.verified_rooftop_coordinates_total, 3);
});

test("3. Lakshadweep & all 43 jurisdictions obey coordinate & count arithmetic", async () => {
  const jResp = await researchApi.getMapJurisdictions();
  assert.equal(jResp.jurisdictions.length, 43);
  const lak = jResp.jurisdictions.find((j) => j.jurisdiction_id === "JUR-IN-35");
  assert.ok(lak, "Lakshadweep JUR-IN-35 must exist");
  assert.equal(lak.total_tracked_entities, 0);
  assert.equal(lak.verified_operating_count, 0);
  assert.equal(lak.numeric_coordinates_count, 0);
  assert.equal(lak.null_coordinates_count, 0);
  assert.equal(lak.verified_rooftops_count, 0);

  for (const j of jResp.jurisdictions) {
    assert.equal(
      j.numeric_coordinates_count + j.null_coordinates_count,
      j.total_tracked_entities,
      `Coordinate mismatch for ${j.jurisdiction_name}`
    );
    assert.ok(j.verified_rooftops_count <= j.numeric_coordinates_count);
  }
});

test("4. Physical geography separation across Energy, Water & Hardware (no HQ leakage)", async () => {
  const usHw = await researchApi.listHardware({ country: "United States", page_size: 200 });
  for (const row of usHw.items) {
    assert.equal(row.physical_country, "United States");
    assert.equal(row.synthetic_electricity_estimate_kwh, null);
  }

  const usEnergy = await researchApi.listEnergy({ domain: "pue_carbon", country: "United States", page_size: 100 });
  for (const row of usEnergy.items) {
    assert.equal(row.physical_country, "United States");
  }

  const usWater = await researchApi.listWater({ country: "United States", page_size: 100 });
  for (const row of usWater.items) {
    assert.equal(row.physical_country, "United States");
  }
});

test("5. Facility profile endpoints for Yotta NM1, Google Mayes, Microsoft Des Moines", async () => {
  for (const fid of ["IN-MH-014", "US-OK-DC-001", "US-IA-DC-004"]) {
    const [detail, en, wat, hw, src] = await Promise.all([
      researchApi.getFacilityDetail(fid),
      researchApi.getFacilityEnergy(fid),
      researchApi.getFacilityWater(fid),
      researchApi.getFacilityHardware(fid),
      researchApi.getFacilitySources(fid),
    ]);
    assert.equal(detail.facility.facility_id, fid);
    assert.ok(detail.data_availability === null || typeof detail.data_availability === "object");
    assert.equal(en.facility_id, fid);
    assert.equal(wat.facility_id, fid);
    assert.equal(hw.facility_id, fid);
    assert.equal(src.facility_id, fid);
  }
});

test("6. Corporate profiles preserve Keppel, RailTel zero debt, Digital Realty, Global Switch, Amazon, ESDS & Gov Budgets", async () => {
  const keppelDebt = await researchApi.getCompanyDebt("COMP-014");
  assert.ok(keppelDebt.debt_auxiliary_schedules.length >= 2);

  const railtelDebt = await researchApi.getCompanyDebt("COMP-034");
  assert.equal(railtelDebt.debt_summary.debt_availability_code, "VERIFIED_ZERO");
  assert.equal(railtelDebt.standardized_debt_metric.value, 0.0);

  const dlrFin = await researchApi.getCompanyFinancials("COMP-003");
  assert.equal(dlrFin.financial_performance_records[0].ebitda_metric_type, "CALCULATED_EBITDA");
  const dlrExp = await researchApi.getCompanyCapexOpex("COMP-003");
  assert.ok(dlrExp.expenditure_observations.some((x) => x.exp_obs_id === "EXP-057"));

  const gsExp = await researchApi.getCompanyCapexOpex("COMP-032");
  assert.ok(gsExp.expenditure_observations.some((x) => x.exp_obs_id === "EXP-058"));

  const awsInst = await researchApi.getCompanyDebtInstruments("COMP-012");
  assert.ok(awsInst.multi_currency_components.length >= 3);

  const esdsOwn = await researchApi.getCompanyOwnership("COMP-047");
  assert.equal(esdsOwn.listed_issuers_and_tickers.length, 2);

  const govBudgets = await researchApi.getGovernmentBudgets();
  assert.equal(govBudgets.unique_budgets_count, 10);
  const nic = govBudgets.unique_government_budgets.find((b) => b.unique_budget_id === "BUDGET-NIC-001");
  assert.ok(nic);
  assert.equal(nic.budget_amount_native, 1595.0);
  assert.equal(nic.counting_flag_sum, 1);

  const py = govBudgets.unique_government_budgets.find((b) => b.unique_budget_id === "BUDGET-PY-001");
  assert.ok(py);
  assert.equal(py.actual_expenditure_status, "UNAVAILABLE");
});

test("7. Sources, Limitations, Methodology & Error propagation contracts", async () => {
  const [lim, meth, srcs, srcOne, avail] = await Promise.all([
    researchApi.getLimitations(),
    researchApi.getMethodology(),
    researchApi.listSources({ page_size: 10 }),
    researchApi.getSourceDetail("GSRC-0001"),
    researchApi.listDataAvailability({ page_size: 10 }),
  ]);
  assert.equal(lim.total_governance_rules, 20);
  assert.equal(meth.platform_database_architecture.total_user_tables, 37);
  assert.equal(srcs.pagination.total_items, 656);
  assert.equal(srcOne.source.global_source_id, "GSRC-0001");
  assert.ok(avail.pagination.total_items >= 583);

  // Non-existent entity rejects with status 404
  await assert.rejects(
    () => researchApi.getFacilityDetail("NONEXISTENT-999"),
    (err) => err.status === 404
  );
  // Invalid query parameter rejected with 400
  await assert.rejects(
    () => researchApi.getMapJurisdictions({ sort_order: "BOGUS" }),
    (err) => err.status === 400
  );
});

test("8. Frontend JSX source hygiene checks (no hardcoded fake KWh or conflated country filters)", () => {
  const files = fs.readdirSync(path.resolve("frontend/src/research")).filter((f) => f.endsWith(".jsx"));
  assert.ok(files.length >= 9, "Expected modular JSX files inside frontend/src/research");
  const hwSrc = fs.readFileSync(path.resolve("frontend/src/research/HardwareResearchSection.jsx"), "utf8");
  assert.match(hwSrc, /synthetic_electricity_estimate_kwh/);
  assert.match(hwSrc, /Prohibited/);
});
