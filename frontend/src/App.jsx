import React, { Suspense, lazy, useCallback, useEffect, useState } from "react";
import HomePage from "./components/HomePage.jsx";
import FacilityDetailDrawer from "./components/FacilityDetailDrawer.jsx";
import ScientificGlossaryModal from "./components/ScientificGlossaryModal.jsx";

// Route-level code splitting for faster initial load
const MapExplorer = lazy(() => import("./components/MapExplorer.jsx"));
const IndiaDirectoryExplorer = lazy(() => import("./components/IndiaDirectoryExplorer.jsx"));
const NearbyFinderPage = lazy(() => import("./components/NearbyFinderPage.jsx"));
const IndiaComparePage = lazy(() => import("./components/IndiaComparePage.jsx"));
const ComparisonView = lazy(() => import("./components/ComparisonView.jsx"));
const FacilityDashboard = lazy(() => import("./components/FacilityDashboard.jsx"));
const SimulatorPanel = lazy(() => import("./components/SimulatorPanel.jsx"));
const ResourceCalculatorPage = lazy(() => import("./components/ResourceCalculatorPage.jsx"));
const ModelComparisonPage = lazy(() => import("./components/ModelComparisonPage.jsx"));
const ActualVsCalculatedPage = lazy(() => import("./components/ActualVsCalculatedPage.jsx"));
const ScientificMethodPage = lazy(() => import("./components/ScientificMethodPage.jsx"));
const CommunityConcerns = lazy(() => import("./components/CommunityConcerns.jsx"));
const VoiceChatbot = lazy(() => import("./components/VoiceChatbot.jsx"));
const CommunityPage = lazy(() => import("./components/CommunityPage.jsx"));
const AdminContributionsPage = lazy(() => import("./components/AdminContributionsPage.jsx"));
const ResearchExplorer = lazy(() => import("./research/ResearchExplorer.jsx"));
const WaterCoolingResearchSection = lazy(() => import("./research/WaterCoolingResearchSection.jsx"));
const EnergyResearchSection = lazy(() => import("./research/EnergyResearchSection.jsx"));
const SatelliteIntelligencePanel = lazy(() => import("./components/SatelliteIntelligencePanel.jsx"));

const PRIMARY_TABS = [
  ["home", "Home"],
  ["map", "India Map"],
  ["data-centers", "Data Centers"],
  ["nearby", "Nearby"],
  ["compare", "Compare"],
  ["calculator", "Calculator"],
  ["environment", "Environment"],
  ["research", "Research"],
  ["community", "Community"],
];

const THEME_KEY = "ui_theme_preference";

function getInitialThemePref() {
  if (typeof window === "undefined") return "light";
  const saved = window.localStorage.getItem(THEME_KEY);
  return saved === "dark" ? "dark" : "light";
}

function getInitialParam(name, fallback = "") {
  if (typeof window === "undefined") return fallback;
  return new URLSearchParams(window.location.search).get(name) || fallback;
}

function resolveInitialState() {
  if (typeof window !== "undefined" && window.location.pathname.replace(/\/+$/, "") === "/admin/contributions") {
    return { tab: "admin-contributions", sub: "" };
  }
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
  if (raw === "contribute") return { tab: "community", sub: "contribute" };
  if (raw === "contributors") return { tab: "community", sub: "contributors" };
  if (raw === "updates") return { tab: "community", sub: "updates" };
  if (raw === "community") return { tab: "community", sub: getInitialParam("view", "contribute") };
  if (raw === "admin-contributions") return { tab: raw, sub: "" };
  const valid = new Set(PRIMARY_TABS.map(([k]) => k));
  return { tab: valid.has(raw) ? raw : "home", sub: getInitialParam("view", "") };
}

/* Crisp minimal SVG icons */
const BrandMark = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="4" y="4" width="16" height="6" rx="2" />
    <rect x="4" y="14" width="16" height="6" rx="2" />
    <circle cx="8" cy="7" r="1" fill="currentColor" stroke="none" />
    <circle cx="8" cy="17" r="1" fill="currentColor" stroke="none" />
  </svg>
);

const SparkleIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 3l1.9 5.8L20 11l-6.1 2.2L12 19l-1.9-5.8L4 11l6.1-2.2L12 3z" />
  </svg>
);

const SunIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="4" />
    <path d="M12 2v2m0 16v2M4.93 4.93l1.41 1.41m11.32 11.32l1.41 1.41M2 12h2m16 0h2M4.93 19.07l1.41-1.41m11.32-11.32l1.41-1.41" />
  </svg>
);

