/**
 * Phase 13C.4 V1.1 Executable Formatter, Component Rendering & Governance Tests
 * Covers UI-02 (no misleading hardcoded fallbacks), UI-03 (strict missing vs verified-zero),
 * and UI-04 (explicit error/stale/empty/loading UI states) directly against the actual JSX source.
 * Usage: node --test tests/test_frontend_formatters_and_components.mjs
 */
import test from "node:test";
import assert from "node:assert/strict";
import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const esbuildPath = pathToFileURL(path.resolve("frontend/node_modules/esbuild/lib/main.js")).href;
const { build } = await import(esbuildPath);

const reactMod = await import(pathToFileURL(path.resolve("frontend/node_modules/react/index.js")).href);
const React = reactMod.default || reactMod;
const reactDomServer = await import(
  pathToFileURL(path.resolve("frontend/node_modules/react-dom/server.node.js")).href
);
const { renderToStaticMarkup } = reactDomServer.default || reactDomServer;

// Compile ResearchCommon.jsx cleanly to a temporary ESM module inside frontend/ so Node resolves react cleanly
const tmpOut = path.resolve(`frontend/.tmp_research_common_test_${process.pid}.mjs`);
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

test("UI-03.1: parseStrictFiniteNumber rejects all missing, blank & non-numeric inputs and preserves valid numbers", () => {
  // Missing & placeholder values -> strictly null
  const rejected = [
    null,
    undefined,
    "",
    "   ",
    "\t\n ",
    "UNAVAILABLE",
    "unavailable",
    "UNAVAILABLE_NULL",
    "N/A",
    "n/a",
    "NA",
    "NULL",
    "none",
    "-",
    "--",
    "TBD",
    "unknown",
    NaN,
    Infinity,
    -Infinity,
    "NaN",
    "Infinity",
    "-Infinity",
    "abc",
    "12.34.56",
    "0x10",
    "123abc",
    true,
    false,
    [],
    [0],
    [123],
    {},
    { value: 0 },
  ];
  for (const bad of rejected) {
    assert.equal(rc.parseStrictFiniteNumber(bad), null, `Expected null for ${JSON.stringify(bad)}`);
  }

  // Legitimate finite numbers (including negative financials & genuine zero)
  assert.equal(rc.parseStrictFiniteNumber(0), 0);
  assert.equal(rc.parseStrictFiniteNumber(-0), 0);
  assert.equal(rc.parseStrictFiniteNumber("0"), 0);
  assert.equal(rc.parseStrictFiniteNumber(" 0.0 "), 0);
  assert.equal(rc.parseStrictFiniteNumber(-142.75), -142.75);
  assert.equal(rc.parseStrictFiniteNumber("-142.75"), -142.75);
  assert.equal(rc.parseStrictFiniteNumber(1595), 1595);
  assert.equal(rc.parseStrictFiniteNumber(" 2375.6 "), 2375.6);
  assert.equal(rc.parseStrictFiniteNumber("1.25e3"), 1250);
});

test("UI-03.2: classifyNumericDisplay and formatNullableNumber never turn empty/missing/invalid into 0 or Verified Zero", () => {
  for (const missing of [null, undefined, "", "   ", "UNAVAILABLE", "N/A"]) {
    const info = rc.classifyNumericDisplay(missing, { verifiedZero: true, availabilityStatus: "VERIFIED_ZERO" });
    assert.equal(info.isAvailable, false);
    assert.equal(info.isVerifiedZero, false);
    assert.equal(info.numericValue, null);
    assert.equal(info.text, "Unavailable (NULL)");

    const html = renderToStaticMarkup(rc.formatNullableNumber(missing, { verifiedZero: true }));
    assert.match(html, /Unavailable \(NULL\)/);
    assert.doesNotMatch(html, /Verified Zero/);
    assert.doesNotMatch(html, />0</);
  }

  for (const invalid of [NaN, Infinity, -Infinity, "not-a-number", "0x10", true, false, [], {}, [0]]) {
    const info = rc.classifyNumericDisplay(invalid, { verifiedZero: true });
    assert.equal(info.isAvailable, false);
    assert.equal(info.isVerifiedZero, false);
    assert.equal(info.numericValue, null);
    assert.equal(info.text, "Unavailable (Invalid)");

    const html = renderToStaticMarkup(rc.formatNullableNumber(invalid, { verifiedZero: true }));
    assert.match(html, /Unavailable \(Invalid\)/);
    assert.doesNotMatch(html, /Verified Zero/);
  }

  // Genuine zero WITHOUT verifiedZero classification renders ordinary "0" (not "0 (Verified Zero)")
  const plainZero = rc.classifyNumericDisplay(0, { decimals: 0 });
  assert.equal(plainZero.isAvailable, true);
  assert.equal(plainZero.isVerifiedZero, false);
  assert.equal(plainZero.text, "0");

  // Genuine zero WITH VERIFIED_ZERO classification renders explicit "0 (Verified Zero)"
  const verZero = rc.classifyNumericDisplay(0, {
    decimals: 2,
    suffix: "INR",
    availabilityStatus: "VERIFIED_ZERO_CONVENTIONAL_BORROWINGS",
  });
  assert.equal(verZero.isAvailable, true);
  assert.equal(verZero.isVerifiedZero, true);
  assert.equal(verZero.text, "0 (Verified Zero) INR");

  // Negative financial metric preserved accurately
  const neg = rc.classifyNumericDisplay(-48.55, { decimals: 2, suffix: "USD" });
  assert.equal(neg.isAvailable, true);
  assert.equal(neg.numericValue, -48.55);
  assert.equal(neg.text, "-48.55 USD");
});

