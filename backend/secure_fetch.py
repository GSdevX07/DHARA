"""
Phase 22F — Shared Secure External Retrieval & SSRF Guard (Parts F1 & F2)
==========================================================================
Single hardened external HTTP retrieval module used across:
  - backend/automation_router.py (WF-A, WF-B, WF-C, WF-F/G/H)
  - backend/literature_engine.py (OpenAlex, Crossref, OA PDFs)
  - backend/contributions_router.py (public URL validation)

Protections:
  - Validates initial URL AND every redirect hop manually (follow_redirects=False).
  - Resolves IPv4 & IPv6 DNS records and checks all addresses.
  - Correctly unwraps RFC 6052 NAT64 well-known prefix (64:ff9b::/96) to inspect
    the embedded IPv4 address — allows legitimate public destinations on NAT64
    networks while BLOCKING embedded private, loopback, link-local, metadata
    (169.254.169.254), multicast, or reserved IPv4 addresses!
  - Blocks cloud metadata hostnames and private TLDs.
  - Streams responses with enforced byte limit (stops reading immediately when cap
    is exceeded instead of buffering unrestricted payloads in memory).
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

import httpx

ALLOWED_SCHEMES = frozenset({"http", "https"})
NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")
BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "metadata.google.internal",
    "metadata.goog",
    "metadata.internal",
})
DEFAULT_MAX_REDIRECTS = 5
DEFAULT_USER_AGENT = "IndiaDCResearchBot/2.2 (+local-research-only; respects robots/403/429)"


def _check_ipv4_public(ip4: ipaddress.IPv4Address) -> Tuple[bool, str]:
    if ip4.is_private or ip4.is_loopback or ip4.is_link_local or ip4.is_multicast or ip4.is_reserved or ip4.is_unspecified:
        return False, f"non-public IPv4 {ip4}"
    # Explicitly block carrier-grade NAT 100.64.0.0/10
    if ip4 in ipaddress.IPv4Network("100.64.0.0/10"):
        return False, f"carrier-grade NAT IPv4 {ip4}"
    return True, "ok"


def is_ip_public_safe(raw_ip: str) -> Tuple[bool, str]:
    """Check whether an IPv4 or IPv6 address (including NAT64-wrapped IPv4) is publicly routable."""
    try:
        addr = ipaddress.ip_address(raw_ip)
    except ValueError:
        return False, f"invalid IP {raw_ip}"

    if isinstance(addr, ipaddress.IPv4Address):
        return _check_ipv4_public(addr)

    # IPv4-mapped IPv6 (::ffff:a.b.c.d)
    if addr.ipv4_mapped is not None:
        return _check_ipv4_public(addr.ipv4_mapped)

    # RFC 6052 NAT64 well-known prefix (64:ff9b::/96) — unwrap embedded IPv4 and validate strictly!
    if addr in NAT64_PREFIX:
        embedded_v4 = ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF)
        ok, reason = _check_ipv4_public(embedded_v4)
        if not ok:
            return False, f"NAT64-wrapped {reason} ({addr})"
        return True, f"nat64-public-ipv4:{embedded_v4}"

    if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_multicast or addr.is_reserved or addr.is_unspecified or not addr.is_global:
        return False, f"non-public IPv6 {addr}"
    return True, "ok"


def validate_public_url(url: str) -> Tuple[bool, str, List[str]]:
    """
    Validate URL scheme, hostname, and resolved IP addresses (IPv4, IPv6, NAT64-unwrapped).
    Returns (is_safe, reason, resolved_ips).
    """
    u = (url or "").strip()
    if not u:
        return False, "Empty URL", []
    try:
        parsed = urlparse(u)
    except Exception:
        return False, "Malformed URL", []
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        return False, f"Disallowed scheme: {parsed.scheme}", []
    host = (parsed.hostname or "").strip().lower()
    if not host:
        return False, "Missing hostname", []
    if host in BLOCKED_HOSTNAMES or host.endswith((".local", ".internal", ".localhost")):
        return False, f"Blocked host: {host}", []

    # Direct IP literal check
    try:
        ipaddress.ip_address(host)
        ok, reason = is_ip_public_safe(host)
        return (ok, reason if not ok else "ok", [host])
    except ValueError:
        pass

    try:
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        return False, f"DNS resolution failed for {host}: {exc}", []

    resolved: List[str] = []
    for info in infos:
        ip_str = info[4][0]
        if ip_str not in resolved:
            resolved.append(ip_str)
        ok, reason = is_ip_public_safe(ip_str)
        if not ok:
            return False, f"Hostname resolves to non-public IP {ip_str} ({reason}, SSRF guard)", resolved
    if not resolved:
        return False, f"No IP addresses resolved for {host}", []
    return True, "ok", resolved


def fetch_public_bytes_streaming(
    url: str,
    *,
    max_bytes: int = 4 * 1024 * 1024,
    timeout_s: float = 20.0,
    max_redirects: int = DEFAULT_MAX_REDIRECTS,
    headers: Optional[Dict[str, str]] = None,
    allowed_content_prefixes: Optional[Tuple[str, ...]] = None,
) -> Dict[str, Any]:
    """
    Secure streaming HTTP GET:
      - Validates initial URL and EVERY redirect hop manually (follow_redirects=False).
      - Stops downloading immediately when max_bytes is reached (truncated=True).
      - Never bypasses 401/403/429.
    """
    req_headers = {"User-Agent": DEFAULT_USER_AGENT}
    if headers:
        req_headers.update(headers)

    current_url = url.strip()
    hops: List[str] = [current_url]
    try:
        with httpx.Client(timeout=timeout_s, follow_redirects=False, headers=req_headers) as client:
            for hop_idx in range(max_redirects + 1):
                ok, reason, _ips = validate_public_url(current_url)
                if not ok:
                    return {
                        "ok": False,
                        "status_code": None,
                        "final_url": current_url,
                        "content_type": "",
                        "data": b"",
                        "truncated": False,
                        "redirect_hops": hops,
                        "error": f"SSRF blocked: {reason}",
                    }
                with client.stream("GET", current_url) as resp:
                    status = resp.status_code
                    if status in (301, 302, 303, 307, 308):
                        loc = resp.headers.get("location")
                        if not loc:
                            return {
                                "ok": False, "status_code": status, "final_url": current_url,
                                "content_type": "", "data": b"", "truncated": False,
                                "redirect_hops": hops, "error": "Redirect missing Location header",
                            }
                        if hop_idx >= max_redirects:
                            return {
                                "ok": False, "status_code": status, "final_url": current_url,
                                "content_type": "", "data": b"", "truncated": False,
                                "redirect_hops": hops, "error": f"Exceeded max redirects ({max_redirects})",
                            }
                        next_url = urljoin(current_url, loc)
                        hops.append(next_url)
                        current_url = next_url
                        continue

                    ctype = (resp.headers.get("content-type") or "").split(";", 1)[0].strip().lower()
                    if status != 200:
                        return {
                            "ok": False, "status_code": status, "final_url": current_url,
                            "content_type": ctype, "data": b"", "truncated": False,
                            "redirect_hops": hops, "error": f"HTTP {status}",
                        }
                    if allowed_content_prefixes and ctype and not any(ctype.startswith(p) for p in allowed_content_prefixes):
                        return {
                            "ok": False, "status_code": status, "final_url": current_url,
                            "content_type": ctype, "data": b"", "truncated": False,
                            "redirect_hops": hops, "error": f"Disallowed content-type: {ctype}",
                        }

                    chunks: List[bytes] = []
                    total = 0
                    truncated = False
                    for chunk in resp.iter_bytes(chunk_size=65536):
                        if total + len(chunk) > max_bytes:
                            remain = max_bytes - total
                            if remain > 0:
                                chunks.append(chunk[:remain])
                                total += remain
                            truncated = True
                            break
                        chunks.append(chunk)
                        total += len(chunk)
                    return {
                        "ok": True,
                        "status_code": status,
                        "final_url": current_url,
                        "content_type": ctype,
                        "data": b"".join(chunks),
                        "bytes_read": total,
                        "truncated": truncated,
                        "redirect_hops": hops,
                        "error": None,
                    }
    except httpx.TimeoutException:
        return {"ok": False, "status_code": None, "final_url": current_url, "content_type": "", "data": b"", "truncated": False, "redirect_hops": hops, "error": "Request timeout"}
    except Exception as exc:
        return {"ok": False, "status_code": None, "final_url": current_url, "content_type": "", "data": b"", "truncated": False, "redirect_hops": hops, "error": str(exc)[:240]}
    return {"ok": False, "status_code": None, "final_url": current_url, "content_type": "", "data": b"", "truncated": False, "redirect_hops": hops, "error": "Unexpected redirect loop"}
