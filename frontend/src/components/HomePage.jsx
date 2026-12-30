import React, { useEffect, useState } from "react";

/* Original minimalist editorial illustration — soft architectural fins, clean energy & cooling curves */
function HeroInfrastructureGraphic() {
  return (
    <svg viewBox="0 0 960 360" fill="none" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="Abstract architectural illustration of digital infrastructure, clean energy, and water cooling flows">
      <defs>
        <linearGradient id="bgGrad" x1="0" y1="0" x2="960" y2="360" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style={{ stopColor: "var(--hero-bg-1)" }} />
          <stop offset="50%" style={{ stopColor: "var(--hero-bg-2)" }} />
          <stop offset="100%" style={{ stopColor: "var(--hero-bg-3)" }} />
        </linearGradient>
        <linearGradient id="finGrad" x1="0" y1="0" x2="0" y2="240" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style={{ stopColor: "var(--accent)", stopOpacity: 0.2 }} />
          <stop offset="100%" style={{ stopColor: "var(--accent)", stopOpacity: 0.04 }} />
        </linearGradient>
        <linearGradient id="finGradTeal" x1="0" y1="0" x2="0" y2="240" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor="#0d9488" stopOpacity="0.22" />
          <stop offset="100%" stopColor="#0d9488" stopOpacity="0.04" />
        </linearGradient>
        <linearGradient id="flowBlue" x1="40" y1="220" x2="920" y2="120" gradientUnits="userSpaceOnUse">
          <stop offset="0%" style={{ stopColor: "var(--accent)", stopOpacity: 0 }} />
          <stop offset="35%" style={{ stopColor: "var(--accent)", stopOpacity: 0.65 }} />
          <stop offset="70%" stopColor="#14b8a6" stopOpacity="0.65" />
          <stop offset="100%" stopColor="#14b8a6" stopOpacity="0" />
        </linearGradient>
      </defs>

      <rect width="960" height="360" fill="url(#bgGrad)" />

      {/* Subtle architectural grid lines */}
      <g style={{ stroke: "var(--hero-grid)" }} strokeOpacity="0.45" strokeWidth="1">
        <line x1="0" y1="290" x2="960" y2="290" />
        <line x1="160" y1="40" x2="160" y2="290" />
        <line x1="480" y1="40" x2="480" y2="290" />
        <line x1="800" y1="40" x2="800" y2="290" />
      </g>

      {/* Glass server-rack inspired monolith fins */}
      <g>
        {[
          { x: 255, y: 120, w: 34, h: 170, fill: "url(#finGrad)", stroke: "#0071e3" },
          { x: 300, y: 88, w: 36, h: 202, fill: "url(#finGrad)", stroke: "#0071e3" },
          { x: 347, y: 108, w: 36, h: 182, fill: "url(#finGradTeal)", stroke: "#0d9488" },
          { x: 394, y: 66, w: 42, h: 224, fill: "url(#finGrad)", stroke: "#0071e3" },
          { x: 447, y: 96, w: 38, h: 194, fill: "url(#finGradTeal)", stroke: "#0d9488" },
          { x: 496, y: 58, w: 46, h: 232, fill: "url(#finGrad)", stroke: "#0071e3" },
          { x: 553, y: 92, w: 38, h: 198, fill: "url(#finGradTeal)", stroke: "#0d9488" },
          { x: 602, y: 114, w: 36, h: 176, fill: "url(#finGrad)", stroke: "#0071e3" },
          { x: 649, y: 132, w: 34, h: 158, fill: "url(#finGradTeal)", stroke: "#0d9488" },
        ].map((b, i) => (
          <rect
            key={i}
            x={b.x}
            y={b.y}
            width={b.w}
            height={b.h}
            rx="10"
            fill={b.fill}
            stroke={b.stroke}
            strokeOpacity="0.22"
            strokeWidth="1.2"
          />
        ))}
      </g>

      {/* Flowing translucent energy & cooling curves */}
      <path d="M20 250 C 200 180, 340 285, 510 180 C 660 90, 770 190, 940 120" stroke="url(#flowBlue)" strokeWidth="3" fill="none" strokeLinecap="round" />
      <path d="M20 272 C 210 215, 360 255, 530 205 C 690 155, 810 210, 940 165" stroke="url(#flowBlue)" strokeWidth="1.8" strokeOpacity="0.65" fill="none" strokeLinecap="round" />

      {/* Subtle hub nodes suggesting national connectivity */}
      {[
        { cx: 290, cy: 232, r: 4.5, c: "#0071e3" },
        { cx: 415, cy: 205, r: 5, c: "#0071e3" },
        { cx: 519, cy: 175, r: 6, c: "#0d9488" },
        { cx: 620, cy: 162, r: 4.5, c: "#0071e3" },
        { cx: 740, cy: 150, r: 4, c: "#0d9488" },
      ].map((n, i) => (
        <g key={i}>
          <circle cx={n.cx} cy={n.cy} r={n.r + 7} fill={n.c} fillOpacity="0.12" />
          <circle cx={n.cx} cy={n.cy} r={n.r} fill={n.c} />
        </g>
      ))}
    </svg>
  );
}

