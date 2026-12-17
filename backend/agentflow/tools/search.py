"""Web search and SSRF-hardened webpage fetching tools with DNS pinning and response caps."""

from __future__ import annotations

import ipaddress
import os
import re
import socket
from dataclasses import dataclass
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup
from langchain_core.tools import BaseTool, StructuredTool
from pydantic import BaseModel, Field

from agentflow.config.settings import SearchConfig

_BLOCKED_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "metadata.google.internal",
        "metadata",
    }
)
_BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa")
_NAT64_NETWORKS = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)
_ALLOWED_CONTENT_TYPE_PREFIXES = (
    "text/",
    "application/xhtml",
    "application/json",
    "application/xml",
    "application/rss+xml",
    "application/atom+xml",
)
_WHITESPACE_RE = re.compile(r"\n{3,}")
_MAX_REDIRECTS = 5
MAX_RESPONSE_BYTES = 2 * 1024 * 1024  # 2 MiB


class SSRFError(ValueError):
    """Raised when a target URL violates SSRF network safety boundaries."""


@dataclass(frozen=True)
class _ValidatedTarget:
    url: str
    scheme: str
    hostname: str
    port: int
    pinned_ip: ipaddress.IPv4Address | ipaddress.IPv6Address
    path_and_query: str

    def pinned_request_url(self) -> str:
        ip_host = (
            f"[{self.pinned_ip}]"
            if isinstance(self.pinned_ip, ipaddress.IPv6Address)
            else str(self.pinned_ip)
        )
        default_port = 443 if self.scheme == "https" else 80
        port_part = "" if self.port == default_port else f":{self.port}"
        return f"{self.scheme}://{ip_host}{port_part}{self.path_and_query}"

    def host_header(self) -> str:
        default_port = 443 if self.scheme == "https" else 80
        return self.hostname if self.port == default_port else f"{self.hostname}:{self.port}"


def _is_forbidden_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        if ip.ipv4_mapped is not None and _is_forbidden_ip(ip.ipv4_mapped):
            return True
        if any(ip in net for net in _NAT64_NETWORKS):
            return True
    return (
        ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )


def _resolve_safe_target(url: str) -> _ValidatedTarget:
    """Validate URL scheme/host/port/DNS and return a pinned public IP target."""
    if not isinstance(url, str) or not url.strip():
        raise SSRFError("URL must be a non-empty string")

    cleaned = url.strip()
    parsed = urlparse(cleaned)
    scheme = (parsed.scheme or "").lower()
    if scheme not in {"http", "https"}:
        raise SSRFError(f"Unsupported URL scheme '{scheme}': only http and https are allowed")

    hostname = (parsed.hostname or "").strip().lower().rstrip(".")
    if not hostname:
        raise SSRFError("URL must contain a valid hostname")

    if hostname in _BLOCKED_HOSTNAMES or any(hostname.endswith(sfx) for sfx in _BLOCKED_SUFFIXES):
        raise SSRFError(f"Blocked internal/local hostname: '{hostname}'")

    try:
        explicit_port = parsed.port
    except ValueError as exc:
        raise SSRFError(f"Invalid port in URL '{url}': {exc}") from exc
    port = explicit_port or (443 if scheme == "https" else 80)

    path = parsed.path or "/"
    path_and_query = f"{path}?{parsed.query}" if parsed.query else path

    try:
        ip_literal = ipaddress.ip_address(hostname)
    except ValueError:
        ip_literal = None

    if ip_literal is not None:
        if _is_forbidden_ip(ip_literal):
            raise SSRFError(f"Blocked non-public IP address: '{ip_literal}'")
        return _ValidatedTarget(
            url=cleaned,
            scheme=scheme,
            hostname=hostname,
            port=port,
            pinned_ip=ip_literal,
            path_and_query=path_and_query,
        )

    try:
        addr_infos = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror as exc:
        raise SSRFError(f"DNS resolution failed for '{hostname}': {exc}") from exc

    if not addr_infos:
        raise SSRFError(f"No IP addresses resolved for '{hostname}'")

    resolved_ips: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for _family, _socktype, _proto, _canonname, sockaddr in addr_infos:
        raw_ip = sockaddr[0]
        ip_obj = ipaddress.ip_address(raw_ip)
        if _is_forbidden_ip(ip_obj):
            raise SSRFError(
                f"Hostname '{hostname}' resolved to blocked non-public IP '{ip_obj}'"
            )
        resolved_ips.append(ip_obj)

    return _ValidatedTarget(
        url=cleaned,
        scheme=scheme,
        hostname=hostname,
        port=port,
        pinned_ip=resolved_ips[0],
        path_and_query=path_and_query,
    )


