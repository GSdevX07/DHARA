import React, { useCallback, useEffect, useState } from "react";
import GoogleSignInBar from "./GoogleSignInBar.jsx";

const CATEGORIES = [
  {
    id: "correction",
    title: "Suggest a correction",
    desc: "Fix an inaccurate capacity, location, operator, energy, water, or status entry with a supporting source.",
    icon: "✎",
  },
  {
    id: "missing_data",
    title: "Provide missing data",
    desc: "Share verified measurements or specifications that are currently unavailable for a documented site.",
    icon: "＋",
  },
  {
    id: "new_facility",
    title: "Suggest a new data center",
    desc: "Tell us about a facility missing from our inventory. We automatically check for possible duplicates.",
    icon: "⌖",
  },
  {
    id: "feature",
    title: "Suggest a feature",
    desc: "Recommend improvements to the map, calculator, search, accessibility, mobile view, or AI assistant.",
    icon: "✦",
  },
  {
    id: "problem",
    title: "Report a problem",
    desc: "Flag a broken link, calculation issue, wrong AI answer, map glitch, or layout problem.",
    icon: "!",
  },
];

const PARAMETER_OPTIONS = [
  ["it_capacity_mw", "IT capacity (MW)"],
  ["annual_facility_electricity_mwh", "Annual facility electricity (MWh/year)"],
  ["annual_it_electricity_mwh", "Annual IT electricity (MWh/year)"],
  ["average_it_load_pct", "Average IT load (%)"],
  ["pue", "Measured / reported PUE"],
  ["wue", "Measured / reported WUE (L/kWh)"],
  ["water_withdrawal_ml", "Water withdrawal (ML/year)"],
  ["water_consumption_ml", "Water consumption (ML/year)"],
  ["water_discharge_ml", "Water discharge (ML/year)"],
  ["cooling_technology", "Cooling technology"],
  ["external_heat_rejection", "External heat rejection method"],
  ["water_recycling", "Water recycling / reuse"],
  ["water_source", "Water source"],
  ["renewable_energy", "Renewable energy"],
  ["carbon_emissions", "Carbon emissions"],
  ["rack_count", "Rack count"],
  ["server_count", "Server count"],
  ["facility_name", "Facility name"],
  ["operator", "Operator"],
  ["parent_company", "Parent company"],
  ["ownership", "Ownership"],
  ["operational_status", "Operational status"],
  ["commissioning_date", "Commissioning date"],
  ["public_location", "Public location / address"],
  ["state_district_city", "State, district, or city"],
  ["investment", "Investment"],
  ["certifications", "Certifications"],
  ["other", "Other parameter"],
];

const BOUNDARY_OPTIONS = [
  ["actual_measurement", "Actual measurement (metered / statutory)"],
  ["design_specification", "Design specification"],
  ["planned_capacity", "Planned capacity"],
  ["reported_estimate", "Reported estimate"],
  ["calculated_value", "Calculated value"],
  ["company_wide", "Company-wide information"],
  ["campus_level", "Campus-level information"],
  ["regional_information", "Regional information"],
];

const FEATURE_CATS = [
  "Website design", "India map", "Search and filters", "Facility comparison",
  "Resource Calculator", "Environmental research", "AI assistant",
  "Voice interaction", "Accessibility", "Mobile experience",
  "New scientific functionality", "Other suggestions",
];

const PROBLEM_CATS = [
  "Incorrect data", "Incorrect mathematical results", "Incorrect AI responses",
  "Broken source links", "Map problems", "Website errors",
  "Voice interaction problems", "Mobile layout problems", "Accessibility issues",
];

const STATUS_LABELS = {
  submitted: "Submitted",
  under_review: "Under review",
  needs_evidence: "Additional evidence required",
  accepted: "Accepted",
  rejected: "Rejected",
  implemented: "Implemented",
  duplicate: "Duplicate",
  withdrawn: "Withdrawn",
};

