import React from "react";
import { RESEARCH_SECTIONS } from "./ResearchCommon";
import ResearchOverviewSection from "./ResearchOverviewSection";
import GeographicFacilityExplorerSection from "./GeographicFacilityExplorerSection";
import FacilityProfileView from "./FacilityProfileView";
import EnergyResearchSection from "./EnergyResearchSection";
import WaterCoolingResearchSection from "./WaterCoolingResearchSection";
import HardwareResearchSection from "./HardwareResearchSection";
import CorporateExplorerSection from "./CorporateExplorerSection";
import TransparencyGovernanceSection from "./TransparencyGovernanceSection";
import NationalCandidatePreview from "./NationalCandidatePreview";

const GROUPS = ["Explore", "Environment", "Corporate", "Transparency"];

export default function ResearchExplorer({
  section,
  onChangeSection,
  selectedFacilityId,
  onSelectFacility,
  selectedCompanyId,
  onSelectCompany,
}) {
  const activeSection =
    RESEARCH_SECTIONS.some((s) => s.key === section) || section === "facility" || section === "national-v2"
      ? section
      : "overview";

  const isCorporateSection = ["ownership", "financials", "capex-opex", "debt", "govt-funding"].includes(activeSection);
  const isTransparencySection = ["availability", "sources"].includes(activeSection);

  return (
    <div>
      <div className="card" style={{ marginBottom: 16 }}>
        <div
          style={{
            display: "flex",
            justifyContent: "space-between",
            flexWrap: "wrap",
            gap: 10,
            alignItems: "center",
            marginBottom: 10,
          }}
        >
          <div>
            <h2 style={{ margin: 0, fontSize: "1.15rem", color: "var(--navy)" }}>
              Research Explorer — Governed Multi-Country Corpus
            </h2>
            <p className="muted-meta" style={{ margin: "2px 0 0" }}>
              Frozen December 2026 Phase 13B Baseline • Read-only SQLite Research API • Each module queries live database endpoints
            </p>
          </div>
          <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
            <button
              type="button"
              className={activeSection === "facility" ? "btn" : "btn-secondary"}
              onClick={() => onSelectFacility(selectedFacilityId || "IN-MH-014")}
            >
              Facility Profile ({selectedFacilityId || "IN-MH-014"})
            </button>
            <button
              type="button"
              className={activeSection === "national-v2" ? "btn" : "btn-secondary"}
              onClick={() => onChangeSection("national-v2")}
            >
              Phase 15C V1.1 National Preview (V2)
            </button>
          </div>
        </div>

        {/* Grouped Accessible Navigation for all 12 Research Sections */}
        <div className="research-nav-groups" role="navigation" aria-label="Research Explorer Sections">
          {GROUPS.map((grp) => (
            <div key={grp} className="research-nav-group">
              <span className="research-nav-group-label">{grp}</span>
              <div className="research-nav-pills">
                {RESEARCH_SECTIONS.filter((s) => s.group === grp).map((s) => (
                  <button
                    key={s.key}
                    type="button"
                    className={`research-pill-btn ${activeSection === s.key ? "active" : ""}`}
                    onClick={() => onChangeSection(s.key)}
                  >
                    {s.label}
                  </button>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>

      {activeSection === "overview" && <ResearchOverviewSection onNavigateSection={onChangeSection} />}

      {activeSection === "geography" && (
        <GeographicFacilityExplorerSection
          onSelectFacility={onSelectFacility}
          onSelectCompany={onSelectCompany}
        />
      )}

      {activeSection === "facility" && (
        <FacilityProfileView
          facilityId={selectedFacilityId}
          onSelectFacility={onSelectFacility}
          onSelectCompany={onSelectCompany}
          onBack={() => onChangeSection("geography")}
        />
      )}

      {activeSection === "energy" && (
        <EnergyResearchSection onSelectFacility={onSelectFacility} onSelectCompany={onSelectCompany} />
      )}

      {activeSection === "water" && (
        <WaterCoolingResearchSection onSelectFacility={onSelectFacility} onSelectCompany={onSelectCompany} />
      )}

      {activeSection === "hardware" && (
        <HardwareResearchSection onSelectFacility={onSelectFacility} onSelectCompany={onSelectCompany} />
      )}

      {isCorporateSection && (
        <CorporateExplorerSection
          activeSection={activeSection}
          selectedCompanyId={selectedCompanyId}
          onSelectCompany={onSelectCompany}
          onSelectFacility={onSelectFacility}
          onNavigateSection={onChangeSection}
        />
      )}

      {isTransparencySection && (
        <TransparencyGovernanceSection
          activeSection={activeSection}
          onSelectFacility={onSelectFacility}
          onSelectCompany={onSelectCompany}
        />
      )}

      {activeSection === "national-v2" && <NationalCandidatePreview />}
    </div>
  );
}
