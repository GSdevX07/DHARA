"""
evidence.py — Read-only V8 evidence classification and full 134-facility
capacity reconciliation (zero silently discarded records).
"""

from dataclasses import dataclass
from typing import Dict, List, Optional, Tuple
import sqlite3

# Explicitly quarantined V8 operational capacity outliers (preserved untouched in V8)
V8_QUARANTINE_IDS: Dict[str, str] = {
    "NAT-DC-0010": (
        "QUARANTINED_MASTERPLAN_OUTLIER: 500 MW Sify-Meta Paradesipalem is an "
        "announced/proposed hyperscale campus master plan, not verified live IT load."
    ),
    "NAT-DC-0413": (
        "CAMPUS_ENVELOPE_FLAG: 72 MW CtrlS Chennai Datacenter Park (DC1 & DC2) is "
        "a multi-building park envelope requiring phase-level live IT verification."
    ),
    "NAT-DC-0001": (
        "CAMPUS_ENVELOPE_FLAG: 60 MW Pi Datacenters Vijayawada reflects ultimate "
        "campus design envelope rather than confirmed current live IT load."
    ),
}

ISLAND_GRID_STATES = {
    "andaman and nicobar islands",
    "andaman & nicobar islands",
    "lakshadweep",
}

OPERATING_APPLICABILITY = {
    "OPERATING_COMMERCIAL_PHYSICAL_DC",
    "OPERATING_COMMERCIAL_PHYSICAL",
    "ACADEMIC_HPC_FACILITY",
    "OTHER_OPERATING_PHYSICAL_DC",
    "CAPTIVE_ENTERPRISE_FACILITY",
}

FUTURE_PIPELINE_APPLICABILITY = {
    "CONSTRUCTION_STAGE_FACILITY",
    "UNDER_CONSTRUCTION_COMMERCIAL_DC",
    "ANNOUNCED_AND_PROPOSED_PROJECT",
    "PIPELINE_COMMERCIAL_PROJECT",
    "PLANNED_OR_PROPOSED_COMMERCIAL_DC",
}


@dataclass(frozen=True)
class FacilityEvidence:
    canonical_entity_id: str
    entity_name: str
    state_ut: str
    district: str
    applicability_class: str
    capacity_classification: str
    campus_dedup_flag: str
    m1_m2_eligibility: str
    operational_it_mw: Optional[float]
    gross_electrical_mw: Optional[float]
    planned_or_uc_mw: Optional[float]
    ultimate_campus_mw: Optional[float]
    rack_count: Optional[float]
    floor_area_sqft: Optional[float]
    raw_p02_capacity: Optional[str]
    evidence_level: str
    reconciliation_bucket: str
    is_island_grid: bool
    quarantine_or_note: Optional[str]
    cgwb_category: Optional[str]
    city_hub: str


def _map_state_to_hub(state_ut: str, district: str) -> str:
    s = (state_ut or "").lower()
    d = (district or "").lower()
    if "pune" in d:
        return "Pune"
    if "navi mumbai" in d or "thane" in d or "raigad" in d:
        return "Mumbai"
    if "maharashtra" in s:
        return "Mumbai"
    if "karnataka" in s or "bengaluru" in d or "bangalore" in d:
        return "Bengaluru"
    if "tamil nadu" in s or "chennai" in d:
        return "Chennai"
    if "telangana" in s or "hyderabad" in d:
        return "Hyderabad"
    if any(k in s for k in ["delhi", "haryana", "uttar pradesh", "noida", "gurugram"]):
        return "Delhi NCR"
    if "west bengal" in s or "kolkata" in d:
        return "Kolkata"
    if "gujarat" in s or "ahmedabad" in d:
        return "Ahmedabad"
    return "Mumbai"


