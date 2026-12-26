"""
CGWB Groundwater Research Automation Pipeline (Phase 7)
-------------------------------------------------------
Reusable, non-destructive, reproducible processing, validation, candidate
monitoring-location matching, coverage analysis, OLS/Theil-Sen trend analysis,
data-center spatial screening, and deliverable generation for CGWB datasets.

Absolute Protection Rules:
  - Never modifies original PDFs in data/phase6_manual_downloads/cgwb_originals/
  - Never modifies intermediate CGWB_Study_Districts_Groundwater_Extract.xlsx
  - Never deletes duplicate-looking records silently
  - Never converts missing/unavailable measurements into 0
  - Never merges distinct monitoring wells or infers data-center causation
"""

from __future__ import annotations

import argparse
import csv
import difflib
import hashlib
import json
import logging
import math
import re
import sqlite3
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import openpyxl

BASE_DIR = Path(__file__).resolve().parent.parent
ORIG_DIR = BASE_DIR / "data" / "phase6_manual_downloads" / "cgwb_originals"
PROC_SRC_DIR = BASE_DIR / "data" / "phase6_manual_downloads" / "cgwb_processed"
OUT_DATA_DIR = BASE_DIR / "data" / "processed" / "cgwb"
OUT_REPORT_DIR = BASE_DIR / "reports" / "cgwb_groundwater"
OUT_CHART_DIR = OUT_REPORT_DIR / "charts"
DB_PATH = BASE_DIR / "data" / "sustainability_platform.db"
LOG_PATH = OUT_REPORT_DIR / "cgwb_pipeline.log"

DEFAULT_STUDY_YEARS = (2016, 2025)
SEASONS_ORDER = ("January", "Pre-monsoon", "August", "November_Post-monsoon")
LOCAL_SCREENING_KM = 15.0
MAX_SCREENING_KM = 50.0

# Configurable study districts grouped by state (canonical names)
STUDY_DISTRICTS: Dict[str, List[str]] = {
    "Telangana": ["Hyderabad", "Ranga Reddy"],
    "Maharashtra": ["Mumbai", "Mumbai Suburban", "Thane", "Raigad"],
    "Tamil Nadu": ["Chennai", "Kancheepuram", "Chengalpattu"],
    "Uttar Pradesh": ["Gautam Buddha Nagar"],
}

# Documented alias mapping (preserves original district column; never merges distinct admin units)
DISTRICT_ALIAS_MAPPING: Dict[str, str] = {
    "hyderabad": "Hyderabad",
    "ranga reddy": "Ranga Reddy",
    "rangareddy": "Ranga Reddy",
    "k.v. rangareddy": "Ranga Reddy",
    "kv rangareddy": "Ranga Reddy",
    "mumbai": "Mumbai",
    "mumbai city": "Mumbai",
    "mumbai suburban": "Mumbai Suburban",
    "mumbai (suburban)": "Mumbai Suburban",
    "thane": "Thane",
    "raigad": "Raigad",
    "raigarh (mh)": "Raigad",
    "chennai": "Chennai",
    "kancheepuram": "Kancheepuram",
    "kanchipuram": "Kancheepuram",
    "chengalpattu": "Chengalpattu",
    "chengalpet": "Chengalpattu",
    "gautam buddha nagar": "Gautam Buddha Nagar",
    "gautam budh nagar": "Gautam Buddha Nagar",
    "gautambuddha nagar": "Gautam Buddha Nagar",
}

SEASON_NORMALIZATION: Dict[str, str] = {
    "january": "January",
    "jan": "January",
    "pre-monsoon": "Pre-monsoon",
    "premonsoon": "Pre-monsoon",
    "pre monsoon": "Pre-monsoon",
    "may": "Pre-monsoon",
    "august": "August",
    "aug": "August",
    "november_post-monsoon": "November_Post-monsoon",
    "november": "November_Post-monsoon",
    "post-monsoon": "November_Post-monsoon",
    "post monsoon": "November_Post-monsoon",
    "nov": "November_Post-monsoon",
}

SOURCE_PDF_METADATA: Dict[str, Dict[str, Any]] = {
    "Pre-monsoon_WL_1994-2025.txt": {
        "source_dataset": "CGWB_Pre_Monsoon_1994_2025",
        "original_source_file": "Pre-monsoon_WL_1994-2025.pdf",
        "source_season": "Pre-monsoon",
        "declared_unit": "m bgl",
        "coverage_limit": "1994–2025 (study districts present across 1994–2025; uneven by district/year)",
    },
    "January.txt": {
        "source_dataset": "CGWB_January_1994_2025",
        "original_source_file": "January_WL_1994-2025.pdf",
        "source_season": "January",
        "declared_unit": "m bgl",
        "coverage_limit": "1994–2025 (January 2026 not included unless supplied separately)",
    },
    "august.txt": {
        "source_dataset": "CGWB_August_1994_2023",
        "original_source_file": "august_wl_1994-2023_compressed.pdf",
        "source_season": "August",
        "declared_unit": "m bgl",
        "coverage_limit": "1994–2023 (source compilation ends in August 2023; 2024–2025 absent)",
    },
    "post-monsoon_wl_1994-2023_compressed.txt": {
        "source_dataset": "CGWB_November_Post_Monsoon_1994_2023",
        "original_source_file": "post-monsoon_wl_1994-2023_compressed.pdf",
        "source_season": "November_Post-monsoon",
        "declared_unit": "m bgl",
        "coverage_limit": "Study-district observations yielded only for 2020–2023 in this file",
    },
}

MIN_TREND_OBS = 5
MIN_TREND_UNIQUE_YEARS = 4
MIN_TREND_SPAN_YEARS = 3.0
MIN_MEANINGFUL_SLOPE_M_YR = 0.05


def setup_logger() -> logging.Logger:
    OUT_REPORT_DIR.mkdir(parents=True, exist_ok=True)
    logger = logging.getLogger("cgwb_pipeline")
    logger.setLevel(logging.INFO)
    if not logger.handlers:
        fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
        fh = logging.FileHandler(LOG_PATH, encoding="utf-8")
        fh.setFormatter(fmt)
        sh = logging.StreamHandler()
        sh.setFormatter(fmt)
        logger.addHandler(fh)
        logger.addHandler(sh)
    return logger


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2.0 * r * math.asin(math.sqrt(min(1.0, max(0.0, a))))


def normalize_district(raw_district: Optional[str]) -> str:
    if not raw_district:
        return ""
    cleaned = re.sub(r"\s+", " ", str(raw_district).strip())
    return DISTRICT_ALIAS_MAPPING.get(cleaned.lower(), cleaned)


def normalize_season(raw_season: Optional[str], source_file: str = "") -> str:
    if raw_season:
        key = re.sub(r"\s+", " ", str(raw_season).strip()).lower()
        if key in SEASON_NORMALIZATION:
            return SEASON_NORMALIZATION[key]
    sf = source_file.lower()
    if "jan" in sf:
        return "January"
    if "pre" in sf:
        return "Pre-monsoon"
    if "aug" in sf:
        return "August"
    if "post" in sf or "nov" in sf:
        return "November_Post-monsoon"
    return str(raw_season or "").strip()


def parse_iso_date(raw_date: Any) -> Optional[str]:
    """Convert supported CGWB date formats into strict ISO YYYY-MM-DD, never inventing dates."""
    if raw_date is None:
        return None
    if isinstance(raw_date, datetime):
        return raw_date.strftime("%Y-%m-%d")
    s = str(raw_date).strip()
    if not s or s.lower() in {"na", "n/a", "null", "none", "-", "--"}:
        return None
    # Strip trailing time if present like '2025-05-24 00:00:00'
    s_head = s.split()[0]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d-%m-%y", "%d/%m/%Y", "%d/%m/%y", "%Y/%m/%d"):
        try:
            dt = datetime.strptime(s_head, fmt)
            if dt.year < 1980 or dt.year > 2035:
                return None
            return dt.strftime("%Y-%m-%d")
        except ValueError:
            continue
    return None