const MoonIcon = () => (
  <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z" />
  </svg>
);

const MenuIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M4 7h16M4 12h16M4 17h16" />
  </svg>
);

const CloseIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M18 6L6 18M6 6l12 12" />
  </svg>
);

function PageLoader() {
  return (
    <div className="card" style={{ textAlign: "center", padding: "48px 24px", color: "var(--text-muted)" }}>
      Loading view…
    </div>
  );
}

export default function App() {
  const init = resolveInitialState();
  const [tab, setTab] = useState(init.tab);
  const [compareView, setCompareView] = useState("india");
  const [calcView, setCalcView] = useState(init.tab === "calculator" && init.sub ? init.sub : "aecpi");
  const [envView, setEnvView] = useState(init.tab === "environment" && init.sub ? init.sub : "water");
  const [researchView, setResearchView] = useState(init.tab === "research" && init.sub ? init.sub : "method");
  const [communityView, setCommunityView] = useState(init.tab === "community" && init.sub ? init.sub : "contribute");
  const [nearbyOriginId, setNearbyOriginId] = useState("");
  const [aiPrefill, setAiPrefill] = useState("");
  const [contribCtx, setContribCtx] = useState(() => ({
    cat: getInitialParam("cat", ""),
    facilityId: getInitialParam("facilityId", ""),
    param: getInitialParam("param", ""),
  }));

  // Theme state (direct Light / Dark toggle) persisted locally
  const [themePref, setThemePref] = useState(getInitialThemePref);
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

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

  const [drawerDetail, setDrawerDetail] = useState(null);
  const [drawerLoading, setDrawerLoading] = useState(false);
  const [drawerError, setDrawerError] = useState("");

  // Apply Light / Dark theme to <html data-theme="...">
  useEffect(() => {
    document.documentElement.setAttribute("data-theme", themePref);
    try { window.localStorage.setItem(THEME_KEY, themePref); } catch { /* ignore */ }
  }, [themePref]);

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
  const [glossaryOpen, setGlossaryOpen] = useState(false);

  const handleAskAboutFacility = useCallback((facilityName) => {
    setDrawerDetail(null);
    setAiPrefill(facilityName ? `Tell me about ${facilityName}.` : "");
    setResearchView("chat");
    setTab("research");
  }, []);

  const handleSuggestCorrection = useCallback((facilityId, param = "it_capacity_mw") => {
    setDrawerDetail(null);
    setContribCtx({ cat: "correction", facilityId: facilityId || "", param });
    setCommunityView("contribute");
    setTab("community");
  }, []);

  const handleNavigate = useCallback((target, sub = "") => {
    setMobileMenuOpen(false);
    if (target === "chat") {
      setResearchView("chat");
      setTab("research");
      return;
    }
    if (target === "contribute" || target === "track" || target === "contributors" || target === "updates") {
      setCommunityView(target);
      setTab("community");
      return;
    }
    if (target === "community") {
      if (sub) setCommunityView(sub);
      setTab("community");
      return;
    }
    if (target === "water") { setEnvView(sub || "water"); setTab("environment"); return; }
    if (target === "electricity") { setEnvView("electricity"); setTab("environment"); return; }
    if (target === "sources") { setResearchView(sub || "explorer"); setTab("research"); return; }
    if (target === "models") { setCalcView("models"); setTab("calculator"); return; }
    if (target === "method") { setResearchView("method"); setTab("research"); return; }
    if (target === "validation") { setResearchView("validation"); setTab("research"); return; }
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
      if (next.tab === "community" && next.sub) setCommunityView(next.sub);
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
    if (tab === "admin-contributions") {
      if (window.location.pathname !== "/admin/contributions") {
        window.history.pushState(null, "", "/admin/contributions");
      }
      return;
    }
    const basePath = window.location.pathname === "/admin/contributions" ? "/" : window.location.pathname;
    sp.set("tab", tab);
    if (tab === "calculator") sp.set("view", calcView);
    else if (tab === "environment") sp.set("view", envView);
    else if (tab === "research") sp.set("view", researchView);
    else if (tab === "community") sp.set("view", communityView);
    else sp.delete("view");
    if (tab === "research" && researchView === "explorer") {
      sp.set("section", researchSection);
      if (researchFacilityId) sp.set("facilityId", researchFacilityId);
      if (researchCompanyId) sp.set("companyId", researchCompanyId);
    } else if (tab !== "community") {
      sp.delete("section");
      sp.delete("facilityId");
      sp.delete("companyId");
    }
    const nextUrl = `${basePath}?${sp.toString()}`;
    const currentUrl = `${window.location.pathname}${window.location.search}`;
    if (nextUrl !== currentUrl) window.history.pushState(null, "", nextUrl);
  }, [tab, calcView, envView, researchView, communityView, researchSection, researchFacilityId, researchCompanyId]);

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
      .catch((e) => {
        if (e.name !== "AbortError") {
          setHealthError((prev) => prev || "Global reference entities couldn't be loaded right now.");
        }
      });
    fetch("/api/v8/india-map/bootstrap", { signal: ctrl.signal })
      .then((r) => (r.ok ? r.json() : Promise.reject(new Error("v8"))))
      .then(setV6Boot)
      .catch((e) => {
        if (e.name !== "AbortError") setV6Error("India data center records couldn't be loaded right now.");
      });
    return () => ctrl.abort();
  }, [bootstrapReload]);

  useEffect(() => {
    if (typeof window === "undefined") return;
    const fac = new URLSearchParams(window.location.search).get("facility");
    if (fac) openV6Drawer(fac);
  }, []);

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

  const containerCls =
    tab === "home" ? "container container-home" : tab === "map" ? "container container-wide" : "container";

  return (
    <div style={{ minHeight: "100vh", display: "flex", flexDirection: "column" }}>
      {/* Compact Sticky Translucent Navigation Bar (64px) */}
      <header className="site-nav">
        <div className="site-nav-inner">
          <button type="button" className="site-brand" onClick={() => handleNavigate("home")} title="DHARA — Data-center Hub for Analytics, Research and Assessment">
            <span className="site-brand-mark"><BrandMark /></span>
            <span>DHARA</span>
          </button>

          <nav className="site-nav-links" aria-label="Main navigation">
            {PRIMARY_TABS.map(([key, label]) => (
              <button
                key={key}
                type="button"
                className={`nav-link-btn ${tab === key && !(key === "research" && researchView === "chat") ? "active" : ""}`}
                onClick={() => handleNavigate(key)}
              >
                {label}
              </button>
            ))}
          </nav>

          <div className="site-nav-right">
            <button
              type="button"
              className="nav-ai-btn"
              onClick={() => handleNavigate("chat")}
              aria-label="Open AI Research Assistant"
            >
              <SparkleIcon />
              <span className="nav-ai-label">Ask AI</span>
            </button>

            <button
              type="button"
              className="nav-icon-btn"
              onClick={() => setThemePref((prev) => (prev === "dark" ? "light" : "dark"))}
              aria-label={themePref === "dark" ? "Switch to light mode" : "Switch to dark mode"}
              title={themePref === "dark" ? "Switch to light mode" : "Switch to dark mode"}
            >
              {themePref === "dark" ? <MoonIcon /> : <SunIcon />}
            </button>

            <button
              type="button"
              className="nav-icon-btn nav-mobile-toggle"
              onClick={() => setMobileMenuOpen((o) => !o)}
              aria-label={mobileMenuOpen ? "Close menu" : "Open menu"}
              aria-expanded={mobileMenuOpen}
            >
              {mobileMenuOpen ? <CloseIcon /> : <MenuIcon />}
            </button>
          </div>
        </div>
      </header>

      {/* Mobile Menu Drawer */}
      {mobileMenuOpen && (
        <nav className="mobile-drawer-nav" aria-label="Mobile navigation">
          {PRIMARY_TABS.map(([key, label]) => (
            <button
              key={key}
              type="button"
              className={`nav-link-btn ${tab === key ? "active" : ""}`}
              onClick={() => handleNavigate(key)}
            >
              {label}
            </button>
          ))}
        </nav>
      )}

      {/* Main Content */}
      <main className={`${containerCls} page-fade`} key={tab} style={{ flex: 1, width: "100%" }}>
        {(healthError || v6Error) && (
          <div className="banner-err" role="alert" style={{ marginBottom: 14 }}>
            <strong>Connection issue:</strong> {v6Error || healthError}{" "}
            <button
              type="button"
              className="btn-secondary"
              style={{ marginLeft: 10, padding: "4px 12px" }}
              onClick={() => setBootstrapReload((k) => k + 1)}
            >
              Try again
            </button>
          </div>
        )}

        {tab === "home" && <HomePage health={health} v6Boot={v6Boot} onNavigate={handleNavigate} />}

        <Suspense fallback={<PageLoader />}>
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
                  India Data Centers
                </button>
                <button type="button" className={compareView === "global" ? "btn" : "btn-secondary"} onClick={() => setCompareView("global")}>
                  US &amp; Singapore Reference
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
                  Cooling Comparison
                </button>
                <button type="button" className={calcView === "simple" ? "btn" : "btn-secondary"} onClick={() => setCalcView("simple")}>
                  Simple Scenario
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
                  Water &amp; Cooling
                </button>
                <button type="button" className={envView === "local" ? "btn" : "btn-secondary"} onClick={() => setEnvView("local")}>
                  Groundwater
                </button>
                <button type="button" className={envView === "electricity" ? "btn" : "btn-secondary"} onClick={() => setEnvView("electricity")}>
                  Electricity &amp; Carbon
                </button>
                <button type="button" className={envView === "concerns" ? "btn" : "btn-secondary"} onClick={() => setEnvView("concerns")}>
                  Community Concerns
                </button>
                <button type="button" className={envView === "satellite" ? "btn" : "btn-secondary"} onClick={() => setEnvView("satellite")}>
                  Satellite Intelligence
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
              {envView === "satellite" && <SatelliteIntelligencePanel />}
            </div>
          )}

          {tab === "research" && (
            <div>
              <div className="subnav-pills">
                <button type="button" className={researchView === "method" ? "btn" : "btn-secondary"} onClick={() => setResearchView("method")}>
                  Scientific Method
                </button>
                <button type="button" className={researchView === "validation" ? "btn" : "btn-secondary"} onClick={() => setResearchView("validation")}>
                  Actual vs. Calculated
                </button>
                <button type="button" className={researchView === "explorer" ? "btn" : "btn-secondary"} onClick={() => setResearchView("explorer")}>
                  Research Sources
                </button>
                <button type="button" className={researchView === "chat" ? "btn" : "btn-secondary"} onClick={() => setResearchView("chat")}>
                  AI Research Assistant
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
              {researchView === "chat" && (
                <VoiceChatbot
                  health={health}
                  prefillQuery={aiPrefill}
                  onClearPrefill={() => setAiPrefill("")}
                  onNavigate={handleNavigate}
                  onOpenFacility={openV6Drawer}
                  onFindNearby={handleFindNearby}
                />
              )}
            </div>
          )}

          {tab === "community" && (
            <CommunityPage
              activeTab={communityView}
              onChangeTab={(next) => { setCommunityView(next); setTab("community"); }}
              initialCategory={contribCtx.cat}
              initialFacilityId={contribCtx.facilityId}
              initialParameter={contribCtx.param}
            />
          )}

          {tab === "admin-contributions" && (
            <AdminContributionsPage
              onDataChanged={() => setBootstrapReload((n) => n + 1)}
              onOpenFacility={openV6Drawer}
            />
          )}
        </Suspense>
      </main>

      {/* Minimal Footer */}
      <footer className="site-footer">
        <div className="site-footer-inner">
          <div className="site-footer-top">
            <div>
              <strong style={{ color: "var(--text)" }}>DHARA — Data-center Hub for Analytics, Research and Assessment</strong>
              <p style={{ margin: "2px 0 0", fontSize: "0.78rem", color: "var(--accent)", fontWeight: 500 }}>
                Data Center Sustainability Intelligence · Mapping Infrastructure. Measuring Impact. Protecting Earth.
              </p>
              <p style={{ margin: "4px 0 0", maxWidth: 540 }}>
                Independent public-data research exploring India&apos;s data center locations, electricity use, cooling water, groundwater context, and carbon emissions.
              </p>
            </div>
            <div className="site-footer-links">
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("contribute")}>Contribute</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("contributors")}>Contributors</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("updates")}>Research Updates</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("method")}>Scientific Method</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("validation")}>Validation</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("sources")}>Sources</button>
              <button type="button" className="site-footer-link" onClick={() => setGlossaryOpen(true)}>Glossary</button>
              <button type="button" className="site-footer-link" onClick={() => handleNavigate("chat")}>AI Assistant</button>
            </div>
          </div>
          <div style={{ display: "flex", flexWrap: "wrap", justifyContent: "space-between", gap: 8 }}>
            <span>Missing information is always marked unavailable and never replaced with zero.</span>
            <span>Location &amp; voice features run only when you click them; no personal location or audio is stored.</span>
          </div>
        </div>
      </footer>

      <FacilityDetailDrawer
        detail={drawerDetail}
        loading={drawerLoading}
        error={drawerError}
        onClose={() => setDrawerDetail(null)}
        onFindNearby={handleFindNearby}
        onAskAI={handleAskAboutFacility}
        onSuggestCorrection={handleSuggestCorrection}
      />
      <ScientificGlossaryModal open={glossaryOpen} onClose={() => setGlossaryOpen(false)} />
    </div>
  );
}