def validate_safe_url(url: str) -> str:
    """Validate that a URL uses http/https and resolves strictly to public global IPs."""
    return _resolve_safe_target(url).url


class _WebSearchInput(BaseModel):
    query: str = Field(description="Search query keywords or question.")
    max_results: int | None = Field(
        default=None,
        ge=1,
        le=20,
        description="Optional override for number of search results to return.",
    )


class _FetchWebpageInput(BaseModel):
    url: str = Field(description="Public http:// or https:// URL to fetch and parse.")
    max_chars: int = Field(
        default=12000,
        ge=200,
        le=50000,
        description="Maximum number of extracted text characters to return.",
    )


def _search_duckduckgo(query: str, max_results: int) -> list[dict[str, str]]:
    try:
        from ddgs import DDGS
    except ImportError:  # pragma: no cover - fallback for legacy package name
        from duckduckgo_search import DDGS  # type: ignore[import-not-found]

    with DDGS() as ddgs:
        raw_results = list(ddgs.text(query, max_results=max_results) or [])

    formatted: list[dict[str, str]] = []
    for item in raw_results:
        if not isinstance(item, dict):
            continue
        formatted.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("href") or item.get("url") or "").strip(),
                "snippet": str(item.get("body") or item.get("snippet") or "").strip(),
            }
        )
    return formatted


def _search_tavily(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    if not api_key:
        raise RuntimeError("Tavily API key is not configured")
    with httpx.Client(timeout=20.0) as client:
        resp = client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "include_answer": False,
            },
        )
        resp.raise_for_status()
        payload = resp.json()

    results: list[dict[str, str]] = []
    for item in payload.get("results", []):
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "snippet": str(item.get("content") or "").strip(),
            }
        )
    return results


