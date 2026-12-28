import React, { useCallback, useEffect, useState } from "react";
import HomePage from "./components/HomePage.jsx";
import MapExplorer from "./components/MapExplorer.jsx";
import IndiaDirectoryExplorer from "./components/IndiaDirectoryExplorer.jsx";
import NearbyFinderPage from "./components/NearbyFinderPage.jsx";
import IndiaComparePage from "./components/IndiaComparePage.jsx";
import FacilityDashboard from "./components/FacilityDashboard.jsx";
import ComparisonView from "./components/ComparisonView.jsx";
import SimulatorPanel from "./components/SimulatorPanel.jsx";
import ResourceCalculatorPage from "./components/ResourceCalculatorPage.jsx";
import ModelComparisonPage from "./components/ModelComparisonPage.jsx";
import ActualVsCalculatedPage from "./components/ActualVsCalculatedPage.jsx";
import ScientificMethodPage from "./components/ScientificMethodPage.jsx";
import CommunityConcerns from "./components/CommunityConcerns.jsx";
import VoiceChatbot from "./components/VoiceChatbot.jsx";
import FacilityDetailDrawer from "./components/FacilityDetailDrawer.jsx";
import ResearchExplorer from "./research/ResearchExplorer.jsx";
import WaterCoolingResearchSection from "./research/WaterCoolingResearchSection.jsx";
import EnergyResearchSection from "./research/EnergyResearchSection.jsx";

const PRIMARY_TABS = [
  ["home", "Home"],
  ["map", "India Map"],
  ["data-centers", "Data Centers"],
  ["nearby", "Nearby"],
  ["compare", "Compare"],
  ["calculator", "Resource Calculator"],
  ["environment", "Environment"],
  ["research", "Research"],
];

function getInitialParam(name, fallback = "") {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(name) || fallback;
}

function resolveInitialState() {
  const raw = getInitialParam("tab", "home");
  if (raw === "dashboard") return { tab: "environment", sub: "local" };
  if (raw === "water") return { tab: "environment", sub: getInitialParam("view", "water") };
  if (raw === "electricity") return { tab: "environment", sub: "electricity" };
  if (raw === "concerns" || raw === "sustainability") return { tab: "environment", sub: "concerns" };
  if (raw === "simulate") return { tab: "calculator", sub: "aecpi" };
  if (raw === "models") return { tab: "calculator", sub: "models" };
  if (raw === "method") return { tab: "research", sub: "method" };
  if (raw === "validation") return { tab: "research", sub: "validation" };
  if (raw === "chat") return { tab: "research", sub: "chat" };
  if (raw === "sources") return { tab: "research", sub: getInitialParam("view", "explorer") };
  const valid = new Set(PRIMARY_TABS.map(([k]) => k));
  return { tab: valid.has(raw) ? raw : "home", sub: getInitialParam("view", "") };
}

