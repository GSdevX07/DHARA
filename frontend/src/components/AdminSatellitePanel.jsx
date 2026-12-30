import React, { useCallback, useEffect, useState } from "react";
import { formatIST } from "../utils/formatIST.js";

export default function AdminSatellitePanel({ authHeaders }) {
  const [status, setStatus] = useState(null);
  const [msg, setMsg] = useState("");
  const [err, setErr] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await fetch("/api/v1/satellite/admin/status", { headers: authHeaders(), cache: "no-store" });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || "Could not load satellite status.");
      setStatus(d);
    } catch (e) {
      setErr(e.message);
    }
  }, [authHeaders]);

  useEffect(() => {
    load();
  }, [load]);

  const runBhoonidhiPilot = async () => {
    setBusy(true);
    setMsg("");
    setErr("");
    try {
      const r = await fetch("/api/v1/satellite/admin/bhoonidhi/monitor", {
        method: "POST",
        headers: { ...authHeaders(), "Content-Type": "application/json" },
        body: JSON.stringify({ hub: "Hyderabad", collection_id: "CartoSat-1_PAN_CartoDEM_30m", radius_km: 10 }),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || d.error || "Bhoonidhi search failed");
      setMsg(`Bhoonidhi CartoDEM Hyderabad check: ok=${d.ok}, inserted=${d.inserted}, deduped=${d.deduped} (auto_downloaded=false).`);
      load();
    } catch (e) {
      setErr(e.message);
    } finally {
      setBusy(false);
    }
  };

  if (err && !status) return <div className="banner-warn">{err}</div>;
  if (!status) return <div className="card"><p className="muted-meta">Loading Phase 23 satellite status…</p></div>;

  const pol = status.cost_policy || {};

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: 14 }}>
      <div className="card" style={{ marginBottom: 0 }}>
        <div style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: 8, alignItems: "center" }}>
          <div>
            <h3 style={{ margin: 0 }}>₹0.00 Zero-Cost Policy &amp; Satellite Providers</h3>
            <p className="muted-footnote" style={{ margin: "2px 0 0" }}>{pol.billing_data_note}</p>
          </div>
          <div style={{ display: "flex", gap: 8 }}>
            <button type="button" className="btn" disabled={busy} onClick={runBhoonidhiPilot}>
              {busy ? "Checking…" : "Run Bhoonidhi Metadata Check"}
            </button>
            <button type="button" className="btn-secondary" onClick={load}>Refresh</button>
          </div>
        </div>
        {msg && <div className="banner-info" style={{ marginTop: 10 }}>{msg}</div>}
        {err && <div className="banner-warn" style={{ marginTop: 10 }}>{err}</div>}
        <div className="grid-4" style={{ marginTop: 12 }}>
          <div className="subcard"><strong>Free-Only Mode:</strong> {pol.free_only_mode_enabled ? "ENABLED (₹0.00)" : "OFF"}</div>
          <div className="subcard"><strong>Confirmed Free:</strong> {(pol.confirmed_free_datasets || []).length} datasets</div>
          <div className="subcard"><strong>Pricing Unconfirmed:</strong> {(pol.pricing_unconfirmed_datasets || []).length} datasets</div>
          <div className="subcard"><strong>Storage Used:</strong> {(Number(status.storage_used_bytes || 0) / 1024).toFixed(1)} KB</div>
        </div>
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        <h4 style={{ marginTop: 0 }}>Provider Connection &amp; Auth Health</h4>
        <div className="table-scroll">
          <table style={{ fontSize: "0.82rem" }}>
            <thead>
              <tr>
                <th>Provider</th>
                <th>Credentials</th>
                <th>Status</th>
                <th>Free-Only</th>
              </tr>
            </thead>
            <tbody>
              {(status.providers || []).map((p) => (
                <tr key={p.provider_id}>
                  <td><strong>{p.provider_name}</strong></td>
                  <td>{p.credential_configured ? "Configured (hidden)" : "Not set"}</td>
                  <td><span className="pe-pill pe-pill-info">{p.provider_id === "mosdac" ? "Awaiting MOSDAC account approval" : p.service_status}</span></td>
                  <td>{p.free_only_status}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="muted-footnote" style={{ marginTop: 8, marginBottom: 0 }}>
          Bhoonidhi token reused/active: <strong>{status.bhoonidhi_auth_health?.has_active_token ? "Yes" : "No"}</strong> · Max concurrent downloads: <strong>1</strong> · VEDAS disabled zero-quota services: <strong>{status.vedas_status?.disabled_zero_quota_count ?? 4}</strong>.
        </p>
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        <h4 style={{ marginTop: 0 }}>Private CartoDEM 30m Raster Processing Results (<code>LOCAL_RESEARCH_ONLY</code>)</h4>
        <p className="muted-footnote" style={{ marginTop: 0 }}>
          Actual processed GeoTIFF statistics (10 km geodesic buffer) retained strictly in the private admin interface pending NRSC EULA confirmation. Never exposed publicly.
        </p>
        {(status.private_raster_results || []).length === 0 ? (
          <p className="muted-meta" style={{ marginBottom: 0 }}>No raster processing results stored yet.</p>
        ) : (
          <div className="table-scroll">
            <table style={{ fontSize: "0.8rem" }}>
              <thead>
                <tr>
                  <th>Hub</th>
                  <th>Metric</th>
                  <th>Value</th>
                  <th>Unit</th>
                  <th>Resolution / CRS</th>
                  <th>Valid Px %</th>
                  <th>Sensor</th>
                </tr>
              </thead>
              <tbody>
                {status.private_raster_results.map((r) => (
                  <tr key={r.id}>
                    <td><strong>{r.hub_name}</strong></td>
                    <td>{r.metric}</td>
                    <td><strong>{r.value}</strong></td>
                    <td>{r.unit}</td>
                    <td>{r.spatial_resolution} · {r.native_crs}</td>
                    <td>{r.valid_pixel_fraction != null ? `${(r.valid_pixel_fraction * 100).toFixed(1)}%` : "—"}</td>
                    <td>{r.sensor_identity}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <div className="card" style={{ marginBottom: 0 }}>
        <h4 style={{ marginTop: 0 }}>Indexed Bhoonidhi Catalogue Metadata ({(status.catalogue_items || []).length})</h4>
        {(status.catalogue_items || []).length === 0 ? (
          <p className="muted-meta" style={{ marginBottom: 0 }}>No catalogue items indexed yet. Click "Run Bhoonidhi Metadata Check" above.</p>
        ) : (
          <div className="table-scroll">
            <table style={{ fontSize: "0.8rem" }}>
              <thead>
                <tr>
                  <th>Collection</th>
                  <th>Item ID</th>
                  <th>Resolution</th>
                  <th>Online</th>
                  <th>Free</th>
                  <th>Discovered (IST)</th>
                </tr>
              </thead>
              <tbody>
                {status.catalogue_items.map((it) => (
                  <tr key={it.id}>
                    <td>{it.collection_id}</td>
                    <td><code>{it.item_id}</code></td>
                    <td>{it.resolution_m}</td>
                    <td>{it.online_flag}</td>
                    <td>{it.is_free ? "Yes" : "No"}</td>
                    <td style={{ whiteSpace: "nowrap" }}>{formatIST(it.discovered_at)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