def parse_depth_m_bgl(raw_val: Any, unit_confirmed: bool = True) -> Optional[float]:
    """Parse depth to water in m bgl; never convert missing/null text into 0."""
    if not unit_confirmed or raw_val is None or isinstance(raw_val, bool):
        return None
    if isinstance(raw_val, (int, float)):
        v = float(raw_val)
        return round(v, 4) if math.isfinite(v) else None
    s = str(raw_val).strip()
    if not s or s.lower() in {"na", "n/a", "null", "none", "dry", "blocked", "-", "--", "nan"}:
        return None
    try:
        v = float(s)
        return round(v, 4) if math.isfinite(v) else None
    except ValueError:
        return None


def validate_coordinates(lat_raw: Any, lon_raw: Any) -> Tuple[Optional[float], Optional[float], bool, bool]:
    """Return (lat, lon, missing_flag, invalid_flag) for Indian study coordinates."""
    if lat_raw is None or lon_raw is None or str(lat_raw).strip() == "" or str(lon_raw).strip() == "":
        return None, None, True, False
    try:
        lat = float(lat_raw)
        lon = float(lon_raw)
    except (TypeError, ValueError):
        return None, None, False, True
    if not (math.isfinite(lat) and math.isfinite(lon)):
        return None, None, False, True
    if lat == 0.0 and lon == 0.0:
        return lat, lon, False, True
    # Global validity plus India geographical sanity envelope (6..38 N, 68..98 E)
    if not (6.0 <= lat <= 38.0 and 68.0 <= lon <= 98.0):
        return lat, lon, False, True
    return round(lat, 6), round(lon, 6), False, False


def _betacf(a: float, b: float, x: float) -> float:
    max_iter = 200
    eps = 3.0e-7
    fpmin = 1.0e-30
    qab = a + b
    qap = a + 1.0
    qam = a - 1.0
    c = 1.0
    d = 1.0 - qab * x / qap
    if abs(d) < fpmin:
        d = fpmin
    d = 1.0 / d
    h = d
    for m in range(1, max_iter + 1):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1.0 + aa * d
        if abs(d) < fpmin:
            d = fpmin
        c = 1.0 + aa / c
        if abs(c) < fpmin:
            c = fpmin
        d = 1.0 / d
        delta = d * c
        h *= delta
        if abs(delta - 1.0) < eps:
            break
    return h


def _betainc(a: float, b: float, x: float) -> float:
    if x <= 0.0:
        return 0.0
    if x >= 1.0:
        return 1.0
    bt = math.exp(math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b) + a * math.log(x) + b * math.log(1.0 - x))
    if x < (a + 1.0) / (a + b + 2.0):
        return bt * _betacf(a, b, x) / a
    return 1.0 - bt * _betacf(b, a, 1.0 - x) / b


def student_t_two_sided_p(t_abs: float, df: int) -> float:
    """Pure-Python exact two-sided Student's t p-value."""
    if df <= 0:
        return 1.0
    if not math.isfinite(t_abs):
        return 0.0
    x = df / (df + t_abs * t_abs)
    return max(0.0, min(1.0, _betainc(0.5 * df, 0.5, x)))


def student_t_crit_95(df: int) -> float:
    """Pure-Python 95% two-sided Student's t critical value via binary search."""
    if df <= 0:
        return 1.96
    lo, hi = 1.95, 13.0
    for _ in range(50):
        mid = 0.5 * (lo + hi)
        if student_t_two_sided_p(mid, df) > 0.05:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def compute_trend_metrics(points: Sequence[Tuple[str, float]]) -> Dict[str, Any]:
    """
    Compute OLS slope, R^2, p-value, 95% CI, and Theil-Sen robust slope for dated
    observations at ONE monitoring location and ONE season.
    """
    parsed: List[Tuple[float, int, str, float]] = []
    for d_str, val in points:
        iso = parse_iso_date(d_str)
        if iso is None or val is None:
            continue
        dt = datetime.strptime(iso, "%Y-%m-%d")
        parsed.append((dt.toordinal() / 365.25, dt.year, iso, float(val)))

    parsed.sort(key=lambda t: t[2])
    n = len(parsed)
    unique_years = len({p[1] for p in parsed})
    if n == 0:
        return {
            "observation_count": 0,
            "unique_years_count": 0,
            "first_observation_date": None,
            "last_observation_date": None,
            "mean_depth_m_bgl": None,
            "min_depth_m_bgl": None,
            "max_depth_m_bgl": None,
            "ols_slope_m_per_yr": None,
            "theil_sen_slope_m_per_yr": None,
            "r_squared": None,
            "ols_p_value": None,
            "ols_ci_95_low": None,
            "ols_ci_95_high": None,
            "meets_min_data_rule": False,
            "trend_classification": "Insufficient observations",
        }

    xs = [p[0] for p in parsed]
    ys = [p[3] for p in parsed]
    span_years = max(xs) - min(xs)
    meets_rule = n >= MIN_TREND_OBS and unique_years >= MIN_TREND_UNIQUE_YEARS and span_years >= MIN_TREND_SPAN_YEARS

    mean_y = sum(ys) / n
    min_y = min(ys)
    max_y = max(ys)

    ols_slope = None
    r_sq = None
    p_val = None
    ci_low = None
    ci_high = None
    ts_slope = None

    if n >= 3 and len(set(xs)) >= 2:
        mx = sum(xs) / n
        sxx = sum((x - mx) ** 2 for x in xs)
        sxy = sum((x - mx) * (y - mean_y) for x, y in zip(xs, ys))
        syy = sum((y - mean_y) ** 2 for y in ys)
        if sxx > 0:
            slope = sxy / sxx
            intercept = mean_y - slope * mx
            ss_res = sum((y - (intercept + slope * x)) ** 2 for x, y in zip(xs, ys))
            ols_slope = round(slope, 4)
            r_sq = round(1.0 - (ss_res / syy), 4) if syy > 0 else 0.0
            df = n - 2
            se = math.sqrt((ss_res / df) / sxx) if df > 0 and ss_res >= 0 else 0.0
            if se > 0:
                t_stat = abs(slope) / se
                p_val = round(student_t_two_sided_p(t_stat, df), 6)
                t_crit = student_t_crit_95(df)
                ci_low = round(slope - t_crit * se, 4)
                ci_high = round(slope + t_crit * se, 4)
            else:
                p_val = 0.0 if abs(slope) > 0 else 1.0
                ci_low = ols_slope
                ci_high = ols_slope

        # Theil-Sen median pairwise slope
        pair_slopes: List[float] = []
        for i in range(n):
            for j in range(i + 1, n):
                dx = xs[j] - xs[i]
                if abs(dx) > 1e-6:
                    pair_slopes.append((ys[j] - ys[i]) / dx)
        if pair_slopes:
            pair_slopes.sort()
            m_idx = len(pair_slopes) // 2
            if len(pair_slopes) % 2 == 1:
                ts_val = pair_slopes[m_idx]
            else:
                ts_val = 0.5 * (pair_slopes[m_idx - 1] + pair_slopes[m_idx])
            ts_slope = round(ts_val, 4)

    if not meets_rule or ols_slope is None:
        classification = "Insufficient observations"
    elif p_val is not None and p_val < 0.05 and abs(ols_slope) >= MIN_MEANINGFUL_SLOPE_M_YR:
        classification = "Groundwater depth increasing" if ols_slope > 0 else "Groundwater depth decreasing"
    else:
        classification = "No statistically significant trend"

    return {
        "observation_count": n,
        "unique_years_count": unique_years,
        "first_observation_date": parsed[0][2],
        "last_observation_date": parsed[-1][2],
        "mean_depth_m_bgl": round(mean_y, 3),
        "min_depth_m_bgl": round(min_y, 3),
        "max_depth_m_bgl": round(max_y, 3),
        "ols_slope_m_per_yr": ols_slope if meets_rule else None,
        "theil_sen_slope_m_per_yr": ts_slope if meets_rule else None,
        "r_squared": r_sq if meets_rule else None,
        "ols_p_value": p_val if meets_rule else None,
        "ols_ci_95_low": ci_low if meets_rule else None,
        "ols_ci_95_high": ci_high if meets_rule else None,
        "meets_min_data_rule": meets_rule,
        "trend_classification": classification,
    }


