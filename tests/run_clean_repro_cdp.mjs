/**
 * Phase 14A Clean-Directory Reproduction Browser Check (Headless Google Chrome CDP)
 * Expects CLEAN_DIST_DIR and CLEAN_API_BASE env vars pointing to the reconstructed clean folder.
 */
import http from "node:http";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { spawn } from "node:child_process";

const CHROME_PATH = "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe";
const CLEAN_DIST_DIR = path.resolve(process.env.CLEAN_DIST_DIR);
const CLEAN_API_BASE = process.env.CLEAN_API_BASE || "http://127.0.0.1:8014";
const SHOTS_DIR = path.resolve("reports/Phase_14A_Production_Hardening_and_Portable_Packaging/screenshots");
const RESULTS_OUT = path.resolve(
  "reports/Phase_14A_Production_Hardening_and_Portable_Packaging/Clean_Directory_Reproduction_Browser_Results.json"
);
fs.mkdirSync(SHOTS_DIR, { recursive: true });

const MIME = {
  ".html": "text/html; charset=utf-8",
  ".js": "application/javascript; charset=utf-8",
  ".css": "text/css; charset=utf-8",
  ".json": "application/json; charset=utf-8",
  ".svg": "image/svg+xml",
  ".png": "image/png",
};

const server = http.createServer(async (req, res) => {
  try {
    const reqUrl = new URL(req.url, "http://127.0.0.1");
    if (reqUrl.pathname.startsWith("/api/")) {
      const bodyChunks = [];
      for await (const c of req) bodyChunks.push(c);
      const bodyBuf = Buffer.concat(bodyChunks);
      const upstream = await fetch(`${CLEAN_API_BASE}${req.url}`, {
        method: req.method,
        headers: {
          Accept: req.headers.accept || "*/*",
          ...(req.headers["content-type"] ? { "Content-Type": req.headers["content-type"] } : {}),
        },
        ...(req.method !== "GET" && req.method !== "HEAD" && bodyBuf.length ? { body: bodyBuf } : {}),
      });
      const buf = Buffer.from(await upstream.arrayBuffer());
      const headers = {};
      for (const [k, v] of upstream.headers.entries()) {
        if (!["content-encoding", "transfer-encoding"].includes(k.toLowerCase())) headers[k] = v;
      }
      res.writeHead(upstream.status, headers);
      res.end(buf);
      return;
    }
    let filePath = path.join(CLEAN_DIST_DIR, reqUrl.pathname === "/" ? "index.html" : reqUrl.pathname);
    if (!fs.existsSync(filePath) || fs.statSync(filePath).isDirectory()) {
      filePath = path.join(CLEAN_DIST_DIR, "index.html");
    }
    const ext = path.extname(filePath).toLowerCase();
    res.writeHead(200, { "Content-Type": MIME[ext] || "application/octet-stream" });
    fs.createReadStream(filePath).pipe(res);
  } catch (err) {
    res.writeHead(502, { "Content-Type": "application/json" });
    res.end(JSON.stringify({ detail: err.message }));
  }
});

await new Promise((r) => server.listen(0, "127.0.0.1", r));
const port = server.address().port;
const baseUrl = `http://127.0.0.1:${port}`;

const userDataDir = fs.mkdtempSync(path.join(os.tmpdir(), "chrome_clean_14a_"));
const chrome = spawn(
  CHROME_PATH,
  [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    `--user-data-dir=${userDataDir}`,
    "--remote-debugging-port=9239",
    "--window-size=1400,900",
    "about:blank",
  ],
  { stdio: "ignore" }
);

async function waitForTarget() {
  for (let i = 0; i < 40; i += 1) {
    try {
      const list = await (await fetch("http://127.0.0.1:9239/json/list")).json();
      const page = list.find((t) => t.type === "page");
      if (page?.webSocketDebuggerUrl) return page.webSocketDebuggerUrl;
    } catch {}
    await new Promise((r) => setTimeout(r, 200));
  }
  throw new Error("Chrome CDP not ready");
}

