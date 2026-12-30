"""
Phase 23 — ISRO SAC VEDAS API Console Adapter
=============================================
Does NOT invent endpoints, fabricate responses, or bypass origin/connection resets.
Tracks all 15 nonzero-quota services and strictly disables the 4 zero-quota services.
Live probe on 2026-12-30 recorded WinError 10054 connection reset from vedas.sac.gov.in.
"""

from __future__ import annotations

import os
import ssl
import urllib.request
from typing import Any, Dict

import certifi

from . import satellite_license_registry as lic


def get_vedas_status() -> Dict[str, Any]:
    key_set = bool(os.getenv("VEDAS_API_KEY", "").strip())
    enabled_services = [s for s in lic.VEDAS_SERVICES if s["enabled"]]
    disabled_services = [s for s in lic.VEDAS_SERVICES if not s["enabled"]]
    return {
        "provider_id": "vedas",
        "credential_configured": key_set,
        "service_status": "externally_restricted" if key_set else "implemented_but_awaiting_credentials",
        "free_access_status": "PRICING_UNCONFIRMED",
        "enabled_services_count": len(enabled_services),
        "disabled_zero_quota_count": len(disabled_services),
        "enabled_services": enabled_services,
        "disabled_services": disabled_services,
        "connectivity_note": (
            "Direct HTTPS probes to vedas.sac.gov.in (/vconsole/, /api/v1/, /geoapi/) "
            "received TCP connection resets (WinError 10054) on 2026-12-30. "
            "Service-specific endpoints & redistribution terms remain unconfirmed — "
            "no fabricated endpoints or simulated responses are served."
        ),
    }


def probe_vedas_portal() -> Dict[str, Any]:
    """Read-only honest probe of VEDAS console host (zero guessed data endpoints)."""
    key = os.getenv("VEDAS_API_KEY", "").strip()
    if not key:
        return {"ok": False, "classification": "awaiting_credentials", "error": "VEDAS_API_KEY not configured"}
    ctx = ssl.create_default_context(cafile=certifi.where())
    req = urllib.request.Request(
        "https://vedas.sac.gov.in/vconsole/",
        headers={"User-Agent": "DHARA-Research/2.3", "X-API-KEY": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=10.0, context=ctx) as resp:
            return {"ok": True, "http_status": resp.status, "content_type": resp.headers.get("Content-Type", "")}
    except Exception as exc:
        return {
            "ok": False,
            "classification": "externally_restricted",
            "error": f"{type(exc).__name__}: {str(exc)[:180]}",
        }
