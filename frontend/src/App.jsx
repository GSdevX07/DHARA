import React, { useEffect, useState } from "react";
import MapExplorer from "./components/MapExplorer.jsx";
import FacilityDashboard from "./components/FacilityDashboard.jsx";
import ComparisonView from "./components/ComparisonView.jsx";
import SimulatorPanel from "./components/SimulatorPanel.jsx";
import CommunityConcerns from "./components/CommunityConcerns.jsx";
import VoiceChatbot from "./components/VoiceChatbot.jsx";
import ResearchExplorer from "./research/ResearchExplorer.jsx";

const VALID_TABS = new Set(["map", "dashboard", "compare", "simulate", "concerns", "chat", "research"]);

function getInitialParam(name, fallback = "") {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(name) || fallback;
}

function getInitialTab() {
  const t = getInitialParam("tab", "map");
  return VALID_TABS.has(t) ? t : "map";
}

export default function App() {
  const [tab, setTab] = useState(getInitialTab);
  const [researchSection, setResearchSection] = useState(() => getInitialParam("section", "overview"));
  const [researchFacilityId, setResearchFacilityId] = useState(() => getInitialParam("facilityId", "IN-MH-014"));
  const [researchCompanyId, setResearchCompanyId] = useState(() => getInitialParam("companyId", "COMP-014"));
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [entities, setEntities] = useState([]);
  const [entitiesError, setEntitiesError] = useState("");
  const [bootstrapReload, setBootstrapReload] = useState(0);
  const [selectedId, setSelectedId] = useState("US-IA-01C");

  // Sync state with browser Back/Forward navigation
  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPopState = () => {
      const nextTab = getInitialTab();
      setTab(nextTab);
      setResearchSection(getInitialParam("section", "overview"));
      setResearchFacilityId(getInitialParam("facilityId", "IN-MH-014"));
      setResearchCompanyId(getInitialParam("companyId", "COMP-014"));
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const sp = new URLSearchParams(window.location.search);
    sp.set("tab", tab);
    if (tab === "research") {
      sp.set("section", researchSection);
      if (researchFacilityId) sp.set("facilityId", researchFacilityId);
      if (researchCompanyId) sp.set("companyId", researchCompanyId);
    } else {
      sp.delete("section");
      sp.delete("facilityId");
      sp.delete("companyId");
    }
    const nextUrl = `${window.location.pathname}?${sp.toString()}`;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl !== currentUrl) {
      window.history.pushState(null, "", nextUrl);
    }
  }, [tab, researchSection, researchFacilityId, researchCompanyId]);

  useEffect(() => {
    const ctrl = new AbortController();
    setHealthError("");
    setEntitiesError("");
    fetch("/api/health", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then(setHealth)
      .catch((e) => {
        if (e.name !== "AbortError") setHealthError(e.message || "Health endpoint unreachable");
      });
    fetch("/api/entities", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        return r.json();
      })
      .then((d) => setEntities(d.entities || []))
      .catch((e) => {
        if (e.name !== "AbortError") setEntitiesError(e.message || "Entities endpoint unreachable");
      });
    return () => ctrl.abort();
  }, [bootstrapReload]);

  const handleSelectEntity = (id) => {
    setSelectedId(id);
    setTab("dashboard");
  };

  const handleOpenResearchFacility = (facId) => {
    setResearchFacilityId(facId);
    setResearchSection("facility");
    setTab("research");
  };

  const handleOpenResearchCompany = (compId) => {
    setResearchCompanyId(compId);
    if (!["ownership", "financials", "capex-opex", "debt", "govt-funding"].includes(researchSection)) {
      setResearchSection("ownership");
    }
    setTab("research");
  };

  const envByType = health?.environmental_records_by_type || {};
  const envSummary = health
    ? `${health.environmental_records_total} Environmental Records (${envByType["Real-time observation"] || 0} Real-Time, ${envByType["Historical observation"] || 0} Historical, ${envByType["Long-term climatology"] || 0} Climatology, ${envByType["Modelled environmental indicator"] || 0} WRI Aqueduct 4.0 Modelled)`
    : "";

  return (
    <div>
      <header className="header">
        <h1>Data Center Resource Depletion &amp; Sustainability Platform (Phase 4 — v4 Frozen Baseline + Audited GIS)</h1>
        <p>
          {health
            ? `${health.total_entity_records} Entity Records (${health.unique_physical_or_regional_entities} Unique) • ${health.measurement_provenance_rows} Provenance Rows • ${envSummary} • ${health.facility_environmental_matches} Spatial Matches • Chatbot: ${health.chatbot_mode === "live_gemini_api" ? "Live Gemini API Mode" : "Deterministic SQLite Fallback Mode"}`
            : "Loading audited SQLite & FastAPI baseline..."}
        </p>
      </header>

      <nav className="tabs">
        {[
          ["map", "1. Interactive GIS Map & Env Layers"],
          ["compare", "2. Two-DC & Group Comparisons"],
          ["dashboard", "3. Facility Dashboard & Provenance"],
          ["simulate", "4. Illustrative Scenario Simulator"],
          ["concerns", "5. US Community Concerns"],
          ["chat", "6. Grounded Voice Chatbot"],
          ["research", "7. Research Explorer (Multi-Country Corpus & Corporate Finance)"],
        ].map(([key, label]) => (
          <button key={key} className={`tab-btn ${tab === key ? "active" : ""}`} onClick={() => setTab(key)}>
            {label}
          </button>
        ))}
      </nav>

      <main className="container">
        {(healthError || entitiesError) && (
          <div className="banner-err" role="alert" style={{ marginBottom: 14 }}>
            <strong>Baseline API Connection Issue:</strong>{" "}
            {[healthError && `/api/health (${healthError})`, entitiesError && `/api/entities (${entitiesError})`]
              .filter(Boolean)
              .join(" • ")}
            <button
              type="button"
              className="btn-secondary"
              style={{ marginLeft: 12 }}
              onClick={() => setBootstrapReload((k) => k + 1)}
            >
              Retry
            </button>
          </div>
        )}
        {tab === "map" && (
          <MapExplorer
            onSelectEntity={handleSelectEntity}
            onOpenResearchFacility={handleOpenResearchFacility}
          />
        )}
        {tab === "compare" && <ComparisonView entities={entities} />}
        {tab === "dashboard" && <FacilityDashboard entities={entities} selectedId={selectedId} onSelect={setSelectedId} />}
        {tab === "simulate" && <SimulatorPanel />}
        {tab === "concerns" && <CommunityConcerns />}
        {tab === "chat" && <VoiceChatbot health={health} />}
        {tab === "research" && (
          <ResearchExplorer
            section={researchSection}
            onChangeSection={setResearchSection}
            selectedFacilityId={researchFacilityId}
            onSelectFacility={handleOpenResearchFacility}
            selectedCompanyId={researchCompanyId}
            onSelectCompany={handleOpenResearchCompany}
          />
        )}
      </main>
    </div>
  );
}
