/**
 * Shared IST (Asia/Kolkata) timestamp formatter for the DHARA administrator dashboard.
 * Preserves UTC internally in databases/APIs and converts ONCE at display time.
 * Output example: "30 Dec 2026, 2:24:52 PM IST"
 */

export function parseUtcTimestamp(val) {
  if (val === null || val === undefined || val === "") return null;
  if (val instanceof Date) return Number.isNaN(val.getTime()) ? null : val;
  const raw = String(val).trim();
  if (!raw || raw === "On demand" || raw === "Not scheduled") return null;
  // Normalize SQLite naive UTC timestamps ("YYYY-MM-DD HH:MM:SS") by adding Z ONLY if no offset exists.
  const hasOffset = /[zZ]$|[+\-]\d{2}:?\d{2}$/.test(raw);
  let iso = raw;
  if (!hasOffset && /^\d{4}-\d{2}-\d{2}[ T]\d{2}:\d{2}(:\d{2}(\.\d+)?)?$/.test(raw)) {
    iso = raw.replace(" ", "T") + "Z";
  }
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? null : d;
}

export function formatIST(val, { includeSeconds = true, fallback = "—" } = {}) {
  if (val === "On demand") return "On demand";
  if (val === "Not scheduled") return "Not scheduled";
  const d = parseUtcTimestamp(val);
  if (!d) return val ? String(val) : fallback;
  const parts = new Intl.DateTimeFormat("en-IN", {
    timeZone: "Asia/Kolkata",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "numeric",
    minute: "2-digit",
    ...(includeSeconds ? { second: "2-digit" } : {}),
    hour12: true,
  }).formatToParts(d);
  const map = {};
  for (const p of parts) map[p.type] = p.value;
  const period = String(map.dayPeriod || "").toUpperCase();
  const timePart = includeSeconds
    ? `${map.hour}:${map.minute}:${map.second}`
    : `${map.hour}:${map.minute}`;
  return `${map.day} ${map.month} ${map.year}, ${timePart} ${period} IST`;
}
