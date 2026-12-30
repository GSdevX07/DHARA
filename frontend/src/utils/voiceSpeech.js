/**
 * Phase 19 — Speech Sanitizer & Natural Mathematical Pronunciation Helper
 * Converts Markdown, LaTeX, raw URLs, and internal DB identifiers into clean,
 * natural spoken prose without modifying the displayed written answer.
 */

export const SUPPORTED_LANGUAGES = [
  { code: "en-IN", short: "en", label: "English (India)", fallbackLabel: "English" },
  { code: "en-US", short: "en", label: "English (US)", fallbackLabel: "English" },
  { code: "te-IN", short: "te", label: "Telugu (తెలుగు)", fallbackLabel: "Telugu" },
  { code: "hi-IN", short: "hi", label: "Hindi (हिन्दी)", fallbackLabel: "Hindi" },
];

export function latexToSpoken(expr) {
  let s = String(expr || "").trim();
  s = s.replace(/\\text\{([^}]*)\}/g, "$1");
  s = s.replace(/\\mathrm\{([^}]*)\}/g, "$1");
  s = s.replace(/\\frac\{([^}]*)\}\{([^}]*)\}/g, "$1 divided by $2");
  s = s.replace(/\\times/g, " multiplied by ");
  s = s.replace(/\\cdot/g, " times ");
  s = s.replace(/\\approx/g, " approximately equals ");
  s = s.replace(/\\leq|\\le/g, " less than or equal to ");
  s = s.replace(/\\geq|\\ge/g, " greater than or equal to ");
  s = s.replace(/\\lambda/g, "lambda");
  s = s.replace(/\\alpha/g, "alpha");
  s = s.replace(/\\beta/g, "beta");
  s = s.replace(/\\gamma/g, "gamma");
  s = s.replace(/\\Delta/g, "delta");
  s = s.replace(/\\in/g, " in ");
  s = s.replace(/\\cap/g, " intersection of ");
  s = s.replace(/_\{([^}]*)\}/g, " $1 ");
  s = s.replace(/_([a-zA-Z0-9]+)/g, " $1 ");
  s = s.replace(/\^\{([^}]*)\}/g, " to the power $1 ");
  s = s.replace(/\^2/g, " squared ");
  s = s.replace(/[{}\\]/g, " ");
  return s.replace(/\s+/g, " ").trim();
}

export function toSpokenText(markdown) {
  let s = String(markdown || "");

  // 1. Replace block and inline LaTeX equations with natural spoken equivalents
  s = s.replace(/\$\$([\s\S]*?)\$\$/g, (_, expr) => `. Formula: ${latexToSpoken(expr)}. `);
  s = s.replace(/\$(?!\s)((?:\\.|[^$\\])+?)(?<!\s)\$/g, (_, expr) => {
    if (/^\d[\d,.\s]*$/.test(expr)) return `$${expr}`;
    return ` ${latexToSpoken(expr)} `;
  });

  // 2. Replace Markdown links [label](url) -> label (do NOT read URLs aloud!)
  s = s.replace(/\[([^\]]+)\]\(https?:\/\/[^)\s]+\)/g, "$1");
  // Remove bare URLs
  s = s.replace(/https?:\/\/\S+/g, "");

  // 3. Remove internal database IDs (NAT-DC-xxxx, DIST-V13-xxxx, JUR-IN-xx, IN-XX-xxx)
  s = s.replace(/\(?\b(?:NAT-DC-\d+|DIST-V\d+-\d+|JUR-IN-\d+|V6-NEW-\d+|IN-[A-Z]{2}-\d{3}[A-Z]?)\b\)?/g, "");

  // 4. Convert Markdown table pipes into natural sentence pauses
  s = s.replace(/^\|[\s:|-]+\|$/gm, "");
  s = s.replace(/^\|\s*/gm, "");
  s = s.replace(/\s*\|$/gm, ". ");
  s = s.replace(/\s*\|\s*/g, ", ");

  // 5. Strip Markdown formatting symbols
  s = s.replace(/^#{1,6}\s+/gm, "");
  s = s.replace(/^[-*•]\s+/gm, "");
  s = s.replace(/^\d+\.\s+/gm, "");
  s = s.replace(/\*\*([^*]+)\*\*/g, "$1");
  s = s.replace(/\*([^*\n]+)\*/g, "$1");
  s = s.replace(/`([^`]+)`/g, "$1");
  s = s.replace(/---+/g, ". ");

  // 6. Natural pronunciation for scientific units and operators
  s = s.replace(/×/g, " multiplied by ");
  s = s.replace(/≤/g, " less than or equal to ");
  s = s.replace(/≥/g, " greater than or equal to ");
  s = s.replace(/≈/g, " approximately ");
  s = s.replace(/−/g, " minus ");
  s = s.replace(/λ_IT|λ/g, "lambda");
  s = s.replace(/tCO₂\/MWh|tCO2\/MWh/gi, "tonnes of CO2 per megawatt hour");
  s = s.replace(/MWh\/(?:yr|year)/gi, "megawatt hours per year");
  s = s.replace(/L\/kWh/gi, "liters per kilowatt hour");
  s = s.replace(/MCM/g, "million cubic meters");
  s = s.replace(/ML\/(?:yr|year)/gi, "million liters per year");
  s = s.replace(/\bMW\b/g, "megawatts");
  s = s.replace(/\bkm\b/g, "kilometers");
  s = s.replace(/&/g, " and ");

  // 7. Clean whitespace and orphaned punctuation
  s = s.replace(/\(\s*\)/g, "");
  s = s.replace(/\s+([.,;:])/g, "$1");
  s = s.replace(/([.,])\s*([.,])/g, "$1");
  s = s.replace(/\n{2,}/g, ". ");
  s = s.replace(/\n/g, ". ");
  s = s.replace(/\s+/g, " ").trim();
  return s;
}

export function pickVoicesForLang(voices, langCode) {
  if (!Array.isArray(voices) || voices.length === 0) return [];
  const prefix = (langCode || "en-IN").split("-")[0].toLowerCase();
  const exact = voices.filter((v) => (v.lang || "").toLowerCase() === langCode.toLowerCase());
  const samePrefix = voices.filter(
    (v) => (v.lang || "").toLowerCase().startsWith(prefix) && !exact.includes(v)
  );
  return [...exact, ...samePrefix];
}

export function detectSpeechCapabilities() {
  const hasWindow = typeof window !== "undefined";
  const hasTTS = hasWindow && "speechSynthesis" in window;
  const SpeechRec = hasWindow ? window.SpeechRecognition || window.webkitSpeechRecognition : null;
  const hasSTT = Boolean(SpeechRec);
  return { hasTTS, hasSTT, SpeechRec };
}
