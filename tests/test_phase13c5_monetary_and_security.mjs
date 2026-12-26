/**
 * Phase 13C.5 Targeted Tests: Monetary Currency+Scale Formatting, Legacy Error Hygiene & Live API Security
 * Usage: node --test tests/test_phase13c5_monetary_and_security.mjs
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import path from "node:path";
import { pathToFileURL } from "node:url";

const BASE_API = process.env.API_BASE_URL || "http://127.0.0.1:8000";

const esbuildPath = pathToFileURL(path.resolve("frontend/node_modules/esbuild/lib/main.js")).href;
const { build } = await import(esbuildPath);
const reactMod = await import(pathToFileURL(path.resolve("frontend/node_modules/react/index.js")).href);
const React = reactMod.default || reactMod;
const reactDomServer = await import(
  pathToFileURL(path.resolve("frontend/node_modules/react-dom/server.node.js")).href
);
const { renderToStaticMarkup } = reactDomServer.default || reactDomServer;

const tmpOut = path.resolve(`frontend/.tmp_p13c5_common_${process.pid}.mjs`);
await build({
  entryPoints: [path.resolve("frontend/src/research/ResearchCommon.jsx")],
  outfile: tmpOut,
  bundle: true,
  format: "esm",
  platform: "node",
  external: ["react"],
  jsx: "transform",
  resolveExtensions: [".jsx", ".js"],
  nodePaths: [path.resolve("frontend/node_modules")],
});
const rc = await import(pathToFileURL(tmpOut).href);

test("P13C5-01: formatMonetaryUnit always combines ISO currency + unit scale without duplication", () => {
  assert.equal(rc.formatMonetaryUnit("USD", "MILLION"), "USD MILLION");
  assert.equal(rc.formatMonetaryUnit("INR", "CRORE"), "INR CRORE");
  assert.equal(rc.formatMonetaryUnit("SGD", "MILLION"), "SGD MILLION");
  assert.equal(rc.formatMonetaryUnit("USD MILLION", "MILLION"), "USD MILLION");
  assert.equal(rc.formatMonetaryUnit("GBP", null), "GBP");
  assert.equal(rc.formatMonetaryUnit(null, "UNIT"), "UNIT");
  assert.equal(rc.formatMonetaryUnit("", ""), "");
});

test("P13C5-02: MetricContractCell appends unit_scale if backend unit omits scale", () => {
  const html = renderToStaticMarkup(
    React.createElement(rc.MetricContractCell, {
      metric: {
        value: 6112.7,
        unit: "USD",
        currency: "USD",
        unit_scale: "MILLION",
        availability_status: "REPORTED",
        classification: "REPORTED",
      },
    })
  );
  assert.match(html, /6,112\.7 USD MILLION/);
});

test("P13C5-03: App.jsx, MapExplorer.jsx & CorporateExplorerSection.jsx hygiene checks", () => {
  const appSrc = fs.readFileSync(path.resolve("frontend/src/App.jsx"), "utf-8");
  const mapSrc = fs.readFileSync(path.resolve("frontend/src/components/MapExplorer.jsx"), "utf-8");
  const corpSrc = fs.readFileSync(path.resolve("frontend/src/research/CorporateExplorerSection.jsx"), "utf-8");

  assert.equal(/\.catch\(\s*\(\s*\)\s*=>\s*\{\s*\}\s*\)/.test(appSrc), false, "App.jsx must not silently swallow fetch errors");
  assert.equal(/\.catch\(\s*\(\s*\)\s*=>\s*\{\s*\}\s*\)/.test(mapSrc), false, "MapExplorer.jsx must not silently swallow fetch errors");
  assert.match(appSrc, /popstate/);
  assert.match(corpSrc, /formatMonetaryUnit\(/);
  assert.match(corpSrc, /fetch cap: 50\/page/);
});

test("P13C5-04: Security checks — auth gate, CORS restriction, SQLi rejection, zero local path leakage", async () => {
  // 1. Unauthenticated POST must return 401
  const rNoKey = await fetch(`${BASE_API}/api/environmental/ingest`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify([]),
  });
  assert.equal(rNoKey.status, 401);

  // 2. Wrong API key must return 403
  const rBadKey = await fetch(`${BASE_API}/api/environmental/ingest`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Ingest-Key": "wrong-key-test" },
    body: JSON.stringify([]),
  });
  assert.equal(rBadKey.status, 403);

  // 3. Untrusted CORS origin must not be reflected in Access-Control-Allow-Origin
  const rCors = await fetch(`${BASE_API}/api/health`, {
    headers: { Origin: "https://untrusted.example.com" },
  });
  assert.equal(rCors.headers.get("access-control-allow-origin"), null);

  // 4. SQLi-like sort parameter rejected with HTTP 400
  const rSqli = await fetch(`${BASE_API}/api/research/facilities?sort_by=facility_id;DROP%20TABLE%20facilities;--`);
  assert.equal(rSqli.status, 400);

  // 5. No local filesystem paths leaked in core JSON responses
  for (const ep of ["/api/health", "/api/research/overview", "/api/research/methodology", "/api/cgwb/summary"]) {
    const body = await (await fetch(`${BASE_API}${ep}`)).text();
    assert.equal(/[A-Za-z]:\\\\|sathw/i.test(body), false, `Local path exposed in ${ep}`);
  }
});

process.on("exit", () => {
  try {
    fs.unlinkSync(tmpOut);
  } catch {
    // ignore cleanup
  }
});