function connectCdp(wsUrl) {
  const ws = new WebSocket(wsUrl);
  let seq = 0;
  const pending = new Map();
  const consoleErrors = [];
  const failedResponses = [];
  const ready = new Promise((resolve, reject) => {
    ws.addEventListener("open", resolve);
    ws.addEventListener("error", reject);
  });
  ws.addEventListener("message", (evt) => {
    const msg = JSON.parse(evt.data);
    if (msg.method === "Runtime.exceptionThrown") consoleErrors.push(msg.params.exceptionDetails?.text || "Uncaught");
    if (msg.method === "Network.responseReceived") {
      const r = msg.params.response;
      if (r.status >= 400 && r.url.includes("/api/")) failedResponses.push(`${r.status} ${r.url}`);
    }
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
  return { call, consoleErrors, failedResponses, close: () => ws.close() };
}

const report = {
  tested_at_utc: new Date().toISOString(),
  clean_dist_dir: CLEAN_DIST_DIR,
  clean_api_base: CLEAN_API_BASE,
  checks: [],
};

let cdp;
try {
  cdp = connectCdp(await waitForTarget());
  await cdp.call("Page.enable");
  await cdp.call("Runtime.enable");
  await cdp.call("Network.enable");
  await cdp.call("Emulation.setDeviceMetricsOverride", { width: 1400, height: 900, deviceScaleFactor: 1, mobile: false });

  const evalJs = async (expression) => {
    const res = await cdp.call("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (res.exceptionDetails) throw new Error(JSON.stringify(res.exceptionDetails));
    return res.result?.value;
  };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
  const waitForText = async (needle, timeoutMs = 10000) => {
    const start = Date.now();
    while (Date.now() - start < timeoutMs) {
      const txt = await evalJs("document.body.innerText");
      if (txt && txt.includes(needle)) return txt;
      await sleep(150);
    }
    throw new Error(`Timed out waiting for: ${needle}`);
  };
  const shot = async (name) => {
    const { data } = await cdp.call("Page.captureScreenshot", { format: "png" });
    fs.writeFileSync(path.join(SHOTS_DIR, name), Buffer.from(data, "base64"));
    return name;
  };

  // 1. Direct API checks on clean backend (including CGWB, GIS, ingest blocked in prod, chat fallback + scope)
  for (const ep of [
    "/api/health",
    "/api/entities",
    "/api/nearest?lat=19.076&lon=72.8777",
    "/api/cgwb/summary",
    "/api/cgwb/trends",
    "/api/geojson/verified_facilities",
    "/api/geojson/wri_aqueduct40_basins",
    "/api/geojson/imd_rainfall_grid_points",
    "/api/geojson/cgwb_groundwater_observations",
    "/api/research/overview",
    "/api/research/map/facilities",
    "/api/research/map/jurisdictions",
  ]) {
    const r = await fetch(`${CLEAN_API_BASE}${ep}`);
    assert.equal(r.status, 200, `Clean API failed: ${ep} -> ${r.status}`);
  }
  // Confirm production mode disables ingest by default
  const rIng = await fetch(`${CLEAN_API_BASE}/api/environmental/refresh-matches`, { method: "POST" });
  assert.equal(rIng.status, 403, "Expected 403 on disabled prod ingest");
  // Confirm chatbot fallback + honest scope disclosure
  const rChat = await fetch(`${CLEAN_API_BASE}/api/chat`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ message: "What is Google Pryor water consumption?" }),
  });
  assert.equal(rChat.status, 200);
  const chatJson = await rChat.json();
  assert.equal(chatJson.mode, "deterministic_sqlite_fallback");
  assert.match(chatJson.supported_scope, /Does NOT query all 508/);
  report.checks.push({ id: "CLEAN-API", status: "PASS", note: "All 12 core/CGWB/GIS/Research APIs 200, prod ingest 403, chat fallback 200 with scope notice" });

  // 2. All 7 top-level tabs rendered from clean dist/
  await cdp.call("Page.navigate", { url: `${baseUrl}/?tab=map` });
  await waitForText("10,943");
  await waitForText("CGWB Groundwater Wells");
  const sMap = await shot("clean_repro_01_map_1400x900.png");
  for (const t of ["compare", "dashboard", "simulate", "concerns", "chat"]) {
    await cdp.call("Page.navigate", { url: `${baseUrl}/?tab=${t}` });
    await sleep(300);
  }
  const chatBody = await evalJs("document.body.innerText");
  assert.match(chatBody, /legacy v4 SQLite baseline/i);
  assert.match(chatBody, /does NOT query all 508/i);
  const sChat = await shot("clean_repro_02_chat_scope_fallback.png");
  report.checks.push({ id: "CLEAN-TABS-1-6", status: "PASS", shots: [sMap, sChat] });

  // 3. All 12 Research Explorer sections + Facility Profile + Financial Scale
  const sections = [
    ["overview", "508"],
    ["geography", "Subnational Jurisdictions (43 returned)"],
    ["energy", "ELEC-"],
    ["water", "WAT-"],
    ["hardware", "Prohibited"],
    ["ownership", "Keppel"],
    ["financials", "USD MILLION"],
    ["capex-opex", "CapEx"],
    ["debt", "SGD MILLION"],
    ["govt-funding", "BUDGET-NIC-001"],
    ["availability", "GOV-01"],
    ["sources", "GSRC-"],
  ];
  for (const [sec, marker] of sections) {
    const extra = sec === "financials" ? "&companyId=COMP-003" : sec === "debt" ? "&companyId=COMP-014" : "";
    await cdp.call("Page.navigate", { url: `${baseUrl}/?tab=research&section=${sec}${extra}` });
    await waitForText(marker);
  }
  await cdp.call("Page.navigate", { url: `${baseUrl}/?tab=research&section=financials&companyId=COMP-003` });
  await waitForText("6,112.7 USD MILLION");
  const sFin = await shot("clean_repro_03_financials_dlr_clean.png");
  await cdp.call("Page.navigate", { url: `${baseUrl}/?tab=research&section=facility&facilityId=IN-MH-014` });
  await waitForText("Yotta NM1");
  report.checks.push({ id: "CLEAN-RESEARCH-12", status: "PASS", note: "All 12 Research sections + IN-MH-014 + COMP-003 6,112.7 USD MILLION verified in clean room", shot: sFin });

  assert.equal(cdp.consoleErrors.length, 0, `Console errors: ${cdp.consoleErrors}`);
  assert.equal(cdp.failedResponses.length, 0, `Failed API responses: ${cdp.failedResponses}`);
  report.console_errors = cdp.consoleErrors;
  report.failed_api_responses = cdp.failedResponses;
  fs.writeFileSync(RESULTS_OUT, JSON.stringify(report, null, 2), "utf-8");
  console.log("CLEAN-DIRECTORY REPRODUCTION CHROME TEST PASSED: 3/3 groups | console_err=0 | api_err=0");
} finally {
  try { cdp?.close(); } catch {}
  try { chrome.kill(); } catch {}
  try { server.close(); } catch {}
  try { fs.rmSync(userDataDir, { recursive: true, force: true }); } catch {}
}
