"""
Comprehensive Unit & Boundary-Validation Test Suite for Frozen Baseline
Calculation Engine v4 (test_calculation_engine_v4.py)

Runs with: python3 -m unittest test_calculation_engine_v4.py -v

Disclaimer:
Automated unit tests verify arithmetic accuracy, input validation, 6-field
reporting-boundary enforcement, parent-child duplicate-counting prevention,
and coordinate precision guards ONLY. Passing unit tests does NOT constitute
empirical scientific validation of external facility, grid, or watershed data.
"""

import unittest

import calculation_engine_v4 as ce


class TestCalculationEngineV4(unittest.TestCase):
    def test_01_unit_conversions_and_egrid_factors(self):
        # Council Bluffs CY 2025 Campus Consumption: 1,346.0M gal
        m3_cb = ce.liters_to_cubic_meters(ce.gallons_to_liters(1_346_000_000.0))
        self.assertAlmostEqual(m3_cb, 5_095_164.261264, places=3)

        # Group B CY 2025 Combined Campus Consumption: 1,346.0 + 469.0 + 394.3 = 2,209.3M gal
        total_m_gal = 1346.0 + 469.0 + 394.3
        self.assertAlmostEqual(total_m_gal, 2209.3, places=4)
        total_m3 = ce.liters_to_cubic_meters(ce.gallons_to_liters(total_m_gal * 1e6))
        self.assertAlmostEqual(total_m3, 8_363_110.2543912, places=3)

        # Verify EPA eGRID 2023 lb/MWh -> kgCO2/kWh conversions
        expected = {
            920.1: 0.4174,  # MROW
            631.7: 0.2865,  # NWPP
            703.7: 0.3192,  # AZNM
            593.4: 0.2692,  # SRVC
            842.3: 0.3821,  # SRSO
            767.2: 0.3480,  # US Avg
        }
        for lb_mwh, kg_kwh in expected.items():
            self.assertAlmostEqual(ce.lb_per_mwh_to_kg_per_kwh(lb_mwh), kg_kwh, places=4)

    def test_02_group_a_homogeneous_ttm_pue_mean(self):
        # 9 homogeneous Q2 2026 Operational TTM PUE sites
        ttm_values = [1.11, 1.08, 1.10, 1.06, 1.08, 1.09, 1.11, 1.12, 1.15]
        self.assertEqual(len(ttm_values), 9)
        mean_ttm = sum(ttm_values) / len(ttm_values)
        self.assertAlmostEqual(mean_ttm, 1.1000, places=6)

    def test_03_annual_it_energy_and_load_factor_guard(self):
        self.assertAlmostEqual(ce.annual_it_energy_kwh(40.0, 0.65), 227_760_000.0, places=4)
        for bad_lf in (0.0, -0.1, 1.01):
            with self.assertRaises(ValueError):
                ce.annual_it_energy_kwh(40.0, bad_lf)
        with self.assertRaises(ValueError):
            ce.annual_it_energy_kwh(-5.0, 0.65)

    def test_04_leap_year_hours_8784(self):
        e_leap = ce.annual_it_energy_kwh(40.0, 0.65, ce.HOURS_PER_LEAP_YEAR)
        self.assertAlmostEqual(e_leap, 40.0 * 1000.0 * 0.65 * 8784.0, places=4)
        with self.assertRaises(ValueError):
            ce.annual_it_energy_kwh(40.0, 0.65, 8785.0)
        with self.assertRaises(ValueError):
            ce.annual_it_energy_kwh(40.0, 0.65, 0.0)

    def test_05_facility_electricity_and_pue(self):
        e_it = 100_000_000.0
        e_tot = ce.annual_facility_electricity_kwh(e_it, 1.11)
        self.assertAlmostEqual(e_tot, 111_000_000.0, places=4)
        self.assertAlmostEqual(ce.calculate_pue(e_tot, e_it), 1.11, places=6)
        with self.assertRaises(ValueError):
            ce.calculate_pue(95_000_000.0, 100_000_000.0)

    def test_06_wue_site_and_direct_water(self):
        w_dir = ce.annual_direct_water_liters(200_000_000.0, 1.50)
        self.assertAlmostEqual(w_dir, 300_000_000.0, places=4)
        self.assertAlmostEqual(ce.calculate_wue_site(w_dir, 200_000_000.0), 1.50, places=6)

    def test_07_indirect_and_combined_water_no_double_counting(self):
        e_it = 100_000_000.0
        pue = 1.35
        e_tot = ce.annual_facility_electricity_kwh(e_it, pue)
        w_dir = ce.annual_direct_water_liters(e_it, 1.80)
        w_ind = ce.annual_indirect_water_liters(e_tot, 1.25)
        comb = ce.combined_operational_water_liters(w_dir, w_ind)
        self.assertAlmostEqual(comb["total_m3"], 348_750.0, places=4)
        wue_src = ce.calculate_wue_source(1.80, pue, 1.25)
        self.assertAlmostEqual(e_it * wue_src, comb["total_liters"], places=4)

    def test_08_scope2_carbon(self):
        c = ce.annual_scope2_carbon(100_000_000.0, 0.675)
        self.assertAlmostEqual(c["metric_tonnes_co2"], 67_500.0, places=4)

    def test_09_haversine_distance_and_coordinate_guards(self):
        dist = ce.haversine_distance_km(
            19.1136, 73.0169, 17.4401, 78.3489,
            coord1_class="Exact Facility", coord2_class="Exact Facility",
            require_verified_site=True,
        )
        self.assertTrue(585.0 <= dist <= 605.0)
        for bad in [(91, 0, 0, 0), (-91, 0, 0, 0), (0, 181, 0, 0), (0, -181, 0, 0)]:
            with self.assertRaises(ValueError):
                ce.haversine_distance_km(*bad)
        with self.assertRaises(ValueError):
            ce.haversine_distance_km(
                1.3521, 103.8198, 1.3521, 103.7026,
                coord1_class="Regional Centroid", coord2_class="Verified Campus",
                require_verified_site=True,
            )

    def test_10_sensitivity_analysis(self):
        base = ce.FacilityModelInputs(
            rated_it_power_mw=40.0, load_factor=0.65, pue=1.35,
            wue_site_l_per_kwh=1.80, grid_wcf_l_per_kwh=1.25, grid_ef_kg_co2_per_kwh=0.675,
        )
        res = ce.sensitivity_analysis(
            base,
            {"load_factor": (0.50, 0.80), "pue": (1.25, 1.55), "wue_site_l_per_kwh": (1.20, 2.20)},
        )
        self.assertLess(res["joint_scenarios"]["low_bound"]["combined_water_m3"], res["baseline"]["combined_water_m3"])
        self.assertLess(res["baseline"]["combined_water_m3"], res["joint_scenarios"]["high_bound"]["combined_water_m3"])

    def test_11_reject_nan_and_infinities(self):
        for nf in (float("nan"), float("inf"), float("-inf")):
            with self.assertRaises(ValueError):
                ce.gallons_to_liters(nf)
            with self.assertRaises(ValueError):
                ce.annual_it_energy_kwh(nf, 0.65)
            with self.assertRaises(ValueError):
                ce.annual_facility_electricity_kwh(1000.0, nf)
            with self.assertRaises(ValueError):
                ce.calculate_pue(nf, 1000.0)
            with self.assertRaises(ValueError):
                ce.calculate_wue_site(nf, 1000.0)
            with self.assertRaises(ValueError):
                ce.annual_indirect_water_liters(1000.0, nf)
            with self.assertRaises(ValueError):
                ce.annual_scope2_carbon(1000.0, nf)
            with self.assertRaises(ValueError):
                ce.haversine_distance_km(nf, 73.0, 17.4, 78.3)

    def test_12_zero_denominators_and_negatives_rejected(self):
        with self.assertRaises(ValueError):
            ce.calculate_pue(1000.0, 0.0)
        with self.assertRaises(ValueError):
            ce.calculate_wue_site(1000.0, 0.0)
        with self.assertRaises(ValueError):
            ce.annual_direct_water_liters(-10.0, 1.0)
        with self.assertRaises(ValueError):
            ce.combined_operational_water_liters(-1.0, 10.0)

    def test_13_missing_none_and_bool_rejected(self):
        with self.assertRaises(ValueError):
            ce.annual_it_energy_kwh(None, 0.65)  # type: ignore[arg-type]
        with self.assertRaises(TypeError):
            ce.annual_it_energy_kwh(True, 0.65)  # type: ignore[arg-type]
        with self.assertRaises(ValueError):
            ce.evaluate_facility(None)  # type: ignore[arg-type]

    # --- Strengthened 6-Field Boundary Validation Tests (v4) ---
    def test_14_boundary_rejects_same_scope_different_entity_id(self):
        # Same entity_scope ('Individual Facility'), DIFFERENT entity_id -> MUST FAIL
        b1 = ce.MeasurementBoundary("US-IA-01A", "Individual Facility", "Operational_TTM_PUE", "Q2 2026", "dimensionless", "Metered Facility Electricity")
        b2 = ce.MeasurementBoundary("US-IA-01B", "Individual Facility", "Operational_TTM_PUE", "Q2 2026", "dimensionless", "Metered Facility Electricity")
        with self.assertRaises(ValueError):
            ce.validate_reporting_boundary(b1, b2, require_same_entity_id=True)

    def test_15_boundary_rejects_incompatible_metric_definition(self):
        # Operational TTM PUE vs Design PUE on same entity -> MUST FAIL
        b1 = ce.MeasurementBoundary("IN-MH-01", "Multi-Building Campus", "Operational_TTM_PUE", "Q2 2026", "dimensionless", "Metered Facility Electricity")
        b2 = ce.MeasurementBoundary("IN-MH-01", "Multi-Building Campus", "Design_PUE", "Q2 2026", "dimensionless", "Metered Facility Electricity")
        with self.assertRaises(ValueError):
            ce.validate_reporting_boundary(b1, b2, require_same_metric_definition=True)

    def test_16_boundary_rejects_incompatible_units(self):
        b1 = ce.MeasurementBoundary("US-IA-01C", "Multi-Building Campus", "Annual_Water_Consumption", "CY 2025", "million US gal/yr", "Consumptive Water Use")
        b2 = ce.MeasurementBoundary("US-IA-01C", "Multi-Building Campus", "Annual_Water_Consumption", "CY 2025", "m3/yr", "Consumptive Water Use")
        with self.assertRaises(ValueError):
            ce.validate_reporting_boundary(b1, b2, require_same_units=True)

    def test_17_boundary_rejects_withdrawal_vs_consumption_accounting(self):
        # Mixing Freshwater Withdrawal with Consumptive Water Use -> MUST FAIL
        b1 = ce.MeasurementBoundary("US-IA-01C", "Multi-Building Campus", "Direct_Water", "CY 2025", "L/kWh", "Consumptive Water Use")
        b2 = ce.MeasurementBoundary("US-IA-01C", "Multi-Building Campus", "Grid_WCF", "CY 2025", "L/kWh", "Freshwater Withdrawal")
        with self.assertRaises(ValueError):
            ce.validate_reporting_boundary(b1, b2, require_same_accounting_boundary=True)

    def test_18_boundary_rejects_temporal_mismatch_unless_proxy(self):
        bad_inputs = ce.FacilityModelInputs(
            rated_it_power_mw=40.0, load_factor=0.65, pue=1.11,
            wue_site_l_per_kwh=1.50, grid_wcf_l_per_kwh=1.25, grid_ef_kg_co2_per_kwh=0.348,
            entity_id="US-OK-01", entity_scope="Multi-Building Campus",
            pue_scope="Multi-Building Campus", pue_period="Q2 2026",
            wue_scope="Multi-Building Campus", wue_period="CY 2023",
            allow_proxy_scenario=False,
        )
        with self.assertRaises(ValueError):
            ce.evaluate_facility(bad_inputs)

        proxy_inputs = ce.FacilityModelInputs(**{**bad_inputs.__dict__, "allow_proxy_scenario": True})
        out = ce.evaluate_facility(proxy_inputs)
        self.assertTrue(out["is_proxy_scenario"])
        self.assertTrue(any("reporting_period mismatch" in w for w in out["boundary_warnings"]))

    def test_19_parent_child_duplicate_counting_prevented(self):
        # Combining child facility US-IA-01A with parent campus US-IA-01C MUST FAIL
        mixed = [
            {"record_id": "US-IA-01A", "parent_entity_id": "US-IA-01C"},
            {"record_id": "US-IA-01C", "parent_entity_id": None},
        ]
        with self.assertRaises(ValueError):
            ce.validate_no_parent_child_overlap(mixed)

        # Children only (Group A individual PUEs) -> VALID
        children_only = [
            {"record_id": "US-IA-01A", "parent_entity_id": "US-IA-01C"},
            {"record_id": "US-IA-01B", "parent_entity_id": "US-IA-01C"},
        ]
        self.assertTrue(ce.validate_no_parent_child_overlap(children_only)["valid"])

    def test_20_parent_child_campus_only_valid(self):
        # Parent campuses only (Group B CY 2025 water) -> VALID
        parents_only = [
            {"record_id": "US-IA-01C", "parent_entity_id": None},
            {"record_id": "US-OR-01D", "parent_entity_id": None},
            {"record_id": "US-GA-01", "parent_entity_id": None},
        ]
        res = ce.validate_no_parent_child_overlap(parents_only)
        self.assertTrue(res["valid"])
        self.assertEqual(res["record_count"], 3)


if __name__ == "__main__":
    unittest.main(verbosity=2)
