import React, { useEffect, useState } from "react";
import { InfoTip } from "../utils/plainEnglish.jsx";

export default function HomePage({ health, onNavigate }) {
  const [indiaSummary, setIndiaSummary] = useState(null);

  useEffect(() => {
    fetch("/api/v3/india-map/bootstrap")
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => {
        if (d?.summary) setIndiaSummary(d.summary);
      })
      .catch(() => {});
  }, []);

  const quickCards = [
    {
      tab: "map",
      title: "Explore the India Map",
      desc: "See operating data centers, upcoming projects, and university computing centers across all 36 Indian states and union territories.",
      cta: "Open India Map",
      accent: "#16a34a",
    },
    {
      tab: "data-centers",
      title: "Browse & Compare Data Centers",
      desc: "Look up individual facilities, inspect what is publicly known, and compare two sites side by side.",
      cta: "Explore Data Centers",
      accent: "#2563eb",
    },
    {
      tab: "water",
      title: "Water & Local Context",
      desc: "Understand where facilities get their water, how local groundwater is changing, and regional water stress levels.",
      cta: "View Water Data",
      accent: "#0284c7",
    },
    {
      tab: "electricity",
      title: "Electricity & Calculators",
      desc: "See electricity use, cooling efficiency, renewable energy notes, and estimate hypothetical energy and water demand.",
      cta: "Try Electricity Tools",
      accent: "#d97706",
    },
    {
      tab: "sustainability",
      title: "Community & Questions",
      desc: "Read documented community concerns, compare sustainability benchmarks, or ask a question about the research data.",
      cta: "Explore Sustainability",
      accent: "#7c3aed",
    },
    {
      tab: "sources",
      title: "Research Sources & Companies",
      desc: "Inspect original reports, company ownership, investments, data gaps, and full methodology behind every number.",
      cta: "View Sources",
      accent: "#475569",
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
          <button type="button" className="btn-secondary" onClick={() => onNavigate("electricity")}>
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
              <div className="label">Operating Facilities <InfoTip customText="Physical data centers identified as currently operating (commercial, government, or private)." /></div>
              <div className="val">{indiaSummary.proposed_operating_physical}</div>
              <div className="kpi-sub">Commercial, government &amp; private</div>
            </div>
            <div className="kpi kpi-blue">
              <div className="label">Mapped Locations</div>
              <div className="val">{indiaSummary.displayed_locations_total}</div>
              <div className="kpi-sub">Individual pins on the India map</div>
            </div>
            <div className="kpi kpi-teal">
              <div className="label">States &amp; Union Territories</div>
              <div className="val">{indiaSummary.states_and_uts}</div>
              <div className="kpi-sub">Across {indiaSummary.revenue_districts} districts</div>
            </div>
            <div className="kpi">
              <div className="label">Total Research Records</div>
              <div className="val">{indiaSummary.total_historical_records}</div>
              <div className="kpi-sub">Includes upcoming &amp; background items</div>
            </div>
          </div>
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
