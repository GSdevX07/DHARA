/**
 * Phase 13C.4 V1.1 Automated Real-Chrome CDP Verification for Mocked API Failures & Changed Cohort Totals
 * Covers Scenarios #3 (UI-02 changed mock overview totals -> 999 / 777 / Unavailable (NULL))
 * and #12 (UI-04 HTTP 500 -> ErrorRetryBox + StaleDataWarning -> Retry recovery)
 * by proxying http://127.0.0.1:5173 through a fault-injecting local HTTP proxy into real Google Chrome.
 */
import http from "node:http";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";

const CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const SHOTS_DIR = path.resolve("reports/Phase_13C_4_V1_1_Frontend_Governance_Corrections/screenshots");
const RESULTS_OUT = path.resolve(
  "reports/Phase_13C_4_V1_1_Frontend_Governance_Corrections/Phase13C_4_V1_1_Mock_Error_Retry_Chrome_Results.json"
);
fs.mkdirSync(SHOTS_DIR, { recursive: true });

let mockMode = "PASSTHROUGH"; // PASSTHROUGH | MOCK_OVERVIEW | FAIL_JURISDICTIONS

const proxyServer = http.createServer(async (req, res) => {
  try {
    if (mockMode === "MOCK_OVERVIEW" && req.url.startsWith("/api/research/overview")) {
      res.writeHead(200, { "Content-Type": "application/json" });
      res.end(
        JSON.stringify({
          tracked_entities_total: 999,
          verified_operating_entities: 777,
          non_operating_or_context_entities: 222,
          canonical_operators_total: null,
          jurisdictions_total: 43,
          jurisdictions_by_country: { India: 36, Singapore: 1, "United States": 6 },
          us_covered_states_only: ["Arizona", "Georgia", "Iowa", "Oklahoma", "Oregon", "Virginia"],
          india_zero_facility_jurisdictions: ["Lakshadweep"],
          coordinates_summary: {
            numeric_coordinate_pairs: 123,
            null_coordinate_pairs: 876,
            verified_rooftop_coordinates: 9,
          },
          electricity_unique_entity_coverage: null,
          electricity_observation_rows_total: null,
          debt_company_status_counts: { REPORTED: 12 },
          debt_instruments_total: 15,
          debt_instrument_operators_count: 10,
          unique_government_budgets_count: 4,
          global_sources_total: 321,
          phase_source_citations_total: 400,
          segment_breakdown: { VERIFIED_OPERATING_PHYSICAL: 777, PIPELINE_OR_INACTIVE_CANDIDATE: 222 },
          country_coverage: [
            { country: "India", tracked_entities: 500, verified_operating_entities: 400, non_operating_or_context_entities: 100 },
            { country: "Singapore", tracked_entities: 99, verified_operating_entities: 77, non_operating_or_context_entities: 22 },
            { country: "United States", tracked_entities: 400, verified_operating_entities: 300, non_operating_or_context_entities: 100 },
          ],
          governance_notices: ["Mocked test payload verifying UI-02 zero-fallback rendering."],
        })
      );
      return;
    }

    if (mockMode === "FAIL_JURISDICTIONS" && req.url.startsWith("/api/research/map/jurisdictions")) {
      res.writeHead(500, { "Content-Type": "application/json" });
      res.end(JSON.stringify({ detail: "Simulated HTTP 500 jurisdiction endpoint outage" }));
      return;
    }

    const targetUrl = `http://127.0.0.1:5173${req.url}`;
    const upstream = await fetch(targetUrl, {
      method: req.method,
      headers: { Accept: req.headers.accept || "*/*" },
    });
    const buf = Buffer.from(await upstream.arrayBuffer());
    const headers = {};
    for (const [k, v] of upstream.headers.entries()) {
      if (k.toLowerCase() !== "content-encoding" && k.toLowerCase() !== "transfer-encoding") {
        headers[k] = v;
      }
    }
    res.writeHead(upstream.status, headers);
    res.end(buf);
  } catch (err) {
    res.writeHead(502, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ detail: err.message }));
  }
});

await new Promise((resolve) => proxyServer.listen(0, "127.0.0.1", resolve));
const proxyPort = proxyServer.address().port;
const baseProxy = `http://127.0.0.1:${proxyPort}`;

const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "chrome_cdp_13c4_"));
const chrome = spawn(
  CHROME_PATH,
  [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    `--user-data-dir=${userDataDir}`,
    "--remote-debugging-port=9233",
    "--window-size=1400,900",
    "about:blank",
  ],
  { stdio: "ignore" }
);

async function waitForCdpTarget() {
  for (let i = 0; i < 40; i += 1) {
    try {
      const list = await (await fetch("http://127.0.0.1:9233/json/list")).json();
      const page = list.find((t) => t.type === "page");
      if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
    } catch {
      // retry
    }
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("Chrome CDP target did not become ready");
}

function createCdpClient(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let seq = 0;
  const pending = new Map();
  const ready = new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve);
    ws.addEventListener("error", reject);
  });
  ws.addEventListener("message", (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.id && pending.has(msg.id)) {
      const { resolve, reject } = pending.get(msg.id);
      pending.delete(msg.id);
      if (msg.error) reject(new Error(msg.error.message));
      else resolve(msg.result);
    }
  });
  const call = async (method, params = {}) => {
    await ready;
    const id = ++seq;
    ws.send(JSON.stringify({ id, method, params }));
    return new Promise((resolve, reject) => pending.set(id, { resolve, reject }));
  };
  return { call, close: () => ws.close() };
}