def _search_brave(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    if not api_key:
        raise RuntimeError("Brave Search API key is not configured")
    with httpx.Client(timeout=20.0) as client:
        resp = client.get(
            "https://api.search.brave.com/res/v1/web/search",
            params={"q": query, "count": max_results},
            headers={
                "Accept": "application/json",
                "X-Subscription-Token": api_key,
            },
        )
        resp.raise_for_status()
        payload = resp.json()

    web_results = (payload.get("web") or {}).get("results") or []
    results: list[dict[str, str]] = []
    for item in web_results:
        results.append(
            {
                "title": str(item.get("title") or "").strip(),
                "url": str(item.get("url") or "").strip(),
                "snippet": str(item.get("description") or "").strip(),
            }
        )
    return results


def _format_search_results(query: str, items: list[dict[str, str]]) -> str:
    if not items:
        return f"No web search results found for query: '{query}'"

    lines = [f"Search results for '{query}':"]
    for idx, item in enumerate(items, start=1):
        title = item.get("title") or "(untitled)"
        url = item.get("url") or ""
        snippet = item.get("snippet") or ""
        lines.append(f"{idx}. **{title}**\n   URL: {url}\n   {snippet}")
    return "\n".join(lines)


def _extract_readable_text(html: str, max_chars: int) -> tuple[str, str]:
    soup = BeautifulSoup(html, "html.parser")
    title = soup.title.get_text(" ", strip=True) if soup.title else ""

    for tag in soup(["script", "style", "noscript", "svg", "iframe"]):
        tag.decompose()

    text = soup.get_text(separator="\n")
    cleaned_lines = [line.strip() for line in text.splitlines() if line.strip()]
    body = _WHITESPACE_RE.sub("\n\n", "\n".join(cleaned_lines)).strip()
    if max_chars > 0 and len(body) > max_chars:
        body = body[:max_chars] + f"\n... [truncated at {max_chars} chars]"
    return title, body


def _is_allowed_content_type(content_type: str) -> bool:
    mime = content_type.split(";", 1)[0].strip().lower()
    if not mime:
        return True
    return any(mime.startswith(prefix) for prefix in _ALLOWED_CONTENT_TYPE_PREFIXES)


def build_search_tools(settings: SearchConfig) -> list[BaseTool]:
    """Build `web_search` and SSRF-protected `fetch_webpage` LangChain tools."""

    def _web_search(query: str, max_results: int | None = None) -> str:
        limit = max_results or settings.max_results
        try:
            if settings.provider == "tavily":
                api_key = os.getenv(settings.tavily_api_key_env, "")
                items = _search_tavily(query, limit, api_key)
            elif settings.provider == "brave":
                api_key = os.getenv(settings.brave_api_key_env, "")
                items = _search_brave(query, limit, api_key)
            else:
                items = _search_duckduckgo(query, limit)
            return _format_search_results(query, items)
        except Exception as exc:  # noqa: BLE001
            return f"Search error ({settings.provider}): {exc}"

    def _fetch_webpage(url: str, max_chars: int = 12000) -> str:
        try:
            target = _resolve_safe_target(url)
            base_headers = {
                "User-Agent": "AgentFlow-WebFetcher/1.0 (+https://github.com/agentflow)",
                "Accept": "text/html,application/xhtml+xml,text/plain;q=0.9,*/*;q=0.8",
            }
            content_type = ""
            raw_bytes = bytearray()
            truncated_bytes = False
            final_url = target.url

            with httpx.Client(
                timeout=20.0,
                follow_redirects=False,
                trust_env=False,
            ) as client:
                redirects = 0
                while True:
                    req_headers = {**base_headers, "Host": target.host_header()}
                    extensions = (
                        {"sni_hostname": target.hostname}
                        if target.scheme == "https"
                        else None
                    )
                    with client.stream(
                        "GET",
                        target.pinned_request_url(),
                        headers=req_headers,
                        extensions=extensions,
                    ) as response:
                        if response.status_code in {301, 302, 303, 307, 308}:
                            location = response.headers.get("location")
                            if not location:
                                return f"Fetch error: Redirect response missing Location header for {final_url}"
                            redirects += 1
                            if redirects > _MAX_REDIRECTS:
                                return f"Fetch error: Too many redirects (exceeded {_MAX_REDIRECTS})"
                            next_url = urljoin(target.url, location)
                            target = _resolve_safe_target(next_url)
                            final_url = target.url
                            continue

                        response.raise_for_status()
                        content_type = response.headers.get("content-type", "")
                        if not _is_allowed_content_type(content_type):
                            return (
                                f"Fetch error: Unsupported Content-Type '{content_type}' "
                                "(only text/html/json/xml responses are supported)"
                            )

                        for chunk in response.iter_bytes(chunk_size=16384):
                            remaining = MAX_RESPONSE_BYTES - len(raw_bytes)
                            if len(chunk) > remaining:
                                raw_bytes.extend(chunk[:remaining])
                                truncated_bytes = True
                                break
                            raw_bytes.extend(chunk)
                        break

            raw_text = raw_bytes.decode("utf-8", errors="replace")
            byte_note = (
                f"\n... [response capped at {MAX_RESPONSE_BYTES} bytes]"
                if truncated_bytes
                else ""
            )
            if "html" in content_type.lower() or "<html" in raw_text[:512].lower():
                title, body = _extract_readable_text(raw_text, max_chars)
                header = (
                    f"Title: {title}\nURL: {final_url}\n\n"
                    if title
                    else f"URL: {final_url}\n\n"
                )
                return header + body + byte_note

            if max_chars > 0 and len(raw_text) > max_chars:
                raw_text = raw_text[:max_chars] + f"\n... [truncated at {max_chars} chars]"
            return f"URL: {final_url}\n\n{raw_text}{byte_note}"
        except SSRFError as exc:
            return f"Blocked by SSRF policy: {exc}"
        except Exception as exc:  # noqa: BLE001
            return f"Fetch error for '{url}': {exc}"

    return [
        StructuredTool.from_function(
            func=_web_search,
            name="web_search",
            description=(
                f"Search the public web using {settings.provider} and return titles, URLs, and snippets."
            ),
            args_schema=_WebSearchInput,
        ),
        StructuredTool.from_function(
            func=_fetch_webpage,
            name="fetch_webpage",
            description=(
                "Fetch a public http/https webpage and extract clean readable text. "
                "Localhost, loopback, link-local, private networks, DNS rebinding, and oversize binary responses are blocked."
            ),
            args_schema=_FetchWebpageInput,
        ),
    ]
