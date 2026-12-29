import React, { useEffect, useState } from "react";
import { InfoTip } from "../utils/plainEnglish.jsx";

export default function HomePage({ health, v6Boot, onNavigate }) {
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

  const indiaSummary = v6Boot?.summary || fallbackSummary;

  const quickCards = [
    {
      tab: "map",
      title: "India Map",
      desc: "Explore individual location pins for data centers, upcoming projects, and university computing centers across all 28 states and 8 union territories.",
      cta: "Open India Map",
      accent: "#16a34a",
    },
    {
      tab: "calculator",
      title: "Resource Calculator",
      desc: "Estimate electricity, cooling water, indirect grid water, and carbon emissions with honest abstention when key inputs are missing.",
      cta: "Open Calculator",
      accent: "#d97706",
    },
    {
      tab: "environment",
      title: "Environment & Groundwater",
      desc: "Understand water sources, cooling methods, nearby groundwater levels, electricity & carbon context, and community concerns.",
      cta: "Explore Environment",
      accent: "#0284c7",
    },
    {
      tab: "nearby",
      title: "Nearby Data Centers",
      desc: "Find public data centers near your current location (with permission), near another facility, or near any spot you click on the map.",
      cta: "Find Nearby",
      accent: "#0d9488",
    },
    {
      tab: "compare",
      title: "Compare Data Centers",
      desc: "Compare 2 to 4 facilities side by side across size, cooling, water, electricity, investment, and certifications.",
      cta: "Compare Sites",
      accent: "#7c3aed",
    },
    {
      tab: "research",
      title: "Scientific Method & Validation",
      desc: "Read how our eight models work, inspect actual-vs-calculated tests (including models that did not beat baselines), and browse all sources.",
      cta: "Explore Research",
      accent: "#2563eb",
    },
  ];

  return (
    <div className="home-wrap">
      <section className="hero-card">
        <div className="hero-eyebrow">Public Research Platform</div>
        <h2>How much water and electricity do data centers use?</h2>
        <p className="hero-lead">
          Data centers power everyday apps, cloud storage, banking, and AI — and they need electricity and cooling water to run.
          This platform gathers publicly available records across <strong>India</strong>, <strong>Singapore</strong>, and selected <strong>US locations</strong> so anyone can explore what is known, what is estimated, and what companies have not yet made public.
        </p>
        <div className="hero-actions">
          <button type="button" className="btn" onClick={() => onNavigate("map")}>
            Explore the India Map
          </button>
          <button type="button" className="btn-secondary" onClick={() => onNavigate("calculator")}>
            Try the Simple Calculator
          </button>
        </div>
      </section>

      {indiaSummary && (
        <section className="card">
          <h3 style={{ marginBottom: 4 }}>At a Glance — India Coverage</h3>
          <p className="muted-meta" style={{ marginTop: 0, marginBottom: 14 }}>
            Simple summary counts from our current research database. Operating facilities are counted separately from planned projects and other background records.
          </p>
          <div className="grid-4">
            <div className="kpi kpi-green">
              <div className="label">Public Facility Pins <InfoTip customText="Verified public commercial data center locations shown on the map and included in nearby search." /></div>
              <div className="val">{indiaSummary.public_facility_markers}</div>
              <div className="kpi-sub">{indiaSummary.operating_commercial_dcs} operating commercial sites</div>
            </div>
            <div className="kpi kpi-blue">
              <div className="label">Reconciled Operating IT Capacity <InfoTip customText="Admissible operational IT capacity after removing quarantined master-plan/campus envelopes and unverified RFS records. Planned capacity is kept separate." /></div>
              <div className="val">{indiaSummary.verified_operational_it_mw != null ? `${Number(indiaSummary.verified_operational_it_mw).toLocaleString()} MW` : "—"}</div>
              <div className="kpi-sub">
                {indiaSummary.verified_operational_it_facilities} sites • {indiaSummary.verified_planned_uc_mw != null ? `${Number(indiaSummary.verified_planned_uc_mw).toLocaleString()} MW planned (separate)` : "planned kept separate"}
              </div>
            </div>
            <div className="kpi kpi-teal">
              <div className="label">Mapped Locations</div>
              <div className="val">{indiaSummary.displayed_locations_total}</div>
              <div className="kpi-sub">{indiaSummary.nearby_unique_pairs?.toLocaleString()} nearby pairs • {indiaSummary.states_and_uts} states &amp; UTs</div>
            </div>
            <div className="kpi">
              <div className="label">Total Research Records</div>
              <div className="val">{indiaSummary.total_records}</div>
              <div className="kpi-sub">{indiaSummary.inventory_only_records} without map pins yet</div>
            </div>
          </div>
          {indiaSummary.raw_v8_operational_it_mw != null && (
            <p className="muted-footnote" style={{ marginTop: 10, marginBottom: 8 }}>
              <strong>Capacity reconciliation trail:</strong> Raw V8 ({Number(indiaSummary.raw_v8_operational_it_mw).toLocaleString()} MW, {indiaSummary.raw_v8_operational_it_facilities} rows)
              {" → "}minus {Number(indiaSummary.v1_1_quarantined_mw || 0).toLocaleString()} MW master-plan/campus envelopes (V1.1 admissible: {Number(indiaSummary.v1_1_admissible_it_mw || 0).toLocaleString()} MW)
              {" → "}after Recovery V1 quarantines &amp; primary corrections: <strong>{Number(indiaSummary.verified_operational_it_mw).toLocaleString()} MW</strong> ({indiaSummary.verified_operational_it_facilities} sites).
            </p>
          )}
          {indiaSummary.per_model_eligibility && (
            <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginTop: 8 }}>
              {Object.entries(indiaSummary.per_model_eligibility).map(([k, cnt]) => (
                <span key={k} className="pe-pill pe-pill-info" style={{ fontSize: "0.73rem" }}>
                  {k.replace("_", " ")}: <strong>{cnt}</strong>
                </span>
              ))}
            </div>
          )}
        </section>
      )}

      <section className="home-cards-grid">
        {quickCards.map((c) => (
          <div
            key={c.tab}
            className="card home-nav-card"
            style={{ borderTop: `4px solid ${c.accent}`, marginBottom: 0 }}
          >
            <h3 style={{ marginBottom: 6 }}>{c.title}</h3>
            <p style={{ fontSize: "0.9rem", color: "#475569", marginTop: 0, marginBottom: 14, flex: 1 }}>
              {c.desc}
            </p>
            <button type="button" className="btn-secondary" onClick={() => onNavigate(c.tab)}>
              {c.cta} →
            </button>
          </div>
        ))}
      </section>

      <section className="card" style={{ marginTop: 18 }}>
        <h3 style={{ marginBottom: 8 }}>How to Read Our Numbers</h3>
        <div className="grid-4" style={{ gap: 10 }}>
          <div className="subcard">
            <strong>Reported value</strong>
            <p className="muted-footnote" style={{ marginBottom: 0 }}>Published directly in an official filing, company report, or government document.</p>
          </div>
          <div className="subcard">
            <strong>Designed or planned</strong>
            <p className="muted-footnote" style={{ marginBottom: 0 }}>What a facility was designed for on paper — not necessarily its actual daily usage.</p>
          </div>
          <div className="subcard">
            <strong>Company or regional info</strong>
            <p className="muted-footnote" style={{ marginBottom: 0 }}>Applies to a whole company, district, or state — never treated as one building's exact number.</p>
          </div>
          <div className="subcard">
            <strong>Not publicly available</strong>
            <p className="muted-footnote" style={{ marginBottom: 0 }}>Missing information is always labeled clearly and is <strong>never</strong> shown as zero.</p>
          </div>
        </div>
        {health && (
          <p className="muted-footnote" style={{ marginTop: 12, marginBottom: 0 }}>
            Also includes global reference records for the United States and Singapore, plus {health.environmental_records_total} environmental measurements for regional context.
          </p>
        )}
      </section>
    </div>
  );
}