def discover_source_files(logger: logging.Logger) -> Dict[str, Any]:
    """Detect CGWB PDFs, intermediate Excel workbook, and any supplementary CSV/XLSX files."""
    pdfs = sorted(ORIG_DIR.glob("*.pdf")) if ORIG_DIR.exists() else []
    workbooks = sorted(PROC_SRC_DIR.glob("*.xlsx")) if PROC_SRC_DIR.exists() else []
    extra_csvs = sorted(PROC_SRC_DIR.glob("*.csv")) if PROC_SRC_DIR.exists() else []
    extra_orig_csvs = sorted(ORIG_DIR.glob("*.csv")) if ORIG_DIR.exists() else []

    inventory: List[Dict[str, Any]] = []
    for p in pdfs:
        inventory.append({
            "file_name": p.name,
            "file_type": "Original CGWB PDF",
            "relative_path": str(p.relative_to(BASE_DIR)).replace("\\", "/"),
            "size_bytes": p.stat().st_size,
            "readable": p.exists() and p.stat().st_size > 0,
        })
    for w in workbooks:
        inventory.append({
            "file_name": w.name,
            "file_type": "Intermediate Extracted Workbook",
            "relative_path": str(w.relative_to(BASE_DIR)).replace("\\", "/"),
            "size_bytes": w.stat().st_size,
            "readable": w.exists() and w.stat().st_size > 0,
        })
    for c in extra_csvs + extra_orig_csvs:
        inventory.append({
            "file_name": c.name,
            "file_type": "Supplementary CSV",
            "relative_path": str(c.relative_to(BASE_DIR)).replace("\\", "/"),
            "size_bytes": c.stat().st_size,
            "readable": c.exists() and c.stat().st_size > 0,
        })
    logger.info("Discovered %d PDFs, %d workbooks, %d extra CSVs.", len(pdfs), len(workbooks), len(extra_csvs) + len(extra_orig_csvs))
    return {"pdfs": pdfs, "workbooks": workbooks, "extra_csvs": extra_csvs + extra_orig_csvs, "inventory": inventory}


def audit_source_workbook_and_pdfs(
    sources: Dict[str, Any],
    logger: logging.Logger,
    verify_pdfs: bool = True,
) -> Dict[str, Any]:
    """Verify PDF readability, workbook sheet structure, and sample PDF cross-check."""
    pdf_checks: List[Dict[str, Any]] = []
    if verify_pdfs:
        import pypdf  # installed in venv specifically for PDF verification

        for p in sources["pdfs"]:
            try:
                reader = pypdf.PdfReader(str(p))
                page0 = (reader.pages[0].extract_text() or "").splitlines() if reader.pages else []
                header_line = page0[0] if page0 else ""
                pdf_checks.append({
                    "file_name": p.name,
                    "pages": len(reader.pages),
                    "readable": True,
                    "header_line": header_line,
                    "unit_confirmed_mbgl": "mbgl" in header_line.lower().replace(" ", ""),
                })
            except Exception as exc:
                pdf_checks.append({"file_name": p.name, "pages": 0, "readable": False, "error": str(exc)})
                logger.error("Failed reading PDF %s: %s", p.name, exc)

    workbook_sheets: List[Dict[str, Any]] = []
    for wb_path in sources["workbooks"]:
        wb = openpyxl.load_workbook(str(wb_path), read_only=True, data_only=True)
        for sname in wb.sheetnames:
            ws = wb[sname]
            rows = list(ws.iter_rows(values_only=True))
            non_empty = sum(1 for r in rows if any(x is not None for x in r))
            workbook_sheets.append({
                "workbook": wb_path.name,
                "sheet_name": sname,
                "total_rows": len(rows),
                "non_empty_rows": non_empty,
            })
        wb.close()

    return {"pdf_checks": pdf_checks, "workbook_sheets": workbook_sheets}


def extract_long_format_records(
    sources: Dict[str, Any],
    logger: logging.Logger,
    target_districts: Optional[Sequence[str]] = None,
    year_range: Optional[Tuple[int, int]] = None,
) -> List[Dict[str, Any]]:
    """
    Task 1: Extract and standardize CGWB rows from the intermediate workbook
    (All_History) and any additional CSVs (e.g., January 2026) into one long-format table.
    """
    allowed_canon = {normalize_district(d) for d in target_districts} if target_districts else None
    records: List[Dict[str, Any]] = []

    expected_cols = [
        "season", "state", "district", "block", "village",
        "latitude", "longitude", "observation_date", "depth_to_water_m_bgl",
        "source_pdf", "source_text_line",
    ]

    for wb_path in sources["workbooks"]:
        wb = openpyxl.load_workbook(str(wb_path), read_only=True, data_only=True)
        if "All_History" not in wb.sheetnames:
            raise ValueError(f"Workbook {wb_path.name} missing required 'All_History' worksheet.")
        ws = wb["All_History"]
        header_idx = None
        col_map: Dict[str, int] = {}
        for row_num, row in enumerate(ws.iter_rows(values_only=True), start=1):
            if row and any(str(c).strip().lower() == "observation_date" for c in row if c is not None):
                header_idx = row_num
                col_map = {str(c).strip(): idx for idx, c in enumerate(row) if c is not None}
                missing_cols = [c for c in expected_cols if c not in col_map]
                if missing_cols:
                    raise ValueError(f"Missing expected columns in {wb_path.name}/All_History: {missing_cols}")
                continue
            if header_idx is None or row is None or not any(x is not None for x in row):
                continue

            raw_season = row[col_map["season"]]
            raw_state = str(row[col_map["state"]] or "").strip()
            raw_district = str(row[col_map["district"]] or "").strip()
            canon_district = normalize_district(raw_district)
            if allowed_canon and canon_district not in allowed_canon:
                continue

            raw_block = str(row[col_map["block"]] or "").strip()
            raw_village = str(row[col_map["village"]] or "").strip()
            raw_lat = row[col_map["latitude"]]
            raw_lon = row[col_map["longitude"]]
            raw_date = row[col_map["observation_date"]]
            raw_depth = row[col_map["depth_to_water_m_bgl"]]
            src_txt = str(row[col_map["source_pdf"]] or "").strip()
            src_line = str(row[col_map["source_text_line"]] or "").strip()

            meta = SOURCE_PDF_METADATA.get(src_txt, {})
            season = normalize_season(raw_season, src_txt)
            iso_date = parse_iso_date(raw_date)
            obs_year = int(iso_date[:4]) if iso_date else None
            if year_range and obs_year is not None and not (year_range[0] <= obs_year <= year_range[1]):
                continue

            lat, lon, missing_coord, invalid_coord = validate_coordinates(raw_lat, raw_lon)
            unit_confirmed = meta.get("declared_unit") == "m bgl" or "depth_to_water_m_bgl" in col_map
            depth_val = parse_depth_m_bgl(raw_depth, unit_confirmed=unit_confirmed)
            non_numeric_depth = depth_val is None and raw_depth is not None and str(raw_depth).strip() != ""

            source_dataset = meta.get("source_dataset", f"CGWB_{season}")
            if obs_year == 2026 and season == "January":
                source_dataset = "CGWB_January_2026"
            orig_pdf = meta.get("original_source_file", src_txt)

            uid_seed = f"{wb_path.name}|All_History|{row_num}|{src_txt}|{src_line}|{season}|{raw_district}|{raw_village}|{iso_date}|{depth_val}"
            obs_uid = "CGWB-" + hashlib.sha1(uid_seed.encode("utf-8")).hexdigest()[:16].upper()

            records.append({
                "observation_uid": obs_uid,
                "source_dataset": source_dataset,
                "original_source_file": orig_pdf,
                "intermediate_source_txt": src_txt,
                "source_worksheet": "All_History",
                "original_row_reference": f"All_History:row={row_num}|src_line={src_line}",
                "season": season,
                "state": raw_state,
                "district": raw_district,
                "canonical_district": canon_district,
                "block": raw_block,
                "village": raw_village,
                "latitude": lat,
                "longitude": lon,
                "raw_latitude": raw_lat,
                "raw_longitude": raw_lon,
                "observation_date": iso_date,
                "raw_observation_date": str(raw_date) if raw_date is not None else "",
                "observation_year": obs_year,
                "depth_to_water_m_bgl": depth_val,
                "raw_depth_value": str(raw_depth) if raw_depth is not None else "",
                "unit": "m bgl" if unit_confirmed else "unknown",
                "aquifer_type": "Undisclosed in CGWB compilation PDF",
                "data_classification": "Historical groundwater level observation (CGWB PDF compilation)",
                "extraction_status": "valid",
                "_missing_coord": missing_coord,
                "_invalid_coord": invalid_coord,
                "_invalid_date": iso_date is None,
                "_non_numeric_depth": non_numeric_depth,
                "_missing_depth": depth_val is None,
            })
        wb.close()

    # Optional supplementary CSV ingestion (e.g., separate January 2026 CGWB extract)
    for csv_path in sources["extra_csvs"]:
        with open(csv_path, "r", encoding="utf-8-sig") as f:
            reader = csv.DictReader(f)
            for idx, row in enumerate(reader, start=2):
                lower = {k.strip().lower(): v for k, v in row.items() if k}
                raw_state = (lower.get("state") or "").strip()
                raw_district = (lower.get("district") or "").strip()
                canon_district = normalize_district(raw_district)
                if allowed_canon and canon_district not in allowed_canon:
                    continue
                raw_season = lower.get("season")
                season = normalize_season(raw_season, csv_path.name)
                iso_date = parse_iso_date(lower.get("observation_date") or lower.get("date"))
                obs_year = int(iso_date[:4]) if iso_date else None
                if year_range and obs_year is not None and not (year_range[0] <= obs_year <= year_range[1]):
                    continue
                lat, lon, missing_coord, invalid_coord = validate_coordinates(
                    lower.get("latitude") or lower.get("lat"),
                    lower.get("longitude") or lower.get("lon"),
                )
                raw_depth = lower.get("depth_to_water_m_bgl") or lower.get("wl_mbgl") or lower.get("value")
                depth_val = parse_depth_m_bgl(raw_depth, unit_confirmed=True)
                ds_name = "CGWB_January_2026" if (obs_year == 2026 and season == "January") else f"CGWB_Supplementary_{csv_path.stem}"
                uid_seed = f"{csv_path.name}|row={idx}|{season}|{raw_district}|{lower.get('village')}|{iso_date}|{depth_val}"
                records.append({
                    "observation_uid": "CGWB-" + hashlib.sha1(uid_seed.encode("utf-8")).hexdigest()[:16].upper(),
                    "source_dataset": ds_name,
                    "original_source_file": csv_path.name,
                    "intermediate_source_txt": csv_path.name,
                    "source_worksheet": "CSV",
                    "original_row_reference": f"{csv_path.name}:row={idx}",
                    "season": season,
                    "state": raw_state,
                    "district": raw_district,
                    "canonical_district": canon_district,
                    "block": (lower.get("block") or "").strip(),
                    "village": (lower.get("village") or "").strip(),
                    "latitude": lat,
                    "longitude": lon,
                    "raw_latitude": lower.get("latitude") or lower.get("lat"),
                    "raw_longitude": lower.get("longitude") or lower.get("lon"),
                    "observation_date": iso_date,
                    "raw_observation_date": str(lower.get("observation_date") or lower.get("date") or ""),
                    "observation_year": obs_year,
                    "depth_to_water_m_bgl": depth_val,
                    "raw_depth_value": str(raw_depth or ""),
                    "unit": "m bgl",
                    "aquifer_type": (lower.get("aquifer_type") or "Undisclosed in CGWB compilation PDF").strip(),
                    "data_classification": "Historical groundwater level observation (CGWB supplementary CSV)",
                    "extraction_status": "valid",
                    "_missing_coord": missing_coord,
                    "_invalid_coord": invalid_coord,
                    "_invalid_date": iso_date is None,
                    "_non_numeric_depth": depth_val is None and bool(raw_depth),
                    "_missing_depth": depth_val is None,
                })

    logger.info("Extracted %d standardized long-format CGWB records.", len(records))
    return records


