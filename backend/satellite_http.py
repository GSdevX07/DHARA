"""
Phase 23B — Hardened DNS-Pinned Authenticated Provider Transport & Safe Archive Extraction
===========================================================================================
Reuses secure_fetch.py DNS validation, IP pinning, certifi TLS verification, and
proxy-env bypass — adding strict provider host allowlists, zero credential forwarding
on redirects, streaming byte caps, and safe ZIP extraction (anti-zip-slip / anti-zip-bomb).
"""

from __future__ import annotations

import hashlib
import os
import time
import zipfile
from pathlib import Path
from typing import Any, Dict, FrozenSet, Optional
from urllib.parse import urlparse

from . import secure_fetch as sf


def redact_secrets(text: str, extra_secrets: tuple[str, ...] = ()) -> str:
    out = str(text or "")
    candidates = list(extra_secrets) + [
        os.getenv("BHOONIDHI_USER_ID", ""),
        os.getenv("BHOONIDHI_PASSWORD", ""),
        os.getenv("VEDAS_API_KEY", ""),
        os.getenv("DATA_GOV_IN_API_KEY", ""),
        os.getenv("MOSDAC_USERNAME", ""),
        os.getenv("MOSDAC_PASSWORD", ""),
    ]
    for s in candidates:
        if s and len(s) >= 4:
            out = out.replace(s, "[REDACTED]")
    return out


def pinned_provider_request(
    method: str,
    url: str,
    *,
    allowed_hosts: FrozenSet[str],
    headers: Optional[Dict[str, str]] = None,
    body_bytes: Optional[bytes] = None,
    max_bytes: int = 8 * 1024 * 1024,
    allow_partial_on_cap: bool = False,
    timeout_s: float = 20.0,
    allow_redirects: bool = False,
    secret_values: tuple[str, ...] = (),
) -> Dict[str, Any]:
    """
    Execute a single DNS-pinned, certifi-TLS-verified HTTP/HTTPS request strictly
    restricted to `allowed_hosts`. Never forwards Authorization/API-key headers on redirects.
    """
    parsed = urlparse((url or "").strip())
    if parsed.scheme.lower() != "https":
        return {"ok": False, "status": None, "error": "Only HTTPS allowed for satellite/gov providers"}
    host = (parsed.hostname or "").strip().lower()
    if host not in {h.lower() for h in allowed_hosts}:
        return {"ok": False, "status": None, "error": f"Host '{host}' blocked by provider allowlist"}

    ok, reason, ips = sf.validate_public_url(url)
    if not ok or not ips:
        return {"ok": False, "status": None, "error": f"SSRF/DNS validation failed: {reason}"}

    # Order validated public IPs with IPv4 first to avoid broken IPv6 routes on local ISPs
    ordered_ips = sorted(ips, key=lambda ip: 0 if ":" not in ip else 1)
    port = parsed.port or 443
    path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    req_headers = {"Host": parsed.netloc, "User-Agent": "DHARA-Research/2.3B", "Accept-Encoding": "identity"}
    if headers:
        req_headers.update(headers)

    t0 = time.monotonic()
    last_exc: Optional[Exception] = None
    conn = None
    pinned_ip = ordered_ips[0]
    for cand_ip in ordered_ips[:3]:
        try:
            conn = sf._open_pinned_connection("https", cand_ip, port, host, timeout_s)
            pinned_ip = cand_ip
            break
        except Exception as exc:
            last_exc = exc
            conn = None
    if conn is None:
        return {"ok": False, "status": None, "error": redact_secrets(f"{type(last_exc).__name__}: {last_exc}", secret_values), "pinned_ip": pinned_ip}
    try:
        conn.request(method.upper(), path, body=body_bytes, headers=req_headers)
        resp = conn.getresponse()
        status = int(resp.status)
        dur = int((time.monotonic() - t0) * 1000)
        if status == 402:
            return {"ok": False, "status": 402, "error": "HTTP 402 Payment Required — hard-blocked under ₹0.00 policy", "duration_ms": dur, "pinned_ip": pinned_ip}
        if status in (301, 302, 303, 307, 308):
            if not allow_redirects:
                return {"ok": False, "status": status, "error": "Redirect blocked (credentials never forwarded)", "duration_ms": dur, "pinned_ip": pinned_ip}
            return {"ok": False, "status": status, "error": "Redirect blocked by strict provider policy", "duration_ms": dur, "pinned_ip": pinned_ip}
        if status == 429:
            ra = 60.0
            try:
                hdr_ra = resp.getheader("Retry-After")
                if hdr_ra:
                    ra = max(60.0, float(hdr_ra))
            except ValueError:
                pass
            return {"ok": False, "status": 429, "error": f"HTTP 429 Rate limited (cooldown {int(ra)}s)", "retry_after": ra, "duration_ms": dur, "pinned_ip": pinned_ip}

        chunks = []
        total = 0
        partial = False
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                if allow_partial_on_cap and chunks:
                    partial = True
                    joined = b"".join(chunks)
                    nl = joined.rfind(b"\n")
                    data = joined[: nl + 1] if nl > 0 else joined
                    total = len(data)
                    break
                return {"ok": False, "status": status, "error_kind": "resource_size_restriction", "error": f"Response exceeded max_bytes cap ({max_bytes})", "duration_ms": dur, "pinned_ip": pinned_ip}
            chunks.append(chunk)
        if not partial:
            data = b"".join(chunks)
        ctype = resp.getheader("Content-Type") or ""
        if status >= 400:
            err_txt = redact_secrets(data[:1024].decode("utf-8", errors="replace"), secret_values)
            return {"ok": False, "status": status, "error": f"HTTP {status}: {err_txt[:180]}", "duration_ms": dur, "pinned_ip": pinned_ip}
        return {
            "ok": True,
            "status": status,
            "data": data,
            "bytes_read": total,
            "partial": partial,
            "content_type": ctype,
            "pinned_ip": pinned_ip,
            "duration_ms": dur,
            "proxy_env_ignored": True,
        }
    except Exception as exc:
        dur = int((time.monotonic() - t0) * 1000)
        return {"ok": False, "status": None, "error": redact_secrets(f"{type(exc).__name__}: {exc}", secret_values)[:200], "duration_ms": dur, "pinned_ip": pinned_ip}
    finally:
        try:
            conn.close()
        except Exception:
            pass


