import React from "react";

export const RESEARCH_SECTIONS = [
  { key: "overview", label: "Overview", group: "Explore" },
  { key: "geography", label: "Geography & Facilities", group: "Explore" },
  { key: "energy", label: "Electricity & Energy", group: "Environment" },
  { key: "water", label: "Water & Cooling", group: "Environment" },
  { key: "hardware", label: "Hardware & AI", group: "Environment" },
  { key: "ownership", label: "Corporate Ownership", group: "Corporate" },
  { key: "financials", label: "Financial Performance", group: "Corporate" },
  { key: "capex-opex", label: "CapEx & OpEx", group: "Corporate" },
  { key: "debt", label: "Debt & Financing", group: "Corporate" },
  { key: "govt-funding", label: "Government Funding", group: "Corporate" },
  { key: "availability", label: "Availability & Limits", group: "Transparency" },
  { key: "sources", label: "Sources & Methodology", group: "Transparency" },
];

const PLACEHOLDER_STRINGS = new Set([
  "",
  "UNAVAILABLE",
  "UNAVAILABLE_NULL",
  "N/A",
  "NA",
  "NULL",
  "NONE",
  "NAN",
  "INFINITY",
  "-INFINITY",
  "+INFINITY",
  "INF",
  "-INF",
  "+INF",
  "TBD",
  "UNKNOWN",
  "-",
  "--",
]);

const VERIFIED_ZERO_STATUSES = new Set([
  "VERIFIED_ZERO",
  "VERIFIED_ZERO_CONVENTIONAL_BORROWINGS",
  "VERIFIED_ZERO_UNDRAWN",
]);

const STRICT_NUMERIC_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?$/;

/**
 * Strictly parse finite numbers from API payloads without unsafe JS coercions.
 * Rejects null, undefined, empty/whitespace strings, placeholders ("UNAVAILABLE", "N/A"),
 * NaN, Infinity, booleans, arrays, and objects. Preserves finite negative numbers and genuine 0.
 */
export function parseStrictFiniteNumber(val) {
  if (val === null || val === undefined) return null;
  if (typeof val === "boolean" || typeof val === "object" || typeof val === "symbol") return null;
  if (typeof val === "number") {
    if (!Number.isFinite(val)) return null;
    return val === 0 ? 0 : val;
  }
  if (typeof val === "string") {
    const trimmed = val.trim();
    if (!trimmed) return null;
    if (PLACEHOLDER_STRINGS.has(trimmed.toUpperCase())) return null;
    if (!STRICT_NUMERIC_RE.test(trimmed)) return null;
    const parsed = Number(trimmed);
    if (!Number.isFinite(parsed)) return null;
    return parsed === 0 ? 0 : parsed;
  }
  return null;
}

/**
 * Determine human-readable numeric formatting state cleanly (pure logic helper for tests & JSX).
 */
export function classifyNumericDisplay(val, opts = {}) {
  const { decimals = 2, suffix = "", verifiedZero = false, availabilityStatus = null } = opts;
  const parsed = parseStrictFiniteNumber(val);

  if (parsed === null) {
    const isExplicitNullOrPlaceholder =
      val === null ||
      val === undefined ||
      (typeof val === "string" && (val.trim() === "" || PLACEHOLDER_STRINGS.has(val.trim().toUpperCase())));
    return {
      isAvailable: false,
      isVerifiedZero: false,
      numericValue: null,
      text: isExplicitNullOrPlaceholder ? "Unavailable (NULL)" : "Unavailable (Invalid)",
    };
  }

  const isZeroAllowed =
    verifiedZero === true ||
    (availabilityStatus !== null && VERIFIED_ZERO_STATUSES.has(String(availabilityStatus).toUpperCase()));

  if (parsed === 0 && isZeroAllowed) {
    return {
      isAvailable: true,
      isVerifiedZero: true,
      numericValue: 0,
      text: `0 (Verified Zero)${suffix ? ` ${suffix}` : ""}`,
    };
  }

  const formatted =
    Number.isInteger(parsed) && decimals === 0
      ? parsed.toLocaleString("en-US")
      : parsed.toLocaleString("en-US", { maximumFractionDigits: decimals });

  return {
    isAvailable: true,
    isVerifiedZero: false,
    numericValue: parsed,
    text: `${formatted}${suffix ? ` ${suffix}` : ""}`,
  };
}

