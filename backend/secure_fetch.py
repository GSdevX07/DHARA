"""
Phase 22G — Hardened Secure External Retrieval with DNS-Pinned Connections
==========================================================================
Single hardened external HTTP retrieval module used across:
  - backend/automation_router.py (WF-A, WF-B, WF-C, WF-F/G/H)
  - backend/environmental_ingestion.py (WF-F, WF-G, WF-H datasets)
  - backend/literature_engine.py (OpenAlex, Crossref, OA PDFs)
  - backend/contributions_router.py (public URL validation)

Protections:
  - Resolves IPv4 & IPv6 DNS records and validates EVERY address BEFORE connecting.
  - Correctly unwraps RFC 6052 NAT64 well-known prefix (64:ff9b::/96) to validate
    the embedded IPv4 address — allows legitimate public IPv4 destinations on
    NAT64 hosts while BLOCKING embedded private, loopback, link-local, metadata
    (169.254.169.254), multicast, reserved, or CGNAT (100.64.0.0/10) addresses.
  - DNS-REBINDING PROTECTION (Phase 22G Req #2): connects directly to the exact
    pre-validated IP address using a custom http.client connection — never performs
    a second DNS lookup at connect time!
  - Preserves FULL TLS certificate & hostname verification (SNI server_hostname
    and check_hostname=True via ssl.create_default_context()).
  - Completely ignores HTTP_PROXY / HTTPS_PROXY / ALL_PROXY environment variables
    so rogue proxy configs cannot bypass egress validation.
  - Manually validates EVERY redirect hop (no automatic redirects).
  - Streams response bytes with enforced max_bytes cap (never buffers unbounded data).
"""

from __future__ import annotations

import http.client
import ipaddress
import socket
import ssl
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urljoin, urlparse

ALLOWED_SCHEMES = frozenset({"http", "https"})
NAT64_PREFIX = ipaddress.IPv6Network("64:ff9b::/96")
BLOCKED_HOSTNAMES = frozenset({
    "localhost",
    "metadata.google.internal",
    "metadata.goog",
    "metadata.internal",
})
DEFAULT_MAX_REDIRECTS = 5
DEFAULT_USER_AGENT = "DHARA-ResearchBot/2.2G (+local-research-only; respects robots/403/429)"


def _check_ipv4_public(ip4: ipaddress.IPv4Address) -> Tuple[bool, str]:
    if ip4.is_private or ip4.is_loopback or ip4.is_link_local or ip4.is_multicast or ip4.is_reserved or ip4.is_unspecified:
        return False, f"non-public IPv4 {ip4}"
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

    if addr.ipv4_mapped is not None:
        return _check_ipv4_public(addr.ipv4_mapped)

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
    Validate URL scheme, hostname, and ALL resolved IP addresses (IPv4, IPv6, NAT64-unwrapped).
    Returns (is_safe, reason, validated_ips).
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

    try:
        ipaddress.ip_address(host)
        ok, reason = is_ip_public_safe(host)
        return (ok, reason if not ok else "ok", [host])
    except ValueError:
        pass

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        infos = socket.getaddrinfo(host, port, proto=socket.IPPROTO_TCP)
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


class _PinnedHTTPConnection(http.client.HTTPConnection):
    """Connects directly to a pre-validated IP literal (zero second DNS lookup)."""

    def __init__(self, pinned_ip: str, port: int, timeout: float):
        super().__init__(pinned_ip, port=port, timeout=timeout)
        self._pinned_ip = pinned_ip

    def connect(self) -> None:
        self.sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """Connects directly to a pre-validated IP literal while preserving full TLS SNI & cert verification."""

    def __init__(self, pinned_ip: str, port: int, tls_hostname: str, timeout: float):
        try:
            import certifi
            ctx = ssl.create_default_context(cafile=certifi.where())
        except ImportError:
            ctx = ssl.create_default_context()
        ctx.check_hostname = True
        ctx.verify_mode = ssl.CERT_REQUIRED
        super().__init__(pinned_ip, port=port, timeout=timeout, context=ctx)
        self._pinned_ip = pinned_ip
        self._tls_hostname = tls_hostname

    def connect(self) -> None:
        raw_sock = socket.create_connection((self._pinned_ip, self.port), self.timeout, self.source_address)
        self.sock = self._context.wrap_socket(raw_sock, server_hostname=self._tls_hostname)