def safe_extract_zip(zip_path: Path, dest_dir: Path, *, max_member_bytes: int = 120 * 1024 * 1024, max_total_bytes: int = 250 * 1024 * 1024) -> Dict[str, Any]:
    """Safe ZIP extraction guarding against zip-slip path traversal and zip-bombs."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_root = dest_dir.resolve()
    extracted = []
    total = 0
    with zipfile.ZipFile(zip_path) as zf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            member_path = Path(info.filename)
            if member_path.is_absolute() or ".." in member_path.parts:
                raise ValueError(f"Unsafe zip member path blocked: {info.filename}")
            if info.file_size > max_member_bytes:
                raise ValueError(f"Zip member exceeds cap ({info.file_size} > {max_member_bytes})")
            total += info.file_size
            if total > max_total_bytes:
                raise ValueError(f"Total extracted size exceeds cap ({max_total_bytes})")
            target = (dest_root / member_path.name).resolve()
            if dest_root not in target.parents:
                raise ValueError(f"Zip-slip escape blocked: {info.filename}")
            with zf.open(info) as src, open(target, "wb") as out:
                h = hashlib.sha256()
                while True:
                    b = src.read(65536)
                    if not b:
                        break
                    h.update(b)
                    out.write(b)
            extracted.append({"filename": target.name, "size_bytes": target.stat().st_size, "sha256": h.hexdigest()})
    return {"ok": True, "extracted": extracted, "total_bytes": total}