export function formatCoordinate(val, digits = 4) {
  const parsed = parseStrictFiniteNumber(val);
  return parsed === null ? null : parsed.toFixed(digits);
}

/**
 * Combine ISO currency code and native unit scale (e.g. "USD" + "MILLION" -> "USD MILLION").
 * Never duplicates the scale if already present inside currency or unit text.
 */
export function formatMonetaryUnit(currency, unitScale) {
  const cur = currency ? String(currency).trim() : "";
  const scale = unitScale ? String(unitScale).trim() : "";
  if (cur && scale) {
    return cur.toUpperCase().includes(scale.toUpperCase()) ? cur : `${cur} ${scale}`;
  }
  return cur || scale || "";
}

export function StatusBadge({ status }) {
  const s = String(status || "UNAVAILABLE");
  let cls = "badge badge-neutral";
  if (
    [
      "REPORTED",
      "VERIFIED_OPERATING_PHYSICAL",
      "HAS_VERIFIED_OPERATING",
      "CURRENT_INSTALLED",
      "ALLOCATED_TO_FACILITY_GEOGRAPHY",
      "REPORTED_EBITDA",
    ].includes(s)
  ) {
    cls = "badge badge-ok";
  } else if (["VERIFIED_ZERO", "VERIFIED_ZERO_CONVENTIONAL_BORROWINGS", "VERIFIED_ZERO_UNDRAWN"].includes(s)) {
    cls = "badge badge-info";
  } else if (
    [
      "PARTIAL",
      "HISTORICAL",
      "CALCULATED",
      "CALCULATED_EBITDA",
      "ADJUSTED",
      "ADJUSTED_EBITDA",
      "REPORTED_NON_GAAP_NPI",
      "REPORTED_RATING_AGENCY_PBILDT",
      "HISTORICAL_OR_CUMULATIVE",
      "ANNOUNCED_OR_PLANNED",
      "DESIGN_SPECIFICATION",
      "DESIGN_SPECIFICATION_NOT_OPERATIONAL",
      "QUALITATIVE_OR_DELTA_DISCLOSURE",
    ].includes(s)
  ) {
    cls = "badge badge-warn";
  } else if (["UNAVAILABLE", "UNAVAILABLE_NULL", "HARDWARE_SPECIFICATION_NO_KWH_CONVERSION"].includes(s)) {
    cls = "badge badge-err";
  }
  return <span className={cls}>{s}</span>;
}

export function formatNullableNumber(val, opts = {}) {
  const info = classifyNumericDisplay(val, opts);
  if (!info.isAvailable) {
    return <span className="text-unavail">{info.text}</span>;
  }
  if (info.isVerifiedZero) {
    return <strong>{info.text}</strong>;
  }
  return <span>{info.text}</span>;
}

export function LoadingState({ label = "Loading research data from SQLite API..." }) {
  return (
    <div className="card" role="status" aria-live="polite">
      <div className="research-skeleton-bar" />
      <p className="muted-meta">{label}</p>
    </div>
  );
}