export default function ContributePage({
  initialCategory = "",
  initialFacilityId = "",
  initialParameter = "",
  embedded = false,
  embeddedTab = "contribute",
  onTabChange,
  onNavigate,
  authConfig = null,
  authToken = "",
  authUser = null,
  onSignedIn,
  onSignOut,
}) {
  const [myItems, setMyItems] = useState([]);
  const [myLoading, setMyLoading] = useState(false);
  const [myErr, setMyErr] = useState("");
  const [myMsg, setMyMsg] = useState("");

  const loadMyContributions = useCallback(async (tok) => {
    if (!tok) {
      setMyItems([]);
      return;
    }
    setMyLoading(true);
    setMyErr("");
    try {
      const r = await fetch("/api/v1/contributions/my", {
        headers: { Authorization: `Bearer ${tok}` },
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not load your contributions.");
      setMyItems(d.items || []);
    } catch (err) {
      setMyErr(err.message);
    } finally {
      setMyLoading(false);
    }
  }, []);

  useEffect(() => {
    if (authToken && authUser) {
      loadMyContributions(authToken);
    } else {
      setMyItems([]);
      setMyErr("");
      setMyMsg("");
    }
  }, [authToken, authUser, loadMyContributions]);
  const [internalView, setInternalView] = useState("contribute"); // contribute | track
  const view = embedded ? embeddedTab : internalView;
  const setView = (next) => {
    if (embedded && onTabChange) onTabChange(next);
    else setInternalView(next);
  };
  const [category, setCategory] = useState(initialCategory || "");

  // Facility search & snapshot
  const [facSearch, setFacSearch] = useState("");
  const [facOptions, setFacOptions] = useState([]);
  const [selectedFacId, setSelectedFacId] = useState(initialFacilityId || "");
  const [snapshot, setSnapshot] = useState(null);

  // Common fields
  const [paramKey, setParamKey] = useState(initialParameter || "it_capacity_mw");
  const [proposedValue, setProposedValue] = useState("");
  const [unit, setUnit] = useState("MW");
  const [period, setPeriod] = useState("");
  const [boundary, setBoundary] = useState("actual_measurement");
  const [explanation, setExplanation] = useState("");
  const [sourceUrl, setSourceUrl] = useState("");
  const [extraUrl, setExtraUrl] = useState("");
  const [pageSection, setPageSection] = useState("");
  const [file, setFile] = useState(null);

  // New facility fields
  const [newName, setNewName] = useState("");
  const [newOperator, setNewOperator] = useState("");
  const [newParent, setNewParent] = useState("");
  const [newFacCat, setNewFacCat] = useState("Commercial colocation");
  const [newStatus, setNewStatus] = useState("Operating");
  const [newState, setNewState] = useState("");
  const [newDistrict, setNewDistrict] = useState("");
  const [newCity, setNewCity] = useState("");
  const [newAddress, setNewAddress] = useState("");
  const [newCommission, setNewCommission] = useState("");
  const [dupWarning, setDupWarning] = useState([]);

  // Feature / Problem fields
  const [featCat, setFeatCat] = useState("Website design");
  const [featTitle, setFeatTitle] = useState("");
  const [featUseful, setFeatUseful] = useState("");
  const [probCat, setProbCat] = useState("Incorrect data");
  const [probExpected, setProbExpected] = useState("");
  const [probActual, setProbActual] = useState("");
  const [aiQ, setAiQ] = useState("");
  const [aiA, setAiA] = useState("");
  const [calcInputsText, setCalcInputsText] = useState("");

  // Contributor identity (unchecked consent by default!)
  const [isAnonymous, setIsAnonymous] = useState(false);
  const [displayName, setDisplayName] = useState("");
  const [org, setOrg] = useState("");
  const [email, setEmail] = useState("");
  const [profileUrl, setProfileUrl] = useState("");
  const [consent, setConsent] = useState(false);
  const [honeypot, setHoneypot] = useState("");

  // Submit & tracking state
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState("");
  const [confirmation, setConfirmation] = useState(null);

  const [trackRef, setTrackRef] = useState("");
  const [trackTok, setTrackTok] = useState("");
  const [trackRes, setTrackRes] = useState(null);
  const [trackErr, setTrackErr] = useState("");
  const [trackMsg, setTrackMsg] = useState("");

  useEffect(() => {
    if (initialCategory) setCategory(initialCategory);
    if (initialFacilityId) setSelectedFacId(initialFacilityId);
    if (initialParameter) setParamKey(initialParameter);
  }, [initialCategory, initialFacilityId, initialParameter]);

  // Suggest sensible unit when parameter changes
  useEffect(() => {
    const unitMap = {
      it_capacity_mw: "MW",
      annual_facility_electricity_mwh: "MWh/year",
      annual_it_electricity_mwh: "MWh/year",
      average_it_load_pct: "%",
      wue: "L/kWh",
      water_withdrawal_ml: "ML/year",
      water_consumption_ml: "ML/year",
      water_discharge_ml: "ML/year",
      rack_count: "racks",
      server_count: "servers",
      pue: "ratio",
    };
    if (unitMap[paramKey]) setUnit(unitMap[paramKey]);
  }, [paramKey]);

  // Search facilities for dropdown
  useEffect(() => {
    if (category !== "correction" && category !== "missing_data") return undefined;
    const t = setTimeout(() => {
      fetch(`/api/v1/contributions/facilities/search?q=${encodeURIComponent(facSearch)}&limit=15`)
        .then((r) => (r.ok ? r.json() : { items: [] }))
        .then((d) => setFacOptions(d.items || []))
        .catch(() => setFacOptions([]));
    }, 200);
    return () => clearTimeout(t);
  }, [facSearch, category]);

  // Load existing facility snapshot
  const loadSnapshot = useCallback((fid, pkey) => {
    if (!fid) { setSnapshot(null); return; }
    fetch(`/api/v1/contributions/facilities/${encodeURIComponent(fid)}/snapshot?param=${encodeURIComponent(pkey || "")}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((d) => setSnapshot(d))
      .catch(() => setSnapshot(null));
  }, []);

  useEffect(() => {
    if (selectedFacId && (category === "correction" || category === "missing_data")) {
      loadSnapshot(selectedFacId, paramKey);
    }
  }, [selectedFacId, paramKey, category, loadSnapshot]);

  // Preliminary duplicate check for new facility suggestions
  const runDuplicateCheck = async () => {
    if (newName.trim().length < 2) return;
    try {
      const r = await fetch("/api/v1/contributions/duplicate-check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ facility_name: newName, operator: newOperator, state_ut: newState, district: newDistrict }),
      });
      if (r.ok) {
        const d = await r.json();
        setDupWarning(d.potential_duplicates || []);
      }
    } catch {
      // non-blocking
    }
  };

  const resetForm = () => {
    setProposedValue("");
    setPeriod("");
    setExplanation("");
    setSourceUrl("");
    setExtraUrl("");
    setPageSection("");
    setFile(null);
    setNewName("");
    setNewOperator("");
    setNewParent("");
    setNewState("");
    setNewDistrict("");
    setNewCity("");
    setNewAddress("");
    setNewCommission("");
    setDupWarning([]);
    setFeatTitle("");
    setFeatUseful("");
    setProbExpected("");
    setProbActual("");
    setAiQ("");
    setAiA("");
    setCalcInputsText("");
    setError("");
    setConfirmation(null);
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setSubmitting(true);
    try {
      let calcObj = null;
      if (category === "problem" && calcInputsText.trim()) {
        calcObj = { summary: calcInputsText.trim() };
      }
      const payload = {
        category,
        canonical_entity_id: (category === "correction" || category === "missing_data") ? selectedFacId || null : null,
        facility_name: category === "new_facility" ? newName : (snapshot?.entity_name || null),
        operator: newOperator || null,
        parent_company: newParent || null,
        facility_category: newFacCat || null,
        operational_status: newStatus || null,
        state_ut: newState || null,
        district: newDistrict || null,
        city: newCity || null,
        public_address: newAddress || null,
        commissioning_info: newCommission || null,
        parameter_key: (category === "correction" || category === "missing_data") ? paramKey : null,
        proposed_value: proposedValue || null,
        unit: unit || null,
        reporting_period: period || null,
        measurement_boundary: (category === "correction" || category === "missing_data") ? boundary : null,
        explanation,
        source_url: sourceUrl || null,
        additional_source_urls: extraUrl.trim() ? [extraUrl.trim()] : [],
        page_or_section: pageSection || null,
        page_route: typeof window !== "undefined" ? window.location.search : "",
        feature_category: featCat,
        feature_title: featTitle,
        usefulness_note: featUseful,
        problem_category: probCat,
        expected_behavior: probExpected,
        actual_behavior: probActual,
        calc_inputs: calcObj,
        ai_question_text: aiQ || null,
        ai_answer_text: aiA || null,
        is_anonymous: isAnonymous,
        display_name: isAnonymous ? null : displayName,
        organization: isAnonymous ? null : org,
        contact_email: email || null,
        public_profile_url: isAnonymous ? null : profileUrl,
        recognition_consent: isAnonymous ? false : consent,
        website_hp: honeypot,
      };
      const headers = { "Content-Type": "application/json" };
      if (authToken) headers.Authorization = `Bearer ${authToken}`;
      const r = await fetch("/api/v1/contributions/submit", {
        method: "POST",
        headers,
        body: JSON.stringify(payload),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Could not submit contribution.");

      let uploadNote = "";
      if (file) {
        const fd = new FormData();
        fd.append("tracking_token", d.tracking_token);
        fd.append("file", file);
        const ur = await fetch(`/api/v1/contributions/${encodeURIComponent(d.reference_code)}/attachment`, {
          method: "POST",
          body: fd,
        });
        if (!ur.ok) {
          const ud = await ur.json().catch(() => ({}));
          uploadNote = ` Note: attachment was not saved (${ud.detail || "unsupported file"}).`;
        } else {
          uploadNote = " Supporting document attached securely for review.";
        }
      }

      setConfirmation({ ...d, uploadNote });
      setTrackRef(d.reference_code);
      setTrackTok(d.tracking_token);
      if (authToken && authUser) loadMyContributions(authToken);
    } catch (err) {
      setError(err.message || "Could not submit right now.");
    } finally {
      setSubmitting(false);
    }
  };

  const handleTrack = async (e) => {
    e.preventDefault();
    setTrackErr("");
    setTrackMsg("");
    setTrackRes(null);
    try {
      const r = await fetch("/api/v1/contributions/track", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reference_code: trackRef.trim(), tracking_token: trackTok.trim() }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Submission not found.");
      setTrackRes(d);
    } catch (err) {
      setTrackErr(err.message);
    }
  };

  const handleWithdrawMyConsent = async (refCode) => {
    if (!authToken) return;
    setMyErr("");
    setMyMsg("");
    try {
      const r = await fetch(`/api/v1/contributions/my/${encodeURIComponent(refCode)}/withdraw-consent`, {
        method: "POST",
        headers: { Authorization: `Bearer ${authToken}` },
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not withdraw consent.");
      setMyMsg(d.message);
      setMyItems((prev) => prev.map((it) => (it.reference_code === refCode ? { ...it, recognition_consent: false } : it)));
    } catch (err) {
      setMyErr(err.message);
    }
  };

  const handleWithdrawConsent = async () => {
    setTrackErr("");
    setTrackMsg("");
    try {
      const r = await fetch("/api/v1/contributions/consent/withdraw", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reference_code: trackRef.trim(), tracking_token: trackTok.trim() }),
      });
      const d = await r.json();
      if (!r.ok) throw new Error(d.detail || "Could not withdraw consent.");
      setTrackMsg(d.message);
      setTrackRes((prev) => (prev ? { ...prev, recognition_consent: false } : prev));
    } catch (err) {
      setTrackErr(err.message);
    }
  };

  const isFactual = category === "correction" || category === "missing_data" || category === "new_facility";

  return (
    <div style={{ width: "100%", maxWidth: 960, margin: "0 auto", display: "flex", flexDirection: "column", gap: 20 }}>
      {/* Clean Page Hero (hidden when inside unified CommunityPage shell) */}
      {!embedded && (
        <div style={{ textAlign: "center", padding: "18px 12px 6px" }}>
          <div className="apple-feature-kicker">Collaborative Research</div>
          <h2 style={{ margin: "0 0 10px", fontSize: "clamp(1.8rem, 3.6vw, 2.5rem)", fontWeight: 700, letterSpacing: "-0.03em", color: "var(--text)" }}>
            Help improve our research.
          </h2>
          <p className="muted-meta" style={{ maxWidth: 620, margin: "0 auto", fontSize: "1rem" }}>
            Your knowledge can help us build a more accurate and transparent understanding of India&apos;s data centers.
          </p>

          <div className="subnav-pills" style={{ marginTop: 18, marginBottom: 0 }}>
            <button type="button" className={view === "contribute" ? "btn" : "btn-secondary"} onClick={() => setView("contribute")}>
              Contribute
            </button>
            <button type="button" className={view === "track" ? "btn" : "btn-secondary"} onClick={() => setView("track")}>
              Track Status
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigate?.("contributors")}>
              Contributors
            </button>
            <button type="button" className="btn-secondary" onClick={() => onNavigate?.("updates")}>
              Research Updates
            </button>
          </div>
        </div>
      )}

      {/* Confirmation View */}
      {confirmation && view === "contribute" && (
        <div className="card" style={{ borderColor: "var(--ok-border)", background: "var(--ok-soft)" }}>
          <h3 style={{ color: "var(--ok)", marginTop: 0 }}>Submission received</h3>
          <p style={{ fontSize: "0.94rem", color: "var(--text)" }}>
            {confirmation.message}{confirmation.uploadNote}
          </p>
          <div className="grid-2" style={{ gap: 12, marginTop: 12 }}>
            <div className="subcard">
              <div className="label-sm">Reference number</div>
              <div style={{ fontWeight: 700, fontSize: "1.05rem", color: "var(--text)" }}>{confirmation.reference_code}</div>
            </div>
            <div className="subcard">
              <div className="label-sm">Private tracking token (save this!)</div>
              <div style={{ fontWeight: 600, fontSize: "0.86rem", wordBreak: "break-all", color: "var(--text)" }}>{confirmation.tracking_token}</div>
            </div>
          </div>
          <p className="muted-footnote" style={{ marginTop: 10 }}>
            Pending submissions are never published automatically and do not alter research records until reviewed and approved.
          </p>
          <div style={{ display: "flex", gap: 10, flexWrap: "wrap", marginTop: 12 }}>
            <button type="button" className="btn" onClick={() => setView("track")}>Track this submission</button>
            <button type="button" className="btn-secondary" onClick={() => { resetForm(); setCategory(""); }}>Submit another</button>
          </div>
        </div>
      )}

      {/* Track Status View */}
      {view === "track" && (
        <div style={{ display: "flex", flexDirection: "column", gap: 16 }}>
          <div className="card" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>{authUser ? "Your contributions" : "Track with Google"}</h3>
            <p className="muted-meta" style={{ marginTop: 0 }}>
              {authUser
                ? "All contributions linked to your Google account appear below. Your email is kept private and never published."
                : "Sign in with Google to view all contributions linked to your account in one place. Your email is kept private and never published."}
            </p>
            <GoogleSignInBar
              authConfig={authConfig}
              authUser={authUser}
              onSignedIn={onSignedIn}
              onSignOut={onSignOut}
              compact
            />
            {myErr && <div className="banner-err" style={{ marginTop: 12, marginBottom: 0 }}>{myErr}</div>}
            {myMsg && <div className="banner-info" style={{ marginTop: 12, marginBottom: 0 }}>{myMsg}</div>}
            {authUser && (
              <div style={{ marginTop: 14 }}>
                {myLoading ? (
                  <p className="muted-meta" style={{ margin: 0 }}>Loading your contributions...</p>
                ) : myItems.length === 0 ? (
                  <p className="muted-meta" style={{ margin: 0 }}>
                    No contributions are linked to this Google account yet. Submit one while signed in to track it automatically here.
                  </p>
                ) : (
                  <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
                    {myItems.map((it) => (
                      <div key={it.reference_code} className="subcard">
                        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                          <strong>{it.reference_code}</strong>
                          <span className="pe-pill pe-pill-info">{STATUS_LABELS[it.status] || it.status}</span>
                        </div>
                        <p className="muted-meta" style={{ marginTop: 6, marginBottom: 0 }}>
                          Type: <strong>{String(it.category || "").replace("_", " ")}</strong>
                          {it.facility_name ? ` · Facility: ${it.facility_name}` : ""}
                          {it.parameter_key ? ` · Parameter: ${it.parameter_key.replace(/_/g, " ")}` : ""}
                        </p>
                        {Array.isArray(it.history) && it.history.length > 0 && (
                          <ul style={{ margin: "8px 0 0", paddingLeft: 18, fontSize: "0.82rem", color: "var(--text-secondary)" }}>
                            {it.history.map((h, i) => (
                              <li key={i}>{STATUS_LABELS[h.new_status] || h.new_status} · {h.changed_at}</li>
                            ))}
                          </ul>
                        )}
                        {it.recognition_consent && (
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ marginTop: 10, fontSize: "0.8rem" }}
                            onClick={() => handleWithdrawMyConsent(it.reference_code)}
                          >
                            Withdraw public recognition consent
                          </button>
                        )}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          <div className="card" style={{ marginBottom: 0 }}>
            <h3 style={{ marginTop: 0 }}>Track with reference number</h3>
            <p className="muted-meta">Enter the reference number and private tracking token you received when submitting.</p>
            <form onSubmit={handleTrack} style={{ display: "grid", gridTemplateColumns: "1fr 1fr auto", gap: 10, alignItems: "end", marginTop: 12 }}>
              <label className="calc-lbl">Reference number
                <input className="input" value={trackRef} onChange={(e) => setTrackRef(e.target.value)} placeholder="CR-2026-XXXXXX" required />
              </label>
              <label className="calc-lbl">Tracking token
                <input className="input" value={trackTok} onChange={(e) => setTrackTok(e.target.value)} placeholder="Paste private token" required />
              </label>
              <button type="submit" className="btn">Check status</button>
            </form>
            {trackErr && <div className="banner-err" style={{ marginTop: 12, marginBottom: 0 }}>{trackErr}</div>}
            {trackMsg && <div className="banner-info" style={{ marginTop: 12, marginBottom: 0 }}>{trackMsg}</div>}
            {trackRes && (
              <div className="subcard" style={{ marginTop: 14 }}>
                <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
                  <strong>{trackRes.reference_code}</strong>
                  <span className="pe-pill pe-pill-info">{STATUS_LABELS[trackRes.status] || trackRes.status}</span>
                </div>
                <p className="muted-meta" style={{ marginTop: 8 }}>
                  Type: <strong>{trackRes.category.replace("_", " ")}</strong>
                  {trackRes.facility_name ? ` • Facility: ${trackRes.facility_name}` : ""}
                  {trackRes.parameter_key ? ` • Parameter: ${trackRes.parameter_key.replace(/_/g, " ")}` : ""}
                </p>
                <div style={{ fontSize: "0.82rem", color: "var(--text-secondary)", marginTop: 8 }}>
                  <strong>Status history:</strong>
                  <ul style={{ margin: "4px 0 0", paddingLeft: 18 }}>
                    {(trackRes.history || []).map((h, i) => (
                      <li key={i}>{STATUS_LABELS[h.new_status] || h.new_status} · {h.changed_at}</li>
                    ))}
                  </ul>
                </div>
                {trackRes.recognition_consent && (
                  <button type="button" className="btn-secondary" style={{ marginTop: 12, fontSize: "0.8rem" }} onClick={handleWithdrawConsent}>
                    Withdraw public recognition consent
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      )}

      {/* Contribution Categories (progressive disclosure) */}
      {view === "contribute" && !confirmation && (
        <>
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(240px, 1fr))", gap: 14 }}>
            {CATEGORIES.map((c) => {
              const active = category === c.id;
              return (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => { setCategory(c.id); setError(""); }}
                  className="card"
                  style={{
                    marginBottom: 0,
                    textAlign: "left",
                    cursor: "pointer",
                    borderColor: active ? "var(--accent)" : "var(--border-subtle)",
                    background: active ? "var(--accent-soft)" : "var(--surface)",
                    transition: "border-color 0.15s ease, background 0.15s ease",
                  }}
                >
                  <div style={{ fontSize: "1.3rem", color: "var(--accent)", marginBottom: 6 }}>{c.icon}</div>
                  <div style={{ fontWeight: 650, fontSize: "1rem", color: "var(--text)", marginBottom: 4 }}>{c.title}</div>
                  <div style={{ fontSize: "0.84rem", color: "var(--text-secondary)", lineHeight: 1.45 }}>{c.desc}</div>
                </button>
              );
            })}
          </div>

          {/* Active Category Form */}
          {category && (
            <form className="card" onSubmit={handleSubmit}>
              <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 8, marginBottom: 14 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
                  <button type="button" className="btn-secondary" style={{ padding: "5px 12px", fontSize: "0.8rem" }} onClick={() => setCategory("")}>
                    ← Back
                  </button>
                  <h3 style={{ margin: 0 }}>{CATEGORIES.find((x) => x.id === category)?.title}</h3>
                </div>
              </div>

              {/* Honeypot anti-spam (hidden from real visitors) */}
              <div style={{ position: "absolute", left: "-9999px" }} aria-hidden="true">
                <input tabIndex={-1} value={honeypot} onChange={(e) => setHoneypot(e.target.value)} autoComplete="off" />
              </div>

              {/* Correction / Missing Data */}
              {(category === "correction" || category === "missing_data") && (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                  {category === "missing_data" && (
                    <div className="banner-info" style={{ marginBottom: 0 }}>
                      Actual metered measurements and design specifications are different and are never mixed. Please select the exact measurement type below.
                    </div>
                  )}
                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Search data center
                      <input className="input" value={facSearch} onChange={(e) => setFacSearch(e.target.value)} placeholder="Type name, city, or company..." />
                    </label>
                    <label className="calc-lbl">Select data center *
                      <select className="input" value={selectedFacId} onChange={(e) => setSelectedFacId(e.target.value)} required>
                        <option value="">Choose a facility</option>
                        {snapshot?.found && !facOptions.some((o) => o.canonical_entity_id === snapshot.canonical_entity_id) && (
                          <option value={snapshot.canonical_entity_id}>{snapshot.entity_name} ({snapshot.state_ut})</option>
                        )}
                        {facOptions.map((o) => (
                          <option key={o.canonical_entity_id} value={o.canonical_entity_id}>
                            {o.entity_name} ({o.state_ut})
                          </option>
                        ))}
                      </select>
                    </label>
                  </div>

                  {snapshot?.found && (
                    <div className="subcard" style={{ fontSize: "0.84rem" }}>
                      <strong>Current value on file:</strong>{" "}
                      {snapshot.existing_value ? (
                        <span>{snapshot.existing_value} {snapshot.existing_unit || ""}</span>
                      ) : (
                        <span className="text-unavail">Not currently available</span>
                      )}
                      {snapshot.existing_source && (
                        <span className="muted-footnote" style={{ display: "block", marginTop: 4 }}>
                          Facility: {snapshot.entity_name} ({snapshot.district ? `${snapshot.district}, ` : ""}{snapshot.state_ut})
                        </span>
                      )}
                    </div>
                  )}

                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Parameter *
                      <select className="input" value={paramKey} onChange={(e) => setParamKey(e.target.value)}>
                        {PARAMETER_OPTIONS.map(([k, lbl]) => <option key={k} value={k}>{lbl}</option>)}
                      </select>
                    </label>
                    <label className="calc-lbl">What does this value represent? *
                      <select className="input" value={boundary} onChange={(e) => setBoundary(e.target.value)}>
                        {BOUNDARY_OPTIONS.map(([k, lbl]) => <option key={k} value={k}>{lbl}</option>)}
                      </select>
                    </label>
                    <label className="calc-lbl">{category === "correction" ? "Proposed corrected value *" : "Reported value *"}
                      <input className="input" value={proposedValue} onChange={(e) => setProposedValue(e.target.value)} placeholder="e.g. 24" required />
                    </label>
                    <label className="calc-lbl">Unit
                      <input className="input" value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="e.g. MW, MWh/year, ML/year" />
                    </label>
                    <label className="calc-lbl">Reporting year / period
                      <input className="input" value={period} onChange={(e) => setPeriod(e.target.value)} placeholder="e.g. FY 2024–25" />
                    </label>
                    <label className="calc-lbl">Page or section in source (optional)
                      <input className="input" value={pageSection} onChange={(e) => setPageSection(e.target.value)} placeholder="e.g. Page 14, Table 2" />
                    </label>
                  </div>
                </div>
              )}

              {/* New Data Center */}
              {category === "new_facility" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Facility name *
                      <input className="input" value={newName} onChange={(e) => setNewName(e.target.value)} onBlur={runDuplicateCheck} required />
                    </label>
                    <label className="calc-lbl">Operator
                      <input className="input" value={newOperator} onChange={(e) => setNewOperator(e.target.value)} onBlur={runDuplicateCheck} />
                    </label>
                    <label className="calc-lbl">Parent company (if known)
                      <input className="input" value={newParent} onChange={(e) => setNewParent(e.target.value)} />
                    </label>
                    <label className="calc-lbl">Facility category
                      <select className="input" value={newFacCat} onChange={(e) => setNewFacCat(e.target.value)}>
                        <option>Commercial colocation</option>
                        <option>Hyperscale</option>
                        <option>Government / public sector</option>
                        <option>Enterprise / captive</option>
                        <option>Academic / research HPC</option>
                      </select>
                    </label>
                    <label className="calc-lbl">Operating status
                      <select className="input" value={newStatus} onChange={(e) => setNewStatus(e.target.value)}>
                        <option>Operating</option>
                        <option>Under construction</option>
                        <option>Announced / planned</option>
                      </select>
                    </label>
                    <label className="calc-lbl">State / UT *
                      <input className="input" value={newState} onChange={(e) => setNewState(e.target.value)} onBlur={runDuplicateCheck} required />
                    </label>
                    <label className="calc-lbl">District
                      <input className="input" value={newDistrict} onChange={(e) => setNewDistrict(e.target.value)} />
                    </label>
                    <label className="calc-lbl">City / locality
                      <input className="input" value={newCity} onChange={(e) => setNewCity(e.target.value)} />
                    </label>
                    <label className="calc-lbl">Publicly available address (optional)
                      <input className="input" value={newAddress} onChange={(e) => setNewAddress(e.target.value)} placeholder="Do not submit sensitive coordinates" />
                    </label>
                    <label className="calc-lbl">Commissioning info (optional)
                      <input className="input" value={newCommission} onChange={(e) => setNewCommission(e.target.value)} placeholder="e.g. Q3 2025" />
                    </label>
                  </div>
                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Available capacity (optional)
                      <input className="input" value={proposedValue} onChange={(e) => setProposedValue(e.target.value)} placeholder="e.g. 30" />
                    </label>
                    <label className="calc-lbl">Unit
                      <input className="input" value={unit} onChange={(e) => setUnit(e.target.value)} placeholder="MW" />
                    </label>
                  </div>
                  {dupWarning.length > 0 && (
                    <div className="banner-warn" style={{ marginBottom: 0 }}>
                      <strong>Possible existing matches found:</strong> We already track similar facilities. Please check whether this is a duplicate before submitting:
                      <ul style={{ margin: "6px 0 0", paddingLeft: 18 }}>
                        {dupWarning.map((m) => (
                          <li key={m.canonical_entity_id}>
                            <strong>{m.entity_name}</strong> ({m.operator || "Unknown operator"}, {m.state_ut})
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              )}

              {/* Feature Suggestion */}
              {category === "feature" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Category
                      <select className="input" value={featCat} onChange={(e) => setFeatCat(e.target.value)}>
                        {FEATURE_CATS.map((fc) => <option key={fc}>{fc}</option>)}
                      </select>
                    </label>
                    <label className="calc-lbl">Short title *
                      <input className="input" value={featTitle} onChange={(e) => setFeatTitle(e.target.value)} placeholder="e.g. Export comparison as PDF" required />
                    </label>
                  </div>
                  <label className="calc-lbl">Why would this feature be useful?
                    <textarea className="input" rows={2} value={featUseful} onChange={(e) => setFeatUseful(e.target.value)} />
                  </label>
                </div>
              )}

              {/* Problem Report */}
              {category === "problem" && (
                <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                  <label className="calc-lbl">Problem category
                    <select className="input" value={probCat} onChange={(e) => setProbCat(e.target.value)}>
                      {PROBLEM_CATS.map((pc) => <option key={pc}>{pc}</option>)}
                    </select>
                  </label>
                  <div className="grid-2" style={{ gap: 12 }}>
                    <label className="calc-lbl">Expected behavior
                      <textarea className="input" rows={2} value={probExpected} onChange={(e) => setProbExpected(e.target.value)} />
                    </label>
                    <label className="calc-lbl">Actual behavior
                      <textarea className="input" rows={2} value={probActual} onChange={(e) => setProbActual(e.target.value)} />
                    </label>
                  </div>
                  {probCat === "Incorrect mathematical results" && (
                    <label className="calc-lbl">Calculation inputs used (optional)
                      <textarea className="input" rows={2} value={calcInputsText} onChange={(e) => setCalcInputsText(e.target.value)} placeholder="e.g. 50 MW, 65% load, PUE 1.50, expected 427,050 MWh/yr" />
                    </label>
                  )}
                  {probCat === "Incorrect AI responses" && (
                    <div className="grid-2" style={{ gap: 12 }}>
                      <label className="calc-lbl">Question you asked (optional)
                        <textarea className="input" rows={2} value={aiQ} onChange={(e) => setAiQ(e.target.value)} />
                      </label>
                      <label className="calc-lbl">Answer returned (optional)
                        <textarea className="input" rows={2} value={aiA} onChange={(e) => setAiA(e.target.value)} />
                      </label>
                    </div>
                  )}
                </div>
              )}

              {/* Explanation & Sources */}
              <div style={{ display: "flex", flexDirection: "column", gap: 12, marginBottom: 16 }}>
                <label className="calc-lbl">{category === "feature" ? "Description *" : "Explanation / details *"}
                  <textarea className="input" rows={3} value={explanation} onChange={(e) => setExplanation(e.target.value)} placeholder="Share clear details so our reviewers can verify accurately." required />
                </label>

                <div className="grid-2" style={{ gap: 12 }}>
                  <label className="calc-lbl">Supporting source link {isFactual ? "*" : "(optional)"}
                    <input className="input" type="url" value={sourceUrl} onChange={(e) => setSourceUrl(e.target.value)} placeholder="https://..." required={isFactual} />
                  </label>
                  <label className="calc-lbl">Additional source link (optional)
                    <input className="input" type="url" value={extraUrl} onChange={(e) => setExtraUrl(e.target.value)} placeholder="https://..." />
                  </label>
                </div>

                <label className="calc-lbl">Supporting document or screenshot (optional: PDF, PNG, JPG, WebP up to 5 MB)
                  <input className="input" type="file" accept=".pdf,.png,.jpg,.jpeg,.webp" onChange={(e) => setFile(e.target.files?.[0] || null)} />
                </label>
              </div>

              {/* Optional Contributor Identity */}
              <div className="subcard" style={{ marginBottom: 16 }}>
                <h4 style={{ marginTop: 0 }}>About you (optional)</h4>
                <div style={{ marginBottom: 12 }}>
                  <GoogleSignInBar
                    authConfig={authConfig}
                    authUser={authUser}
                    onSignedIn={onSignedIn}
                    onSignOut={onSignOut}
                    compact
                  />
                  {authUser && (
                    <p className="muted-footnote" style={{ marginTop: 6, marginBottom: 0 }}>
                      This submission will be linked to your Google account so you can track it under Track Status anytime.
                    </p>
                  )}
                </div>
                <label className="checkbox-label" style={{ marginBottom: 10 }}>
                  <input type="checkbox" checked={isAnonymous} onChange={(e) => { setIsAnonymous(e.target.checked); if (e.target.checked) setConsent(false); }} />
                  Submit anonymously
                </label>

                {!isAnonymous && (
                  <div className="grid-2" style={{ gap: 10 }}>
                    <label className="calc-lbl">Name or display name
                      <input className="input" value={displayName} onChange={(e) => setDisplayName(e.target.value)} placeholder="Optional" />
                    </label>
                    <label className="calc-lbl">Organization (self-reported)
                      <input className="input" value={org} onChange={(e) => setOrg(e.target.value)} placeholder="Optional" />
                    </label>
                    <label className="calc-lbl">Contact email (private, never published)
                      <input className="input" type="email" value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Optional" />
                    </label>
                    <label className="calc-lbl">Public profile link (optional)
                      <input className="input" type="url" value={profileUrl} onChange={(e) => setProfileUrl(e.target.value)} placeholder="https://..." />
                    </label>
                  </div>
                )}

                {!isAnonymous && (
                  <label className="checkbox-label" style={{ marginTop: 12 }}>
                    <input type="checkbox" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
                    <span>I would like to be publicly recognized if my contribution is accepted.</span>
                  </label>
                )}
              </div>

              {error && <div className="banner-err">{error}</div>}

              <div style={{ display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
                <button type="submit" className="btn" disabled={submitting}>
                  {submitting ? "Submitting…" : "Submit for review"}
                </button>
                <span className="muted-footnote" style={{ margin: 0 }}>
                  Reviewed before publication. Never modifies live research automatically.
                </span>
              </div>
            </form>
          )}
        </>
      )}

      {/* Privacy Notice */}
      <div className="subcard" style={{ fontSize: "0.78rem", color: "var(--text-muted)", lineHeight: 1.5 }}>
        <strong style={{ color: "var(--text)" }}>Privacy notice:</strong> Contribution details are collected only to verify research accuracy and website feedback. Contact emails are optional and never published publicly. Public recognition is opt-in and can be withdrawn anytime using your tracking token. Do not upload confidential operator documents, security settings, or sensitive infrastructure coordinates.
      </div>
    </div>
  );
}
