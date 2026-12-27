import React, { useEffect, useState } from "react";
import HomePage from "./components/HomePage.jsx";
import MapExplorer from "./components/MapExplorer.jsx";
import FacilityDashboard from "./components/FacilityDashboard.jsx";
import ComparisonView from "./components/ComparisonView.jsx";
import SimulatorPanel from "./components/SimulatorPanel.jsx";
import CommunityConcerns from "./components/CommunityConcerns.jsx";
import VoiceChatbot from "./components/VoiceChatbot.jsx";
import ResearchExplorer from "./research/ResearchExplorer.jsx";
import WaterCoolingResearchSection from "./research/WaterCoolingResearchSection.jsx";
import EnergyResearchSection from "./research/EnergyResearchSection.jsx";
import GeographicFacilityExplorerSection from "./research/GeographicFacilityExplorerSection.jsx";

const PRIMARY_TABS = [
  ["home", "Home"],
  ["map", "India Map"],
  ["data-centers", "Data Centers"],
  ["water", "Water"],
  ["electricity", "Electricity"],
  ["sustainability", "Sustainability"],
  ["sources", "Research Sources"],
];

function getInitialParam(name, fallback = "") {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(name) || fallback;
}

// Keep every legacy deep link (?tab=compare, ?tab=dashboard, ?tab=simulate, etc.) working smoothly!
function resolveInitialState() {
  const raw = getInitialParam("tab", "home");
  if (raw === "compare") return { tab: "data-centers", sub: "compare" };
  if (raw === "dashboard") return { tab: "data-centers", sub: "profiles" };
  if (raw === "simulate") return { tab: "electricity", sub: "calculator" };
  if (raw === "concerns") return { tab: "sustainability", sub: "concerns" };
  if (raw === "chat") return { tab: "sustainability", sub: "chat" };
  if (raw === "research") return { tab: "sources", sub: "" };
  const valid = new Set(PRIMARY_TABS.map(([k]) => k));
  return { tab: valid.has(raw) ? raw : "home", sub: getInitialParam("view", "") };
}