export function ErrorRetryBox({ error, onRetry, contextLabel }) {
  if (!error) return null;
  return (
    <div className="banner-err" role="alert">
      <strong>{contextLabel ? `${contextLabel}: ` : "API Request Error: "}</strong>
      {error.message || String(error)}
      {onRetry && (
        <button type="button" className="btn-secondary" style={{ marginLeft: 12 }} onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function StaleDataWarning({ visible, onRetry, message }) {
  if (!visible) return null;
  return (
    <div className="banner-warn" role="status" aria-live="polite">
      <strong>STALE DATA WARNING:</strong>{" "}
      {message || "Displaying previous cached results because the latest refresh failed."}
      {onRetry && (
        <button type="button" className="btn-secondary" style={{ marginLeft: 12 }} onClick={onRetry}>
          Retry Refresh
        </button>
      )}
    </div>
  );
}

export function EmptyState({ message = "No matching records returned for the selected filters.", suggestion }) {
  return (
    <div className="subcard" style={{ textAlign: "center", padding: 20 }}>
      <p style={{ margin: 0, fontWeight: 600 }}>{message}</p>
      {suggestion && <p className="muted-footnote">{suggestion}</p>}
    </div>
  );
}

export function GovernanceBanner({ title, notices = [], tone = "warn" }) {
  if (!notices || notices.length === 0) return null;
  const cls = tone === "info" ? "banner-info" : "banner-warn";
  return (
    <div className={cls}>
      {title && <div style={{ fontWeight: 700, marginBottom: 4 }}>{title}</div>}
      <ul style={{ margin: 0, paddingLeft: 18 }}>
        {notices.map((n, i) => (
          <li key={i}>{n}</li>
        ))}
      </ul>
    </div>
  );
}

export function PaginationControls({ pagination, onPageChange }) {
  if (!pagination || pagination.total_pages <= 1) return null;
  const { page, total_pages, total_items, page_size } = pagination;
  return (
    <div className="pagination-bar">
      <span className="muted-meta">
        Page {page} of {total_pages} ({total_items.toLocaleString("en-US")} total rows, {page_size}/page)
      </span>
      <div style={{ display: "flex", gap: 6 }}>
        <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => onPageChange(1)}>
          First
        </button>
        <button type="button" className="btn-secondary" disabled={page <= 1} onClick={() => onPageChange(page - 1)}>
          Prev
        </button>
        <button type="button" className="btn-secondary" disabled={page >= total_pages} onClick={() => onPageChange(page + 1)}>
          Next
        </button>
        <button type="button" className="btn-secondary" disabled={page >= total_pages} onClick={() => onPageChange(total_pages)}>
          Last
        </button>
      </div>
    </div>
  );
}

export function SourceLink({ sourceId, sourceUrl, evidenceGrade }) {
  if (!sourceId && !sourceUrl) return <span className="text-unavail">Unavailable</span>;
  return (
    <span style={{ display: "inline-flex", alignItems: "center", gap: 4, flexWrap: "wrap" }}>
      {sourceId && <code style={{ fontSize: "0.78rem" }}>{sourceId}</code>}
      {evidenceGrade && <span className="badge badge-neutral">{evidenceGrade}</span>}
      {sourceUrl && (
        <a href={sourceUrl} target="_blank" rel="noreferrer" className="source-link">
          Source ↗
        </a>
      )}
    </span>
  );
}

export function MetricContractCell({ metric }) {
  if (!metric) return <span className="text-unavail">Unavailable (NULL)</span>;
  const status = metric.availability_status;
  const isVerifiedZero = VERIFIED_ZERO_STATUSES.has(String(status || "").toUpperCase());
  const rawUnit = metric.unit ? String(metric.unit).trim() : "";
  const scale = metric.unit_scale ? String(metric.unit_scale).trim() : "";
  const displayUnit =
    metric.currency && scale && !rawUnit.toUpperCase().includes(scale.toUpperCase())
      ? `${rawUnit || metric.currency} ${scale}`.trim()
      : rawUnit || formatMonetaryUnit(metric.currency, scale);
  return (
    <div>
      <div>
        <strong>
          {formatNullableNumber(metric.value, {
            decimals: 2,
            suffix: displayUnit,
            verifiedZero: isVerifiedZero,
            availabilityStatus: status,
          })}
        </strong>{" "}
        <StatusBadge status={status} />
      </div>
      <div className="muted-footnote">
        Class: <code>{metric.classification || "UNAVAILABLE"}</code>
        {metric.accounting_definition ? ` • ${metric.accounting_definition}` : ""}
        {metric.reporting_period ? ` • Period: ${metric.reporting_period}` : ""}
        {metric.reporting_boundary ? ` • Boundary: ${metric.reporting_boundary}` : ""}
      </div>
    </div>
  );
}
