import React from "react";

const GLOSSARY_TERMS = [
  ["IT Capacity (MW)", "Maximum electrical power dedicated specifically to computing equipment (servers, storage, networking). Kept separate from gross building power and planned future capacity."],
  ["Load Factor (λ)", "Average share of IT capacity actually used over a year. Unmeasured publicly across Indian data centers; DHARA uses the 0.30–0.70 blind scenario range unless the user specifies an assumption."],
  ["PUE (Power Usage Effectiveness)", "Total facility electricity divided by IT equipment electricity (ideal = 1.0). Metered operational PUE is distinguished from vendor design PUE."],
  ["WUE (Water Usage Effectiveness)", "Annual water used (liters) divided by annual IT electricity (kWh). Direct site cooling water is always separated from indirect power-plant water."],
  ["Withdrawal vs. Consumption", "Withdrawal is total water drawn from an external source; consumption is the portion evaporated or lost (not returned); discharge is water released back."],
  ["Location-Based vs. Market-Based Scope 2", "Location-based Scope 2 multiplies purchased grid electricity by the regional grid emission factor (CEA v22.0). Contractual PPAs and RECs are never subtracted from location-based Scope 2."],
  ["ERA5 vs. Synthetic Weather", "Six major Indian hubs use cached hourly CY2025 ERA5 reanalysis; six remaining hubs use clearly labeled synthetic hourly expansions from monthly NASA POWER climatology."],
  ["CGWB Groundwater Stress", "Regional district assessment (Safe, Semi-Critical, Critical, Over-Exploited). Proximity to a stressed district does not prove a facility extracts groundwater."],
  ["M1–M8 Scientific Models", "AEC-PI models covering IT capacity (M1), electricity (M2), climate PUE (M3), direct water balance (M4), indirect grid water (M5), carbon (M6), groundwater context (M7), and future demand scenarios (M8)."],
];

export default function ScientificGlossaryModal({ open, onClose }) {
  if (!open) return null;
  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-label="DHARA Scientific Glossary"
      onClick={onClose}
      style={{
        position: "fixed", inset: 0, zIndex: 1200,
        background: "rgba(15, 23, 42, 0.5)", backdropFilter: "blur(4px)",
        display: "flex", alignItems: "center", justifyContent: "center", padding: 16,
      }}
    >
      <div
        className="card"
        onClick={(e) => e.stopPropagation()}
        style={{ maxWidth: 680, width: "100%", maxHeight: "82vh", overflowY: "auto", margin: 0, padding: 24 }}
      >
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: 12 }}>
          <div>
            <h3 style={{ margin: 0 }}>DHARA Scientific Glossary</h3>
            <p className="muted-footnote" style={{ margin: "2px 0 0" }}>
              Plain-language definitions for key terms used across the platform.
            </p>
          </div>
          <button type="button" className="btn-secondary" onClick={onClose} style={{ padding: "5px 12px" }}>
            Close
          </button>
        </div>
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          {GLOSSARY_TERMS.map(([term, defn]) => (
            <div key={term} className="subcard" style={{ padding: "10px 14px" }}>
              <strong style={{ fontSize: "0.9rem", color: "var(--text)" }}>{term}</strong>
              <p style={{ margin: "4px 0 0", fontSize: "0.84rem", color: "var(--muted)" }}>{defn}</p>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
