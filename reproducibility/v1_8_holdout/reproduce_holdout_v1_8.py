#!/usr/bin/env python3
"""
Reproducible OVH-8 / All-10 International Holdout Benchmark & Ablation Runner
for DHARA & AEC-PI (V1.8 Frozen Parameters).

Usage (requires internet once to fetch hourly ERA5 weather from Open-Meteo):
    python reproduce_holdout_v1_8.py
"""

import hashlib
import json
import math
import sys
import urllib.request
from pathlib import Path

HOLDOUT_SITES = [
    ("NREL_ESIF", "NREL ESIF (US)", "NREL", 39.7406, -105.1686, 0.70, 1.034, "hybrid_dry_open_tower", True, False, False),
    ("OVH_RBX", "OVH Roubaix (FR)", "OVHcloud", 50.6942, 3.1746, 0.29, 1.30, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_GRA", "OVH Gravelines (FR)", "OVHcloud", 50.9869, 2.1275, 0.20, 1.21, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_SBG", "OVH Strasbourg (FR)", "OVHcloud", 48.5734, 7.7521, 0.39, 1.19, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_ERI", "OVH Erith (UK)", "OVHcloud", 51.4800, 0.1750, 0.18, 1.19, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_LIM", "OVH Limburg (DE)", "OVHcloud", 50.3880, 8.0630, 0.21, 1.19, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_WAW", "OVH Warsaw (PL)", "OVHcloud", 52.1672, 20.9679, 0.42, 1.25, "dlc_dry_cooler_assist", True, True, True),
    ("OVH_VIN", "OVH Vint Hill (US)", "OVHcloud", 38.7490, -77.6720, 0.40, 1.36, "dlc_dry_cooler_assist", True, True, False),
    ("OVH_HIL", "OVH Hillsboro (US)", "OVHcloud", 45.5229, -122.9898, 1.31, 1.27, "dlc_dry_cooler_assist", True, True, False),
    ("OVH_BHS", "OVH Beauharnois (CA)", "OVHcloud", 45.3150, -73.8730, 0.86, 1.21, "dlc_dry_cooler_assist", False, False, False),
]

FROZEN_ARCHITECTURES = {
    "open_cooling_tower": {
        "f_max": 0.80, "t_c": 10.0, "k": 0.30, "t_on": 2.0, "t_full": 18.0,
        "rh_cut": 98.0, "coc": 4.0, "w_nc": 0.08, "alpha_el0": 0.08,
        "alpha_dry": 0.08, "alpha_mech": 0.14, "d_frac": 0.002,
    },
    "hybrid_dry_open_tower": {
        "f_max": 0.65, "t_c": 16.0, "k": 0.32, "t_on": 8.0, "t_full": 24.0,
        "rh_cut": 95.0, "coc": 4.5, "w_nc": 0.08, "alpha_el0": 0.08,
        "alpha_dry": 0.10, "alpha_mech": 0.18, "d_frac": 0.002,
    },
    "dlc_dry_cooler_assist": {
        "f_max": 0.35, "t_c": 24.0, "k": 0.35, "t_on": 17.0, "t_full": 31.0,
        "rh_cut": 92.0, "coc": 5.0, "w_nc": 0.08, "alpha_el0": 0.07,
        "alpha_dry": 0.07, "alpha_mech": 0.09, "d_frac": 0.001,
    },
    "adiabatic_air_chiller": {
        "f_max": 0.45, "t_c": 27.0, "k": 0.35, "t_on": 20.0, "t_full": 34.0,
        "rh_cut": 85.0, "coc": 4.0, "w_nc": 0.08, "alpha_el0": 0.08,
        "alpha_dry": 0.11, "alpha_mech": 0.22, "d_frac": 0.001,
    },
    "pure_dry_air_cooled": {
        "f_max": 0.00, "t_c": 50.0, "k": 0.35, "t_on": 50.0, "t_full": 60.0,
        "rh_cut": 85.0, "coc": 4.0, "w_nc": 0.08, "alpha_el0": 0.08,
        "alpha_dry": 0.12, "alpha_mech": 0.26, "d_frac": 0.000,
    },
}


def clip(x: float, lo: float, hi: float) -> float:
    return min(max(x, lo), hi)


def stull_wet_bulb(t_db: float, rh: float) -> float:
    rh_c = clip(rh, 5.0, 99.0)
    return (
        t_db * math.atan(0.151977 * math.sqrt(rh_c + 8.313659))
        + math.atan(t_db + rh_c)
        - math.atan(rh_c - 1.676331)
        + 0.00391838 * (rh_c ** 1.5) * math.atan(0.023101 * rh_c)
        - 4.686035
    )


def moist_air_density(t_db: float, rh: float, p_hpa: float) -> float:
    t_k = t_db + 273.15
    p_pa = p_hpa * 100.0
    e_sat = 610.78 * math.exp((17.27 * t_db) / (t_db + 237.3))
    p_v = clip(rh / 100.0, 0.0, 1.0) * e_sat
    p_d = max(p_pa - p_v, 1000.0)
    return p_d / (287.05 * t_k) + p_v / (461.5 * t_k)


def phi_rh(rh: float, rh_cut: float) -> float:
    return clip(1.0 - 0.95 * (rh - (rh_cut - 12.0)) / 20.0, 0.05, 1.0)


def run_coupled_hourly(
    weather: dict,
    params: dict,
    model: str = "C",
    p_it_op_mw: float = 10.0,
    mean_util: float = 0.65,
    t_c_override: float = None,
    f_max_override: float = None,
    w_nc_override: float = None,
    coc_override: float = None,
    use_static_ot: bool = False,
    use_monthly_heuristic: bool = False,
) -> dict:
    t_arr = weather["temperature_2m"]
    rh_arr = weather["relative_humidity_2m"]
    p_arr = weather["surface_pressure"]
    n_hrs = len(t_arr)

    f_max = params["f_max"] if f_max_override is None else f_max_override
    t_c = params["t_c"] if t_c_override is None else t_c_override
    k = params["k"]
    t_on = params["t_on"] + (t_c - params["t_c"])
    t_full = params["t_full"] + (t_c - params["t_c"])
    rh_cut = params["rh_cut"]
    coc = params["coc"] if coc_override is None else coc_override
    w_nc = params["w_nc"] if w_nc_override is None else w_nc_override
    alpha_el0 = params["alpha_el0"]
    alpha_dry = params["alpha_dry"]
    alpha_mech = params["alpha_mech"]
    d_frac = params["d_frac"]

    monthly_t = []
    if use_monthly_heuristic:
        chunk = max(1, n_hrs // 12)
        for m in range(12):
            seg = t_arr[m * chunk : (m + 1) * chunk if m < 11 else n_hrs]
            monthly_t.append(sum(seg) / len(seg))

    e_it_kwh = 0.0
    e_tot_kwh = 0.0
    w_evap_ml = 0.0

    for idx in range(n_hrs):
        h = idx % 24
        t_db = t_arr[idx]
        rh = rh_arr[idx]
        p_hpa = p_arr[idx]
        t_wb = stull_wet_bulb(t_db, rh)
        lam = clip(mean_util * (1.05 if 9 <= h <= 19 else 0.95), 0.10, 0.95)
        p_it = p_it_op_mw * lam

        if use_static_ot:
            f_ev = 0.80
            coc_eff = 4.0
        elif use_monthly_heuristic:
            m_idx = min(11, idx // max(1, n_hrs // 12))
            f_ev = f_max if monthly_t[m_idx] > t_c else 0.0
            coc_eff = coc
        else:
            coc_eff = coc
            phi = phi_rh(rh, rh_cut)
            if model == "A":
                f_ev = f_max if (t_db > t_c and rh < rh_cut) else 0.0
            elif model == "B":
                ramp = clip((t_db - t_on) / max(t_full - t_on, 1e-6), 0.0, 1.0)
                f_ev = f_max * ramp * phi
            elif model == "C":
                z = clip(k * (t_db - t_c), -40.0, 40.0)
                f_ev = (f_max / (1.0 + math.exp(-z))) * phi
            elif model == "D":
                rho = moist_air_density(t_db, rh, p_hpa)
                t_eff_c = t_c - 2.5 * (lam - 0.65) - 3.0 * (1.0 - rho / 1.204)
                z = clip(k * (t_db - t_eff_c), -40.0, 40.0)
                dt_wb = max(t_db - t_wb, 0.0)
                psi = phi * clip(dt_wb / 8.0, 0.15, 1.0)
                f_ev = (f_max / (1.0 + math.exp(-z))) * psi
            else:
                raise ValueError(f"Unknown model: {model}")

        alpha_el = alpha_el0 + 0.03 * max(0.0, 0.65 - lam)
        alpha_cool = alpha_dry + alpha_mech * clip((t_db - 15.0) / 22.0, 0.0, 1.0) * (1.0 - 0.18 * f_ev)
        p_tot = p_it * (1.0 + alpha_el + alpha_cool)
        q_rej = p_it * (1.0 + 0.70 * alpha_el + 0.65 * alpha_cool)
        h_fg = 2501.3 - 2.361 * t_wb

        w_evap_ml += (3.6 * q_rej * f_ev) / (1.0 * h_fg)
        e_it_kwh += p_it * 1000.0
        e_tot_kwh += p_tot * 1000.0

    w_blow_ml = w_evap_ml / max(coc_eff - 1.0, 0.5)
    w_drift_ml = d_frac * w_evap_ml
    w_noncool_ml = (w_nc * e_it_kwh) / 1e6
    w_gross_ml = w_evap_ml + w_blow_ml + w_drift_ml + w_noncool_ml
    w_withdraw_ml = w_gross_ml
    w_consumed_ml = w_evap_ml + w_drift_ml + 0.15 * w_noncool_ml
    w_discharge_ml = w_blow_ml + 0.85 * w_noncool_ml
    closure_residual = abs(w_withdraw_ml - (w_consumed_ml + w_discharge_ml))
    assert closure_residual < 1e-9, f"Mass balance residual {closure_residual}"

    return {
        "pue": e_tot_kwh / e_it_kwh,
        "wue_total_site_withdraw_l_per_kwh_it": (w_withdraw_ml * 1e6) / e_it_kwh,
        "wue_cool_withdraw_l_per_kwh_it": ((w_evap_ml + w_blow_ml + w_drift_ml) * 1e6) / e_it_kwh,
        "wue_cool_consumptive_l_per_kwh_it": ((w_evap_ml + w_drift_ml) * 1e6) / e_it_kwh,
        "wue_total_site_consumed_l_per_kwh_it": (w_consumed_ml * 1e6) / e_it_kwh,
        "closure_residual_ml": closure_residual,
    }


def fetch_or_load_weather(cache_path: Path) -> dict:
    if cache_path.exists():
        with open(cache_path, "r", encoding="utf-8") as f:
            return json.load(f)

    cache = {}
    for s in HOLDOUT_SITES:
        sid, name, _, lat, lon, *_ = s
        url = (
            "https://archive-api.open-meteo.com/v1/era5"
            f"?latitude={lat}&longitude={lon}"
            "&start_date=2024-09-01&end_date=2025-08-31"
            "&hourly=temperature_2m,relative_humidity_2m,surface_pressure"
            "&timezone=UTC"
        )
        print(f"Fetching ERA5 FY25 (2024-09-01 to 2025-08-31) for {name}...")
        req = urllib.request.Request(url, headers={"User-Agent": "DHARA-AECPI-Reproducibility/1.8"})
        with urllib.request.urlopen(req, timeout=30) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        cache[sid] = payload["hourly"]

    with open(cache_path, "w", encoding="utf-8") as f:
        json.dump(cache, f)
    return cache


def compute_metrics(rows: list, pred_key: str, low_key: str = None, high_key: str = None) -> dict:
    n = len(rows)
    ape = [abs(r[pred_key] - r["obs_wue"]) / r["obs_wue"] * 100.0 for r in rows]
    ae = [abs(r[pred_key] - r["obs_wue"]) for r in rows]
    bias = [r[pred_key] - r["obs_wue"] for r in rows]
    res = {"n": n, "mape": sum(ape) / n, "mae": sum(ae) / n, "bias": sum(bias) / n}
    if low_key and high_key:
        cov = [1.0 if r[low_key] <= r["obs_wue"] <= r[high_key] else 0.0 for r in rows]
        width = [r[high_key] - r[low_key] for r in rows]
        res["coverage_pct"] = 100.0 * sum(cov) / n
        res["mean_width"] = sum(width) / n
    return res


def main():
    cache_path = Path("era5_holdout_cache.json")
    weather_db = fetch_or_load_weather(cache_path)
    cache_sha = hashlib.sha256(json.dumps(weather_db, sort_keys=True).encode()).hexdigest()[:16]
    print(f"\nWeather dataset SHA-256 prefix: {cache_sha}")

    PRIMARY_FIELD = "wue_total_site_withdraw_l_per_kwh_it"
    CONSUMPTIVE_FIELD = "wue_cool_consumptive_l_per_kwh_it"

    results = []
    for s in HOLDOUT_SITES:
        sid, name, op, lat, lon, obs_wue, obs_pue, arch, in_c9, in_o8, in_e6 = s
        w = weather_db[sid]
        p = FROZEN_ARCHITECTURES[arch]
        coc_site = 12.8 if sid == "NREL_ESIF" else p["coc"]

        row = {
            "id": sid, "site": name, "arch": arch, "obs_wue": obs_wue, "obs_pue": obs_pue,
            "in_c9": in_c9, "in_o8": in_o8, "in_e6": in_e6,
            "prior": 0.35, "prior_lo": 0.15, "prior_hi": 0.55,
        }
        row["static_ot"] = run_coupled_hourly(w, FROZEN_ARCHITECTURES["open_cooling_tower"], use_static_ot=True)[PRIMARY_FIELD]
        row["monthly"] = run_coupled_hourly(w, p, coc_override=coc_site, use_monthly_heuristic=True)[PRIMARY_FIELD]

        for m in ["A", "B", "C", "D"]:
            out = run_coupled_hourly(w, p, model=m, coc_override=coc_site)
            row[f"mod_{m}"] = out[PRIMARY_FIELD]
            row[f"mod_{m}_cons"] = out[CONSUMPTIVE_FIELD]

        lo_out = run_coupled_hourly(w, p, model="C", mean_util=0.85, t_c_override=p["t_c"] + 4.0, w_nc_override=0.03, coc_override=coc_site)
        hi_out = run_coupled_hourly(w, p, model="C", mean_util=0.45, t_c_override=p["t_c"] - 4.0, w_nc_override=0.15, coc_override=coc_site)
        row["mod_C_lo"] = min(lo_out[PRIMARY_FIELD], hi_out[PRIMARY_FIELD])
        row["mod_C_hi"] = max(lo_out[PRIMARY_FIELD], hi_out[PRIMARY_FIELD])

        for alt_arch in ["hybrid_dry_open_tower", "open_cooling_tower"]:
            row[f"ablate_{alt_arch}"] = run_coupled_hourly(w, FROZEN_ARCHITECTURES[alt_arch], model="C")[PRIMARY_FIELD]

        results.append(row)

    subsets = {
        "All-10": results,
        "Clean-9": [r for r in results if r["in_c9"]],
        "OVH-8": [r for r in results if r["in_o8"]],
        "Europe-6": [r for r in results if r["in_e6"]],
    }

    print(f"\n=== PRIMARY METRICS (Output Field: {PRIMARY_FIELD}) ===")
    models = [
        ("Static OT", "static_ot", None, None),
        ("Monthly", "monthly", None, None),
        ("Fixed Prior", "prior", "prior_lo", "prior_hi"),
        ("Model A", "mod_A", None, None),
        ("Model B", "mod_B", None, None),
        ("Model C", "mod_C", "mod_C_lo", "mod_C_hi"),
        ("Model D", "mod_D", None, None),
    ]
    for sub_name, sub_rows in subsets.items():
        print(f"\n--- {sub_name} (n={len(sub_rows)}) ---")
        for label, key, lo, hi in models:
            m = compute_metrics(sub_rows, key, lo, hi)
            extra = f" | Cov={m['coverage_pct']:.1f}% Width={m['mean_width']:.3f}" if lo else ""
            print(f"  {label:12s}: MAPE={m['mape']:6.1f}% | MAE={m['mae']:.4f} | Bias={m['bias']:+.4f}{extra}")

    print("\n=== OVH-8 ABLATION (Numerator & Archetype Sensitivity on Model C) ===")
    ovh8 = subsets["OVH-8"]
    for label, key in [
        ("Default dlc_dry_cooler_assist (Withdrawal)", "mod_C"),
        ("Default dlc_dry_cooler_assist (Consumptive)", "mod_C_cons"),
        ("Alt hybrid_dry_open_tower (Withdrawal)", "ablate_hybrid_dry_open_tower"),
        ("Alt open_cooling_tower (Withdrawal)", "ablate_open_cooling_tower"),
    ]:
        m = compute_metrics(ovh8, key)
        print(f"  {label:44s}: MAPE={m['mape']:6.1f}% | MAE={m['mae']:.4f} | Bias={m['bias']:+.4f}")

    print("\n=== PER-SITE PREDICTIONS (Model C Withdrawal + Interval) ===")
    for r in results:
        print(
            f"  {r['site']:22s} | Obs={r['obs_wue']:.2f} | OT={r['static_ot']:.4f} | "
            f"Mon={r['monthly']:.4f} | A={r['mod_A']:.4f} B={r['mod_B']:.4f} "
            f"C={r['mod_C']:.4f} [{r['mod_C_lo']:.3f},{r['mod_C_hi']:.3f}] D={r['mod_D']:.4f}"
        )

    with open("holdout_results_v1_8.json", "w", encoding="utf-8") as f:
        json.dump({"weather_sha256": cache_sha, "primary_field": PRIMARY_FIELD, "per_site": results}, f, indent=2)
    print("\nSaved holdout_results_v1_8.json successfully.")


if __name__ == "__main__":
    main()