const report = { tested_at_utc: new Date().toISOString(), chrome_path: CHROME_PATH, checks: [] };

let cdp;
try {
  const wsUrl = await waitForCdpTarget();
  cdp = createCdpClient(wsUrl);
  await cdp.call("Page.enable");
  await cdp.call("Runtime.enable");
  await cdp.call("Emulation.setDeviceMetricsOverride", {
    width: 1400,
    height: 900,
    deviceScaleFactor: 1,
    mobile: false,
  });

  const evalJs = async (expression) => {
    const res = await cdp.call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.exceptionDetails) throw new Error(JSON.stringify(res.exceptionDetails));
    return res.result?.value;
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const waitForText = async (needle, timeoutMs = 8000) => {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const txt = await evalJs("document.body.innerText");
      if (txt && txt.includes(needle)) return txt;
      await sleep(150);
    }
    throw new Error(`Timed out waiting for text: ${needle}`);
  };
  const screenshot = async (filename) => {
    const { data } = await cdp.call("Page.captureScreenshot", { format: "png" });
    const outPath = path.join(SHOTS_DIR, filename);
    fs.writeFileSync(outPath, Buffer.from(data, "base64"));
    return outPath;
  };

  // CHECK A (Scenario #3): UI-02 Mocked Overview Cohort Totals (999 / 777 / Unavailable NULL)
  mockMode = "MOCK_OVERVIEW";
  await cdp.call("Page.navigate", { url: `${baseProxy}/?tab=research&section=overview` });
  const bodyA = await waitForText("777 verified operating physical");
  assert.match(bodyA, /999/);
  assert.match(bodyA, /777 verified operating physical/);
  assert.match(bodyA, /Unavailable \(NULL\)/);
  assert.match(bodyA, /321 global sources/);
  // Must NOT display stale hardcoded 508/291/75/656 when API returned 999/777/null/321
  assert.doesNotMatch(bodyA, /508/);
  assert.doesNotMatch(bodyA, /656 global sources/);
  const shotMockOverview = await screenshot("chrome_ui02_mock_overview_999_777_null.png");
  report.checks.push({
    scenario: "#3 UI-02 Mocked Overview Cohort Totals & Missing Fields",
    status: "PASS",
    url: `${baseProxy}/?tab=research&section=overview`,
    viewport: "1400x900",
    verified: ["999", "777", "Unavailable (NULL)", "321 global sources", "zero 508/656 hardcoded fallbacks"],
    screenshot: shotMockOverview,
  });

  // CHECK B (Scenario #12): UI-04 HTTP 500 Jurisdiction Failure -> ErrorRetryBox + StaleDataWarning -> Retry Recovery
  mockMode = "PASSTHROUGH";
  await cdp.call("Page.navigate", { url: `${baseProxy}/?tab=research&section=geography` });
  await waitForText("Subnational Jurisdictions (43 returned)");

  // Switch proxy to fail ONLY jurisdiction requests, trigger Jurisdiction Country Filter change
  mockMode = "FAIL_JURISDICTIONS";
  await evalJs(`
    const sel = document.querySelector('select[aria-label="Jurisdiction Country Filter"]');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLSelectElement.prototype, 'value').set;
    setter.call(sel, 'United States');
    sel.dispatchEvent(new Event('change', { bubbles: true }));
  `);
  const bodyErr = await waitForText("Jurisdiction Coverage Request Failed");
  assert.match(bodyErr, /Simulated HTTP 500 jurisdiction endpoint outage/);
  assert.match(bodyErr, /STALE DATA WARNING/);
  await evalJs(`document.querySelector('[role="alert"]')?.scrollIntoView({ block: 'center' })`);
  await sleep(200);
  const shotErr = await screenshot("chrome_ui04_error_stale_retry_banner.png");

  // Restore proxy and click Retry button inside Jurisdiction ErrorRetryBox
  mockMode = "PASSTHROUGH";
  await evalJs(`
    const alert = Array.from(document.querySelectorAll('[role="alert"]')).find(e => e.innerText.includes('Jurisdiction Coverage Request Failed'));
    alert.querySelector('button').click();
  `);
  const bodyRecovered = await waitForText("Subnational Jurisdictions (6 returned)");
  assert.doesNotMatch(bodyRecovered, /Jurisdiction Coverage Request Failed/);
  assert.doesNotMatch(bodyRecovered, /STALE DATA WARNING/);
  const shotRecovered = await screenshot("chrome_ui04_retry_recovered_6_states.png");

  report.checks.push({
    scenario: "#12 UI-04 HTTP 500 Jurisdiction Failure -> Error Banner & Stale Warning -> Retry Recovery",
    status: "PASS",
    url: `${baseProxy}/?tab=research&section=geography`,
    viewport: "1400x900",
    verified: [
      "HTTP 500 surfaced Jurisdiction Coverage Request Failed role=alert",
      "STALE DATA WARNING rendered visibly while prior 43 jurisdictions remained",
      "Retry button recovered cleanly to Subnational Jurisdictions (6 returned)",
    ],
    error_screenshot: shotErr,
    recovered_screenshot: shotRecovered,
  });

  fs.writeFileSync(RESULTS_OUT, JSON.stringify(report, null, 2), "utf-8");
  console.log("CHROME CDP MOCK & ERROR/RETRY TEST PASSED:", report.checks.length, "checks");
} finally {
  try { cdp?.close(); } catch {}
  try { chrome.kill(); } catch {}
  try { proxyServer.close(); } catch {}
  try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch {}
}
