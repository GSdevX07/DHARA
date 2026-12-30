import assert from "node:assert/strict";
import test from "node:test";
import { toSpokenText, latexToSpoken, pickVoicesForLang, SUPPORTED_LANGUAGES } from "../frontend/src/utils/voiceSpeech.js";

test("latexToSpoken converts equations to natural speech", () => {
  const s = latexToSpoken("\\text{GHG}_{\\text{loc}} = E_{\\text{grid}} \\times 0.675");
  assert.ok(!s.includes("\\"));
  assert.ok(!s.includes("{"));
  assert.ok(s.includes("multiplied by"));
  assert.ok(s.includes("0.675"));
});

test("toSpokenText strips URLs, Markdown, LaTeX, and internal IDs", () => {
  const raw = [
    "### Telangana Operating Data Centers",
    "See **CtrlS Hyderabad DC1** (`NAT-DC-0447` / `IN-TG-001`) at [CEA](https://cea.nic.in/report.pdf).",
    "$$E = 50 \\times 0.65 \\times 1.50 \\times 8760 = 427050$$",
    "| Metric | Value |",
    "| :--- | :---: |",
    "| Electricity | 427,050 MWh/yr |",
    "Factor: 0.675 tCO₂/MWh; Chennai: 89.2 MCM; distance: 12.5 km.",
  ].join("\n");
  const out = toSpokenText(raw);
  assert.ok(!out.includes("https://"), "must not speak raw URLs");
  assert.ok(!out.includes("**"), "must not speak Markdown bold");
  assert.ok(!out.includes("###"), "must not speak headings");
  assert.ok(!out.includes("$$"), "must not speak LaTeX delimiters");
  assert.ok(!out.includes("NAT-DC-0447"), "must not speak canonical IDs");
  assert.ok(!out.includes("IN-TG-001"), "must not speak historical IDs");
  assert.ok(!out.includes("|"), "must not speak table pipes");
  assert.ok(out.includes("megawatt hours per year"));
  assert.ok(out.includes("tonnes of CO2 per megawatt hour"));
  assert.ok(out.includes("million cubic meters"));
  assert.ok(out.includes("kilometers"));
});

test("toSpokenText preserves currency numbers cleanly", () => {
  const out = toSpokenText("Budget is $50 million and $100 million.");
  assert.ok(out.includes("$50"));
  assert.ok(out.includes("$100"));
});

test("pickVoicesForLang prioritizes exact language then prefix", () => {
  const voices = [
    { name: "US Eng", lang: "en-US", voiceURI: "1" },
    { name: "India Eng", lang: "en-IN", voiceURI: "2" },
    { name: "Telugu", lang: "te-IN", voiceURI: "3" },
    { name: "Hindi", lang: "hi-IN", voiceURI: "4" },
  ];
  assert.equal(pickVoicesForLang(voices, "en-IN")[0].name, "India Eng");
  assert.equal(pickVoicesForLang(voices, "te-IN")[0].name, "Telugu");
  assert.equal(pickVoicesForLang(voices, "hi-IN")[0].name, "Hindi");
  assert.equal(pickVoicesForLang(voices, "fr-FR").length, 0);
  assert.ok(SUPPORTED_LANGUAGES.some((l) => l.code === "te-IN"));
  assert.ok(SUPPORTED_LANGUAGES.some((l) => l.code === "hi-IN"));
});
