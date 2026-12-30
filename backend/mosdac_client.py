"""
Phase 23 — ISRO SAC MOSDAC Modular Adapter (DISABLED PENDING APPROVAL)
======================================================================
Registration request submitted; administrator approval pending.
Do NOT attempt authentication until the owner confirms approval and sets MOSDAC_ENABLED=true.
"""

from __future__ import annotations

import os
from typing import Any, Dict


def is_mosdac_enabled() -> bool:
    return os.getenv("MOSDAC_ENABLED", "false").strip().lower() in ("1", "true", "yes")


def get_mosdac_status() -> Dict[str, Any]:
    return {
        "provider_id": "mosdac",
        "enabled": is_mosdac_enabled(),
        "credential_configured": bool(os.getenv("MOSDAC_USERNAME") and os.getenv("MOSDAC_PASSWORD")),
        "service_status": "awaiting_administrator_approval",
        "display_message": "Awaiting MOSDAC account approval",
        "free_access_status": "PRICING_UNCONFIRMED",
        "planned_products": [
            "INSAT-3DR/3DS Land Surface Temperature (LST, 4 km — distinct from ambient air temperature!)",
            "INSAT Satellite-Derived Rainfall",
            "INSAT Solar Insolation (Wm⁻² vs accumulated kWh/m²)",
        ],
        "note": "Adapter kept disabled. Zero login attempts executed. Never displays nonfunctional LST layers publicly.",
    }


def fetch_mosdac_product(*args: Any, **kwargs: Any) -> Dict[str, Any]:
    return {
        "ok": False,
        "classification": "awaiting_administrator_approval",
        "error": "Awaiting MOSDAC account approval (MOSDAC_ENABLED=false).",
    }
