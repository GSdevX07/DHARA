import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import katex from "katex";
import "katex/dist/katex.min.css";
import {
  SUPPORTED_LANGUAGES,
  detectSpeechCapabilities,
  pickVoicesForLang,
  toSpokenText,
} from "../utils/voiceSpeech.js";

const SUGGESTED_PROMPTS = [
  {
    id: "nearby",
    label: "Find data centers near me",
    query: "Find data centers near me",
  },
  {
    id: "electricity",
    label: "Calculate electricity requirements",
    query: "How much electricity would a 50 MW data center require at 65% load and PUE 1.50?",
  },
  {
    id: "groundwater",
    label: "Explore groundwater conditions",
    query: "What are the groundwater conditions in Chennai?",
  },
];

/* Minimal crisp SVG icons (no external icon dependency needed) */
const BotBadgeIcon = () => (
  <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="4" y="8" width="16" height="11" rx="3" />
    <path d="M12 4v4" />
    <circle cx="9.5" cy="13.5" r="1" fill="currentColor" stroke="none" />
    <circle cx="14.5" cy="13.5" r="1" fill="currentColor" stroke="none" />
    <path d="M9.5 16.5h5" />
  </svg>
);

const ChatBubbleIcon = () => (
  <svg width="34" height="34" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z" />
  </svg>
);

const NewChatIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 20h9" />
    <path d="M16.5 3.5a2.12 2.12 0 1 1 3 3L7 19l-4 1 1-4Z" />
  </svg>
);

const SettingsIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <circle cx="12" cy="12" r="3" />
    <path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33H9a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82V9c.26.604.852.997 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1Z" />
  </svg>
);

const MicIcon = () => (
  <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <rect x="9" y="3" width="6" height="11" rx="3" />
    <path d="M5 11a7 7 0 0 0 14 0" />
    <path d="M12 18v3" />
  </svg>
);

const SendArrowIcon = () => (
  <svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2.3" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M12 19V5" />
    <path d="m5 12 7-7 7 7" />
  </svg>
);

const SpeakerIcon = () => (
  <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" />
    <path d="M15.54 8.46a5 5 0 0 1 0 7.07" />
    <path d="M19.07 4.93a10 10 0 0 1 0 14.14" />
  </svg>
);

const PauseIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="6" y="5" width="4" height="14" rx="1" />
    <rect x="14" y="5" width="4" height="14" rx="1" />
  </svg>
);

const PlayIcon = () => (
  <svg width="14" height="14" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <polygon points="6 4 20 12 6 20 6 4" />
  </svg>
);

const StopIcon = () => (
  <svg width="13" height="13" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true">
    <rect x="5" y="5" width="14" height="14" rx="2" />
  </svg>
);

function renderMathHtml(expr, displayMode) {
  try {
    return katex.renderToString(expr.trim(), {
      displayMode,
      throwOnError: false,
      trust: false,
      strict: false,
    });
  } catch {
    return null;
  }
}

function renderInlineWithBreaks(text, keyPrefix = "") {
  const segs = String(text || "").split(/<br\s*\/?>/gi);
  if (segs.length === 1) return renderInline(text, keyPrefix);
  return segs.map((seg, si) => (
    <React.Fragment key={`${keyPrefix}-br-${si}`}>
      {si > 0 && <br />}
      {renderInline(seg, `${keyPrefix}-s${si}`)}
    </React.Fragment>
  ));
}

