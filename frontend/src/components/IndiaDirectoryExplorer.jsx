import React, { useMemo, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { friendlyLifecycle, InfoTip } from "../utils/plainEnglish.jsx";

export default function IndiaDirectoryExplorer({ boot, onOpenFacility }) {
  const [level, setLevel] = useState("state"); // "state" | "district" | "city" | "company"
  const [stateFilter, setStateFilter] = useState("ALL");
  const [searchQ, setSearchQ] = useState("");

  const stateStats = boot?.state_stats || [];
  const districtStats = boot?.district_stats || [];
  const cityStats = boot?.city_stats || [];
  const entities = boot?.entities || [];

  const companyStats = useMemo(() => {
    const map = new Map();
    entities.forEach((e) => {
      const raw = (e.operator_label || "").trim();
      if (!raw || /^[\d.,\s%-]+$/.test(raw) || /^\d+(st|nd|rd|th)\s+floor\b/i.test(raw)) return;
      const item = map.get(raw) || { company: raw, total: 0, operating: 0, upcoming: 0, mapped: 0, states: new Set() };
      item.total += 1;
      if (e.pin_category === "operating_commercial" || e.pin_category === "operating_other") item.operating += 1;
      if (e.pin_category === "construction" || e.pin_category === "proposal") item.upcoming += 1;
      if (e.display_lat != null) item.mapped += 1;
      if (e.state_ut) item.states.add(e.state_ut);
      map.set(raw, item);
    });
    return Array.from(map.values())
      .map((x) => ({ ...x, state_count: x.states.size }))
      .sort((a, b) => b.total - a.total || a.company.localeCompare(b.company));
  }, [entities]);

  const topStatesChart = useMemo(() => {
    return [...stateStats]
      .sort((a, b) => (b.operating_commercial_dcs || 0) - (a.operating_commercial_dcs || 0))
      .slice(0, 10)
      .map((s) => ({
        name: s.state_ut.length > 14 ? `${s.state_ut.slice(0, 13)}…` : s.state_ut,
        Operating: s.operating_commercial_dcs || 0,
        "Under construction": s.under_construction_projects || 0,
        Planned: s.proposed_or_planned_projects || 0,
      }));
  }, [stateStats]);

  const q = searchQ.trim().toLowerCase();

  const filteredStates = useMemo(
    () => stateStats.filter((s) => !q || s.state_ut.toLowerCase().includes(q)),
    [stateStats, q]
  );
  const filteredDistricts = useMemo(
    () => districtStats.filter((d) => (stateFilter === "ALL" || d.state_ut === stateFilter) && (!q || `${d.district} ${d.state_ut}`.toLowerCase().includes(q))),
    [districtStats, stateFilter, q]
  );
  const filteredCities = useMemo(
    () => cityStats.filter((c) => (stateFilter === "ALL" || c.state_ut === stateFilter) && (!q || `${c.city_or_locality} ${c.district} ${c.state_ut}`.toLowerCase().includes(q))),
    [cityStats, stateFilter, q]
  );
  const filteredCompanies = useMemo(
    () => companyStats.filter((c) => !q || c.company.toLowerCase().includes(q)),
    [companyStats, q]
  );
  const filteredFacilities = useMemo(() => {
    return entities
      .filter((e) => stateFilter === "ALL" || e.state_ut === stateFilter)
      .filter((e) => {
        if (!q) return true;
        const hay = `${e.canonical_entity_id || ""} ${e.entity_name || ""} ${e.operator_label || ""} ${e.web_place || ""} ${e.district || ""} ${e.state_ut || ""}`.toLowerCase();
        return hay.includes(q);
      });
  }, [entities, stateFilter, q]);

  const exportFacilitiesCsv = () => {
    const hdr = ["canonical_entity_id", "facility_name", "operator", "state_ut", "district", "city", "status", "operational_it_mw", "planned_or_uc_mw", "public_pin", "source_url"];
    const esc = (v) => `"${String(v ?? "").replace(/"/g, '""')}"`;
    const lines = [hdr.join(",")];
    for (const e of filteredFacilities) {
      lines.push([
        e.canonical_entity_id, e.entity_name, e.operator_label, e.state_ut, e.district,
        e.web_place, e.national_lifecycle, e.operational_it_mw ?? "", e.planned_or_uc_mw ?? "",
        e.public_marker === 1 ? "Yes" : "Inventory-only", e.web_url || "",
      ].map(esc).join(","));
    }
    const blob = new Blob([lines.join("\n")], { type: "text/csv;charset=utf-8;" });
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `india_data_centers_public_export_${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const mwText = (v) => (v != null && Number.isFinite(Number(v)) && Number(v) > 0 ? `${Number(v).toLocaleString()} MW` : "Not reported");
  const sitesText = (n) => `${n} ${Number(n) === 1 ? "site" : "sites"}`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 18 }}>
      <div style={{ padding: "4px 2px 2px" }}>
        <div className="apple-feature-kicker">National Inventory</div>
        <h2 style={{ margin: "0 0 6px", fontSize: "clamp(1.6rem, 3vw, 2.2rem)", fontWeight: 700, letterSpacing: "-0.03em", color: "var(--text)" }}>
          Explore data centers.
        </h2>
        <p className="muted-meta" style={{ maxWidth: 680, fontSize: "0.96rem", margin: 0 }}>
          Browse India&apos;s documented sites by state, district, city, or company. Operating capacity and planned projects are always kept separate.
        </p>
      </div>
      <div className="card" style={{ marginBottom: 0 }}>

        {/* Simple Chart */}
        {topStatesChart.length > 0 && (
          <div className="subcard" style={{ marginBottom: 16 }}>
            <h4 style={{ margin: "0 0 4px" }}>Top States by Commercial Data Center Activity</h4>
            <p className="muted-footnote" style={{ marginTop: 0 }}>
              Hover over any bar to compare operating sites, projects under construction, and planned announcements.
            </p>
            <div style={{ height: 300 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={topStatesChart} margin={{ top: 8, right: 16, left: 0, bottom: 58 }}>
                  <CartesianGrid strokeDasharray="3 3" />
                  <XAxis dataKey="name" angle={-28} textAnchor="end" interval={0} height={64} tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} />
                  <Tooltip />
                  <Legend verticalAlign="top" height={30} wrapperStyle={{ fontSize: "0.8rem" }} />
                  <Bar dataKey="Operating" stackId="a" fill="#16a34a" />
                  <Bar dataKey="Under construction" stackId="a" fill="#7c3aed" />
                  <Bar dataKey="Planned" stackId="a" fill="#ea580c" />
                </BarChart>
              </ResponsiveContainer>
            </div>
          </div>
        )}

        {/* Controls */}
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, marginBottom: 12, alignItems: "center" }}>
          {[
            ["facilities", `All Sites (${entities.length})`],
            ["state", `By State (${stateStats.length})`],
            ["district", `By District (${districtStats.length})`],
            ["city", `By City (${cityStats.length})`],
            ["company", `By Company (${companyStats.length})`],
          ].map(([k, lbl]) => (
            <button key={k} type="button" className={level === k ? "btn" : "btn-secondary"} onClick={() => setLevel(k)}>
              {lbl}
            </button>
          ))}
          {(level === "facilities" || level === "district" || level === "city") && (
            <select className="input" style={{ maxWidth: 200 }} value={stateFilter} onChange={(e) => setStateFilter(e.target.value)} aria-label="Filter by state">
              <option value="ALL">All states &amp; UTs</option>
              {stateStats.map((s) => <option key={s.state_ut} value={s.state_ut}>{s.state_ut}</option>)}
            </select>
          )}
          <input
            className="input"
            style={{ maxWidth: 270, marginLeft: "auto" }}
            placeholder={level === "facilities" ? "Search name, company, city, ID..." : `Search ${level}...`}
            aria-label={level === "facilities" ? "Search individual data centers" : `Search ${level}`}
            value={searchQ}
            onChange={(e) => setSearchQ(e.target.value)}
          />
          {level === "facilities" && (
            <button type="button" className="btn-secondary" onClick={exportFacilitiesCsv} title="Export filtered public records with sources and units as CSV">
              Export CSV
            </button>
          )}
        </div>

        {/* Individual Facilities Search Table (ISS-15 / Part J / Part K) */}
        {level === "facilities" && (
          <div className="table-scroll" style={{ maxHeight: 460 }}>
            <div className="muted-footnote" style={{ marginBottom: 6 }}>
              Showing {Math.min(filteredFacilities.length, 200)} of {filteredFacilities.length} matching records. Missing values are never shown as zero.
            </div>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>Facility</th>
                  <th>Operator</th>
                  <th>Location</th>
                  <th>Status</th>
                  <th>Operating MW</th>
                  <th>Planned MW</th>
                  <th>Action</th>
                </tr>
              </thead>
              <tbody>
                {filteredFacilities.slice(0, 200).map((e) => (
                  <tr key={e.canonical_entity_id}>
                    <td>
                      <strong>{e.entity_name}</strong>
                      <br /><small style={{ color: "#64748b" }}>{e.canonical_entity_id}</small>
                    </td>
                    <td>{e.operator_label || "Not reported"}</td>
                    <td>{[e.web_place || e.district, e.state_ut].filter(Boolean).join(", ")}</td>
                    <td>{friendlyLifecycle(e.national_lifecycle)}</td>
                    <td>{mwText(e.operational_it_mw)}</td>
                    <td>{mwText(e.planned_or_uc_mw)}</td>
                    <td>
                      {onOpenFacility ? (
                        <button type="button" className="btn-secondary" style={{ padding: "3px 9px", fontSize: "0.75rem" }} onClick={() => onOpenFacility(e.canonical_entity_id)}>
                          Details
                        </button>
                      ) : "—"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {/* Tables */}
        {level === "state" && (
          <div className="table-scroll" style={{ maxHeight: 420 }}>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>State / UT</th>
                  <th>Operating</th>
                  <th>Building / Planned</th>
                  <th>Operating MW <InfoTip termKey="it_capacity" /></th>
                  <th>Planned MW</th>
                  <th>Water info</th>
                  <th>Electricity info</th>
                </tr>
              </thead>
              <tbody>
                {filteredStates.map((s) => (
                  <tr key={s.state_ut}>
                    <td><strong>{s.state_ut}</strong><br /><small style={{ color: "#64748b" }}>{s.total_research_records} total records</small></td>
                    <td><strong>{s.operating_commercial_dcs}</strong></td>
                    <td>{s.under_construction_projects} building • {s.proposed_or_planned_projects} planned</td>
                    <td>{mwText(s.reported_operational_it_mw)}</td>
                    <td>{mwText(s.reported_planned_or_uc_mw)}</td>
                    <td>{sitesText(s.water_disclosures_available)}</td>
                    <td>{sitesText(s.electricity_disclosures_available)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {level === "district" && (
          <div className="table-scroll" style={{ maxHeight: 420 }}>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>District</th>
                  <th>State / UT</th>
                  <th>Operating</th>
                  <th>Building / Planned</th>
                  <th>Operating MW</th>
                  <th>Planned MW</th>
                </tr>
              </thead>
              <tbody>
                {filteredDistricts.map((d) => (
                  <tr key={`${d.state_ut}-${d.district}`}>
                    <td><strong>{d.district}</strong></td>
                    <td>{d.state_ut}</td>
                    <td>{d.operating_commercial_dcs}</td>
                    <td>{d.under_construction_projects} building • {d.proposed_or_planned_projects} planned</td>
                    <td>{mwText(d.reported_operational_it_mw)}</td>
                    <td>{mwText(d.reported_planned_or_uc_mw)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {level === "city" && (
          <div className="table-scroll" style={{ maxHeight: 420 }}>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>City / Area</th>
                  <th>District, State</th>
                  <th>Public map pins</th>
                  <th>Operating</th>
                  <th>Operating MW</th>
                  <th>Planned MW</th>
                </tr>
              </thead>
              <tbody>
                {filteredCities.map((c) => (
                  <tr key={`${c.state_ut}-${c.district}-${c.city_or_locality}`}>
                    <td><strong>{c.city_or_locality}</strong></td>
                    <td>{c.district}, {c.state_ut}</td>
                    <td>{c.available_public_locations}</td>
                    <td>{c.operating_commercial_dcs}</td>
                    <td>{mwText(c.reported_operational_it_mw)}</td>
                    <td>{mwText(c.reported_planned_or_uc_mw)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {level === "company" && (
          <div className="table-scroll" style={{ maxHeight: 420 }}>
            <table style={{ fontSize: "0.82rem" }}>
              <thead>
                <tr>
                  <th>Company / Operator</th>
                  <th>Operating</th>
                  <th>Upcoming</th>
                  <th>Total records</th>
                  <th>States covered</th>
                </tr>
              </thead>
              <tbody>
                {filteredCompanies.slice(0, 120).map((c) => (
                  <tr key={c.company}>
                    <td><strong>{c.company}</strong></td>
                    <td>{c.operating}</td>
                    <td>{c.upcoming}</td>
                    <td>{c.total}</td>
                    <td>{c.state_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {/* Quick Browse Individual Facilities */}
      <div className="card" style={{ marginBottom: 0 }}>
        <h3 style={{ marginTop: 0 }}>Featured Operating &amp; Recently Added Facilities</h3>
        <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(260px, 1fr))", gap: 10 }}>
          {entities
            .filter((e) => e.added_in_v6 || e.public_marker === 1)
            .sort((a, b) => (b.added_in_v6 ? 1 : 0) - (a.added_in_v6 ? 1 : 0))
            .slice(0, 9)
            .map((e) => (
              <div
                key={e.canonical_entity_id}
                className="subcard"
                style={{ cursor: "pointer" }}
                onClick={() => onOpenFacility && onOpenFacility(e.canonical_entity_id)}
              >
                <div style={{ display: "flex", justifyContent: "space-between", gap: 6, alignItems: "flex-start" }}>
                  <strong style={{ fontSize: "0.9rem", color: "#142c4c" }}>{e.entity_name}</strong>
                  {e.added_in_v6 && <span className="pe-pill pe-pill-info">New</span>}
                </div>
                <div style={{ fontSize: "0.8rem", color: "#5b6b7f", margin: "3px 0" }}>
                  {e.district ? `${e.district}, ` : ""}{e.state_ut}
                </div>
                <div style={{ fontSize: "0.78rem", color: "#334155" }}>
                  {friendlyLifecycle(e.national_lifecycle)}
                </div>
              </div>
            ))}
        </div>
      </div>
    </div>
  );
}
