import React, { useEffect, useMemo, useState } from "react";
import { cleanValue, friendlyLifecycle, friendlyParamName, hasRealValue, StatusPill } from "../utils/plainEnglish.jsx";

const COMPARE_PARAMS = [
  "G08_OPERATIONAL_IT_MW",
  "G09_PLANNED_IT_MW",
  "G27_COOLING_TECHNOLOGY",
  "G22_WATER_SOURCE",
  "G23_WATER_CONSUMPTION_WITHDRAWAL",
  "G24_DESIGN_WATER_COOLING_DEMAND",
  "G25_WATER_RECYCLING_RAINWATER",
  "G16_ELECTRICITY_CONSUMPTION",
  "G17_RENEWABLE_ENERGY_USAGE_PCT",
  "G20_PUE_MEASURED_OR_DESIGN",
  "G26_WUE",
  "G28_CARBON_EMISSIONS_CUE",
  "G32_CAPEX_INVESTMENT_FINANCING",
  "G34_UPTIME_TIER_CERTIFICATION",
  "G35_GREEN_BUILDING_LEED_IGBC",
];

export default function IndiaComparePage({ entities = [], onOpenFacility }) {
  const [selectedIds, setSelectedIds] = useState([]);
  const [filterQ, setFilterQ] = useState("");
  const [compData, setCompData] = useState(null);
  const [pubEnvObs, setPubEnvObs] = useState([]);
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    fetch("/api/v1/satellite/observations")
      .then((r) => (r.ok ? r.json() : { observations: [] }))
      .then((d) => setPubEnvObs(d.observations || []))
      .catch(() => setPubEnvObs([]));
  }, []);

  // Pick facilities from ?compare=ID1,ID2 shareable link or default to well-documented sites
  useEffect(() => {
    if (selectedIds.length === 0 && entities.length > 0) {
      const sp = new URLSearchParams(window.location.search);
      const fromUrl = (sp.get("compare") || "").split(",").map((x) => x.trim()).filter((id) => id && entities.some((e) => e.canonical_entity_id === id));
      if (fromUrl.length >= 2) {
        setSelectedIds(fromUrl.slice(0, 4));
        return;
      }
      const defaults = ["NAT-DC-0246", "NAT-DC-0412", "NAT-DC-0497"].filter((id) =>
        entities.some((e) => e.canonical_entity_id === id)
      );
      if (defaults.length >= 2) setSelectedIds(defaults.slice(0, 3));
      else setSelectedIds(entities.slice(0, 2).map((e) => e.canonical_entity_id));
    }
  }, [entities, selectedIds.length]);

  const [shareMsg, setShareMsg] = useState("");
  const copyShareLink = () => {
    const u = `${window.location.origin}/?tab=compare&compare=${encodeURIComponent(selectedIds.join(","))}`;
    if (navigator.clipboard?.writeText) {
      navigator.clipboard.writeText(u).then(() => { setShareMsg("Share link copied"); setTimeout(() => setShareMsg(""), 2500); }).catch(() => setShareMsg(u));
    } else {
      setShareMsg(u);
    }
  };

  useEffect(() => {
    if (selectedIds.length < 2) {
      setCompData(null);
      return;
    }
    setLoading(true);
    fetch(`/api/v8/india-map/compare?ids=${encodeURIComponent(selectedIds.join(","))}`)
      .then((r) => (r.ok ? r.json() : null))
      .then(setCompData)
      .catch(() => {})
      .finally(() => setLoading(false));
  }, [selectedIds]);

  const choices = useMemo(() => {
    const q = filterQ.trim().toLowerCase();
    return entities
      .filter((e) => {
        if (!q) return true;
        return `${e.entity_name} ${e.operator_label || ""} ${e.state_ut} ${e.district || ""}`.toLowerCase().includes(q);
      })
      .slice(0, 60);
  }, [entities, filterQ]);

  const toggleId = (id) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) return prev.filter((x) => x !== id);
      if (prev.length >= 4) return [...prev.slice(1), id];
      return [...prev, id];
    });
  };

  const facs = compData?.facilities || [];

  return (
    <div className="card">
      <h3 style={{ marginTop: 0 }}>Compare India Data Centers Side by Side</h3>
      <p className="muted-meta" style={{ marginTop: 0 }}>
        Select <strong>2 to 4</strong> data centers to compare what is publicly known. We never create rankings when information is missing or reported on different terms (for example, design targets vs. actual daily usage).
      </p>

      <div className="subcard" style={{ marginBottom: 14 }}>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 8, alignItems: "center", marginBottom: 8 }}>
          <input
            className="input"
            style={{ maxWidth: 320 }}
            placeholder="Search to add a facility (up to 4)..."
            value={filterQ}
            onChange={(e) => setFilterQ(e.target.value)}
          />
          <span style={{ fontSize: "0.82rem", color: "#5b6b7f" }}>
            Selected: <strong>{selectedIds.length}</strong> / 4
          </span>
          {selectedIds.length >= 2 && (
            <button type="button" className="btn-secondary" style={{ padding: "4px 10px", fontSize: "0.78rem", marginLeft: "auto" }} onClick={copyShareLink}>
              {shareMsg || "Copy share link"}
            </button>
          )}
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: 6, marginBottom: 8 }}>
          {selectedIds.map((id) => {
            const e = entities.find((x) => x.canonical_entity_id === id);
            return (
              <button
                key={id}
                type="button"
                className="btn"
                style={{ padding: "4px 10px", fontSize: "0.78rem", borderRadius: 999 }}
                onClick={() => toggleId(id)}
              >
                {e?.entity_name || id} ✕
              </button>
            );
          })}
        </div>
        {filterQ.trim() && (
          <div style={{ display: "flex", flexWrap: "wrap", gap: 5, maxHeight: 110, overflowY: "auto" }}>
            {choices.map((c) => {
              const active = selectedIds.includes(c.canonical_entity_id);
              return (
                <button
                  key={c.canonical_entity_id}
                  type="button"
                  className={active ? "btn" : "btn-secondary"}
                  style={{ padding: "3px 8px", fontSize: "0.75rem" }}
                  onClick={() => toggleId(c.canonical_entity_id)}
                >
                  {active ? "✓ " : "+ "}{c.entity_name} ({c.state_ut})
                </button>
              );
            })}
          </div>
        )}
      </div>

      {selectedIds.length < 2 && (
        <p className="muted-meta">Choose at least 2 data centers above to view the comparison table.</p>
      )}
      {loading && <p className="muted-meta">Loading comparison...</p>}

      {facs.length >= 2 && (
        <div className="table-scroll" style={{ overflowX: "auto" }}>
          <table style={{ fontSize: "0.82rem", width: "100%", minWidth: 680, tableLayout: "fixed" }}>
            <thead>
              <tr>
                <th style={{ width: "22%", minWidth: 130, whiteSpace: "normal", overflowWrap: "anywhere" }}>What we&apos;re comparing</th>
                {facs.map((f) => (
                  <th key={f.info.canonical_entity_id} style={{ width: `${78 / facs.length}%`, minWidth: 165, whiteSpace: "normal", overflowWrap: "anywhere", verticalAlign: "top" }}>
                    <button
                      type="button"
                      className="btn-link"
                      style={{ color: "var(--text)", fontSize: "0.86rem", textAlign: "left", whiteSpace: "normal", overflowWrap: "anywhere", maxWidth: "100%", display: "block", padding: 0 }}
                      onClick={() => onOpenFacility && onOpenFacility(f.info.canonical_entity_id)}
                    >
                      {f.info.entity_name}
                    </button>
                    <div style={{ fontWeight: 400, fontSize: "0.74rem", color: "#5b6b7f", whiteSpace: "normal", overflowWrap: "anywhere", marginTop: 2 }}>
                      {f.info.district ? `${f.info.district}, ` : ""}{f.info.state_ut}
                    </div>
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              <tr>
                <td><strong>Operating status</strong></td>
                {facs.map((f) => (
                  <td key={f.info.canonical_entity_id}>{friendlyLifecycle(f.info.national_lifecycle)}</td>
                ))}
              </tr>
              <tr>
                <td><strong>Company / operator</strong></td>
                {facs.map((f) => (
                  <td key={f.info.canonical_entity_id}>{f.info.operator_label || <span style={{ color: "#64748b" }}>Not publicly available</span>}</td>
                ))}
              </tr>
              {COMPARE_PARAMS.map((pid) => (
                <tr key={pid}>
                  <td><strong>{friendlyParamName(pid)}</strong></td>
                  {facs.map((f) => {
                    const p = f.params?.[pid];
                    const hasVal = p && hasRealValue(p.value_text);
                    return (
                      <td key={f.info.canonical_entity_id} className="word-safe">
                        {p ? (
                          <div style={{ display: "flex", flexDirection: "column", gap: 4, alignItems: "flex-start" }}>
                            <StatusPill status={p.availability_status} observationLevel={p.observation_level} />
                            <span style={{ color: hasVal ? "#0f172a" : "#64748b", fontWeight: hasVal ? 500 : 400 }}>
                              {hasVal ? cleanValue(p.value_text, p.unit) : "Not publicly available"}
                            </span>
                          </div>
                        ) : (
                          <span style={{ color: "#64748b" }}>Not publicly available</span>
                        )}
                      </td>
                    );
                  })}
                </tr>
              ))}
              <tr>
                <td><strong>Published regional environmental observations</strong></td>
                {facs.map((f) => {
                  const hubKey = String(f.info.city || f.info.district || f.info.state_ut || "").toLowerCase();
                  const hits = pubEnvObs.filter((o) => {
                    const h = String(o.hub_name || "").toLowerCase();
                    return h && (hubKey.includes(h) || h.includes(hubKey) || String(o.state_ut || "").toLowerCase() === String(f.info.state_ut || "").toLowerCase());
                  });
                  return (
                    <td key={f.info.canonical_entity_id} className="word-safe">
                      {hits.length > 0 ? (
                        <div style={{ display: "flex", flexDirection: "column", gap: 3 }}>
                          {hits.slice(0, 2).map((o, idx) => (
                            <span key={idx} style={{ fontSize: "0.78rem" }}>
                              <strong>{o.parameter}:</strong> {o.normalized_value} {o.unit} ({o.observation_period})
                            </span>
                          ))}
                          <span style={{ fontSize: "0.7rem", color: "#64748b" }}>Regional context only</span>
                        </div>
                      ) : (
                        <span style={{ color: "#64748b", fontSize: "0.78rem" }}>No published observation yet</span>
                      )}
                    </td>
                  );
                })}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
