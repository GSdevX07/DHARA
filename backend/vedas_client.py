"""
Phase 23B — ISRO SAC VEDAS API Console Adapter (Timestamped Live Probe)
=======================================================================
Does NOT invent endpoints, fabricate responses, or bypass origin resets.
Replaces hardcoded error notes with real timestamped DNS-pinned probe results.
Tracks all 15 nonzero-quota services and keeps the 4 zero-quota services disabled.
"""

from __future__ import annotations

import os
from typing import Any, Dict, FrozenSet

from . import satellite_db as sat_db
from . import satellite_http as shttp
from . import satellite_license_registry as lic

VEDAS_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"vedas.sac.gov.in"})
_last_probe: Dict[str, Any] = {
    "checked_at_utc": None,
    "ok": False,
    "classification": "not_yet_probed_this_session",
    "error": "Awaiting official service-specific endpoint documentation from authenticated VEDAS Console.",
}


def probe_vedas_portal() -> Dict[str, Any]:
    """Read-only timestamped DNS-pinned probe (NEVER fabricates data endpoints)."""
    key = os.getenv("VEDAS_API_KEY", "").strip()
    if not key:
        _last_probe.update({"checked_at_utc": sat_db.now_utc_iso(), "ok": False, "classification": "awaiting_credentials", "error": "VEDAS_API_KEY not configured"})
        return dict(_last_probe)

    res = shttp.pinned_provider_request(
        "GET",
        "https://vedas.sac.gov.in/vconsole/",
        allowed_hosts=VEDAS_ALLOWED_HOSTS,
        headers={"X-API-KEY": key},
        timeout_s=10.0,
        secret_values=(key,),
    )
    _last_probe.update({
        "checked_at_utc": sat_db.now_utc_iso(),
        "ok": res["ok"],
        "http_status": res.get("status"),
        "classification": "reachable_docs_required" if res["ok"] else "externally_restricted",
        "error": None if res["ok"] else res.get("error"),
    })
    return dict(_last_probe)


def get_vedas_status() -> Dict[str, Any]:
    key_set = bool(os.getenv("VEDAS_API_KEY", "").strip())
    enabled_services = [s for s in lic.VEDAS_SERVICES if s["enabled"]]
    disabled_services = [s for s in lic.VEDAS_SERVICES if not s["enabled"]]
    return {
        "provider_id": "vedas",
        "credential_configured": key_set,
        "service_status": _last_probe["classification"] if key_set else "implemented_but_awaiting_credentials",
        "free_access_status": "PRICING_UNCONFIRMED",
        "enabled_services_count": len(enabled_services),
        "disabled_zero_quota_count": len(disabled_services),
        "enabled_services": enabled_services,
        "disabled_services": disabled_services,
        "last_probe": dict(_last_probe),
        "connectivity_note": (
            f"Last checked ({_last_probe['checked_at_utc'] or 'not yet probed'}): "
            f"{_last_probe['error'] or 'Console reachable; official service-specific endpoints required before numerical retrieval.'}"
        ),
    }
