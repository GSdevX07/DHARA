import React, { useCallback, useEffect, useState } from "react";
import HomePage from "./components/HomePage.jsx";
import MapExplorer from "./components/MapExplorer.jsx";
import IndiaDirectoryExplorer from "./components/IndiaDirectoryExplorer.jsx";
import NearbyFinderPage from "./components/NearbyFinderPage.jsx";
import IndiaComparePage from "./components/IndiaComparePage.jsx";
import FacilityDashboard from "./components/FacilityDashboard.jsx";
import ComparisonView from "./components/ComparisonView.jsx";
import SimulatorPanel from "./components/SimulatorPanel.jsx";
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
  ["water", "Water & Environment"],
  ["electricity", "Electricity"],
  ["calculator", "Calculator"],
  ["sources", "Research Sources"],
];

function getInitialParam(name, fallback = "") {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(name) || fallback;
}

function resolveInitialState() {
  const raw = getInitialParam("tab", "home");
  if (raw === "dashboard") return { tab: "water", sub: "local" };
  if (raw === "simulate") return { tab: "calculator", sub: "" };
  if (raw === "concerns") return { tab: "water", sub: "concerns" };
  if (raw === "chat") return { tab: "sources", sub: "chat" };
  if (raw === "research") return { tab: "sources", sub: "" };
  if (raw === "sustainability") return { tab: "water", sub: "concerns" };
  const valid = new Set(PRIMARY_TABS.map(([k]) => k));
  return { tab: valid.has(raw) ? raw : "home", sub: getInitialParam("view", "") };
}

export default function App() {
  const init = resolveInitialState();
  const [tab, setTab] = useState(init.tab);
  const [compareView, setCompareView] = useState("india"); // "india" | "global"
  const [waterView, setWaterView] = useState(init.tab === "water" && init.sub ? init.sub : "overview");
  const [sourcesView, setSourcesView] = useState(init.tab === "sources" && init.sub ? init.sub : "explorer");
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

  // Shared 6-tab V6 drawer accessible from Directory, Nearby & Compare pages!
  const [drawerDetail, setDrawerDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");

  const openV6Drawer = useCallback(async (entityId) => {
    setDrawerLoading(true);
    setDrawerError("");
    setDrawerDetail(null);
    try {
      const r = await fetch(`/api/v7/india-map/facilities/${encodeURIComponent(entityId)}`);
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

  useEffect(() => {
    if (typeof window === "undefined") return;
    const onPopState = () => {
      const next = resolveInitialState();
      setTab(next.tab);
      if (next.tab === "water" && next.sub) setWaterView(next.sub);
      if (next.tab === "sources" && next.sub) setSourcesView(next.sub);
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
    if (tab === "sources" && sourcesView === "explorer") {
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
  }, [tab, sourcesView, researchSection, researchFacilityId, researchCompanyId]);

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
    fetch("/api/v7/india-map/bootstrap", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("v6"))))
      .then(setV6Boot)
      .catch((e) => {
        if (e.name !== "AbortError") setV6Error("India data center records couldn't be loaded right now.");
      });
    return () => ctrl.abort();
  }, [bootstrapReload]);

  const handleSelectEntity = (id) => {
    setSelectedId(id);
    setWaterView("local");
    setTab("water");
  };

  const handleOpenResearchFacility = (facId) => {
    setResearchFacilityId(facId);
    setResearchSection("facility");
    setSourcesView("explorer");
    setTab("sources");
  };

  const handleOpenResearchCompany = (compId) => {
    setResearchCompanyId(compId);
    if (!["ownership", "financials", "capex-opex", "debt", "govt-funding"].includes(researchSection)) {
      setResearchSection("ownership");
    }
    setSourcesView("explorer");
    setTab("sources");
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

        {tab === "home" && <HomePage health={health} v6Boot={v6Boot} onNavigate={setTab} />}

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

        {tab === "water" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={waterView === "overview" ? "btn" : "btn-secondary"} onClick={() => setWaterView("overview")}>
                Water Use &amp; Cooling
              </button>
              <button type="button" className={waterView === "local" ? "btn" : "btn-secondary"} onClick={() => setWaterView("local")}>
                Groundwater &amp; Water Stress
              </button>
              <button type="button" className={waterView === "concerns" ? "btn" : "btn-secondary"} onClick={() => setWaterView("concerns")}>
                Community Concerns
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
            {waterView === "concerns" && <CommunityConcerns />}
          </div>
        )}

        {tab === "electricity" && (
          <EnergyResearchSection
            onSelectFacility={handleOpenResearchFacility}
            onSelectCompany={handleOpenResearchCompany}
          />
        )}

        {tab === "calculator" && <SimulatorPanel />}

        {tab === "sources" && (
          <div>
            <div className="subnav-pills">
              <button type="button" className={sourcesView === "explorer" ? "btn" : "btn-secondary"} onClick={() => setSourcesView("explorer")}>
                Sources, Companies &amp; Methodology
              </button>
              <button type="button" className={sourcesView === "chat" ? "btn" : "btn-secondary"} onClick={() => setSourcesView("chat")}>
                Ask a Question
              </button>
            </div>
            {sourcesView === "explorer" ? (
              <ResearchExplorer
                section={researchSection}
                onChangeSection={setResearchSection}
                selectedFacilityId={researchFacilityId}
                onSelectFacility={handleOpenResearchFacility}
                selectedCompanyId={researchCompanyId}
                onSelectCompany={handleOpenResearchCompany}
              />
            ) : (
              <VoiceChatbot health={health} />
            )}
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
