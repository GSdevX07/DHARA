import React, { useState } from "react";

// Plain-English explanations for scientific & industry terms (shown via small ⓘ icons)
export const GLOSSARY = {
  pue: {
    term: "PUE (Power Usage Effectiveness)",
    text: "Measures how efficiently a data center uses electricity. A score of 1.0 means all power goes to computers; 1.3 means extra power is used for cooling and lights. Lower is better.",
  },
  design_pue: {
    term: "Design PUE",
    text: "The efficiency target a data center was designed to achieve on paper. Actual day-to-day performance can be different depending on weather and workload.",
  },
  wue: {
    term: "WUE (Water Usage Effectiveness)",
    text: "Shows how many liters of water a data center uses on-site for every kilowatt-hour (kWh) of IT electricity. Lower means less water is consumed per unit of computing.",
  },
  it_capacity: {
    term: "IT Capacity (MW)",
    text: "The maximum electric power available to run computer servers inside a data center, measured in megawatts (MW). Actual electricity used depends on how busy the servers are.",
  },
  load_factor: {
    term: "Average Usage (Load Factor)",
    text: "The fraction of maximum IT capacity used on average across the year (for example, 0.70 means 70%).",
  },
  groundwater: {
    term: "Groundwater Extraction",
    text: "The percentage of naturally replenishable underground water being pumped out in a district or state. Above 100% means water is being used faster than it refills.",
  },
  water_stress: {
    term: "Water Stress",
    text: "How much total water demand from homes, farms, and industry compares to the available renewable water supply in a river basin. High stress means supply is tight.",
  },
  grid_wcf: {
    term: "Indirect Water (Power Grid)",
    text: "Water evaporated at power plants (like coal, gas, or hydro) to generate the electricity sent to a data center.",
  },
  scope2: {
    term: "Electricity Carbon Emissions",
    text: "Greenhouse gases (measured in tonnes of CO₂) released by power plants that supply electricity to a facility.",
  },
  m_bgl: {
    term: "Depth Below Ground (m bgl)",
    text: "How deep underground the water level sits, in meters below the ground surface. A higher number means the water table is deeper.",
  },
};

export function InfoTip({ termKey, customText }) {
  const [open, setOpen] = useState(false);
  const entry = GLOSSARY[termKey];
  const label = entry?.term || "Explanation";
  const body = customText || entry?.text || "";
  if (!body) return null;

  return (
    <span className="info-tip-wrap" onMouseLeave={() => setOpen(false)}>
      <button
        type="button"
        className="info-tip-btn"
        aria-label={`Explain ${label}`}
        title={body}
        onClick={(e) => {
          e.stopPropagation();
          setOpen((v) => !v);
        }}
        onMouseEnter={() => setOpen(true)}
      >
        i
      </button>
      {open && (
        <span className="info-tip-popover" role="tooltip">
          {entry?.term && <strong>{entry.term}</strong>}
          <span>{body}</span>
        </span>
      )}
    </span>
  );
}

const AVAILABILITY_LABELS = {
  REPORTED_MEASURED: { label: "Reported value", tone: "ok" },
  REPORTED_DESIGN: { label: "Designed requirement", tone: "info" },
  REPORTED_ESTIMATE: { label: "Estimated value", tone: "warn" },
  REPORTED_PLANNED: { label: "Planned value", tone: "orange" },
  REPORTED_HISTORICAL: { label: "Historical value", tone: "indigo" },
  CONTEXT_ONLY: { label: "Company-wide information", tone: "purple" },
  CONFLICTING_EVIDENCE: { label: "Sources disagree", tone: "err" },
  IDENTIFIED_NOT_VERIFIED: { label: "Not yet verified", tone: "warn" },
  UNAVAILABLE_AFTER_RESEARCH: { label: "Not publicly available", tone: "muted" },
  NOT_APPLICABLE: { label: "Not applicable", tone: "subtle" },
  WITHHELD_SENSITIVE: { label: "Restricted information", tone: "pink" },
};

export function friendlyAvailability(status, observationLevel = "") {
  const key = String(status || "").toUpperCase();
  const lvl = String(observationLevel || "").toUpperCase();
  if (key === "CONTEXT_ONLY") {
    if (["DISTRICT", "STATE", "NATIONAL", "REGIONAL_GRID"].includes(lvl)) {
      return { label: "Regional information", tone: "purple" };
    }
    return { label: "Company-wide information", tone: "purple" };
  }
  return AVAILABILITY_LABELS[key] || { label: "Not publicly available", tone: "muted" };
}