def validate_and_flag_records(
    records: List[Dict[str, Any]],
    logger: logging.Logger,
) -> Dict[str, Any]:
    """
    Task 2: Non-destructive 10-check validation & flagging.
    Never deletes duplicate-looking observations or zero readings.
    """
    exact_groups: Dict[Tuple[Any, ...], List[int]] = defaultdict(list)
    coord_to_names: Dict[Tuple[str, float, float], set] = defaultdict(set)
    village_to_coords: Dict[Tuple[str, str], set] = defaultdict(set)
    coord_date_depths: Dict[Tuple[str, float, float, str], List[Tuple[int, Optional[float]]]] = defaultdict(list)
    dist_season_depths: Dict[Tuple[str, str], List[float]] = defaultdict(list)

    for idx, r in enumerate(records):
        lat, lon = r["latitude"], r["longitude"]
        cd = r["canonical_district"]
        vill_low = r["village"].lower()
        blk_low = r["block"].lower()
        dt = r["observation_date"]
        d_val = r["depth_to_water_m_bgl"]

        if lat is not None and lon is not None:
            r_lat, r_lon = round(lat, 5), round(lon, 5)
            exact_key = (r["season"], r["state"], cd, blk_low, vill_low, r_lat, r_lon, dt, d_val)
            exact_groups[exact_key].append(idx)
            coord_to_names[(cd, r_lat, r_lon)].add((blk_low, vill_low))
            if vill_low:
                village_to_coords[(cd, vill_low)].add((r_lat, r_lon))
            if dt:
                coord_date_depths[(cd, r_lat, r_lon, dt)].append((idx, d_val))
        if d_val is not None:
            dist_season_depths[(cd, r["season"])].append(d_val)

    # Precompute IQR upper outlier bounds per (district, season)
    iqr_upper: Dict[Tuple[str, str], float] = {}
    for key, vals in dist_season_depths.items():
        if len(vals) >= 12:
            sv = sorted(vals)
            q1 = sv[len(sv) // 4]
            q3 = sv[(3 * len(sv)) // 4]
            iqr = q3 - q1
            iqr_upper[key] = max(35.0, q3 + 3.0 * iqr)
        else:
            iqr_upper[key] = 40.0

    duplicate_audit_rows: List[Dict[str, Any]] = []
    summary = Counter()

    for idx, r in enumerate(records):
        lat, lon = r["latitude"], r["longitude"]
        cd = r["canonical_district"]
        vill_low = r["village"].lower()
        blk_low = r["block"].lower()
        dt = r["observation_date"]
        d_val = r["depth_to_water_m_bgl"]

        flag_missing_val = any(not r[k] for k in ("state", "district", "block", "village")) or r["_missing_depth"]
        flag_missing_coord = r["_missing_coord"]
        flag_invalid_coord = r["_invalid_coord"]
        flag_invalid_date = r["_invalid_date"]
        flag_non_numeric = r["_non_numeric_depth"]
        flag_negative = d_val is not None and d_val < 0.0
        flag_zero = d_val is not None and d_val == 0.0

        flag_exact_dup = False
        flag_possible_dup = False
        flag_diff_loc_same_coord = False
        flag_diff_mon_loc = False
        flag_outlier = False

        if lat is not None and lon is not None:
            r_lat, r_lon = round(lat, 5), round(lon, 5)
            exact_key = (r["season"], r["state"], cd, blk_low, vill_low, r_lat, r_lon, dt, d_val)
            if len(exact_groups[exact_key]) > 1:
                flag_exact_dup = True

            if len(coord_to_names[(cd, r_lat, r_lon)]) > 1:
                flag_diff_loc_same_coord = True
            if vill_low and len(village_to_coords[(cd, vill_low)]) > 1:
                flag_diff_mon_loc = True

            if dt:
                same_dt_list = coord_date_depths[(cd, r_lat, r_lon, dt)]
                distinct_vals = {v for _, v in same_dt_list}
                if len(same_dt_list) > 1 and len(distinct_vals) > 1:
                    flag_possible_dup = True

        upper_thr = iqr_upper.get((cd, r["season"]), 40.0)
        if d_val is not None and (d_val < 0.0 or d_val > upper_thr):
            flag_outlier = True

        # CGWB PDFs have no persistent well ID -> all observations carry unverified station identity flag
        flag_unverified_id = True

        if flag_invalid_coord or flag_invalid_date or flag_non_numeric or flag_missing_coord or r["_missing_depth"]:
            r["extraction_status"] = "invalid"
        elif any([flag_exact_dup, flag_possible_dup, flag_diff_loc_same_coord, flag_diff_mon_loc, flag_outlier, flag_zero]):
            r["extraction_status"] = "valid_with_flags"
        else:
            r["extraction_status"] = "valid"

        r.update({
            "flag_missing_value": flag_missing_val,
            "flag_missing_coordinate": flag_missing_coord,
            "flag_invalid_coordinate": flag_invalid_coord,
            "flag_invalid_date": flag_invalid_date,
            "flag_non_numeric_depth": flag_non_numeric,
            "flag_exact_duplicate": flag_exact_dup,
            "flag_possible_duplicate": flag_possible_dup,
            "flag_different_monitoring_location": flag_diff_mon_loc,
            "flag_same_coord_different_village": flag_diff_loc_same_coord,
            "flag_suspected_outlier": flag_outlier,
            "flag_zero_reading": flag_zero,
            "flag_unverified_station_identity": flag_unverified_id,
        })

        for fk in (
            "flag_missing_value", "flag_missing_coordinate", "flag_invalid_coordinate",
            "flag_invalid_date", "flag_non_numeric_depth", "flag_exact_duplicate",
            "flag_possible_duplicate", "flag_different_monitoring_location",
            "flag_same_coord_different_village", "flag_suspected_outlier",
            "flag_zero_reading", "flag_unverified_station_identity",
        ):
            if r[fk]:
                summary[fk] += 1
        summary[f"status_{r['extraction_status']}"] += 1

        if any([flag_exact_dup, flag_possible_dup, flag_diff_loc_same_coord, flag_diff_mon_loc, flag_outlier, flag_zero]):
            reasons = []
            if flag_exact_dup:
                reasons.append("Exact duplicate")
            if flag_possible_dup:
                reasons.append("Possible duplicate / multiple readings on identical coord+date")
            if flag_diff_loc_same_coord:
                reasons.append("Identical coordinates with different village/block names")
            if flag_diff_mon_loc:
                reasons.append("Repeated village name with different coordinates")
            if flag_zero:
                reasons.append("Zero reading (0.0 m bgl — retained & flagged for verification)")
            if flag_outlier:
                reasons.append(f"Suspected outlier (>{upper_thr:.1f} m bgl or <0)")
            duplicate_audit_rows.append({
                "observation_uid": r["observation_uid"],
                "season": r["season"],
                "state": r["state"],
                "district": r["district"],
                "canonical_district": cd,
                "block": r["block"],
                "village": r["village"],
                "latitude": lat,
                "longitude": lon,
                "observation_date": dt,
                "depth_to_water_m_bgl": d_val,
                "audit_flags": "; ".join(reasons),
                "action_taken": "RETAINED (never auto-deleted)",
                "original_row_reference": r["original_row_reference"],
            })

    logger.info("Validation summary: %s", dict(summary))
    return {"summary": dict(summary), "duplicate_audit_rows": duplicate_audit_rows}


def identify_monitoring_locations(
    records: List[Dict[str, Any]],
    logger: logging.Logger,
) -> Dict[str, Any]:
    """
    Task 3: Create candidate monitoring-location identifiers without merging distinct wells.
    Groups exact (canonical_district, lat_5dp, lon_5dp, block, village) as distinct candidate
    monitoring locations, and separately evaluates nearby coordinate / name-similarity candidate pairs.
    """
    groups: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = defaultdict(list)
    for r in records:
        if r["latitude"] is None or r["longitude"] is None:
            r["candidate_location_id"] = None
            continue
        key = (
            r["canonical_district"],
            round(r["latitude"], 5),
            round(r["longitude"], 5),
            r["block"].strip().lower(),
            r["village"].strip().lower(),
        )
        groups[key].append(r)

    candidates: List[Dict[str, Any]] = []
    sorted_keys = sorted(groups.keys(), key=lambda k: (k[0], k[3], k[4], k[1], k[2]))
    by_district: Dict[str, List[Dict[str, Any]]] = defaultdict(list)

    for idx, key in enumerate(sorted_keys, start=1):
        grp = groups[key]
        cid = f"CGWB-LOC-{idx:04d}"
        for r in grp:
            r["candidate_location_id"] = cid
        years = sorted({r["observation_year"] for r in grp if r["observation_year"] is not None})
        seasons = [s for s in SEASONS_ORDER if any(r["season"] == s for r in grp)]
        dates = sorted(r["observation_date"] for r in grp if r["observation_date"])
        has_coord_collision = any(r["flag_same_coord_different_village"] for r in grp)
        has_name_split = any(r["flag_different_monitoring_location"] for r in grp)

        cand = {
            "candidate_location_id": cid,
            "state": grp[0]["state"],
            "district": grp[0]["district"],
            "canonical_district": grp[0]["canonical_district"],
            "block": grp[0]["block"],
            "village": grp[0]["village"],
            "latitude": round(grp[0]["latitude"], 5),
            "longitude": round(grp[0]["longitude"], 5),
            "observation_count": len(grp),
            "years_available": ",".join(str(y) for y in years),
            "unique_years_count": len(years),
            "seasons_available": ",".join(seasons),
            "seasons_count": len(seasons),
            "first_observation_date": dates[0] if dates else None,
            "last_observation_date": dates[-1] if dates else None,
            "matching_confidence": "Medium" if (has_coord_collision or has_name_split) else ("High" if len(years) >= 3 else "Low"),
            "coordinate_difference_m": 0.0,
            "name_similarity": 1.0,
            "is_verified_well": False,
            "requires_manual_confirmation": True,
            "candidate_pair_matches": "",
            "identity_notes": (
                "Exact coordinate + village/block cluster (source PDFs lack permanent well ID; "
                "manual confirmation required)."
            ),
        }
        candidates.append(cand)
        by_district[cand["canonical_district"]].append(cand)

    # Identify candidate match pairs within same district (<= 500 m apart or identical village name)
    pair_notes: Dict[str, List[str]] = defaultdict(list)
    pair_best_diff: Dict[str, float] = {}
    pair_best_sim: Dict[str, float] = {}
    for cd, c_list in by_district.items():
        n_c = len(c_list)
        for i in range(n_c):
            a = c_list[i]
            for j in range(i + 1, n_c):
                b = c_list[j]
                dist_m = round(haversine_km(a["latitude"], a["longitude"], b["latitude"], b["longitude"]) * 1000.0, 1)
                same_village = a["village"].strip().lower() == b["village"].strip().lower()
                if dist_m <= 500.0 or (same_village and dist_m <= 5000.0):
                    sim = round(difflib.SequenceMatcher(None, a["village"].lower(), b["village"].lower()).ratio(), 3)
                    conf = "High" if dist_m <= 50.0 and sim >= 0.85 else ("Medium" if dist_m <= 300.0 or sim >= 0.8 else "Low")
                    note_a = f"{b['candidate_location_id']} ({b['village']}, d={dist_m}m, sim={sim}, conf={conf})"
                    note_b = f"{a['candidate_location_id']} ({a['village']}, d={dist_m}m, sim={sim}, conf={conf})"
                    pair_notes[a["candidate_location_id"]].append(note_a)
                    pair_notes[b["candidate_location_id"]].append(note_b)
                    pair_best_diff[a["candidate_location_id"]] = min(pair_best_diff.get(a["candidate_location_id"], 1e9), dist_m)
                    pair_best_diff[b["candidate_location_id"]] = min(pair_best_diff.get(b["candidate_location_id"], 1e9), dist_m)
                    pair_best_sim[a["candidate_location_id"]] = max(pair_best_sim.get(a["candidate_location_id"], 0.0), sim)
                    pair_best_sim[b["candidate_location_id"]] = max(pair_best_sim.get(b["candidate_location_id"], 0.0), sim)

    for c in candidates:
        cid = c["candidate_location_id"]
        if cid in pair_notes:
            c["candidate_pair_matches"] = "; ".join(pair_notes[cid][:5])
            c["coordinate_difference_m"] = pair_best_diff[cid]
            c["name_similarity"] = pair_best_sim[cid]
            c["matching_confidence"] = "Medium (Review Nearby/Same-Village Pair)"

    repeated_count = sum(1 for c in candidates if c["observation_count"] > 1)
    logger.info("Identified %d distinct candidate monitoring locations (%d repeated >1 obs).", len(candidates), repeated_count)
    return {"candidates": candidates, "repeated_count": repeated_count}


def build_coverage_and_missing_audit(
    records: List[Dict[str, Any]],
    study_years: Tuple[int, int] = DEFAULT_STUDY_YEARS,
) -> Dict[str, Any]:
    """Task 4: Year, district, season, state coverage & 2016–2025 missing-year matrix."""
    valid_rows = [r for r in records if r["extraction_status"] != "invalid"]
    y0, y1 = study_years
    win_rows = [r for r in valid_rows if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]

    by_year_season: Dict[Tuple[int, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in win_rows:
        by_year_season[(r["observation_year"], r["season"])].append(r)

    coverage_by_year = []
    for yr in range(y0, y1 + 1):
        for s in SEASONS_ORDER:
            grp = by_year_season[(yr, s)]
            coverage_by_year.append({
                "year": yr,
                "season": s,
                "record_count": len(grp),
                "distinct_candidate_locations": len({r["candidate_location_id"] for r in grp if r["candidate_location_id"]}),
                "source_note": "August/November PDF compilations end in 2023" if (s in ("August", "November_Post-monsoon") and yr > 2023) else "Within source compilation period",
            })

    by_dist: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for r in valid_rows:
        by_dist[(r["state"], r["canonical_district"])].append(r)

    coverage_by_district = []
    for (st, dist), grp in sorted(by_dist.items()):
        wgrp = [r for r in grp if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]
        yrs_all = sorted({r["observation_year"] for r in grp if r["observation_year"] is not None})
        coverage_by_district.append({
            "state": st,
            "canonical_district": dist,
            "records_all_history": len(grp),
            "records_2016_2025": len(wgrp),
            "distinct_locations_2016_2025": len({r["candidate_location_id"] for r in wgrp if r["candidate_location_id"]}),
            "january_2016_2025": sum(1 for r in wgrp if r["season"] == "January"),
            "pre_monsoon_2016_2025": sum(1 for r in wgrp if r["season"] == "Pre-monsoon"),
            "august_2016_2025": sum(1 for r in wgrp if r["season"] == "August"),
            "november_2016_2025": sum(1 for r in wgrp if r["season"] == "November_Post-monsoon"),
            "first_year_all": yrs_all[0] if yrs_all else None,
            "last_year_all": yrs_all[-1] if yrs_all else None,
        })

    coverage_by_season = []
    for s in SEASONS_ORDER:
        grp_all = [r for r in valid_rows if r["season"] == s]
        grp_win = [r for r in win_rows if r["season"] == s]
        yrs = sorted({r["observation_year"] for r in grp_all if r["observation_year"] is not None})
        coverage_by_season.append({
            "season": s,
            "records_all_history": len(grp_all),
            "records_2016_2025": len(grp_win),
            "distinct_locations_2016_2025": len({r["candidate_location_id"] for r in grp_win if r["candidate_location_id"]}),
            "first_year": yrs[0] if yrs else None,
            "last_year": yrs[-1] if yrs else None,
        })

    coverage_by_state = []
    by_state: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for r in valid_rows:
        by_state[r["state"]].append(r)
    for st, grp in sorted(by_state.items()):
        wgrp = [r for r in grp if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]
        coverage_by_state.append({
            "state": st,
            "records_all_history": len(grp),
            "records_2016_2025": len(wgrp),
            "distinct_locations_2016_2025": len({r["candidate_location_id"] for r in wgrp if r["candidate_location_id"]}),
        })

    # Missing-year matrix by district & season across 2016–2025
    cell_counts = Counter((r["canonical_district"], r["season"], r["observation_year"]) for r in win_rows)
    missing_audit_rows = []
    all_districts = sorted({r["canonical_district"] for r in valid_rows})
    for dist in all_districts:
        for s in SEASONS_ORDER:
            for yr in range(y0, y1 + 1):
                cnt = cell_counts[(dist, s, yr)]
                if cnt == 0:
                    if s in ("August", "November_Post-monsoon") and yr >= 2024:
                        status = "SOURCE_FILE_ENDS_2023"
                    elif s == "November_Post-monsoon" and yr < 2020:
                        status = "MISSING_IN_NOV_PDF_BEFORE_2020"
                    else:
                        status = "MISSING_IN_SOURCE"
                else:
                    status = "PRESENT"
                missing_audit_rows.append({
                    "canonical_district": dist,
                    "season": s,
                    "year": yr,
                    "observation_count": cnt,
                    "coverage_status": status,
                })

    return {
        "coverage_by_year": coverage_by_year,
        "coverage_by_district": coverage_by_district,
        "coverage_by_season": coverage_by_season,
        "coverage_by_state": coverage_by_state,
        "missing_audit_rows": missing_audit_rows,
    }


def analyze_groundwater_trends(
    records: List[Dict[str, Any]],
    candidates: List[Dict[str, Any]],
    logger: logging.Logger,
    study_years: Optional[Tuple[int, int]] = None,
) -> List[Dict[str, Any]]:
    """
    Task 5: Calculate OLS and Theil-Sen trends per (candidate_location_id, season).
    Never merges distinct wells or distinct seasons.
    """
    cand_map = {c["candidate_location_id"]: c for c in candidates}
    grouped: Dict[Tuple[str, str], List[Tuple[str, float]]] = defaultdict(list)

    for r in records:
        if r["extraction_status"] == "invalid" or not r["candidate_location_id"]:
            continue
        if r["depth_to_water_m_bgl"] is None or not r["observation_date"]:
            continue
        if study_years and r["observation_year"] is not None:
            if not (study_years[0] <= r["observation_year"] <= study_years[1]):
                continue
        grouped[(r["candidate_location_id"], r["season"])].append(
            (r["observation_date"], float(r["depth_to_water_m_bgl"]))
        )

    trend_rows: List[Dict[str, Any]] = []
    for (cid, season), pts in sorted(grouped.items()):
        c = cand_map[cid]
        metrics = compute_trend_metrics(pts)
        trend_rows.append({
            "candidate_location_id": cid,
            "state": c["state"],
            "canonical_district": c["canonical_district"],
            "block": c["block"],
            "village": c["village"],
            "latitude": c["latitude"],
            "longitude": c["longitude"],
            "season": season,
            "analysis_window": f"{study_years[0]}–{study_years[1]}" if study_years else "All available years",
            **metrics,
            "matching_confidence": c["matching_confidence"],
            "requires_manual_confirmation": c["requires_manual_confirmation"],
            "hydrogeological_note": (
                "Higher m bgl = deeper water table below ground surface. "
                "Regional monitoring trend only; does NOT establish data-center-caused depletion."
            ),
        })

    sufficient = sum(1 for t in trend_rows if t["meets_min_data_rule"])
    logger.info("Computed trends for %d location-season series (%d meet min-data rule).", len(trend_rows), sufficient)
    return trend_rows


def match_verified_datacenters(
    candidates: List[Dict[str, Any]],
    trends: List[Dict[str, Any]],
    records: List[Dict[str, Any]],
    logger: logging.Logger,
) -> List[Dict[str, Any]]:
    """
    Task 6: Compare verified physical Indian data-center coordinates (nearest_dc_eligible = 1)
    with nearby CGWB monitoring location candidates. Excludes approximate city centroids.
    """
    if not DB_PATH.exists():
        logger.warning("SQLite database not found at %s; skipping data-center matching.", DB_PATH)
        return []

    with sqlite3.connect(str(DB_PATH)) as conn:
        conn.row_factory = sqlite3.Row
        verified_dcs = [
            dict(r)
            for r in conn.execute(
                "SELECT record_id, facility_name, operator, city, state_region, country, "
                "latitude, longitude, coordinate_classification, nearest_dc_eligible "
                "FROM entities WHERE country = 'India' AND nearest_dc_eligible = 1 ORDER BY record_id"
            ).fetchall()
        ]

    # Latest valid observation per candidate location
    latest_by_cid: Dict[str, Dict[str, Any]] = {}
    for r in records:
        cid = r.get("candidate_location_id")
        if not cid or r["extraction_status"] == "invalid" or not r["observation_date"]:
            continue
        prev = latest_by_cid.get(cid)
        if prev is None or r["observation_date"] > prev["observation_date"]:
            latest_by_cid[cid] = r

    best_trend_by_cid: Dict[str, Dict[str, Any]] = {}
    for t in trends:
        cid = t["candidate_location_id"]
        prev = best_trend_by_cid.get(cid)
        if prev is None or (t["meets_min_data_rule"] and not prev["meets_min_data_rule"]) or (
            t["observation_count"] > prev["observation_count"]
        ):
            best_trend_by_cid[cid] = t

    spatial_matches: List[Dict[str, Any]] = []
    for dc in verified_dcs:
        for c in candidates:
            dist = round(haversine_km(dc["latitude"], dc["longitude"], c["latitude"], c["longitude"]), 3)
            if dist > MAX_SCREENING_KM:
                continue
            latest = latest_by_cid.get(c["candidate_location_id"], {})
            tr = best_trend_by_cid.get(c["candidate_location_id"], {})
            is_local_screen = dist <= LOCAL_SCREENING_KM
            spatial_matches.append({
                "record_id": dc["record_id"],
                "facility_name": dc["facility_name"],
                "operator": dc["operator"],
                "facility_city": dc["city"],
                "facility_coordinate_classification": dc["coordinate_classification"],
                "facility_latitude": dc["latitude"],
                "facility_longitude": dc["longitude"],
                "candidate_location_id": c["candidate_location_id"],
                "well_state": c["state"],
                "well_district": c["canonical_district"],
                "well_block": c["block"],
                "well_village": c["village"],
                "well_latitude": c["latitude"],
                "well_longitude": c["longitude"],
                "distance_km": dist,
                "screening_band": (
                    "Preliminary Local Screening (<=15 km; aquifer connectivity unverified)"
                    if is_local_screen
                    else "Distant Screening Context (15–50 km)"
                ),
                "is_distant_flag": not is_local_screen,
                "latest_observation_date": latest.get("observation_date"),
                "latest_season": latest.get("season"),
                "latest_depth_m_bgl": latest.get("depth_to_water_m_bgl"),
                "location_matching_confidence": c["matching_confidence"],
                "requires_manual_confirmation": c["requires_manual_confirmation"],
                "trend_season": tr.get("season"),
                "ols_slope_m_per_yr": tr.get("ols_slope_m_per_yr"),
                "trend_classification": tr.get("trend_classification"),
                "non_causal_caution": (
                    "Geographic proximity (<=15 km screening) does NOT confirm shared aquifer connectivity "
                    "and does NOT prove data-center-caused groundwater depletion."
                ),
            })

    spatial_matches.sort(key=lambda m: (m["record_id"], m["distance_km"]))
    logger.info("Found %d CGWB spatial matches within %.0f km across %d verified Indian facilities.", len(spatial_matches), MAX_SCREENING_KM, len(verified_dcs))
    return spatial_matches


def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for r in rows:
            writer.writerow(r)


def write_processed_deliverables(
    records: List[Dict[str, Any]],
    validation: Dict[str, Any],
    loc_info: Dict[str, Any],
    coverage: Dict[str, Any],
    trends: List[Dict[str, Any]],
    spatial_matches: List[Dict[str, Any]],
    logger: logging.Logger,
    study_years: Tuple[int, int] = DEFAULT_STUDY_YEARS,
) -> Dict[str, Path]:
    """Task 8 (Part 1): Write all 9 CSV + GeoJSON deliverables under data/processed/cgwb/."""
    OUT_DATA_DIR.mkdir(parents=True, exist_ok=True)
    y0, y1 = study_years

    obs_fields = [
        "observation_uid", "candidate_location_id", "source_dataset", "original_source_file",
        "source_worksheet", "original_row_reference", "season", "state", "district",
        "canonical_district", "block", "village", "latitude", "longitude",
        "observation_date", "observation_year", "depth_to_water_m_bgl", "unit",
        "aquifer_type", "data_classification", "extraction_status",
        "flag_missing_value", "flag_missing_coordinate", "flag_invalid_coordinate",
        "flag_invalid_date", "flag_non_numeric_depth", "flag_exact_duplicate",
        "flag_possible_duplicate", "flag_different_monitoring_location",
        "flag_same_coord_different_village", "flag_suspected_outlier",
        "flag_zero_reading", "flag_unverified_station_identity",
    ]
    p_all = OUT_DATA_DIR / "cgwb_groundwater_observations.csv"
    write_csv(p_all, records, obs_fields)

    win_rows = [r for r in records if r["observation_year"] is not None and y0 <= r["observation_year"] <= y1]
    p_win = OUT_DATA_DIR / "cgwb_study_districts_2016_2025.csv"
    write_csv(p_win, win_rows, obs_fields)

    hyd_rr_rows = [
        dict(r, in_study_window_2016_2025=(r["observation_year"] is not None and y0 <= r["observation_year"] <= y1))
        for r in records
        if r["canonical_district"] in ("Hyderabad", "Ranga Reddy")
    ]
    p_hyd = OUT_DATA_DIR / "cgwb_hyderabad_rangareddy.csv"
    write_csv(p_hyd, hyd_rr_rows, obs_fields + ["in_study_window_2016_2025"])

    cand_fields = [
        "candidate_location_id", "state", "district", "canonical_district", "block", "village",
        "latitude", "longitude", "observation_count", "years_available", "unique_years_count",
        "seasons_available", "seasons_count", "first_observation_date", "last_observation_date",
        "matching_confidence", "coordinate_difference_m", "name_similarity",
        "is_verified_well", "requires_manual_confirmation", "candidate_pair_matches", "identity_notes",
    ]
    p_cand = OUT_DATA_DIR / "cgwb_monitoring_location_candidates.csv"
    write_csv(p_cand, loc_info["candidates"], cand_fields)

    dup_fields = [
        "observation_uid", "season", "state", "district", "canonical_district", "block", "village",
        "latitude", "longitude", "observation_date", "depth_to_water_m_bgl",
        "audit_flags", "action_taken", "original_row_reference",
    ]
    p_dup = OUT_DATA_DIR / "cgwb_duplicate_audit.csv"
    write_csv(p_dup, validation["duplicate_audit_rows"], dup_fields)

    miss_fields = ["canonical_district", "season", "year", "observation_count", "coverage_status"]
    p_miss = OUT_DATA_DIR / "cgwb_missing_data_audit.csv"
    write_csv(p_miss, coverage["missing_audit_rows"], miss_fields)

    trend_fields = [
        "candidate_location_id", "state", "canonical_district", "block", "village",
        "latitude", "longitude", "season", "analysis_window", "observation_count",
        "unique_years_count", "first_observation_date", "last_observation_date",
        "mean_depth_m_bgl", "min_depth_m_bgl", "max_depth_m_bgl",
        "ols_slope_m_per_yr", "theil_sen_slope_m_per_yr", "r_squared",
        "ols_p_value", "ols_ci_95_low", "ols_ci_95_high", "meets_min_data_rule",
        "trend_classification", "matching_confidence", "requires_manual_confirmation",
        "hydrogeological_note",
    ]
    p_tr = OUT_DATA_DIR / "cgwb_groundwater_trends.csv"
    write_csv(p_tr, trends, trend_fields)

    spatial_fields = [
        "record_id", "facility_name", "operator", "facility_city", "facility_coordinate_classification",
        "facility_latitude", "facility_longitude", "candidate_location_id",
        "well_state", "well_district", "well_block", "well_village",
        "well_latitude", "well_longitude", "distance_km", "screening_band",
        "is_distant_flag", "latest_observation_date", "latest_season", "latest_depth_m_bgl",
        "location_matching_confidence", "requires_manual_confirmation",
        "trend_season", "ols_slope_m_per_yr", "trend_classification", "non_causal_caution",
    ]
    p_sp = OUT_DATA_DIR / "cgwb_datacenter_spatial_matches.csv"
    write_csv(p_sp, spatial_matches, spatial_fields)

    # Lightweight GeoJSON per candidate monitoring location (with latest reading per season + trend)
    latest_season_by_cid: Dict[str, Dict[str, Any]] = defaultdict(dict)
    latest_overall: Dict[str, Dict[str, Any]] = {}
    for r in records:
        cid = r.get("candidate_location_id")
        if not cid or r["extraction_status"] == "invalid" or not r["observation_date"]:
            continue
        s = r["season"]
        if s not in latest_season_by_cid[cid] or r["observation_date"] > latest_season_by_cid[cid][s]["date"]:
            latest_season_by_cid[cid][s] = {
                "date": r["observation_date"],
                "depth_m_bgl": r["depth_to_water_m_bgl"],
                "source_file": r["original_source_file"],
            }
        if cid not in latest_overall or r["observation_date"] > latest_overall[cid]["observation_date"]:
            latest_overall[cid] = r

    best_trend = {}
    for t in trends:
        cid = t["candidate_location_id"]
        if cid not in best_trend or (t["meets_min_data_rule"] and not best_trend[cid]["meets_min_data_rule"]):
            best_trend[cid] = t

    features = []
    for c in loc_info["candidates"]:
        cid = c["candidate_location_id"]
        lo = latest_overall.get(cid, {})
        tr = best_trend.get(cid, {})
        features.append({
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [c["longitude"], c["latitude"]]},
            "properties": {
                "candidate_location_id": cid,
                "state": c["state"],
                "district": c["canonical_district"],
                "block": c["block"],
                "village": c["village"],
                "observation_count": c["observation_count"],
                "unique_years_count": c["unique_years_count"],
                "seasons_available": c["seasons_available"],
                "latest_observation_date": lo.get("observation_date"),
                "latest_season": lo.get("season"),
                "latest_depth_m_bgl": lo.get("depth_to_water_m_bgl"),
                "latest_source_file": lo.get("original_source_file"),
                "latest_by_season": latest_season_by_cid.get(cid, {}),
                "trend_classification": tr.get("trend_classification"),
                "ols_slope_m_per_yr": tr.get("ols_slope_m_per_yr"),
                "matching_confidence": c["matching_confidence"],
                "requires_manual_confirmation": True,
                "non_causal_note": "CGWB regional monitoring location only; not facility water use.",
            },
        })

    p_geo = OUT_DATA_DIR / "cgwb_groundwater_observations.geojson"
    with open(p_geo, "w", encoding="utf-8") as f:
        json.dump(
            {
                "type": "FeatureCollection",
                "metadata": {
                    "source": "Central Ground Water Board (CGWB) India PDF Compilations",
                    "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "candidate_locations": len(features),
                    "total_observations": len(records),
                },
                "features": features,
            },
            f,
            indent=2,
        )

    logger.info("Wrote 9 processed deliverables under %s", OUT_DATA_DIR)
    return {
        "observations_csv": p_all,
        "study_2016_2025_csv": p_win,
        "hyderabad_rangareddy_csv": p_hyd,
        "candidates_csv": p_cand,
        "duplicate_audit_csv": p_dup,
        "missing_audit_csv": p_miss,
        "trends_csv": p_tr,
        "spatial_matches_csv": p_sp,
        "geojson": p_geo,
    }


def parse_year_range(spec: str) -> Tuple[int, int]:
    parts = [p.strip() for p in re.split(r"[-:,]", spec) if p.strip()]
    if len(parts) == 1:
        y = int(parts[0])
        return (y, y)
    return (int(parts[0]), int(parts[-1]))


def run_pipeline(
    do_audit: bool = False,
    do_process: bool = False,
    do_report: bool = False,
    study_years: Tuple[int, int] = DEFAULT_STUDY_YEARS,
    districts: Optional[Sequence[str]] = None,
    verify_pdfs: bool = True,
) -> Dict[str, Any]:
    logger = setup_logger()
    sources = discover_source_files(logger)

    audit_info: Dict[str, Any] = {}
    if do_audit or do_report:
        audit_info = audit_source_workbook_and_pdfs(sources, logger, verify_pdfs=verify_pdfs)

    records: List[Dict[str, Any]] = []
    validation: Dict[str, Any] = {}
    loc_info: Dict[str, Any] = {}
    coverage: Dict[str, Any] = {}
    trends: List[Dict[str, Any]] = []
    spatial_matches: List[Dict[str, Any]] = []
    deliverables: Dict[str, Path] = {}
    report_outputs: Dict[str, Any] = {}

    if do_process or do_report or do_audit:
        # Extract full history (preserving pre-2016 records) for target districts
        records = extract_long_format_records(sources, logger, target_districts=districts, year_range=None)
        validation = validate_and_flag_records(records, logger)
        loc_info = identify_monitoring_locations(records, logger)
        coverage = build_coverage_and_missing_audit(records, study_years=study_years)
        trends = analyze_groundwater_trends(records, loc_info["candidates"], logger, study_years=study_years)
        spatial_matches = match_verified_datacenters(loc_info["candidates"], trends, records, logger)

    if do_process or do_report:
        deliverables = write_processed_deliverables(
            records, validation, loc_info, coverage, trends, spatial_matches, logger, study_years=study_years
        )

    if do_report:
        from cgwb_reports import generate_all_reports_and_charts

        report_outputs = generate_all_reports_and_charts(
            sources=sources,
            audit_info=audit_info,
            records=records,
            validation=validation,
            loc_info=loc_info,
            coverage=coverage,
            trends=trends,
            spatial_matches=spatial_matches,
            study_years=study_years,
            out_report_dir=OUT_REPORT_DIR,
            out_chart_dir=OUT_CHART_DIR,
            logger=logger,
        )

    return {
        "sources": sources,
        "audit_info": audit_info,
        "records_count": len(records),
        "valid_count": sum(1 for r in records if r["extraction_status"] != "invalid"),
        "study_window_count": sum(1 for r in records if r["observation_year"] is not None and study_years[0] <= r["observation_year"] <= study_years[1]),
        "hyd_rr_all_count": sum(1 for r in records if r["canonical_district"] in ("Hyderabad", "Ranga Reddy")),
        "hyd_rr_window_count": sum(
            1 for r in records
            if r["canonical_district"] in ("Hyderabad", "Ranga Reddy")
            and r["observation_year"] is not None
            and study_years[0] <= r["observation_year"] <= study_years[1]
        ),
        "validation_summary": validation.get("summary", {}),
        "candidate_locations_count": len(loc_info.get("candidates", [])),
        "repeated_locations_count": loc_info.get("repeated_count", 0),
        "trend_series_count": len(trends),
        "sufficient_trend_count": sum(1 for t in trends if t["meets_min_data_rule"]),
        "spatial_matches_count": len(spatial_matches),
        "deliverables": {k: str(v) for k, v in deliverables.items()},
        "report_outputs": report_outputs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="CGWB Groundwater Processing, Validation, Trend & Reporting Automation")
    parser.add_argument("--audit", action="store_true", help="Verify CGWB PDFs, workbook sheets, and data quality counts")
    parser.add_argument("--process", action="store_true", help="Run extraction, validation, matching, trends, and write CSV/GeoJSON deliverables")
    parser.add_argument("--report", action="store_true", help="Generate all 8 visualizations plus XLSX, DOCX, and Markdown reports")
    parser.add_argument("--all", action="store_true", help="Run --audit, --process, and --report together")
    parser.add_argument("--years", default="2016-2025", help="Study year window, e.g. 2016-2025")
    parser.add_argument("--districts", default="", help="Comma-separated district filter (defaults to all 10 study districts)")
    parser.add_argument("--skip-pdf-scan", action="store_true", help="Skip opening large PDF files during quick runs")
    args = parser.parse_args()

    do_audit = args.audit or args.all or (not args.audit and not args.process and not args.report)
    do_process = args.process or args.all
    do_report = args.report or args.all

    yr_range = parse_year_range(args.years)
    dist_list = [d.strip() for d in args.districts.split(",") if d.strip()] or None

    res = run_pipeline(
        do_audit=do_audit,
        do_process=do_process,
        do_report=do_report,
        study_years=yr_range,
        districts=dist_list,
        verify_pdfs=not args.skip_pdf_scan,
    )
    print(json.dumps(
        {k: v for k, v in res.items() if k != "sources"},
        indent=2,
        default=str,
    ))


if __name__ == "__main__":
    main()