const MapIcon = () => (
  <svg width="52" height="52" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M9 18l-6 3V6l6-3 6 3 6-3v15l-6 3-6-3z" />
    <path d="M9 3v15M15 6v15" />
  </svg>
);

const SearchGridIcon = () => (
  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="11" cy="11" r="7" />
    <path d="M21 21l-4.3-4.3" />
  </svg>
);

const PinIcon = () => (
  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12z" />
    <circle cx="12" cy="10" r="2.5" />
  </svg>
);

const CalcIcon = () => (
  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="4" y="3" width="16" height="18" rx="3" />
    <line x1="8" y1="7" x2="16" y2="7" />
    <circle cx="9" cy="12" r="0.8" fill="currentColor" />
    <circle cx="15" cy="12" r="0.8" fill="currentColor" />
    <circle cx="9" cy="16.5" r="0.8" fill="currentColor" />
    <circle cx="15" cy="16.5" r="0.8" fill="currentColor" />
  </svg>
);

const DropIcon = () => (
  <svg width="40" height="40" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 2.7l5.7 6.8a7.4 7.4 0 1 1-11.4 0L12 2.7z" />
  </svg>
);

const ChatSparkIcon = () => (
  <svg width="52" height="52" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M21 12a8.5 8.5 0 0 1-8.5 8.5c-1.5 0-2.9-.4-4.1-1L3 21l1.5-5.4A8.5 8.5 0 1 1 21 12z" />
    <path d="M12 8.5v7M8.5 12h7" />
  </svg>
);