export function friendlyScope(level) {
  const map = {
    FACILITY: "This facility",
    CAMPUS: "Campus-wide",
    PROJECT: "Planned project",
    OPERATOR: "Company-wide information",
    COMPANY: "Company-wide information",
    PARENT: "Parent company",
    DISTRICT: "District information",
    STATE: "State information",
    NATIONAL: "National information",
    REGIONAL_GRID: "Regional information",
    ACADEMIC_HOST: "University / research",
  };
  const key = String(level || "").toUpperCase();
  return map[key] || "Regional information";
}

export function friendlyLifecycle(lc) {
  const map = {
    Commercial_Operating_Physical: "Operating commercial data center",
    Government_Operating_Physical: "Operating government facility",
    Enterprise_Operating_Physical: "Operating private facility",
    Verified_Construction_Pipeline: "Under construction",
    Pre_Construction_or_Uncommitted_Proposal: "Proposed project",
    Procurement_Stage_Project: "In tender / planning",
    Conditional_Physical_Candidate: "Possible data center",
    Academic_Scientific_HPC_Host: "University / research facility",
    Government_Programme_Context: "Government program record",
    Logical_Service_or_Cloud_Zone: "Cloud service region",
    Excluded_or_External_Hosted: "External / non-facility record",
    Retired_Facility: "Retired facility",
  };
  if (!lc) return "Status not publicly available";
  return map[lc] || String(lc).replace(/_/g, " ");
}

export function friendlyApplicability(cls) {
  const map = {
    OPERATING_COMMERCIAL_PHYSICAL_DC: "Operating commercial data center",
    OTHER_OPERATING_PHYSICAL_DC: "Operating government or private facility",
    CONSTRUCTION_STAGE_FACILITY: "Under construction",
    ANNOUNCED_AND_PROPOSED_PROJECT: "Upcoming or proposed project",
    ACADEMIC_HPC_FACILITY: "University or research computing center",
    GOVERNMENT_PROGRAMME_CONTEXT: "Government program background",
    LOGICAL_SERVICE: "Cloud software region (not a single building)",
    EXTERNALLY_HOSTED_WORKLOAD: "Hosted elsewhere (not a standalone facility)",
    UNSUPPORTED_CLAIM: "Mentioned online without confirmed physical site",
    RETIRED_FACILITY: "No longer operating",
  };
  if (!cls) return "General research record";
  return map[cls] || String(cls).replace(/_/g, " ");
}

export function friendlyPrecision(p) {
  const s = String(p || "").toLowerCase();
  if (!s) return "Location not specified";
  if (s.includes("exact") || s.includes("rooftop") || s.includes("building")) return "Exact building location";
  if (s.includes("campus") || s.includes("park")) return "Approximate campus area";
  if (s.includes("locality") || s.includes("suburb") || s.includes("ward")) return "Approximate neighborhood";
  if (s.includes("city") || s.includes("town")) return "Approximate city center";
  if (s.includes("district")) return "Approximate district center";
  if (s.includes("state")) return "Approximate state center";
  return "Approximate area";
}

export function friendlyConfidence(c) {
  const s = String(c || "").toLowerCase();
  if (!s) return "Not rated";
  if (s.includes("high")) return "High confidence";
  if (s.includes("medium") || s.includes("moderate")) return "Moderate confidence";
  if (s.includes("low")) return "Low confidence";
  return String(c).replace(/_/g, " ");
}

export function friendlyUnit(rawUnit) {
  const u = String(rawUnit || "").trim();
  if (!u || /^\d+$/.test(u)) return "";
  const map = {
    ham: "hectare-meters",
    KLD_or_MLD: "liters per day",
    MW_sqft_racks: "MW / area / racks",
    cooling_system: "cooling method",
    ratio: "ratio",
    certifications: "certifications",
    m_bgl: "meters below ground",
  };
  return map[u] || u.replace(/_/g, " ");
}

