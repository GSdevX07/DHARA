"""
Phase 23 — Official ISRO NRSC Bhoonidhi STAC API Client
======================================================
Official host: https://bhoonidhi-api.nrsc.gov.in
Docs: https://bhoonidhi.nrsc.gov.in/bhoonidhi-api/

Security & ₹0.00 policy guarantees:
  - Strict destination allowlist (only bhoonidhi-api.nrsc.gov.in over HTTPS).
  - Full TLS certificate verification via trusted certifi CA bundle.
  - Thread-safe token reuse & refresh (respects expires_in; prevents duplicate refreshes).
  - Clean session revocation via POST /auth/logout.
  - NEVER logs or returns credentials, access tokens, or refresh tokens.
  - NEVER forwards Authorization headers to untrusted redirects.
  - Single concurrent download lock, conservative 60s+ HTTP 429 cooldown, hard stop on HTTP 402.
  - Downloads ONLY confirmed-free, authorized, Online='Y' products within storage cap.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import ssl
from pathlib import Path
from typing import Any, Dict, List, Optional

import certifi

from . import satellite_db as sat_db
from . import satellite_license_registry as lic

BHOONIDHI_HOST = "bhoonidhi-api.nrsc.gov.in"
BHOONIDHI_BASE = f"https://{BHOONIDHI_HOST}"
MAX_DOWNLOAD_BYTES = 80 * 1024 * 1024  # 80 MB conservative cap per sample
ALLOWED_DOWNLOAD_DIR = Path(__file__).resolve().parent.parent / "data" / "satellite" / "bhoonidhi_samples"

_token_lock = threading.Lock()
_download_sem = threading.Semaphore(1)  # 1 concurrent download (conservative vs 5 max)
_token_state: Dict[str, Any] = {
    "access_token": None,
    "refresh_token": None,
    "expires_at": 0.0,
}
_cooldown_state: Dict[str, float] = {"auth": 0.0, "search": 0.0, "download": 0.0}
_last_search_ts = 0.0

# Confirmed free open collections under Indian Space Policy 2023 (>5m open / CartoDEM 30m)
CONFIRMED_FREE_OPEN_COLLECTIONS = frozenset({
    "CartoSat-1_PAN_CartoDEM_30m",
    "ResourceSat-2_LISS3_BOA",
    "ResourceSat-2A_LISS3_BOA",
    "ResourceSat-2_AWIFS_BOA",
    "ResourceSat-2A_AWIFS_BOA",
    "EOS-06_OCM-GAC_NDVI_8day_1km",
    "EOS-06_OCM-LAC_NDVI_8day_360m",
    "EOS-06_OCM-LAC_AOD_8day_500m",
})


def _ssl_ctx() -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=certifi.where())
    ctx.check_hostname = True
    ctx.verify_mode = ssl.CERT_REQUIRED
    return ctx


def _redact(text: str) -> str:
    out = str(text or "")
    for secret in (
        os.getenv("BHOONIDHI_USER_ID", ""),
        os.getenv("BHOONIDHI_PASSWORD", ""),
        _token_state.get("access_token") or "",
        _token_state.get("refresh_token") or "",
    ):
        if secret and len(secret) >= 4:
            out = out.replace(secret, "[REDACTED]")
    return out


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        # Never auto-forward Authorization header to redirect targets!
        return None


def _bhoonidhi_request(
    method: str,
    path: str,
    *,
    body: Optional[Dict[str, Any]] = None,
    bearer_token: Optional[str] = None,
    timeout_s: float = 20.0,
) -> Dict[str, Any]:
    if not path.startswith("/"):
        return {"ok": False, "status": None, "error": "Invalid Bhoonidhi path"}
    url = f"{BHOONIDHI_BASE}{path}"
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname != BHOONIDHI_HOST:
        return {"ok": False, "status": None, "error": "Destination blocked by Bhoonidhi allowlist"}

    headers = {"Accept": "application/json", "User-Agent": "DHARA-Research/2.3"}
    data = None
    if body is not None:
        headers["Content-Type"] = "application/json"
        data = json.dumps(body).encode("utf-8")
    if bearer_token:
        headers["Authorization"] = f"Bearer {bearer_token}"

    opener = urllib.request.build_opener(
        urllib.request.HTTPSHandler(context=_ssl_ctx()),
        _NoRedirectHandler(),
    )
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    t0 = time.monotonic()
    try:
        with opener.open(req, timeout=timeout_s) as resp:
            raw = resp.read(10 * 1024 * 1024)
            dur = int((time.monotonic() - t0) * 1000)
            return {"ok": True, "status": resp.status, "raw": raw, "content_type": resp.headers.get("Content-Type", ""), "duration_ms": dur}
    except urllib.error.HTTPError as e:
        dur = int((time.monotonic() - t0) * 1000)
        err_body = _redact(e.read(2048).decode("utf-8", errors="replace"))
        if e.code == 402:
            return {"ok": False, "status": 402, "error": "HTTP 402 Payment Required — hard-blocked under ₹0.00 policy", "duration_ms": dur}
        if e.code == 429:
            retry_after = 60.0
            try:
                ra = e.headers.get("Retry-After")
                if ra:
                    retry_after = max(60.0, float(ra))
            except ValueError:
                pass
            return {"ok": False, "status": 429, "error": f"HTTP 429 Rate limited (cooldown {int(retry_after)}s)", "retry_after": retry_after, "duration_ms": dur}
        if e.code in (301, 302, 303, 307, 308):
            return {"ok": False, "status": e.code, "error": "Redirect blocked (Authorization header never forwarded)", "duration_ms": dur}
        return {"ok": False, "status": e.code, "error": f"HTTP {e.code}: {err_body[:180]}", "duration_ms": dur}
    except Exception as exc:
        dur = int((time.monotonic() - t0) * 1000)
        return {"ok": False, "status": None, "error": _redact(f"{type(exc).__name__}: {exc}")[:200], "duration_ms": dur}


def get_valid_token(force_refresh: bool = False) -> Dict[str, Any]:
    """Thread-safe token acquisition & reuse. Refreshes before expiry without duplicate calls."""
    uid = os.getenv("BHOONIDHI_USER_ID", "").strip()
    pwd = os.getenv("BHOONIDHI_PASSWORD", "").strip()
    if not uid or not pwd:
        return {"ok": False, "error": "BHOONIDHI_USER_ID / BHOONIDHI_PASSWORD not configured in local .env"}

    with _token_lock:
        now = time.monotonic()
        if not force_refresh and _token_state["access_token"] and now < (_token_state["expires_at"] - 60.0):
            return {"ok": True, "access_token": _token_state["access_token"], "reused": True}
        if now < _cooldown_state["auth"]:
            return {"ok": False, "status": 429, "error": f"Auth cooldown active ({int(_cooldown_state['auth'] - now)}s left)"}

        # Attempt refresh grant first if available
        if _token_state["refresh_token"]:
            r_ref = _bhoonidhi_request(
                "POST",
                "/auth/token",
                body={"userId": uid, "refresh_token": _token_state["refresh_token"], "grant_type": "refresh_token"},
            )
            if r_ref["ok"]:
                data = json.loads(r_ref["raw"].decode("utf-8", errors="replace"))
                tok = data.get("access_token")
                if tok:
                    exp = float(data.get("expires_in") or 1200)
                    _token_state.update({"access_token": tok, "refresh_token": data.get("refresh_token") or _token_state["refresh_token"], "expires_at": time.monotonic() + exp})
                    return {"ok": True, "access_token": tok, "reused": False, "refreshed": True, "expires_in": exp}

        r_pw = _bhoonidhi_request(
            "POST",
            "/auth/token",
            body={"userId": uid, "password": pwd, "grant_type": "password"},
        )
        if not r_pw["ok"]:
            if r_pw.get("status") == 429:
                _cooldown_state["auth"] = time.monotonic() + float(r_pw.get("retry_after") or 180.0)
            return r_pw
        data = json.loads(r_pw["raw"].decode("utf-8", errors="replace"))
        tok = data.get("access_token")
        if not tok:
            return {"ok": False, "error": "Bhoonidhi auth response missing access_token"}
        exp = float(data.get("expires_in") or 1200)
        _token_state.update({"access_token": tok, "refresh_token": data.get("refresh_token"), "expires_at": time.monotonic() + exp})
        return {"ok": True, "access_token": tok, "reused": False, "refreshed": False, "expires_in": exp}


def logout() -> Dict[str, Any]:
    with _token_lock:
        tok = _token_state.get("access_token")
        _token_state.update({"access_token": None, "refresh_token": None, "expires_at": 0.0})
    if not tok:
        return {"ok": True, "note": "No active Bhoonidhi session"}
    res = _bhoonidhi_request("POST", "/auth/logout", bearer_token=tok, timeout_s=10.0)
    return {"ok": res["ok"], "status": res.get("status")}


def list_collections() -> Dict[str, Any]:
    auth = get_valid_token()
    if not auth["ok"]:
        return auth
    res = _bhoonidhi_request("GET", "/data/collections", bearer_token=auth["access_token"])
    if not res["ok"]:
        return res
    cd = json.loads(res["raw"].decode("utf-8", errors="replace"))
    cols = cd.get("collections") if isinstance(cd, dict) else cd
    items = []
    if isinstance(cols, list):
        for c in cols:
            cid = c.get("id") if isinstance(c, dict) else str(c)
            items.append({
                "id": cid,
                "title": c.get("title") if isinstance(c, dict) else cid,
                "is_priority": cid in lic.PRIORITY_BHOONIDHI_COLLECTIONS,
                "is_confirmed_free_open": cid in CONFIRMED_FREE_OPEN_COLLECTIONS,
            })
    return {"ok": True, "count": len(items), "token_reused": auth.get("reused", False), "collections": items}


def search_catalogue(
    collection_id: str,
    bbox: List[float],
    *,
    date_range: Optional[str] = None,
    limit: int = 5,
    online_only: bool = True,
) -> Dict[str, Any]:
    """
    Search a single Bhoonidhi STAC collection. bbox MUST be [min_lon, min_lat, max_lon, max_lat].
    """
    global _last_search_ts
    if len(bbox) != 4 or bbox[0] >= bbox[2] or bbox[1] >= bbox[3]:
        return {"ok": False, "error": "Invalid bbox (expected [min_lon, min_lat, max_lon, max_lat])"}
    if collection_id not in CONFIRMED_FREE_OPEN_COLLECTIONS and lic.is_free_only_enforced():
        return {"ok": False, "status": 402, "error": f"Collection '{collection_id}' is not confirmed free under ₹0.00 policy"}
    elapsed = time.monotonic() - _last_search_ts
    if elapsed < 0.5:
        time.sleep(0.5 - elapsed)

    auth = get_valid_token()
    if not auth["ok"]:
        return auth

    payload: Dict[str, Any] = {
        "collections": [collection_id],
        "bbox": bbox,
        "limit": max(1, min(int(limit), 25)),
    }
    if date_range:
        payload["datetime"] = date_range

    _last_search_ts = time.monotonic()
    res = _bhoonidhi_request("POST", "/data/search", body=payload, bearer_token=auth["access_token"])
    if not res["ok"]:
        return res
    sd = json.loads(res["raw"].decode("utf-8", errors="replace"))
    feats = sd.get("features") or []
    items = []
    for f in feats:
        props = f.get("properties") or {}
        if online_only and str(props.get("Online") or "").upper() != "Y":
            continue
        items.append({
            "item_id": f.get("id"),
            "collection_id": collection_id,
            "bbox": f.get("bbox"),
            "acquisition_date": props.get("datetime") or props.get("ReqProcDate") or props.get("updated"),
            "online_flag": props.get("Online"),
            "is_free": collection_id in CONFIRMED_FREE_OPEN_COLLECTIONS,
            "resolution_m": props.get("DemResolution") or props.get("Resolution") or props.get("Sat_Spec"),
            "crs": props.get("Datum") or "WGS84",
            "properties": props,
        })
    return {"ok": True, "collection_id": collection_id, "count": len(items), "token_reused": auth.get("reused", False), "items": items}


def download_free_online_product(item_id: str, collection_id: str, *, online_flag: str = "N", max_bytes: int = MAX_DOWNLOAD_BYTES) -> Dict[str, Any]:
    """
    Strictly gated bounded download:
      - Requires confirmed-free open collection when SATELLITE_FREE_ONLY=true
      - Requires Online='Y'
      - Enforces 1 concurrent download semaphore
      - Enforces 60s+ HTTP 429 cooldown & hard stop on HTTP 402
    """
    if collection_id not in CONFIRMED_FREE_OPEN_COLLECTIONS:
        return {"ok": False, "status": 402, "error": f"Download blocked: '{collection_id}' not confirmed free under ₹0.00 policy"}
    if str(online_flag).upper() != "Y":
        return {"ok": False, "error": f"Download blocked: product '{item_id}' is not marked Online='Y' (never auto-orders delayed products)"}
    now = time.monotonic()
    if now < _cooldown_state["download"]:
        return {"ok": False, "status": 429, "error": f"Download cooldown active ({int(_cooldown_state['download'] - now)}s left)"}
    if not _download_sem.acquire(blocking=False):
        return {"ok": False, "status": 429, "error": "Concurrent download limit reached (max 1 active download)"}

    try:
        auth = get_valid_token()
        if not auth["ok"]:
            return auth
        qs = urllib.parse.urlencode({"id": item_id, "collection": collection_id})
        url = f"{BHOONIDHI_BASE}/download?{qs}"
        opener = urllib.request.build_opener(urllib.request.HTTPSHandler(context=_ssl_ctx()), _NoRedirectHandler())
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {auth['access_token']}", "User-Agent": "DHARA-Research/2.3"})
        ALLOWED_DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        safe_name = "".join(c for c in item_id if c.isalnum() or c in ("_", "-", "."))[:100]
        dest = ALLOWED_DOWNLOAD_DIR / f"{safe_name}.bin"
        total = 0
        sha = hashlib.sha256()
        with opener.open(req, timeout=30.0) as resp:
            if resp.status == 402:
                return {"ok": False, "status": 402, "error": "HTTP 402 Payment Required — hard-blocked"}
            with open(dest, "wb") as fh:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > max_bytes:
                        fh.close()
                        dest.unlink(missing_ok=True)
                        return {"ok": False, "error": f"Download exceeded max_bytes cap ({max_bytes})"}
                    sha.update(chunk)
                    fh.write(chunk)
        return {"ok": True, "item_id": item_id, "collection_id": collection_id, "size_bytes": total, "sha256": sha.hexdigest(), "local_file": dest.name}
    except urllib.error.HTTPError as e:
        if e.code == 429:
            _cooldown_state["download"] = time.monotonic() + 60.0
            return {"ok": False, "status": 429, "error": "HTTP 429 on download — 60s cooldown enforced"}
        if e.code == 402:
            return {"ok": False, "status": 402, "error": "HTTP 402 Payment Required — hard-blocked"}
        return {"ok": False, "status": e.code, "error": f"HTTP {e.code} on download"}
    except Exception as exc:
        return {"ok": False, "error": _redact(f"{type(exc).__name__}: {exc}")[:200]}
    finally:
        _download_sem.release()


def get_auth_health() -> Dict[str, Any]:
    """Sanitized auth status for admin dashboard — NEVER returns tokens or passwords."""
    return {
        "provider_id": "bhoonidhi",
        "credential_configured": bool(os.getenv("BHOONIDHI_USER_ID") and os.getenv("BHOONIDHI_PASSWORD")),
        "has_active_token": bool(_token_state["access_token"] and time.monotonic() < _token_state["expires_at"]),
        "auth_cooldown_active": time.monotonic() < _cooldown_state["auth"],
        "download_cooldown_active": time.monotonic() < _cooldown_state["download"],
        "max_concurrent_downloads": 1,
    }