export default function HomePage({ v6Boot, onNavigate }) {
  const [fallbackSummary, setFallbackSummary] = useState(null);

  useEffect(() => {
    if (v6Boot?.summary) return;
    fetch("/api/v8/india-map/bootstrap")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.summary) setFallbackSummary(d.summary);
      })
      .catch(() => {});
  }, [v6Boot]);

  const s = v6Boot?.summary || fallbackSummary;
  const operatingTotal = s
    ? (s.operating_commercial_dcs || 0) + (s.operating_government_dcs || 0)
    : null;

  return (
    <div>
      {/* Editorial Hero */}
      <section className="apple-hero">
        <div className="apple-hero-eyebrow">DHARA · Data-center Hub for Analytics, Research and Assessment</div>
        <h1>Data Center Sustainability Intelligence.</h1>
        <p className="apple-hero-lead">
          Mapping Infrastructure. Measuring Impact. Protecting Earth. Explore India&apos;s data centers, their resource needs, and local environmental context.
        </p>
        <div className="apple-hero-actions">
          <button type="button" className="btn" onClick={() => onNavigate("map")}>
            Explore India Map
          </button>
          <button type="button" className="btn-secondary" onClick={() => onNavigate("chat")}>
            Ask AI
          </button>
        </div>
        <div className="apple-hero-visual">
          <HeroInfrastructureGraphic />
        </div>
      </section>

      {/* Live Research Statistics */}
      {s && (
        <section className="apple-stats-band" aria-label="Key research statistics">
          <div className="apple-stats-grid">
            <div className="apple-stat-item">
              <div className="apple-stat-num">{s.total_records?.toLocaleString() ?? "N/A"}</div>
              <div className="apple-stat-lbl">Research records</div>
              <div className="apple-stat-sub">Includes planned &amp; context entries</div>
            </div>
            <div className="apple-stat-item">
              <div className="apple-stat-num">{s.states_and_uts ?? "N/A"}</div>
              <div className="apple-stat-lbl">States &amp; Union Territories</div>
              <div className="apple-stat-sub">Full national coverage</div>
            </div>
            <div className="apple-stat-item">
              <div className="apple-stat-num">{s.operating_commercial_dcs ?? "N/A"}</div>
              <div className="apple-stat-lbl">Operating commercial sites</div>
              <div className="apple-stat-sub">
                {operatingTotal && operatingTotal > (s.operating_commercial_dcs || 0)
                  ? `+ ${s.operating_government_dcs} government facilities`
                  : "Separate from planned projects"}
              </div>
            </div>
            <div className="apple-stat-item">
              <div className="apple-stat-num">{s.public_facility_markers ?? "N/A"}</div>
              <div className="apple-stat-lbl">Public facility markers</div>
              <div className="apple-stat-sub">{s.displayed_locations_total} plotted ({s.research_context_markers} approx. context)</div>
            </div>
            <div className="apple-stat-item">
              <div className="apple-stat-num">8</div>
              <div className="apple-stat-lbl">Scientific models</div>
              <div className="apple-stat-sub">Energy, water, carbon &amp; stress</div>
            </div>
            <div className="apple-stat-item">
              <div className="apple-stat-num">
                {s.verified_operational_it_mw != null
                  ? `${Number(s.verified_operational_it_mw).toLocaleString()}`
                  : "N/A"}
              </div>
              <div className="apple-stat-lbl">Verified operating IT MW</div>
              <div className="apple-stat-sub">
                {s.verified_operational_it_facilities} verified sites
              </div>
            </div>
          </div>
          <p className="muted-footnote" style={{ marginTop: 18, marginBottom: 0 }}>
            Research records include active data centers, under-construction projects, announced proposals, and background entries. Only verified active sites are counted as operating facilities. Missing information is always marked unavailable and never replaced with zero.
          </p>
        </section>
      )}

      {/* Editorial Explore Sections */}
      <section className="apple-feature-stack" aria-label="Explore platform features">
        {/* Wide Feature 1: India Map */}
        <article className="apple-feature-wide">
          <div>
            <div className="apple-feature-kicker">Interactive Map</div>
            <h2 className="apple-feature-title">See every documented hub across India.</h2>
            <p className="apple-feature-desc">
              Explore individual authorized pins across all 28 states and 8 union territories, inspect overlapping sites, and overlay groundwater and climate context without losing sight of the map.
            </p>
            <button type="button" className="apple-feature-cta" onClick={() => onNavigate("map")}>
              Open India Map →
            </button>
          </div>
          <div className="apple-feature-glyph">
            <MapIcon />
          </div>
        </article>

        {/* Paired Features: Inventory & Nearby */}
        <div className="apple-feature-pair">
          <article className="apple-feature-panel">
            <div>
              <div className="apple-feature-kicker">Data Center Inventory</div>
              <h2 className="apple-feature-title">Search every record clearly.</h2>
              <p className="apple-feature-desc">
                Filter by operator, state, district, or status. Every researched record remains searchable, even when public coordinates are not available.
              </p>
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("data-centers")}>
                Explore Inventory →
              </button>
              <span style={{ color: "var(--accent)", opacity: 0.7 }}><SearchGridIcon /></span>
            </div>
          </article>

          <article className="apple-feature-panel">
            <div>
              <div className="apple-feature-kicker">Nearby Discovery</div>
              <h2 className="apple-feature-title">Find facilities near any city or town.</h2>
              <p className="apple-feature-desc">
                Use your location (with permission), search any Indian city or town, or pick an existing site to see approximate straight-line distances to authorized facilities.
              </p>
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("nearby")}>
                Find Nearby →
              </button>
              <span style={{ color: "var(--accent)", opacity: 0.7 }}><PinIcon /></span>
            </div>
          </article>
        </div>

        {/* Paired Features: Calculator & Environment */}
        <div className="apple-feature-pair">
          <article className="apple-feature-panel">
            <div>
              <div className="apple-feature-kicker">Resource Calculator</div>
              <h2 className="apple-feature-title">Understand electricity, water &amp; carbon.</h2>
              <p className="apple-feature-desc">
                Model realistic IT load, cooling technology, water recycling, and grid emission scenarios, powered by verified backend engineering calculations.
              </p>
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("calculator")}>
                Open Calculator →
              </button>
              <span style={{ color: "var(--accent)", opacity: 0.7 }}><CalcIcon /></span>
            </div>
          </article>

          <article className="apple-feature-panel">
            <div>
              <div className="apple-feature-kicker">Environmental Research</div>
              <h2 className="apple-feature-title">Context on water stress &amp; climate.</h2>
              <p className="apple-feature-desc">
                Review groundwater classifications, rainfall patterns, cooling water sources, and regional electricity carbon intensity alongside documented community concerns.
              </p>
            </div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
              <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("environment")}>
                Explore Environment →
              </button>
              <span style={{ color: "var(--accent)", opacity: 0.7 }}><DropIcon /></span>
            </div>
          </article>
        </div>

        {/* Wide Feature 2: AI Research Assistant */}
        <article className="apple-feature-wide">
          <div>
            <div className="apple-feature-kicker">AI Research Assistant</div>
            <h2 className="apple-feature-title">Ask questions in plain language or by voice.</h2>
            <p className="apple-feature-desc">
              Query verified data center counts, compare facilities, check groundwater conditions, or run resource scenarios in English, Telugu, or Hindi, backed by live research records and transparent source citations.
            </p>
            <button type="button" className="apple-feature-cta" onClick={() => onNavigate("chat")}>
              Start a Conversation →
            </button>
          </div>
          <div className="apple-feature-glyph">
            <ChatSparkIcon />
          </div>
        </article>
      </section>

      {/* Simple Research Introduction */}
      <section className="apple-intro-band">
        <div className="apple-feature-kicker">About This Research</div>
        <h2 className="apple-feature-title" style={{ marginBottom: 12 }}>Honest numbers, even when data is missing.</h2>
        <p className="apple-feature-desc" style={{ maxWidth: 780, marginBottom: 16 }}>
          Data centers power everyday apps, banking, cloud storage, and artificial intelligence, and they rely on electricity and cooling water. Because many operators do not publish building-level bills, this platform carefully separates reported facts from estimated ranges, regional context, and hypothetical scenarios.
        </p>

        <details className="adv-details" style={{ maxWidth: 780 }}>
          <summary>How our calculation framework works</summary>
          <p className="muted-meta" style={{ marginTop: 10 }}>
            We combine established engineering relationships for IT capacity, electricity use, climate-adjusted cooling efficiency, cooling tower water balance, power-plant water footprint, grid carbon emissions, groundwater stress context, and future demand scenarios. Whenever key inputs are missing, the system explicitly states that there is insufficient input data rather than guessing.
          </p>
          <div style={{ display: "flex", flexWrap: "wrap", gap: 14, marginTop: 10 }}>
            <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("method")}>
              Read Scientific Method →
            </button>
            <button type="button" className="apple-feature-cta" style={{ marginTop: 0 }} onClick={() => onNavigate("validation")}>
              See Actual vs. Calculated Tests →
            </button>
          </div>
        </details>
      </section>
    </div>
  );
}