def _open_pinned_connection(scheme: str, pinned_ip: str, port: int, host: str, timeout_s: float) -> http.client.HTTPConnection:
    if scheme == "https":
        return _PinnedHTTPSConnection(pinned_ip=pinned_ip, port=port, tls_hostname=host, timeout=timeout_s)
    return _PinnedHTTPConnection(pinned_ip=pinned_ip, port=port, timeout=timeout_s)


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
    DNS-pinned, proxy-bypass-immune, redirect-validated streaming HTTP/HTTPS GET.
    """
    base_headers = {"User-Agent": DEFAULT_USER_AGENT, "Accept-Encoding": "identity"}
    if headers:
        base_headers.update(headers)

    current_url = url.strip()
    hops: List[str] = [current_url]
    pinned_ips_used: List[str] = []

    for hop_idx in range(max_redirects + 1):
        ok, reason, validated_ips = validate_public_url(current_url)
        if not ok:
            return {
                "ok": False,
                "status_code": None,
                "final_url": current_url,
                "content_type": "",
                "data": b"",
                "truncated": False,
                "redirect_hops": hops,
                "pinned_ips": pinned_ips_used,
                "proxy_env_ignored": True,
                "error": f"SSRF blocked: {reason}",
            }

        parsed = urlparse(current_url)
        scheme = parsed.scheme.lower()
        host = (parsed.hostname or "").strip().lower()
        port = parsed.port or (443 if scheme == "https" else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"
        host_header = parsed.netloc if parsed.netloc else host

        pinned_ip = validated_ips[0]
        pinned_ips_used.append(pinned_ip)

        req_headers = dict(base_headers)
        req_headers["Host"] = host_header
        req_headers["Connection"] = "close"

        conn: Optional[http.client.HTTPConnection] = None
        try:
            conn = _open_pinned_connection(scheme, pinned_ip, port, host, timeout_s)
            conn.request("GET", path, headers=req_headers)
            resp = conn.getresponse()
            status = resp.status
            resp_headers = {k.lower(): v for k, v in resp.getheaders()}

            if status in (301, 302, 303, 307, 308):
                loc = resp_headers.get("location")
                if not loc:
                    return {
                        "ok": False, "status_code": status, "final_url": current_url,
                        "content_type": "", "data": b"", "truncated": False,
                        "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                        "proxy_env_ignored": True, "error": "Redirect missing Location header",
                    }
                if hop_idx >= max_redirects:
                    return {
                        "ok": False, "status_code": status, "final_url": current_url,
                        "content_type": "", "data": b"", "truncated": False,
                        "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                        "proxy_env_ignored": True, "error": f"Exceeded max redirects ({max_redirects})",
                    }
                next_url = urljoin(current_url, loc)
                hops.append(next_url)
                current_url = next_url
                continue

            ctype = (resp_headers.get("content-type") or "").split(";", 1)[0].strip().lower()
            if status != 200:
                return {
                    "ok": False, "status_code": status, "final_url": current_url,
                    "content_type": ctype, "data": b"", "truncated": False,
                    "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                    "proxy_env_ignored": True, "error": f"HTTP {status}",
                }
            if allowed_content_prefixes and ctype and not any(ctype.startswith(p) for p in allowed_content_prefixes):
                return {
                    "ok": False, "status_code": status, "final_url": current_url,
                    "content_type": ctype, "data": b"", "truncated": False,
                    "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                    "proxy_env_ignored": True, "error": f"Disallowed content-type: {ctype}",
                }

            chunks: List[bytes] = []
            total = 0
            truncated = False
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                if total + len(chunk) > max_bytes:
                    rem = max_bytes - total
                    if rem > 0:
                        chunks.append(chunk[:rem])
                        total += rem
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
                "pinned_ips": pinned_ips_used,
                "proxy_env_ignored": True,
                "error": None,
            }
        except (socket.timeout, TimeoutError):
            return {
                "ok": False, "status_code": None, "final_url": current_url,
                "content_type": "", "data": b"", "truncated": False,
                "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                "proxy_env_ignored": True, "error": "Request timeout",
            }
        except Exception as exc:
            return {
                "ok": False, "status_code": None, "final_url": current_url,
                "content_type": "", "data": b"", "truncated": False,
                "redirect_hops": hops, "pinned_ips": pinned_ips_used,
                "proxy_env_ignored": True, "error": str(exc)[:240],
            }
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass

    return {
        "ok": False, "status_code": None, "final_url": current_url,
        "content_type": "", "data": b"", "truncated": False,
        "redirect_hops": hops, "pinned_ips": pinned_ips_used,
        "proxy_env_ignored": True, "error": "Unexpected redirect loop",
    }
