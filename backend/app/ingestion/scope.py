"""
Scope configuration, canonical URL normalization, and SSRF / DNS-rebinding guard (HB §06).
Rejects private, loopback, link-local (169.254.169.254), multicast, and reserved IPs.
"""

import ipaddress
import socket
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import yaml

_TRACKING_PREFIXES = ("utm_", "fbclid", "gclid", "mc_cid", "mc_eid", "ref")


class ScopeViolationError(ValueError):
    """Raised when a URL fails allowlist, exclusion, scheme, or SSRF public-IP checks."""


@dataclass
class ScopeConfig:
    scope_version: str
    authorization_source: str
    approved_sitemaps: list[str] = field(default_factory=list)
    allowed_hosts: list[str] = field(default_factory=list)
    allowed_path_prefixes: list[str] = field(default_factory=lambda: ["/"])
    excluded_path_prefixes: list[str] = field(default_factory=list)
    significant_query_params: list[str] = field(default_factory=list)
    approved_urls: list[str] = field(default_factory=list)
    max_concurrency_per_domain: int = 2
    request_delay_seconds: float = 1.0
    request_timeout_seconds: float = 15.0
    max_retries: int = 3
    max_redirects: int = 5
    max_depth: int = 5
    max_xml_bytes: int = 10 * 1024 * 1024
    max_urls: int = 10000
    max_document_bytes: int = 15 * 1024 * 1024

    @classmethod
    def from_yaml(cls, path: str | Path) -> "ScopeConfig":
        raw = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        rate = raw.get("rate_policy") or {}
        smap = raw.get("sitemap_limits") or {}
        ext = raw.get("extraction_policy") or {}
        return cls(
            scope_version=str(raw.get("scope_version", "uninitialized")),
            authorization_source=str(raw.get("authorization_source", "UNKNOWN")),
            approved_sitemaps=list(raw.get("approved_sitemaps") or []),
            allowed_hosts=[h.lower() for h in (raw.get("allowed_hosts") or [])],
            allowed_path_prefixes=list(raw.get("allowed_path_prefixes") or ["/"]),
            excluded_path_prefixes=list(raw.get("excluded_path_prefixes") or []),
            significant_query_params=list(raw.get("significant_query_params") or []),
            approved_urls=list(raw.get("approved_urls") or []),
            max_concurrency_per_domain=int(rate.get("max_concurrency_per_domain", 2)),
            request_delay_seconds=float(rate.get("request_delay_seconds", 1.0)),
            request_timeout_seconds=float(rate.get("request_timeout_seconds", 15.0)),
            max_retries=int(rate.get("max_retries", 3)),
            max_redirects=int(rate.get("max_redirects", 5)),
            max_depth=int(smap.get("max_depth", 5)),
            max_xml_bytes=int(smap.get("max_xml_bytes", 10 * 1024 * 1024)),
            max_urls=int(smap.get("max_urls", 10000)),
            max_document_bytes=int(ext.get("max_document_bytes", 15 * 1024 * 1024)),
        )


def canonicalize_url(url: str, significant_params: list[str] | None = None) -> str:
    """Normalize scheme/host case, strip fragments & tracking params, keep significant params."""
    parsed = urlparse(url.strip())
    sig = set(significant_params or [])
    filtered_q = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if not k.lower().startswith(_TRACKING_PREFIXES) and (not sig or k in sig)
    ]
    filtered_q.sort(key=lambda item: item[0])
    path = parsed.path or "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return urlunparse(
        (
            parsed.scheme.lower(),
            parsed.netloc.lower(),
            path,
            "",
            urlencode(filtered_q),
            "",
        )
    )


def _is_public_ip(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str)
    return not (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    )


def validate_public_ip(host: str, resolver=socket.getaddrinfo) -> None:
    """Resolve host and verify every returned IP is a globally routable public IP."""
    # Direct IP literal check first
    try:
        if not _is_public_ip(host):
            raise ScopeViolationError(f"Blocked non-public IP destination: {host}")
        return
    except ValueError:
        pass

    try:
        infos = resolver(host, None, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ScopeViolationError(f"DNS resolution failed for {host}: {exc}") from exc

    if not infos:
        raise ScopeViolationError(f"No DNS records resolved for {host}")

    for info in infos:
        addr = info[4][0]
        if not _is_public_ip(addr):
            raise ScopeViolationError(f"Blocked DNS resolution to non-public IP {addr} for {host}")


def validate_url_against_scope(
    url: str,
    scope: ScopeConfig,
    check_dns: bool = True,
    resolver=socket.getaddrinfo,
) -> str:
    """Validate scheme, host allowlist, path allowlist/exclusions, and public IP."""
    parsed = urlparse(url.strip())
    if parsed.scheme.lower() not in ("https",):
        raise ScopeViolationError(f"Disallowed scheme '{parsed.scheme}' for {url}")
    if parsed.username or parsed.password:
        raise ScopeViolationError("Credentials in URL are forbidden.")

    host = (parsed.hostname or "").lower()
    if not host or host not in scope.allowed_hosts:
        raise ScopeViolationError(f"Host '{host}' is not in allowed_hosts.")

    path = parsed.path or "/"
    for ex in scope.excluded_path_prefixes:
        if path.startswith(ex):
            raise ScopeViolationError(f"Path '{path}' matches excluded prefix '{ex}'.")

    canon = canonicalize_url(url, scope.significant_query_params)
    approved_set = {canonicalize_url(u, scope.significant_query_params) for u in scope.approved_urls}
    if canon not in approved_set:
        if scope.allowed_path_prefixes and not any(
            path.startswith(pref) for pref in scope.allowed_path_prefixes
        ):
            raise ScopeViolationError(f"Path '{path}' does not match allowed_path_prefixes.")

    if check_dns:
        validate_public_ip(host, resolver=resolver)

    return canon