export default function App() {
  const init = resolveInitialState();
  const [tab, setTab] = useState(init.tab);
  const [compareView, setCompareView] = useState("india"); // "india" | "global"
  const [calcView, setCalcView] = useState(init.tab === "calculator" && init.sub ? init.sub : "aecpi"); // "aecpi" | "models" | "simple"
  const [envView, setEnvView] = useState(init.tab === "environment" && init.sub ? init.sub : "water"); // "water" | "local" | "electricity" | "concerns"
  const [researchView, setResearchView] = useState(init.tab === "research" && init.sub ? init.sub : "method"); // "method" | "validation" | "explorer" | "chat"
  const [nearbyOriginId, setNearbyOriginId] = useState("");

  const [researchSection, setResearchSection] = useState(() => getInitialParam("section", "overview"));
  const [researchFacilityId, setResearchFacilityId] = useState(() => getInitialParam("facilityId", "IN-MH-014"));
  const [researchCompanyId, setResearchCompanyId] = useState(() => getInitialParam("companyId", "COMP-014"));

  const [health, setHealth] = useState(null);
  const [healthError, setHealthError] = useState("");
  const [entities, setEntities] = useState([]);
  const [v6Boot, setV6Boot] = useState(null);
  const [v6Error, setV6Error] = useState("");
  const [bootstrapReload, setBootstrapReload] = useState(0);
  const [selectedId, setSelectedId] = useState("US-IA-01C");

  // Shared 6-tab V8 drawer accessible from Directory, Nearby & Compare pages
  const [drawerDetail, setDrawerDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");

  const openV6Drawer = useCallback(async (entityId) => {
    setDrawerLoading(true);
    setDrawerError("");
    setDrawerDetail(null);
    try {
      const r = await fetch(`/api/v8/india-map/facilities/${encodeURIComponent(entityId)}`);
      if (!r.ok) throw new Error("Could not load details.");
      setDrawerDetail(await r.json());
    } catch {
      setDrawerError("We couldn't load details for this location.");
    } finally {
      setDrawerLoading(false);
    }
  }, []);

  const handleFindNearby = useCallback((entityId) => {
    setDrawerDetail(null);
    setNearbyOriginId(entityId);
    setTab("nearby");
  }, []);

  const handleNavigate = useCallback((target, sub = "") => {
    if (target === "water") {
      setEnvView(sub || "water");
      setTab("environment");
      return;
    }
    if (target === "electricity") {
      setEnvView("electricity");
      setTab("environment");
      return;
    }
    if (target === "sources") {
      setResearchView(sub || "explorer");
      setTab("research");
      return;
    }
    if (target === "models") {
      setCalcView("models");
      setTab("calculator");
      return;
    }
    if (target === "method") {
      setResearchView("method");
      setTab("research");
      return;
    }
    if (target === "validation") {
      setResearchView("validation");
      setTab("research");
      return;
    }
    if (sub && target === "calculator") setCalcView(sub);
    if (sub && target === "environment") setEnvView(sub);
    if (sub && target === "research") setResearchView(sub);
    setTab(target);
  }, []);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPopState = () => {
      const next = resolveInitialState();
      setTab(next.tab);
      if (next.tab === "calculator" && next.sub) setCalcView(next.sub);
      if (next.tab === "environment" && next.sub) setEnvView(next.sub);
      if (next.tab === "research" && next.sub) setResearchView(next.sub);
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
    if (tab === "calculator") sp.set("view", calcView);
    else if (tab === "environment") sp.set("view", envView);
    else if (tab === "research") sp.set("view", researchView);
    else sp.delete("view");
    if (tab === "research" && researchView === "explorer") {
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
  }, [tab, calcView, envView, researchView, researchSection, researchFacilityId, researchCompanyId]);

  useEffect(() => {
    const ctrl = new AbortController();
    setHealthError("");
    setV6Error("");
    fetch("/api/health", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("health"))))
      .then(setHealth)
      .catch((e) => {
        if (e.name !== "AbortError") setHealthError("We couldn't connect to the data server right now.");
      });
    fetch("/api/entities", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("entities"))))
      .then((d) => setEntities(d.entities || []))
      .catch(() => {});
    fetch("/api/v8/india-map/bootstrap", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("v8"))))
      .then(setV6Boot)
      .catch((e) => {
        if (e.name !== "AbortError") setV6Error("India data center records couldn't be loaded right now.");
      });
    return () => ctrl.abort();
  }, [bootstrapReload]);

  const handleSelectEntity = (id) => {
    setSelectedId(id);
    setEnvView("local");
    setTab("environment");
  };

  const handleOpenResearchFacility = (facId) => {
    setResearchFacilityId(facId);
    setResearchSection("facility");
    setResearchView("explorer");
    setTab("research");
  };

  const handleOpenResearchCompany = (compId) => {
    setResearchCompanyId(compId);
    if (!["ownership", "financials", "capex-opex", "debt", "govt-funding"].includes(researchSection)) {
      setResearchSection("ownership");
    }
    setResearchView("explorer");
    setTab("research");
  };

  return (
    <div>
      <header className="header">
        <h1>Data Center Sustainability Research</h1>
        <p>Discover India&apos;s data centers, explore nearby facilities, and understand their impact on water, electricity, and the environment.</p>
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
        {(healthError || v6Error) && (
          <div className="banner-err" role="alert" style={{ marginBottom: 14 }}>
            <strong>Connection issue:</strong> {v6Error || healthError}{" "}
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

        {tab === "home" && <HomePage health={health} v6Boot={v6Boot} onNavigate={handleNavigate} />}

        {tab === "map" && (
          <MapExplorer
            v6Boot={v6Boot}
            onSelectEntity={handleSelectEntity}
            onOpenResearchFacility={handleOpenResearchFacility}
            onFindNearby={handleFindNearby}
          />
        )}

        {tab === "data-centers" && (
          <IndiaDirectoryExplorer
            boot={v6Boot}
            onOpenFacility={openV6Drawer}
          />
        )}

        {tab === "nearby" && (
          <NearbyFinderPage
            entities={v6Boot?.entities || []}
            initialOriginId={nearbyOriginId}
            onOpenFacility={openV6Drawer}
          />
        )}

        {tab === "compare" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={compareView === "india" ? "btn" : "btn-secondary"} onClick={() => setCompareView("india")}>
                Compare India Data Centers
              </button>
              <button type="button" className={compareView === "global" ? "btn" : "btn-secondary"} onClick={() => setCompareView("global")}>
                Compare US &amp; Singapore Reference Sites
              </button>
            </div>
            {compareView === "india" ? (
              <IndiaComparePage
                entities={v6Boot?.entities || []}
                onOpenFacility={openV6Drawer}
              />
            ) : (
              <ComparisonView entities={entities} />
            )}
          </div>
        )}

        {tab === "calculator" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={calcView === "aecpi" ? "btn" : "btn-secondary"} onClick={() => setCalcView("aecpi")}>
                Resource Calculator
              </button>
              <button type="button" className={calcView === "models" ? "btn" : "btn-secondary"} onClick={() => setCalcView("models")}>
                Model &amp; Cooling Comparison
              </button>
              <button type="button" className={calcView === "simple" ? "btn" : "btn-secondary"} onClick={() => setCalcView("simple")}>
                Simple Scenario Simulator
              </button>
            </div>
            {calcView === "aecpi" && (
              <ResourceCalculatorPage
                entities={v6Boot?.entities || []}
                climateHubs={v6Boot?.climate_hubs || []}
                states={v6Boot?.states || []}
              />
            )}
            {calcView === "models" && <ModelComparisonPage />}
            {calcView === "simple" && <SimulatorPanel />}
          </div>
        )}

        {tab === "environment" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={envView === "water" ? "btn" : "btn-secondary"} onClick={() => setEnvView("water")}>
                Water Use &amp; Cooling
              </button>
              <button type="button" className={envView === "local" ? "btn" : "btn-secondary"} onClick={() => setEnvView("local")}>
                Groundwater &amp; Water Stress
              </button>
              <button type="button" className={envView === "electricity" ? "btn" : "btn-secondary"} onClick={() => setEnvView("electricity")}>
                Electricity &amp; Carbon
              </button>
              <button type="button" className={envView === "concerns" ? "btn" : "btn-secondary"} onClick={() => setEnvView("concerns")}>
                Community Concerns
              </button>
            </div>
            {envView === "water" && (
              <WaterCoolingResearchSection
                onSelectFacility={handleOpenResearchFacility}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
            {envView === "local" && (
              <FacilityDashboard entities={entities} selectedId={selectedId} onSelect={setSelectedId} />
            )}
            {envView === "electricity" && (
              <EnergyResearchSection
                onSelectFacility={handleOpenResearchFacility}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
            {envView === "concerns" && <CommunityConcerns />}
          </div>
        )}

        {tab === "research" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={researchView === "method" ? "btn" : "btn-secondary"} onClick={() => setResearchView("method")}>
                Our Scientific Method
              </button>
              <button type="button" className={researchView === "validation" ? "btn" : "btn-secondary"} onClick={() => setResearchView("validation")}>
                Actual vs. Calculated
              </button>
              <button type="button" className={researchView === "explorer" ? "btn" : "btn-secondary"} onClick={() => setResearchView("explorer")}>
                Sources &amp; Full Explorer
              </button>
              <button type="button" className={researchView === "chat" ? "btn" : "btn-secondary"} onClick={() => setResearchView("chat")}>
                Ask a Question
              </button>
            </div>
            {researchView === "method" && <ScientificMethodPage />}
            {researchView === "validation" && <ActualVsCalculatedPage />}
            {researchView === "explorer" && (
              <ResearchExplorer
                section={researchSection}
                onChangeSection={setResearchSection}
                selectedFacilityId={researchFacilityId}
                onSelectFacility={handleOpenResearchFacility}
                selectedCompanyId={researchCompanyId}
                onSelectCompany={handleOpenResearchCompany}
              />
            )}
            {researchView === "chat" && <VoiceChatbot health={health} />}
          </div>
        )}
      </main>

      <FacilityDetailDrawer
        detail={drawerDetail}
        loading={drawerLoading}
        error={drawerError}
        onClose={() => setDrawerDetail(null)}
        onFindNearby={handleFindNearby}
      />
    </div>
  );
}