def classify_v8_database(v8_db_path: str) -> Tuple[List[FacilityEvidence], List[Dict]]:
    """
    Read-only classification of all 675 records in India_Data_Center_Map_v8.db.
    Returns (classified_records, reconciliation_134_rows).

    V1.1 Correction:
    - Restores the 3 separated-campus operational IT facilities (70.13 MW:
      NAT-DC-0260 40 MW, NAT-DC-0251 30 MW, NAT-DC-0498 0.13 MW) to Level B
      because V8 already separated their 210.92 MW campus ceilings into
      ultimate_campus_mw.
    - Explicitly logs all 50 zero-sentinel records (operational_it_mw == 0.0)
      from V8's 134 ELIGIBLE_M2_OPERATIONAL_SCENARIO rows so zero records are
      silently discarded.
    - Exact arithmetic: 1,732.1170 MW - 632.0000 MW (3 quarantined) =
      1,100.1170 MW across 81 admissible Level B facilities (81 + 3 + 50 = 134).
    """
    con = sqlite3.connect(f"file:{v8_db_path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    cur = con.cursor()

    # Load CGWB district stress mapping if available
    cgwb_map: Dict[str, str] = {}
    try:
        for r in cur.execute(
            "SELECT district_name, state_ut, cgwb_category FROM v8_groundwater_coverage_corrections"
        ).fetchall():
            if r["district_name"]:
                cgwb_map[r["district_name"].strip().lower()] = r["cgwb_category"]
    except sqlite3.OperationalError:
        pass

    rows = cur.execute("SELECT * FROM v8_verified_capacity_inventory ORDER BY canonical_entity_id").fetchall()
    classified: List[FacilityEvidence] = []
    reconciliation_134: List[Dict] = []

    for r in rows:
        cid = r["canonical_entity_id"]
        name = r["entity_name"] or ""
        state = r["state_ut"] or ""
        dist = r["district"] or ""
        app = r["applicability_class"] or ""
        cap_cls = r["capacity_classification"] or ""
        dedup = r["campus_dedup_flag"] or ""
        elig = r["m1_m2_eligibility"] or ""

        op_mw = float(r["operational_it_mw"]) if r["operational_it_mw"] is not None else None
        gross_mw = float(r["gross_electrical_mw"]) if r["gross_electrical_mw"] is not None else None
        plan_mw = float(r["planned_or_uc_mw"]) if r["planned_or_uc_mw"] is not None else None
        ult_mw = float(r["ultimate_campus_mw"]) if r["ultimate_campus_mw"] is not None else None
        racks = float(r["rack_count"]) if r["rack_count"] is not None else None
        area_sqft = float(r["floor_area_sqft"]) if r["floor_area_sqft"] is not None else None
        raw_p02 = r["raw_p02_capacity"]

        is_island = state.strip().lower() in ISLAND_GRID_STATES
        cgwb_cat = cgwb_map.get(dist.strip().lower())
        hub = _map_state_to_hub(state, dist)

        note: Optional[str] = None
        recon_bucket = "OUTSIDE_134_OPERATIONAL_SET"

        # 1. Explicit Quarantine check
        if cid in V8_QUARANTINE_IDS:
            level = "QUARANTINED"
            note = V8_QUARANTINE_IDS[cid]
            recon_bucket = "QUARANTINED_MASTERPLAN_OR_CAMPUS_ENVELOPE"

        # 2. Operating facilities with verified positive operational IT MW
        # Includes both VERIFIED_OPERATIONAL_IT_MW and OPERATIONAL_IT_WITH_SCALABLE_CAMPUS
        elif app in OPERATING_APPLICABILITY and op_mw is not None and op_mw > 0.0:
            level = "B"
            if cap_cls == "OPERATIONAL_IT_WITH_SCALABLE_CAMPUS":
                recon_bucket = "ADMISSIBLE_LEVEL_B_SEPARATED_CAMPUS_RESTORED_V1_1"
                note = (
                    f"Restored in V1.1: verified current operational IT load ({op_mw:.2f} MW) "
                    f"with scalable campus ceiling ({ult_mw or 0.0:.2f} MW) already separated in V8."
                )
            elif app == "ACADEMIC_HPC_FACILITY":
                recon_bucket = "ADMISSIBLE_LEVEL_B_ACADEMIC_HPC"
                note = "Verified operating academic HPC facility with positive reported IT power."
            else:
                recon_bucket = "ADMISSIBLE_LEVEL_B_COMMERCIAL"

        # 3. Zero-sentinel rows inside V8's 134 ELIGIBLE_M2_OPERATIONAL_SCENARIO set
        elif elig == "ELIGIBLE_M2_OPERATIONAL_SCENARIO" and (op_mw is None or op_mw <= 0.0):
            level = "G"
            recon_bucket = "EXCLUDED_ZERO_SENTINEL_NO_POSITIVE_MW"
            note = (
                f"V8 raw_p02_capacity='{raw_p02}' parsed as 0.0 MW; no positive IT power "
                f"available for M2 operational modeling (reclassified to Level G abstain)."
            )

        # 4. Future pipeline / construction projects with positive planned_or_uc_mw
        elif app in FUTURE_PIPELINE_APPLICABILITY and plan_mw is not None and plan_mw > 0.0:
            level = "FUTURE_PIPELINE"
            recon_bucket = "FUTURE_CONDITIONAL_SCENARIO_ONLY"
            note = (
                f"Planned or under-construction project ({plan_mw:.2f} MW); strictly excluded "
                f"from current operational totals. Eligible only for conditional future demand scenarios."
            )

        # 5. Non-operating / logical / unsupported / duplicate records
        elif app not in OPERATING_APPLICABILITY:
            level = "NON_OPERATING"
            recon_bucket = "NON_OPERATING_OR_NON_PHYSICAL"
            note = f"Applicability class '{app}' is non-operating or non-physical."

        # 6. Operating facilities without verified positive IT MW: check M1 proxies (C, D, E, G)
        elif gross_mw is not None and gross_mw > 0.0:
            level = "C"
            recon_bucket = "OPERATING_PROXY_GROSS_POWER_ONLY"
        elif racks is not None and racks > 0.0:
            level = "D"
            recon_bucket = "OPERATING_PROXY_RACKS_ONLY"
        elif area_sqft is not None and area_sqft > 0.0:
            level = "E"
            recon_bucket = "OPERATING_PROXY_FLOOR_AREA_ONLY"
        else:
            level = "G"
            recon_bucket = "OPERATING_NO_CAPACITY_OR_PROXY"
            note = "Operating facility without reported IT power, gross power, rack count, or floor area."

        fe = FacilityEvidence(
            canonical_entity_id=cid,
            entity_name=name,
            state_ut=state,
            district=dist,
            applicability_class=app,
            capacity_classification=cap_cls,
            campus_dedup_flag=dedup,
            m1_m2_eligibility=elig,
            operational_it_mw=op_mw,
            gross_electrical_mw=gross_mw,
            planned_or_uc_mw=plan_mw,
            ultimate_campus_mw=ult_mw,
            rack_count=racks,
            floor_area_sqft=area_sqft,
            raw_p02_capacity=raw_p02,
            evidence_level=level,
            reconciliation_bucket=recon_bucket,
            is_island_grid=is_island,
            quarantine_or_note=note,
            cgwb_category=cgwb_cat,
            city_hub=hub,
        )
        classified.append(fe)

        if elig == "ELIGIBLE_M2_OPERATIONAL_SCENARIO":
            reconciliation_134.append({
                "canonical_entity_id": cid,
                "entity_name": name,
                "state_ut": state,
                "applicability_class": app,
                "capacity_classification": cap_cls,
                "campus_dedup_flag": dedup,
                "v8_operational_it_mw": op_mw if op_mw is not None else 0.0,
                "v8_ultimate_campus_mw": ult_mw if ult_mw is not None else 0.0,
                "v1_1_evidence_level": level,
                "v1_1_admissible_it_mw": op_mw if level == "B" and op_mw is not None else 0.0,
                "reconciliation_bucket": recon_bucket,
                "reason_or_note": note or "Admissible verified operating IT capacity.",
            })

    con.close()
    return classified, reconciliation_134