export default function App() {
  const init = resolveInitialState();
  const [tab, setTab] = useState(init.tab);
  const [dcView, setDcView] = useState(init.tab === "data-centers" && init.sub ? init.sub : "directory");
  const [waterView, setWaterView] = useState(init.tab === "water" && init.sub ? init.sub : "overview");
  const [elecView, setElecView] = useState(init.tab === "electricity" && init.sub ? init.sub : "calculator");
  const [sustView, setSustView] = useState(init.tab === "sustainability" && init.sub ? init.sub : "concerns");

  const [researchSection, setResearchSection] = useState(() => getInitialParam("section", "overview"));
  const [researchFacilityId, setResearchFacilityId] = useState(() => getInitialParam("facilityId", "IN-MH-014"));
  const [researchCompanyId, setResearchCompanyId] = useState(() => getInitialParam("companyId", "COMP-014"));
  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [entities, setEntities] = useState([]);
  const [entitiesError, setEntitiesError] = useState("");
  const [bootstrapReload, setBootstrapReload] = useState(0);
  const [selectedId, setSelectedId] = useState("US-IA-01C");

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPopState = () => {
      const next = resolveInitialState();
      setTab(next.tab);
      if (next.tab === "data-centers" && next.sub) setDcView(next.sub);
      if (next.tab === "water" && next.sub) setWaterView(next.sub);
      if (next.tab === "electricity" && next.sub) setElecView(next.sub);
      if (next.tab === "sustainability" && next.sub) setSustView(next.sub);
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
    sp.delete("view");
    if (tab === "sources") {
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
    if (nextUrl !== currentUrl) window.history.pushState(null, "", nextUrl);
  }, [tab, researchSection, researchFacilityId, researchCompanyId]);

  useEffect(() => {
    const ctrl = new AbortController();
    setHealthError("");
    setEntitiesError("");
    fetch("/api/health", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error("Unable to reach server");
        return r.json();
      })
      .then(setHealth)
      .catch((e) => {
        if (e.name !== "AbortError") setHealthError("We couldn't connect to the data server right now.");
      });
    fetch("/api/entities", { signal: ctrl.signal })
      .then((r) => {
        if (!r.ok) throw new Error("Unable to load facilities");
        return r.json();
      })
      .then((d) => setEntities(d.entities || []))
      .catch((e) => {
        if (e.name !== "AbortError") setEntitiesError("Some global facility records couldn't be loaded.");
      });
    return () => ctrl.abort();
  }, [bootstrapReload]);

  const handleSelectEntity = (id) => {
    setSelectedId(id);
    setDcView("profiles");
    setTab("data-centers");
  };

  const handleOpenResearchFacility = (facId) => {
    setResearchFacilityId(facId);
    setResearchSection("facility");
    setTab("sources");
  };

  const handleOpenResearchCompany = (compId) => {
    setResearchCompanyId(compId);
    if (!["ownership", "financials", "capex-opex", "debt", "govt-funding"].includes(researchSection)) {
      setResearchSection("ownership");
    }
    setTab("sources");
  };

  return (
    <div>
      <header className="header">
        <h1>Data Center Sustainability Research</h1>
        <p>Public guide to how much water, electricity, and land data centers use across India, Singapore, and selected US locations.</p>
      </header>

      <nav className="tabs" aria-label="Main navigation">
        {PRIMARY_TABS.map(([key, label]) => (
          <button
            key={key}
            type="button"
            className={`tab-btn ${tab === key ? "active" : ""}`}
            onClick={() => setTab(key)}
          >
            {label}
          </button>
        ))}
      </nav>

      <main className="container">
        {(healthError || entitiesError) && (
          <div className="banner-err" role="alert" style={{ marginBottom: 14 }}>
            <strong>Connection issue:</strong> {healthError || entitiesError}{" "}
            <button
              type="button"
              className="btn-secondary"
              style={{ marginLeft: 10, padding: "4px 10px" }}
              onClick={() => setBootstrapReload((k) => k + 1)}
            >
              Try again
            </button>
          </div>
        )}

        {tab === "home" && <HomePage health={health} onNavigate={setTab} />}

        {tab === "map" && (
          <MapExplorer
            onSelectEntity={handleSelectEntity}
            onOpenResearchFacility={handleOpenResearchFacility}
          />
        )}

        {tab === "data-centers" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={dcView === "directory" ? "btn" : "btn-secondary"} onClick={() => setDcView("directory")}>
                Browse All Facilities
              </button>
              <button type="button" className={dcView === "compare" ? "btn" : "btn-secondary"} onClick={() => setDcView("compare")}>
                Compare Two Sites
              </button>
              <button type="button" className={dcView === "profiles" ? "btn" : "btn-secondary"} onClick={() => setDcView("profiles")}>
                Detailed Site Profiles
              </button>
            </div>
            {dcView === "directory" && (
              <GeographicFacilityExplorerSection
                onSelectFacility={handleOpenResearchFacility}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
            {dcView === "compare" && <ComparisonView entities={entities} />}
            {dcView === "profiles" && (
              <FacilityDashboard entities={entities} selectedId={selectedId} onSelect={setSelectedId} />
            )}
          </div>
        )}

        {tab === "water" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={waterView === "overview" ? "btn" : "btn-secondary"} onClick={() => setWaterView("overview")}>
                Water Use &amp; Cooling
              </button>
              <button type="button" className={waterView === "local" ? "btn" : "btn-secondary"} onClick={() => setWaterView("local")}>
                Local Groundwater &amp; Water Stress
              </button>
            </div>
            {waterView === "overview" && (
              <WaterCoolingResearchSection
                onSelectFacility={handleOpenResearchFacility}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
            {waterView === "local" && (
              <FacilityDashboard entities={entities} selectedId={selectedId} onSelect={setSelectedId} />
            )}
          </div>
        )}

        {tab === "electricity" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={elecView === "calculator" ? "btn" : "btn-secondary"} onClick={() => setElecView("calculator")}>
                Simple Energy &amp; Water Calculator
              </button>
              <button type="button" className={elecView === "data" ? "btn" : "btn-secondary"} onClick={() => setElecView("data")}>
                Published Electricity &amp; Carbon Data
              </button>
            </div>
            {elecView === "calculator" && <SimulatorPanel />}
            {elecView === "data" && (
              <EnergyResearchSection
                onSelectFacility={handleOpenResearchFacility}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
          </div>
        )}

        {tab === "sustainability" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={sustView === "concerns" ? "btn" : "btn-secondary"} onClick={() => setSustView("concerns")}>
                Community Concerns
              </button>
              <button type="button" className={sustView === "chat" ? "btn" : "btn-secondary"} onClick={() => setSustView("chat")}>
                Ask a Question
              </button>
              <button type="button" className={sustView === "groups" ? "btn" : "btn-secondary"} onClick={() => setSustView("groups")}>
                Compare Groups
              </button>
            </div>
            {sustView === "concerns" && <CommunityConcerns />}
            {sustView === "chat" && <VoiceChatbot health={health} />}
            {sustView === "groups" && <ComparisonView entities={entities} defaultMode="groups" />}
          </div>
        )}

        {tab === "sources" && (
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
