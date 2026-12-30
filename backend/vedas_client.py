"""
Phase 23 Final — ISRO SAC VEDAS API Console Adapter (Awaiting Official Docs)
===========================================================================
Does NOT repeat generic /vconsole/ probes, invent endpoints, or claim external
blocking when the service-specific API documentation has not yet been provided.
Classification while docs are pending: 'awaiting_documentation'.
"""

from __future__ import annotations

import os
from typing import Any, Dict, FrozenSet

from . import satellite_db as sat_db
from . import satellite_license_registry as lic

VEDAS_ALLOWED_HOSTS: FrozenSet[str] = frozenset({"vedas.sac.gov.in"})
PRIORITY_SERVICES_NEEDED = [
    "NDVI / NDMI point profiles",
    "NDVI / NDMI polygon profiles",
    "Cloud-mask profiles",
    "Temperature forecasts",
    "Solar insolation forecasts",
]


def check_vedas_readiness() -> Dict[str, Any]:
    """Return honest documentation/credential readiness without repeating generic console probes."""
    key_set = bool(os.getenv("VEDAS_API_KEY", "").strip())
    if not key_set:
        return {
            "checked_at_utc": sat_db.now_utc_iso(),
            "ok": False,
            "classification": "awaiting_credentials",
            "docs_required": PRIORITY_SERVICES_NEEDED,
            "error": "VEDAS_API_KEY not configured.",
        }
    return {
        "checked_at_utc": sat_db.now_utc_iso(),
        "ok": False,
        "classification": "awaiting_documentation",
        "docs_required": PRIORITY_SERVICES_NEEDED,
        "error": (
            "Awaiting sanitized official service-specific API documentation from the authenticated "
            "VEDAS Console (endpoint URLs, request parameters, units, quality flags, pricing, and licensing). "
            "Never share the API key."
        ),
    }


def get_vedas_status() -> Dict[str, Any]:
    key_set = bool(os.getenv("VEDAS_API_KEY", "").strip())
    enabled_services = [s for s in lic.VEDAS_SERVICES if s["enabled"]]
    disabled_services = [s for s in lic.VEDAS_SERVICES if not s["enabled"]]
    classification = "awaiting_documentation" if key_set else "awaiting_credentials"
    note = (
        "Awaiting sanitized official service-specific API documentation from the authenticated "
        "VEDAS Console (NDVI/NDMI point & polygon profiles, cloud masks, temperature & solar forecasts). "
        "Generic console URL probing is disabled; numerical retrieval is not yet active."
    ) if key_set else "VEDAS_API_KEY not configured."
    return {
        "provider_id": "vedas",
        "credential_configured": key_set,
        "service_status": classification,
        "free_access_status": "PRICING_UNCONFIRMED",
        "enabled_services_count": len(enabled_services),
        "disabled_zero_quota_count": len(disabled_services),
        "priority_services_awaiting_docs": PRIORITY_SERVICES_NEEDED,
        "enabled_services": enabled_services,
        "disabled_services": disabled_services,
        "connectivity_note": note,
    }