function renderInline(text, keyPrefix = "") {
  const parts = [];
  const tokenRe = /(\$\$[^$]+\$\$|\$(?!\s)(?:\\.|[^$\\])+(?<!\s)\$|\*\*[^*]+\*\*|`[^`]+`|\[[^\]]+\]\(https?:\/\/[^)\s]+\)|\*[^*\n]+\*)/g;
  let last = 0;
  let m;
  let idx = 0;
  while ((m = tokenRe.exec(text)) !== null) {
    if (m.index > last) parts.push(text.slice(last, m.index));
    const tok = m[0];
    const key = `${keyPrefix}-${idx++}`;
    if (tok.startsWith("$$") && tok.endsWith("$$")) {
      const html = renderMathHtml(tok.slice(2, -2), true);
      parts.push(html ? <div key={key} className="ai-math-block" dangerouslySetInnerHTML={{ __html: html }} /> : tok);
    } else if (tok.startsWith("$") && tok.endsWith("$") && tok.length > 2) {
      const inner = tok.slice(1, -1);
      if (/^\d[\d,.\s]*$/.test(inner)) {
        parts.push(tok);
      } else {
        const html = renderMathHtml(inner, false);
        parts.push(html ? <span key={key} dangerouslySetInnerHTML={{ __html: html }} /> : tok);
      }
    } else if (tok.startsWith("**") && tok.endsWith("**")) {
      parts.push(<strong key={key}>{renderInline(tok.slice(2, -2), `${key}-b`)}</strong>);
    } else if (tok.startsWith("`") && tok.endsWith("`")) {
      parts.push(<code key={key} className="ai-inline-code">{tok.slice(1, -1)}</code>);
    } else if (tok.startsWith("[")) {
      const lm = /^\[([^\]]+)\]\((https?:\/\/[^)\s]+)\)$/.exec(tok);
      if (lm) {
        parts.push(
          <a key={key} href={lm[2]} target="_blank" rel="noreferrer" className="ai-link">
            {lm[1]}
          </a>
        );
      } else {
        parts.push(tok);
      }
    } else if (tok.startsWith("*") && tok.endsWith("*")) {
      parts.push(<em key={key}>{tok.slice(1, -1)}</em>);
    }
    last = m.index + tok.length;
  }
  if (last < text.length) parts.push(text.slice(last));
  return parts;
}

function SafeMarkdown({ text }) {
  const lines = String(text || "").split("\n");
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const trimmed = lines[i].trim();
    if (!trimmed) { i += 1; continue; }
    if (trimmed.startsWith("$$")) {
      if (trimmed.endsWith("$$") && trimmed.length > 4) {
        const html = renderMathHtml(trimmed.slice(2, -2), true);
        blocks.push(html ? <div key={`eq-${i}`} className="ai-math-block" dangerouslySetInnerHTML={{ __html: html }} /> : <p key={`eq-${i}`}>{trimmed}</p>);
        i += 1;
        continue;
      }
      const eqLines = [trimmed.slice(2)];
      i += 1;
      while (i < lines.length && !lines[i].trim().endsWith("$$")) { eqLines.push(lines[i]); i += 1; }
      if (i < lines.length) { eqLines.push(lines[i].trim().slice(0, -2)); i += 1; }
      const html = renderMathHtml(eqLines.join("\n"), true);
      blocks.push(html ? <div key={`eqm-${i}`} className="ai-math-block" dangerouslySetInnerHTML={{ __html: html }} /> : <pre key={`eqm-${i}`}>{eqLines.join("\n")}</pre>);
      continue;
    }
    if (trimmed.startsWith("|") && i + 1 < lines.length && /^\|[\s:|-]+\|/.test(lines[i + 1].trim())) {
      const header = trimmed.split("|").slice(1, -1).map((s) => s.trim());
      i += 2;
      const rows = [];
      while (i < lines.length && lines[i].trim().startsWith("|")) {
        rows.push(lines[i].trim().split("|").slice(1, -1).map((s) => s.trim()));
        i += 1;
      }
      blocks.push(
        <div key={`tbl-${i}`} className="ai-table-wrap">
          <table className="ai-table">
            <thead>
              <tr>
                {header.map((h, hi) => <th key={hi}>{renderInlineWithBreaks(h, `th-${i}-${hi}`)}</th>)}
              </tr>
            </thead>
            <tbody>
              {rows.map((r, ri) => (
                <tr key={ri}>
                  {r.map((c, ci) => <td key={ci}>{renderInlineWithBreaks(c, `td-${i}-${ri}-${ci}`)}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      );
      continue;
    }
    if (/^(?:---+|\*\*\*+|___+)$/.test(trimmed)) {
      blocks.push(<hr key={`hr-${i}`} className="ai-md-hr" />);
      i += 1;
      continue;
    }
    if (/^#{1,4}\s+/.test(trimmed)) {
      blocks.push(<div key={`h-${i}`} className="ai-md-heading">{renderInlineWithBreaks(trimmed.replace(/^#{1,4}\s+/, ""), `h-${i}`)}</div>);
      i += 1;
      continue;
    }
    if (/^[-*•]\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^[-*•]\s+/.test(lines[i].trim())) { items.push(lines[i].trim().replace(/^[-*•]\s+/, "")); i += 1; }
      blocks.push(<ul key={`ul-${i}`} className="ai-md-list">{items.map((it, ii) => <li key={ii}>{renderInlineWithBreaks(it, `li-${i}-${ii}`)}</li>)}</ul>);
      continue;
    }
    if (/^\d+\.\s+/.test(trimmed)) {
      const items = [];
      while (i < lines.length && /^\d+\.\s+/.test(lines[i].trim())) { items.push(lines[i].trim().replace(/^\d+\.\s+/, "")); i += 1; }
      blocks.push(<ol key={`ol-${i}`} className="ai-md-list">{items.map((it, ii) => <li key={ii}>{renderInlineWithBreaks(it, `oli-${i}-${ii}`)}</li>)}</ol>);
      continue;
    }
    blocks.push(<p key={`p-${i}`} className="ai-md-p">{renderInlineWithBreaks(trimmed, `p-${i}`)}</p>);
    i += 1;
  }
  return <div className="ai-md">{blocks}</div>;
}

const CHAT_STORAGE_KEY = "ai_research_chat_history_v1";

function loadSavedMessages() {
  if (typeof window === "undefined") return [];
  try {
    const raw = window.localStorage.getItem(CHAT_STORAGE_KEY);
    if (!raw) return [];
    const parsed = JSON.parse(raw);
    return Array.isArray(parsed) ? parsed.slice(-40) : [];
  } catch {
    return [];
  }
}

function fmtCalcNum(v, digits = 0) {
  const n = Number(v);
  if (!Number.isFinite(n)) return null;
  return n.toLocaleString(undefined, { maximumFractionDigits: digits });
}

function CalculationDetailsView({ calc }) {
  if (!calc || typeof calc !== "object") return null;
  const inputs = calc.inputs_used || {};
  const m1 = calc.m1_capacity?.result;
  const m2 = calc.m2_electricity?.result;
  const m2Ref = calc.m2_conventional_reference;
  const m3 = calc.m3_pue?.result;
  const m4 = calc.m4_water?.result;
  const m5 = calc.m5_indirect_water;
  const m6 = calc.m6_carbon;
  const m7 = calc.m7_groundwater;
  const m8 = calc.m8_future_demand;

  const isHypothetical = calc.classification === "HYPOTHETICAL_SCENARIO";
  const isInsufficient = calc.classification === "INSUFFICIENT_DATA";

  return (
    <div className="ai-calc-plain">
      {isInsufficient && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">More information needed</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            {calc.message || calc.error || "Insufficient input data to calculate a reliable estimate."}
          </p>
        </div>
      )}

      {!isInsufficient && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Scenario inputs used</div>
          <ul className="ai-calc-rows">
            {inputs.it_mw != null && <li><strong>IT capacity:</strong> {fmtCalcNum(inputs.it_mw, 2)} MW</li>}
            {inputs.load_factor != null && <li><strong>Average load factor:</strong> {fmtCalcNum(Number(inputs.load_factor) * 100, 1)}%</li>}
            {inputs.pue != null && <li><strong>Cooling efficiency (PUE):</strong> {fmtCalcNum(inputs.pue, 2)}</li>}
            {inputs.hours != null && <li><strong>Operating hours:</strong> {fmtCalcNum(inputs.hours)} hours per year</li>}
            {inputs.city_hub && <li><strong>Weather reference city:</strong> {inputs.city_hub}</li>}
            {inputs.state_ut && <li><strong>Grid region:</strong> {inputs.state_ut}</li>}
            {inputs.cooling_mode && <li><strong>Cooling method:</strong> {String(inputs.cooling_mode).replace(/_/g, " ")}</li>}
            {inputs.planned_it_mw > 0 && <li><strong>Planned future capacity:</strong> {fmtCalcNum(inputs.planned_it_mw, 2)} MW</li>}
          </ul>
        </div>
      )}

      {m1 && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Estimated IT capacity range</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            Between <strong>{fmtCalcNum(m1.low_mw, 2)} MW</strong> and <strong>{fmtCalcNum(m1.high_mw, 2)} MW</strong> based on the provided building details.
          </p>
        </div>
      )}

      {m2 && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Annual electricity use</div>
          <ul className="ai-calc-rows">
            {m2.it_energy_mwh != null && <li><strong>IT equipment electricity:</strong> {fmtCalcNum(m2.it_energy_mwh)} MWh/year</li>}
            {m2.facility_electricity_mwh != null && <li><strong>Total facility electricity:</strong> {fmtCalcNum(m2.facility_electricity_mwh)} MWh/year</li>}
            {m2.low_mwh != null && m2.high_mwh != null && (
              <li><strong>Estimated range across part-load models:</strong> {fmtCalcNum(m2.low_mwh)} to {fmtCalcNum(m2.high_mwh)} MWh/year</li>
            )}
            {m2Ref?.by_load_factor_mwh_yr && (
              <li>
                <strong>Fixed-efficiency comparison:</strong> 50% load = {fmtCalcNum(m2Ref.by_load_factor_mwh_yr["50_pct"])} MWh/yr, 65% load = {fmtCalcNum(m2Ref.by_load_factor_mwh_yr["65_pct"])} MWh/yr, 80% load = {fmtCalcNum(m2Ref.by_load_factor_mwh_yr["80_pct"])} MWh/yr, 100% load = {fmtCalcNum(m2Ref.by_load_factor_mwh_yr["100_pct"])} MWh/yr.
              </li>
            )}
          </ul>
          {m2Ref?.envelope_explanation && (
            <p style={{ margin: "6px 0 0", fontSize: "0.76rem", color: "var(--text-muted)" }}>
              Note: Fixed-efficiency values multiply IT capacity, load factor, PUE, and hours directly. Variable part-load ranges account for extra cooling and electrical overhead at partial loads.
            </p>
          )}
        </div>
      )}

      {m3 && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Weather-adjusted efficiency (PUE)</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            Estimated average PUE of <strong>{fmtCalcNum(m3.climate_adjusted_pue, 2)}</strong>
            {m3.low_pue != null && m3.high_pue != null ? ` (range ${fmtCalcNum(m3.low_pue, 2)} to ${fmtCalcNum(m3.high_pue, 2)})` : ""} using local weather conditions.
          </p>
        </div>
      )}

      {m4 && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">On-site cooling water</div>
          <ul className="ai-calc-rows">
            {m4.total_consumption_ml_yr != null && <li><strong>Annual water consumed on-site:</strong> {fmtCalcNum(m4.total_consumption_ml_yr, 2)} million liters/year</li>}
            {m4.total_withdrawal_ml_yr != null && <li><strong>Fresh water withdrawn:</strong> {fmtCalcNum(m4.total_withdrawal_ml_yr, 2)} million liters/year</li>}
            {m4.wue_l_per_kwh != null && <li><strong>Water usage effectiveness (WUE):</strong> {fmtCalcNum(m4.wue_l_per_kwh, 2)} L/kWh</li>}
          </ul>
        </div>
      )}

      {m5?.indirect_water_consumption_ml_yr != null && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Water used to generate grid electricity</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            Approximately <strong>{fmtCalcNum(m5.indirect_water_consumption_ml_yr, 2)} million liters/year</strong> consumed
            {m5.indirect_water_withdrawal_ml_yr != null ? ` (${fmtCalcNum(m5.indirect_water_withdrawal_ml_yr, 2)} million liters/year withdrawn)` : ""}, kept separate from on-site cooling water so nothing is counted twice.
          </p>
        </div>
      )}

      {m6 && (m6.scope2_tonnes_co2_yr != null || m6.message) && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Electricity carbon emissions</div>
          {m6.scope2_tonnes_co2_yr != null ? (
            <ul className="ai-calc-rows">
              <li><strong>Location-based emissions:</strong> {fmtCalcNum(m6.scope2_tonnes_co2_yr, 1)} tonnes CO₂/year</li>
              {m6.ef_tco2_per_mwh != null && <li><strong>Grid emission factor used:</strong> {m6.ef_tco2_per_mwh} tonnes CO₂ per MWh (official mainland India factor)</li>}
              {m6.market_based_separate_sensitivity && (
                <li>
                  <strong>Separate renewable-contract illustration:</strong> With {m6.market_based_separate_sensitivity.renewable_contract_share_pct}% renewable contracts, market-based emissions would be about {fmtCalcNum(m6.market_based_separate_sensitivity.illustrative_market_based_tco2_yr, 1)} tonnes CO₂/year. This is never subtracted from location-based grid emissions.
                </li>
              )}
            </ul>
          ) : (
            <p style={{ margin: 0, fontSize: "0.8rem" }}>{m6.message}</p>
          )}
        </div>
      )}

      {m7 && m7.additional_pct_of_extractable != null && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Local groundwater context</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            This scenario would represent about <strong>{fmtCalcNum(m7.additional_pct_of_extractable, 2)}%</strong> of the district&apos;s extractable groundwater resource (shown for context only; it does not assume groundwater is actually pumped).
          </p>
        </div>
      )}

      {m8 && m8.future_facility_electricity_mwh_yr != null && (
        <div className="ai-calc-card">
          <div className="ai-calc-card-title">Planned future demand</div>
          <p style={{ margin: 0, fontSize: "0.8rem" }}>
            Planned capacity could add approximately <strong>{fmtCalcNum(m8.future_facility_electricity_mwh_yr)} MWh/year</strong> of electricity demand if fully built and operated as assumed.
          </p>
        </div>
      )}

      {isHypothetical && (
        <p style={{ margin: "2px 0 0", fontSize: "0.74rem", color: "var(--text-muted)", fontStyle: "italic" }}>
          This is a hypothetical estimate based on the assumptions listed above, not a metered reading from a real building.
        </p>
      )}
    </div>
  );
}

export default function VoiceChatbot({ prefillQuery = "", onClearPrefill, onNavigate, onOpenFacility, onFindNearby }) {
  const [messages, setMessages] = useState(() => loadSavedMessages());
  const [input, setInput] = useState("");
  const [loading, setLoading] = useState(false);

  // Settings popover & voice preferences
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [language, setLanguage] = useState("en-IN");
  const [selectedVoiceURI, setSelectedVoiceURI] = useState("");
  const [availableVoices, setAvailableVoices] = useState([]);
  const [speechRate, setSpeechRate] = useState(1.0);
  const [autoSpeak, setAutoSpeak] = useState(false);
  const [autoSubmitVoice, setAutoSubmitVoice] = useState(true);

  // Runtime speech state
  const [listening, setListening] = useState(false);
  const [speakingState, setSpeakingState] = useState("idle"); // idle | speaking | paused
  const [activeSpokenIdx, setActiveSpokenIdx] = useState(null);
  const [voiceNotice, setVoiceNotice] = useState("");

  const recRef = useRef(null);
  const cancelRecFlagRef = useRef(false);
  const baseInputRef = useRef("");
  const lastTranscriptRef = useRef("");
  const silenceTimerRef = useRef(null);
  const autoSubmitRef = useRef(true);
  const sendMessageRef = useRef(null);
  const intentionalStopRef = useRef(false);
  const utteranceIdRef = useRef(0);
  const scrollAreaRef = useRef(null);
  const bottomRef = useRef(null);
  const inputRef = useRef(null);
  const settingsRef = useRef(null);

  useEffect(() => {
    autoSubmitRef.current = autoSubmitVoice;
  }, [autoSubmitVoice]);

  const caps = useMemo(() => detectSpeechCapabilities(), []);
  const matchingVoices = useMemo(() => pickVoicesForLang(availableVoices, language), [availableVoices, language]);
  const langVoicesWarning = useMemo(() => {
    if (!caps.hasTTS || availableVoices.length === 0) return "";
    if (matchingVoices.length === 0) {
      const lbl = SUPPORTED_LANGUAGES.find((l) => l.code === language)?.fallbackLabel || language;
      return `No native ${lbl} voice is installed in this browser. Written ${lbl} answers still work normally; audio will fall back to your system voice.`;
    }
    return "";
  }, [caps.hasTTS, availableVoices.length, matchingVoices.length, language]);

  // Close settings popover on outside click
  useEffect(() => {
    if (!settingsOpen) return undefined;
    const onDocClick = (e) => {
      if (settingsRef.current && !settingsRef.current.contains(e.target)) {
        setSettingsOpen(false);
      }
    };
    const onKey = (e) => { if (e.key === "Escape") setSettingsOpen(false); };
    document.addEventListener("mousedown", onDocClick);
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("mousedown", onDocClick);
      document.removeEventListener("keydown", onKey);
    };
  }, [settingsOpen]);

  // Prefill composer when user clicks "Ask AI" from a specific facility (never auto-sends)
  useEffect(() => {
    if (prefillQuery) {
      setInput(prefillQuery);
      inputRef.current?.focus();
      onClearPrefill?.();
    }
  }, [prefillQuery, onClearPrefill]);

  // Persist conversation history across tab switches & reloads
  useEffect(() => {
    if (typeof window === "undefined") return;
    try {
      if (messages.length === 0) window.localStorage.removeItem(CHAT_STORAGE_KEY);
      else window.localStorage.setItem(CHAT_STORAGE_KEY, JSON.stringify(messages.slice(-40)));
    } catch {
      // ignore storage quota errors
    }
  }, [messages]);

  // Scroll only the internal chat area when new messages arrive (never locks scrolling up!)
  const prevMsgCountRef = useRef(messages.length);
  useEffect(() => {
    const el = scrollAreaRef.current;
    if (!el) return;
    const grew = messages.length > prevMsgCountRef.current;
    prevMsgCountRef.current = messages.length;
    if (grew || loading) {
      requestAnimationFrame(() => {
        if (scrollAreaRef.current) {
          scrollAreaRef.current.scrollTop = scrollAreaRef.current.scrollHeight;
        }
      });
    }
  }, [messages.length, loading]);

  // Load voices & ensure clean teardown on unmount
  useEffect(() => {
    if (!caps.hasTTS) return undefined;
    const loadVoices = () => setAvailableVoices(window.speechSynthesis.getVoices() || []);
    loadVoices();
    window.speechSynthesis.onvoiceschanged = loadVoices;
    return () => {
      window.speechSynthesis.onvoiceschanged = null;
      intentionalStopRef.current = true;
      window.speechSynthesis.cancel();
    };
  }, [caps.hasTTS]);

  const clearSilenceTimer = useCallback(() => {
    if (silenceTimerRef.current) {
      clearTimeout(silenceTimerRef.current);
      silenceTimerRef.current = null;
    }
  }, []);

  const stopListening = useCallback((cancel = false) => {
    clearSilenceTimer();
    cancelRecFlagRef.current = cancel;
    if (recRef.current) {
      try {
        if (cancel) recRef.current.abort();
        else recRef.current.stop();
      } catch {
        // safe no-op
      }
      recRef.current = null;
    }
    setListening(false);
  }, [clearSilenceTimer]);

  useEffect(() => () => stopListening(true), [stopListening]);

  // Stop speech cleanly WITHOUT triggering any playback failure notice
  const stopSpeaking = useCallback(() => {
    intentionalStopRef.current = true;
    utteranceIdRef.current += 1;
    if (caps.hasTTS) {
      try { window.speechSynthesis.cancel(); } catch { /* no-op */ }
    }
    setSpeakingState("idle");
    setActiveSpokenIdx(null);
    setVoiceNotice("");
  }, [caps.hasTTS]);

  const pauseOrResumeSpeaking = useCallback(() => {
    if (!caps.hasTTS) return;
    try {
      if (speakingState === "speaking") {
        window.speechSynthesis.pause();
        setSpeakingState("paused");
      } else if (speakingState === "paused") {
        window.speechSynthesis.resume();
        setSpeakingState("speaking");
      }
    } catch {
      // safe no-op
    }
  }, [caps.hasTTS, speakingState]);

  const speakMessage = useCallback(
    (rawText, msgIdx = null) => {
      if (!caps.hasTTS) {
        setVoiceNotice("Speech playback is not available in this browser.");
        return;
      }
      const spoken = toSpokenText(rawText);
      if (!spoken) return;

      setVoiceNotice("");
      // Cancel any currently playing utterance intentionally — do NOT surface a failure warning
      intentionalStopRef.current = true;
      const myUtteranceId = utteranceIdRef.current + 1;
      utteranceIdRef.current = myUtteranceId;
      try {
        window.speechSynthesis.cancel();
      } catch {
        // safe no-op
      }

      try {
        const utter = new SpeechSynthesisUtterance(spoken);
        utter.lang = language;
        utter.rate = speechRate;
        const pool = matchingVoices.length > 0 ? matchingVoices : availableVoices;
        const chosen = pool.find((v) => v.voiceURI === selectedVoiceURI) || matchingVoices[0] || null;
        if (chosen) utter.voice = chosen;

        utter.onstart = () => {
          if (utteranceIdRef.current !== myUtteranceId) return;
          intentionalStopRef.current = false;
          setSpeakingState("speaking");
          setActiveSpokenIdx(msgIdx);
        };
        utter.onend = () => {
          if (utteranceIdRef.current !== myUtteranceId) return;
          intentionalStopRef.current = false;
          setSpeakingState("idle");
          setActiveSpokenIdx(null);
        };
        utter.onerror = (evt) => {
          const errCode = String(evt?.error || "").toLowerCase();
          // Intentionally stopping/canceling/interrupting speech is normal user behavior — NEVER show an error!
          if (
            intentionalStopRef.current ||
            utteranceIdRef.current !== myUtteranceId ||
            errCode === "canceled" ||
            errCode === "interrupted"
          ) {
            if (utteranceIdRef.current === myUtteranceId) {
              setSpeakingState("idle");
              setActiveSpokenIdx(null);
            }
            return;
          }
          setSpeakingState("idle");
          setActiveSpokenIdx(null);
          setVoiceNotice("Could not play audio in this browser. The written response remains available.");
        };

        // Reset flag right before speaking so unexpected real errors still report
        intentionalStopRef.current = false;
        setSpeakingState("speaking");
        setActiveSpokenIdx(msgIdx);
        window.speechSynthesis.speak(utter);
      } catch {
        setSpeakingState("idle");
        setActiveSpokenIdx(null);
        setVoiceNotice("Speech playback is unavailable in this browser.");
      }
    },
    [caps.hasTTS, language, speechRate, matchingVoices, availableVoices, selectedVoiceURI]
  );

  const sendMessage = useCallback(
    async (overrideQuery, viaVoice = false) => {
      const q = (overrideQuery !== undefined ? overrideQuery : input).trim();
      if (!q || loading) return;
      stopSpeaking();
      setSettingsOpen(false);

      const priorHistory = messages
        .slice(-12)
        .map((m) => ({ role: m.role === "user" ? "user" : "model", text: m.text }));

      setMessages((m) => [...m, { role: "user", text: q, viaVoice }]);
      setInput("");
      lastTranscriptRef.current = "";
      setLoading(true);
      try {
        const res = await fetch("/api/v2/chat", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            message: q,
            history: priorHistory,
            language,
            voice_mode: Boolean(viaVoice || autoSpeak),
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`);
        const botMsg = {
          role: "bot",
          text: data.answer || "No answer returned.",
          sources: data.sources || [],
          actions: data.actions || [],
          calculations: data.calculations || [],
        };
        setMessages((m) => {
          const next = [...m, botMsg];
          if (autoSpeak) {
            setTimeout(() => speakMessage(botMsg.text, next.length - 1), 60);
          }
          return next;
        });
      } catch (e) {
        setMessages((m) => [
          ...m,
          {
            role: "bot",
            text: `Unable to reach the assistant right now (${e.message}). Please try again.`,
            sources: [],
            actions: [],
            calculations: [],
          },
        ]);
      } finally {
        setLoading(false);
      }
    },
    [input, loading, messages, language, autoSpeak, speakMessage, stopSpeaking]
  );

  useEffect(() => {
    sendMessageRef.current = sendMessage;
  }, [sendMessage]);

  // Handle the 3 welcome prompts cleanly — "Find data centers near me" tries browser geolocation first
  const handleSuggestedPrompt = (promptObj) => {
    if (promptObj.id === "nearby" && typeof navigator !== "undefined" && navigator.geolocation) {
      navigator.geolocation.getCurrentPosition(
        (pos) => {
          const { latitude, longitude } = pos.coords;
          sendMessage(`Find data centers near ${latitude.toFixed(4)}, ${longitude.toFixed(4)}`, false);
        },
        () => {
          sendMessage("Find data centers near me. If you need my location, please ask which city or town to search.", false);
        },
        { timeout: 5000, maximumAge: 60000 }
      );
      return;
    }
    sendMessage(promptObj.query, false);
  };

  // Explicit user-triggered microphone recording ONLY (never auto-activates!)
  const startListening = () => {
    setVoiceNotice("");
    if (!caps.hasSTT || !caps.SpeechRec) {
      setVoiceNotice("Voice input is not supported in this browser. Please type your question or try Chrome or Edge.");
      return;
    }
    stopSpeaking();
    clearSilenceTimer();
    cancelRecFlagRef.current = false;
    baseInputRef.current = input.trim();
    lastTranscriptRef.current = input.trim();

    try {
      const rec = new caps.SpeechRec();
      rec.lang = language;
      rec.continuous = true;
      rec.interimResults = true;
      recRef.current = rec;

      rec.onstart = () => setListening(true);
      rec.onresult = (evt) => {
        // Rebuild full session transcript from index 0 so zero words are dropped or duplicated
        let finalPart = "";
        let interimPart = "";
        for (let i = 0; i < evt.results.length; i += 1) {
          const txt = (evt.results[i][0]?.transcript || "").trim();
          if (!txt) continue;
          if (evt.results[i].isFinal) finalPart += `${txt} `;
          else interimPart += `${txt} `;
        }
        const sessionText = `${finalPart}${interimPart}`.replace(/\s+/g, " ").trim();
        const combined = [baseInputRef.current, sessionText].filter(Boolean).join(" ").trim();
        if (combined) {
          lastTranscriptRef.current = combined;
          setInput(combined);
        }

        // Auto-stop after ~1.8s of silence once user has spoken (enables smooth autosend)
        clearSilenceTimer();
        if (autoSubmitRef.current && sessionText) {
          silenceTimerRef.current = setTimeout(() => {
            if (recRef.current) {
              try { recRef.current.stop(); } catch { /* safe no-op */ }
            }
          }, 1800);
        }
      };
      rec.onerror = (evt) => {
        clearSilenceTimer();
        const err = evt?.error || "unknown";
        if (err === "not-allowed" || err === "service-not-allowed") {
          setVoiceNotice("Microphone permission denied. Allow access in your browser to use voice input.");
        } else if (err === "audio-capture") {
          setVoiceNotice("No microphone detected. Please connect a microphone or type your question.");
        } else if (err === "no-speech") {
          setVoiceNotice("No speech detected. Try again or type your question.");
        } else if (err === "network") {
          setVoiceNotice("Speech recognition network error. Please type your question.");
        } else if (err !== "aborted") {
          setVoiceNotice(`Voice input stopped (${err}). You can continue typing below.`);
        }
        setListening(false);
        recRef.current = null;
      };
      rec.onend = () => {
        clearSilenceTimer();
        setListening(false);
        recRef.current = null;
        const captured = (lastTranscriptRef.current || "").trim();
        if (!cancelRecFlagRef.current && autoSubmitRef.current && captured) {
          lastTranscriptRef.current = "";
          baseInputRef.current = "";
          sendMessageRef.current?.(captured, true);
        }
      };
      rec.start();
    } catch {
      setListening(false);
      recRef.current = null;
      setVoiceNotice("Could not start the microphone. You can continue typing below.");
    }
  };

  const handleAction = (act) => {
    if (act.type === "facility_detail" && act.entity_id && onOpenFacility) { onOpenFacility(act.entity_id); return; }
    if (act.type === "nearby" && act.entity_id && onFindNearby) { onFindNearby(act.entity_id); return; }
    if (onNavigate && act.tab) onNavigate(act.tab, act.sub || "");
  };

  const handleNewConversation = () => {
    stopListening(true);
    stopSpeaking();
    setMessages([]);
    try { window.localStorage.removeItem(CHAT_STORAGE_KEY); } catch { /* ignore */ }
    setInput("");
    baseInputRef.current = "";
    lastTranscriptRef.current = "";
    setVoiceNotice("");
    setSettingsOpen(false);
    inputRef.current?.focus();
  };

  const handleKeyDown = (e) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      if (listening) stopListening(false);
      sendMessage(undefined, false);
    }
  };

  return (
    <section className="ai-shell" aria-label="AI Research Assistant">
      {/* Minimal Header */}
      <header className="ai-header">
        <div className="ai-brand">
          <div className="ai-brand-icon" aria-hidden="true">
            <BotBadgeIcon />
          </div>
          <div>
            <h2 className="ai-title">DHARA AI Research Assistant</h2>
            <p className="ai-subtitle">Explore India&apos;s data centers.</p>
          </div>
        </div>

        <div className="ai-header-actions" ref={settingsRef}>
          <button
            type="button"
            className="ai-icon-btn"
            onClick={handleNewConversation}
            title="New conversation"
            aria-label="New conversation"
          >
            <NewChatIcon />
          </button>
          <button
            type="button"
            className={`ai-icon-btn ${settingsOpen ? "active" : ""}`}
            onClick={() => setSettingsOpen((o) => !o)}
            title="Settings"
            aria-label="Settings"
            aria-expanded={settingsOpen}
          >
            <SettingsIcon />
          </button>

          {/* Compact Settings Popover */}
          {settingsOpen && (
            <div className="ai-settings-popover" role="dialog" aria-label="Voice and language settings">
              <div className="ai-settings-title">Voice &amp; Language Settings</div>

              <label className="ai-setting-field">
                <span>Language</span>
                <select
                  className="ai-setting-select"
                  value={language}
                  aria-label="Language"
                  onChange={(e) => { stopSpeaking(); setLanguage(e.target.value); setSelectedVoiceURI(""); }}
                >
                  {SUPPORTED_LANGUAGES.map((l) => (
                    <option key={l.code} value={l.code}>{l.label}</option>
                  ))}
                </select>
              </label>

              {caps.hasTTS && (
                <label className="ai-setting-field">
                  <span>Voice</span>
                  <select
                    className="ai-setting-select"
                    value={selectedVoiceURI}
                    aria-label="Voice"
                    onChange={(e) => setSelectedVoiceURI(e.target.value)}
                  >
                    <option value="">Default ({matchingVoices[0]?.name || "System"})</option>
                    {(matchingVoices.length > 0 ? matchingVoices : availableVoices).slice(0, 20).map((v) => (
                      <option key={v.voiceURI} value={v.voiceURI}>{v.name} ({v.lang})</option>
                    ))}
                  </select>
                </label>
              )}

              {langVoicesWarning && (
                <p className="ai-settings-warn">{langVoicesWarning}</p>
              )}

              <label className="ai-setting-field">
                <span>Speaking speed <strong>{speechRate.toFixed(2)}×</strong></span>
                <input
                  type="range"
                  min="0.75"
                  max="1.5"
                  step="0.05"
                  value={speechRate}
                  aria-label="Speaking speed"
                  onChange={(e) => setSpeechRate(Number(e.target.value))}
                  className="ai-setting-range"
                />
              </label>

              <label className="ai-setting-toggle">
                <input
                  type="checkbox"
                  checked={autoSpeak}
                  onChange={(e) => setAutoSpeak(e.target.checked)}
                />
                <span>Automatically speak responses</span>
              </label>

              <label className="ai-setting-toggle">
                <input
                  type="checkbox"
                  checked={autoSubmitVoice}
                  onChange={(e) => setAutoSubmitVoice(e.target.checked)}
                />
                <span>Automatically submit spoken questions</span>
              </label>

              <p className="ai-settings-privacy">
                Microphone activates only when you click the mic icon. No audio is stored. Speech recognition uses your browser&apos;s speech service; spoken replies play locally.
              </p>
            </div>
          )}
        </div>
      </header>

      {/* Single Main Scrollable Conversation Area */}
      <div className={`ai-scroll ${messages.length > 0 ? "has-messages" : ""}`} ref={scrollAreaRef}>
        {messages.length === 0 ? (
          <div className="ai-welcome">
            <div className="ai-welcome-icon"><ChatBubbleIcon /></div>
            <h3 className="ai-welcome-title">How can I help you?</h3>
            <p className="ai-welcome-sub">Ask about data centers, electricity, water or environmental sustainability.</p>
            <div className="ai-suggestions">
              {SUGGESTED_PROMPTS.map((p) => (
                <button
                  key={p.id}
                  type="button"
                  className="ai-suggestion-pill"
                  disabled={loading}
                  onClick={() => handleSuggestedPrompt(p)}
                >
                  {p.label}
                </button>
              ))}
            </div>
          </div>
        ) : (
          <div className="ai-thread">
            {messages.map((m, idx) => {
              const isActiveAudio = activeSpokenIdx === idx && speakingState !== "idle";
              return (
                <div key={idx} className={`ai-msg ${m.role === "user" ? "ai-msg-user" : "ai-msg-bot"}`}>
                  {m.role === "user" ? (
                    <div className="ai-user-bubble">{m.text}</div>
                  ) : (
                    <div className="ai-bot-content">
                      <SafeMarkdown text={m.text} />

                      {/* Minimal footer row under each assistant message */}
                      <div className="ai-msg-controls">
                        {caps.hasTTS && (
                          <>
                            <button
                              type="button"
                              className={`ai-ctrl-btn ${isActiveAudio ? "active" : ""}`}
                              onClick={() => speakMessage(m.text, idx)}
                              title={isActiveAudio ? "Replay response" : "Read aloud"}
                              aria-label={isActiveAudio ? "Replay response" : "Read aloud"}
                            >
                              <SpeakerIcon />
                            </button>

                            {isActiveAudio && (
                              <>
                                <button
                                  type="button"
                                  className="ai-ctrl-btn"
                                  onClick={pauseOrResumeSpeaking}
                                  title={speakingState === "paused" ? "Resume" : "Pause"}
                                  aria-label={speakingState === "paused" ? "Resume" : "Pause"}
                                >
                                  {speakingState === "paused" ? <PlayIcon /> : <PauseIcon />}
                                  <span>{speakingState === "paused" ? "Resume" : "Pause"}</span>
                                </button>
                                <button
                                  type="button"
                                  className="ai-ctrl-btn"
                                  onClick={stopSpeaking}
                                  title="Stop"
                                  aria-label="Stop"
                                >
                                  <StopIcon />
                                  <span>Stop</span>
                                </button>
                              </>
                            )}
                          </>
                        )}
                      </div>

                      {/* Expandable sources, calculation details, and related links */}
                      {(m.sources?.length > 0 || m.calculations?.length > 0 || m.actions?.length > 0) && (
                        <div className="ai-expandables">
                          {m.sources?.length > 0 && (
                            <details className="ai-detail">
                              <summary>Sources ({m.sources.length})</summary>
                              <ul className="ai-source-list">
                                {m.sources.map((s, si) => (
                                  <li key={si}>
                                    <a href={s.url} target="_blank" rel="noreferrer" className="ai-link">
                                      {s.title || s.url}
                                    </a>
                                  </li>
                                ))}
                              </ul>
                            </details>
                          )}

                          {m.calculations?.length > 0 && (
                            <details className="ai-detail">
                              <summary>Calculation details</summary>
                              {m.calculations.map((c, ci) => (
                                <CalculationDetailsView key={ci} calc={c} />
                              ))}
                            </details>
                          )}

                          {m.actions?.length > 0 && (
                            <details className="ai-detail">
                              <summary>Related views</summary>
                              <div className="ai-action-links">
                                {m.actions.map((act, ai) => (
                                  <button key={ai} type="button" className="ai-action-chip" onClick={() => handleAction(act)}>
                                    {act.label} ↗
                                  </button>
                                ))}
                              </div>
                            </details>
                          )}
                        </div>
                      )}
                    </div>
                  )}
                </div>
              );
            })}

            {loading && (
              <div className="ai-msg ai-msg-bot">
                <div className="ai-thinking" aria-live="polite">
                  <span className="ai-dot" />
                  <span className="ai-dot" />
                  <span className="ai-dot" />
                </div>
              </div>
            )}
            <div ref={bottomRef} />
          </div>
        )}
      </div>

      {/* Transient Inline Notice (only shown for real permission/playback issues) */}
      {voiceNotice && (
        <div className="ai-notice" role="alert">
          <span>{voiceNotice}</span>
          <button type="button" className="ai-notice-close" aria-label="Dismiss notice" onClick={() => setVoiceNotice("")}>×</button>
        </div>
      )}

      {/* Fixed Bottom Rounded Composer */}
      <div className="ai-composer-wrap">
        <div className={`ai-composer ${listening ? "listening" : ""}`}>
          <textarea
            ref={inputRef}
            className="ai-input"
            rows={1}
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={handleKeyDown}
            placeholder={listening ? "Listening…" : "Ask anything about data centers..."}
            disabled={loading}
            aria-label="Ask anything about data centers"
          />

          <div className="ai-composer-bar">
            <div className="ai-mic-group">
              {!listening ? (
                <button
                  type="button"
                  className="ai-mic-icon-btn"
                  onClick={startListening}
                  disabled={loading}
                  title="Start voice input"
                  aria-label="Start voice input"
                >
                  <MicIcon />
                </button>
              ) : (
                <div className="ai-listening-pill">
                  <span className="ai-mini-wave" aria-hidden="true"><span /><span /><span /><span /></span>
                  <span>Listening…</span>
                  <button
                    type="button"
                    className="ai-stop-rec-btn"
                    onClick={() => stopListening(false)}
                    aria-label="Stop listening"
                  >
                    Stop
                  </button>
                  <button
                    type="button"
                    className="ai-cancel-rec-btn"
                    onClick={() => { stopListening(true); baseInputRef.current = ""; lastTranscriptRef.current = ""; setInput(""); }}
                    title="Cancel recording"
                    aria-label="Cancel recording"
                  >
                    ×
                  </button>
                </div>
              )}
            </div>

            <button
              type="button"
              className="ai-send-btn"
              onClick={() => { if (listening) stopListening(false); sendMessage(undefined, false); }}
              disabled={loading || !input.trim()}
              title="Send message"
              aria-label="Send message"
            >
              <SendArrowIcon />
            </button>
          </div>
        </div>
        <p className="ai-footer-note">Answers are based on research data and scientific models.</p>
      </div>
    </section>
  );
}