export function friendlyParamName(id, fallbackName) {
  const map = {
    P01_FACILITY_IDENTITY: "Basic identity & location",
    P02_CAPACITY: "Size & computing capacity",
    P03_ELECTRICITY_CONSUMPTION: "Electricity used",
    P04_WATER_SOURCE: "Where water comes from",
    P05_WATER_CONSUMPTION: "Water consumed",
    P06_COOLING_TECHNOLOGY: "Cooling method",
    P07_PUE: "Energy efficiency (PUE)",
    P08_WUE: "Water efficiency (WUE)",
    P09_CARBON_EMISSIONS: "Carbon emissions",
    P10_RENEWABLE_ENERGY: "Renewable energy use",
    P11_HARDWARE_HPC: "Servers & computing hardware",
    P12_CORPORATE_IDENTITY: "Owner & operating company",
    P13_FINANCIAL_INVESTMENT: "Investment & spending",
    P14_CERTIFICATIONS: "Green ratings & approvals",
  };
  return map[id] || fallbackName || "Details";
}

// Convert readable questions for the 6-tab panel
export const PARAM_QUESTIONS = {
  P02_CAPACITY: "How large is it?",
  P06_COOLING_TECHNOLOGY: "How is it cooled?",
  P11_HARDWARE_HPC: "What computing equipment is inside?",
  P14_CERTIFICATIONS: "What green ratings or approvals does it have?",
  P03_ELECTRICITY_CONSUMPTION: "How much electricity does it use?",
  P07_PUE: "How efficiently does it use electricity (PUE)?",
  P09_CARBON_EMISSIONS: "How much carbon does it emit?",
  P10_RENEWABLE_ENERGY: "Does it use renewable energy?",
  P04_WATER_SOURCE: "Where does its water come from?",
  P05_WATER_CONSUMPTION: "How much water does it consume?",
  P08_WUE: "How efficiently does it use water (WUE)?",
  P12_CORPORATE_IDENTITY: "Who owns and operates it?",
  P13_FINANCIAL_INVESTMENT: "How much was invested?",
};

// Sanitize free-text strings from immutable research databases so users never see None%, NULL, NaN, undefined, or raw unit codes like "19"
export function cleanContextText(text) {
  if (text === null || text === undefined) return "";
  let s = String(text).trim();
  if (!s) return "";
  if (/^(null|none|nan|undefined|n\/a|unavailable)$/i.test(s)) return "";
  // Remove ugly "(Ext None/None ham)" or "Stage None%" patterns from immutable upstream strings
  s = s.replace(/Stage\s+None%/gi, "Groundwater stage not publicly available");
  s = s.replace(/\(Ext\s+None\s*\/\s*None[^)]*\)/gi, "(extraction totals not publicly available)");
  s = s.replace(/\bNone\s*\/\s*None\b/gi, "not publicly available");
  s = s.replace(/\b(Ext\s+[\d,.]+\s*\/\s*[\d,.]+)\s+19\b/gi, "$1 (unit as reported by CGWB)");
  s = s.replace(/\bNULL\b/g, "not publicly available");
  s = s.replace(/\bNaN\b/g, "not publicly available");
  s = s.replace(/\bundefined\b/gi, "not publicly available");
  s = s.replace(/\bCONTEXT_ONLY\b/g, "regional background only");
  s = s.replace(/\bUNAVAILABLE_AFTER_RESEARCH\b/g, "not publicly available");
  s = s.replace(/\bWITHHELD_SENSITIVE\b/g, "restricted information");
  s = s.replace(/\bNOT_APPLICABLE\b/g, "not applicable");
  return s;
}

export function cleanValue(val, unit = "") {
  if (val === null || val === undefined) return "Not publicly available";
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return "Not publicly available";
    const u = friendlyUnit(unit);
    return u ? `${val.toLocaleString()} ${u}` : val.toLocaleString();
  }
  const s = String(val).trim();
  if (!s || /^(null|none|nan|undefined|n\/a|unavailable|tbd)$/i.test(s)) {
    return "Not publicly available";
  }
  const cleaned = cleanContextText(s);
  const u = friendlyUnit(unit);
  return u && !cleaned.toLowerCase().includes(u.toLowerCase()) ? `${cleaned} (${u})` : cleaned;
}

export function hasRealValue(val) {
  if (val === null || val === undefined) return false;
  if (typeof val === "number") return Number.isFinite(val);
  const s = String(val).trim();
  if (!s) return false;
  return !/^(null|none|nan|undefined|n\/a|unavailable|tbd)$/i.test(s);
}

export function StatusPill({ status, observationLevel }) {
  const { label, tone } = friendlyAvailability(status, observationLevel);
  return <span className={`pe-pill pe-pill-${tone}`}>{label}</span>;
}

export function ScopeChip({ level }) {
  return <span className="pe-scope">{friendlyScope(level)}</span>;
}