test("UI-03.3: MetricContractCell & StatusBadge & formatCoordinate preserve strict semantics in rendered HTML", () => {
  const unavailHtml = renderToStaticMarkup(
    React.createElement(rc.MetricContractCell, {
      metric: {
        value: "",
        unit: "MWh",
        availability_status: "VERIFIED_ZERO",
        classification: "UNAVAILABLE",
      },
    })
  );
  // Even if status says VERIFIED_ZERO erroneously with empty string value, it MUST NOT coerce "" -> 0!
  assert.match(unavailHtml, /Unavailable \(NULL\)/);
  assert.doesNotMatch(unavailHtml, /0 \(Verified Zero\)/);

  const railtelHtml = renderToStaticMarkup(
    React.createElement(rc.MetricContractCell, {
      metric: {
        value: 0,
        unit: "INR CRORE",
        availability_status: "VERIFIED_ZERO_CONVENTIONAL_BORROWINGS",
        classification: "VERIFIED_ZERO",
        reporting_period: "FY2025",
        reporting_boundary: "STANDALONE",
      },
    })
  );
  assert.match(railtelHtml, /0 \(Verified Zero\) INR CRORE/);
  assert.match(railtelHtml, /VERIFIED_ZERO_CONVENTIONAL_BORROWINGS/);

  assert.equal(rc.formatCoordinate(null, 4), null);
  assert.equal(rc.formatCoordinate("", 4), null);
  assert.equal(rc.formatCoordinate(18.969, 5), "18.96900");
});

test("UI-04: LoadingState, ErrorRetryBox, StaleDataWarning & EmptyState render expected alert/retry UI", () => {
  const errHtml = renderToStaticMarkup(
    React.createElement(rc.ErrorRetryBox, {
      error: new Error("HTTP 500 Internal Error"),
      contextLabel: "Jurisdiction Request Failed",
      onRetry: () => {},
    })
  );
  assert.match(errHtml, /role="alert"/);
  assert.match(errHtml, /Jurisdiction Request Failed/);
  assert.match(errHtml, /HTTP 500 Internal Error/);
  assert.match(errHtml, /Retry/);

  const staleHtml = renderToStaticMarkup(
    React.createElement(rc.StaleDataWarning, {
      visible: true,
      onRetry: () => {},
      message: "Showing previous operator list because refresh failed.",
    })
  );
  assert.match(staleHtml, /STALE DATA WARNING/);
  assert.match(staleHtml, /Retry Refresh/);

  const emptyHtml = renderToStaticMarkup(
    React.createElement(rc.EmptyState, {
      message: "No matching records",
      suggestion: "Clear filters",
    })
  );
  assert.match(emptyHtml, /No matching records/);
  assert.match(emptyHtml, /Clear filters/);
});

test("UI-02: Source audit confirms zero hardcoded KPI fallback expressions (?? 75/40/65/656/203/20/10/24) or silent catches in research/*.jsx", () => {
  const forbiddenFallbackRe = /\?\?\s*(?:75|40|65|656|203|20|10|24|28|38|3)\b/;
  const silentCatchRe = /\.catch\(\s*\(\s*\)\s*=>\s*\{\s*\}\s*\)/;
  const dir = path.resolve("frontend/src/research");
  for (const fname of fs.readdirSync(dir)) {
    if (!fname.endsWith(".jsx") && !fname.endsWith(".js")) continue;
    const content = fs.readFileSync(path.join(dir, fname), "utf-8");
    assert.equal(forbiddenFallbackRe.test(content), false, `Hardcoded fallback detected in ${fname}`);
    assert.equal(silentCatchRe.test(content), false, `Silent .catch(() => {}) detected in ${fname}`);
  }
});

// Cleanup temporary compiled file on process exit
process.on("exit", () => {
  try {
    fs.unlinkSync(tmpOut);
  } catch {
    // ignore cleanup error
  }
});
