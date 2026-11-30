"""Live Domain & URL Intelligence (OSINT) module for JobShield.

Provides both fast offline heuristics (URL extraction, shortener detection,
off-platform lure detection, free-webmail & brand lookalike checks) and
optional live network checks (RDAP domain age, DNS/MX via DoH, and safe
redirect-chain unshortening with SSRF protection).
"""

from __future__ import annotations

import ipaddress
import re
import socket
import time
from datetime import datetime, timezone
from difflib import SequenceMatcher
from typing import Any
from urllib.parse import urlparse

import httpx

FREE_WEBMAIL_DOMAINS = frozenset({
    "gmail.com",
    "googlemail.com",
    "yahoo.com",
    "ymail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "aol.com",
    "proton.me",
    "protonmail.com",
    "icloud.com",
    "mail.com",
    "gmx.com",
    "zoho.com",
    "yandex.com",
})

URL_SHORTENER_DOMAINS = frozenset({
    "bit.ly",
    "tinyurl.com",
    "t.co",
    "goo.gl",
    "ow.ly",
    "rb.gy",
    "is.gd",
    "buff.ly",
    "cutt.ly",
    "shorturl.at",
    "tiny.cc",
    "rebrand.ly",
})

OFF_PLATFORM_DOMAINS = frozenset({
    "t.me",
    "telegram.me",
    "wa.me",
    "chat.whatsapp.com",
    "discord.gg",
    "discord.com",
    "signal.me",
    "forms.gle",
})

SUSPICIOUS_TLDS = frozenset({
    "xyz", "top", "club", "online", "site", "info", "biz", "click",
    "link", "work", "live", "icu", "tk", "ml", "ga", "cf", "gq",
})

URL_REGEX = re.compile(r"https?://[^\s<>'\"\)\]]+", re.IGNORECASE)
EMAIL_REGEX = re.compile(r"[a-zA-Z0-9._%+-]+@([a-zA-Z0-9.-]+\.[a-zA-Z]{2,})")

# Simple in-memory TTL cache for live RDAP/MX lookups (domain -> (expires_at, data))
_OSINT_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 600.0


def normalize_hostname(raw: str) -> str:
    """Extract lowercase hostname without port or leading www."""
    value = (raw or "").strip()
    if not value:
        return ""
    if "://" not in value and "/" not in value and "@" not in value:
        candidate = f"https://{value}"
    elif "@" in value and "://" not in value:
        return value.split("@", 1)[1].strip().lower()
    else:
        candidate = value
    try:
        parsed = urlparse(candidate)
        host = (parsed.hostname or "").lower().strip(".")
        if host.startswith("www."):
            host = host[4:]
        return host
    except Exception:
        return ""


def get_registrable_domain(hostname: str) -> str:
    """Return the registrable domain (e.g. 'careers.acme.com' -> 'acme.com')."""
    host = normalize_hostname(hostname)
    if not host or "." not in host:
        return host
    parts = host.split(".")
    # Handle common two-part public suffixes like .co.uk, .co.in, .com.au
    if len(parts) >= 3 and parts[-2] in {"co", "com", "org", "net", "ac", "gov", "edu"} and len(parts[-1]) == 2:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def _is_public_ip_safe(hostname: str) -> bool:
    """SSRF guard: reject localhost, private, loopback, link-local, or reserved IPs."""
    if not hostname or hostname in {"localhost", "127.0.0.1", "::1"}:
        return False
    try:
        ip = ipaddress.ip_address(hostname)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast)
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(hostname, None, proto=socket.IPPROTO_TCP)
        for info in infos:
            ip_str = info[4][0]
            ip = ipaddress.ip_address(ip_str)
            if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
                return False
        return bool(infos)
    except Exception:
        return False


def extract_urls_and_domains(
    website: str = "",
    application_url: str = "",
    email: str = "",
    text: str = "",
) -> dict[str, Any]:
    """Extract all URLs, emails, and unique registrable domains from inputs."""
    urls: list[str] = []
    for raw in (website, application_url):
        cleaned = (raw or "").strip()
        if cleaned:
            urls.append(cleaned if "://" in cleaned else f"https://{cleaned}")

    if text:
        for match in URL_REGEX.findall(text):
            cleaned = match.rstrip(".,;:!?")
            if cleaned not in urls:
                urls.append(cleaned)

    emails: list[str] = []
    if email and "@" in email:
        emails.append(email.strip().lower())
    if text:
        for m in re.finditer(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}", text):
            addr = m.group(0).lower()
            if addr not in emails:
                emails.append(addr)

    domains: list[str] = []
    for u in urls:
        reg = get_registrable_domain(u)
        if reg and reg not in domains:
            domains.append(reg)
    for e in emails:
        reg = get_registrable_domain(e)
        if reg and reg not in domains:
            domains.append(reg)

    return {"urls": urls[:10], "emails": emails[:10], "domains": domains[:10]}


def _company_slug(company: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (company or "").lower())


def check_lookalike_domain(domain: str, company: str) -> dict[str, Any] | None:
    """Detect lookalike/typosquatted domains relative to the claimed company."""
    reg = get_registrable_domain(domain)
    slug = _company_slug(company)
    if not reg or not slug or len(slug) < 3 or reg in FREE_WEBMAIL_DOMAINS:
        return None
    label = reg.split(".")[0]
    clean_label = re.sub(r"[^a-z0-9]", "", label)
    if not clean_label:
        return None

    # Exact or clear substring match is expected for legitimate domains
    if clean_label == slug:
        return None

    # e.g., careers-google-hr.com or acme-jobs-portal.xyz
    if slug in clean_label and any(
        kw in clean_label for kw in ("career", "careers", "job", "jobs", "hire", "hiring", "hr", "recruit", "apply", "talent")
    ):
        return {
            "domain": reg,
            "reason": f"Domain '{reg}' embeds company name '{company}' with recruiting keywords (common impersonation pattern).",
            "severity": "medium",
        }

    ratio = SequenceMatcher(None, slug, clean_label).ratio()
    if 0.72 <= ratio < 1.0:
        return {
            "domain": reg,
            "reason": f"Domain '{reg}' closely resembles '{company}' (similarity {ratio:.0%}) — possible typosquatting.",
            "severity": "high",
        }
    return None


def _lookup_rdap_age(domain: str, timeout: float = 2.5) -> dict[str, Any]:
    """Query rdap.org for domain registration date and age in days."""
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True) as client:
            resp = client.get(f"https://rdap.org/domain/{domain}", headers={"Accept": "application/rdap+json"})
            if resp.status_code != 200:
                return {"available": False, "status_code": resp.status_code}
            data = resp.json()
            for event in data.get("events", []):
                if event.get("eventAction") == "registration" and event.get("eventDate"):
                    raw_dt = event["eventDate"].replace("Z", "+00:00")
                    reg_dt = datetime.fromisoformat(raw_dt)
                    if reg_dt.tzinfo is None:
                        reg_dt = reg_dt.replace(tzinfo=timezone.utc)
                    age_days = max(0, (datetime.now(timezone.utc) - reg_dt).days)
                    return {
                        "available": True,
                        "registered_at": reg_dt.date().isoformat(),
                        "age_days": age_days,
                    }
            return {"available": False}
    except Exception:
        return {"available": False}


def _lookup_mx_doh(domain: str, timeout: float = 2.0) -> dict[str, Any]:
    """Check MX records using Cloudflare DNS-over-HTTPS JSON API."""
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.get(
                "https://cloudflare-dns.com/dns-query",
                params={"name": domain, "type": "MX"},
                headers={"Accept": "application/dns-json"},
            )
            if resp.status_code != 200:
                return {"checked": False}
            data = resp.json()
            answers = data.get("Answer") or []
            mx_hosts = [a.get("data", "") for a in answers if a.get("type") == 15]
            return {"checked": True, "has_mx": len(mx_hosts) > 0, "mx_count": len(mx_hosts)}
    except Exception:
        return {"checked": False}


def _unshorten_url(url: str, timeout: float = 2.5) -> dict[str, Any]:
    """Safely follow up to 5 HTTP redirects on a shortened URL with SSRF protection."""
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"}:
        return {"url": url, "unshortened": False}
    host = normalize_hostname(url)
    if not _is_public_ip_safe(host):
        return {"url": url, "unshortened": False, "blocked_reason": "non-public host"}

    chain = [url]
    current = url
    try:
        with httpx.Client(timeout=timeout, follow_redirects=False) as client:
            for _ in range(5):
                resp = client.head(current, headers={"User-Agent": "JobShield-OSINT/1.0"})
                if resp.status_code in {301, 302, 303, 307, 308} and resp.headers.get("location"):
                    next_url = str(httpx.URL(current).join(resp.headers["location"]))
                    next_parsed = urlparse(next_url)
                    if next_parsed.scheme not in {"http", "https"}:
                        break
                    if not _is_public_ip_safe(normalize_hostname(next_url)):
                        break
                    chain.append(next_url)
                    current = next_url
                else:
                    break
        return {
            "url": url,
            "final_url": current,
            "final_domain": get_registrable_domain(current),
            "hops": len(chain) - 1,
            "unshortened": current != url,
        }
    except Exception:
        return {"url": url, "final_url": url, "unshortened": False}


def run_osint_checks(
    website: str = "",
    application_url: str = "",
    email: str = "",
    company: str = "",
    text: str = "",
    live: bool = False,
) -> dict[str, Any]:
    """Run domain & URL intelligence checks.

    When `live=False`, runs fast deterministic offline checks (shortener detection,
    off-platform lures, free-webmail, suspicious TLDs, lookalike similarity).
    When `live=True`, also performs RDAP domain age, DoH MX lookup, and URL
    redirect unshortening with strict timeouts and SSRF protection.
    """
    extracted = extract_urls_and_domains(website=website, application_url=application_url, email=email, text=text)
    flags: list[dict[str, str]] = []
    domain_reports: list[dict[str, Any]] = []
    url_reports: list[dict[str, Any]] = []

    # 1. URL checks (shorteners & off-platform lures)
    for url in extracted["urls"]:
        host = normalize_hostname(url)
        reg = get_registrable_domain(url)
        is_shortener = host in URL_SHORTENER_DOMAINS or reg in URL_SHORTENER_DOMAINS
        is_off_platform = host in OFF_PLATFORM_DOMAINS or reg in OFF_PLATFORM_DOMAINS

        report: dict[str, Any] = {
            "url": url,
            "domain": reg,
            "is_shortener": is_shortener,
            "is_off_platform": is_off_platform,
        }

        if is_off_platform:
            flags.append({
                "severity": "high",
                "code": "off_platform_redirect",
                "message": f"URL points to off-platform chat or unverified form ({host}).",
            })

        if is_shortener:
            flags.append({
                "severity": "medium",
                "code": "url_shortener",
                "message": f"Shortened URL detected ({host}) — hides final destination.",
            })
            if live:
                unshortened = _unshorten_url(url)
                report.update(unshortened)
                final_dom = unshortened.get("final_domain", "")
                if final_dom and final_dom in OFF_PLATFORM_DOMAINS:
                    flags.append({
                        "severity": "high",
                        "code": "shortener_to_off_platform",
                        "message": f"Shortened URL {host} redirects to off-platform destination ({final_dom}).",
                    })
                    if final_dom not in extracted["domains"]:
                        extracted["domains"].append(final_dom)

        url_reports.append(report)

    # 2. Email checks
    for addr in extracted["emails"]:
        dom = get_registrable_domain(addr)
        if dom in FREE_WEBMAIL_DOMAINS:
            flags.append({
                "severity": "medium",
                "code": "free_webmail_recruiter",
                "message": f"Recruiter contact '{addr}' uses free webmail ({dom}) instead of a corporate domain.",
            })

    # 3. Domain checks (TLD, lookalike, optional live RDAP + MX)
    now = time.time()
    for dom in extracted["domains"]:
        if dom in FREE_WEBMAIL_DOMAINS or dom in OFF_PLATFORM_DOMAINS or dom in URL_SHORTENER_DOMAINS:
            continue

        tld = dom.rsplit(".", 1)[-1] if "." in dom else ""
        dom_report: dict[str, Any] = {"domain": dom, "tld": tld}

        if tld in SUSPICIOUS_TLDS:
            flags.append({
                "severity": "medium",
                "code": "high_risk_tld",
                "message": f"Domain '{dom}' uses a high-risk/commonly abused TLD (.{tld}).",
            })

        lookalike = check_lookalike_domain(dom, company)
        if lookalike:
            dom_report["lookalike"] = lookalike
            flags.append({
                "severity": lookalike["severity"],
                "code": "lookalike_domain",
                "message": lookalike["reason"],
            })

        if live:
            cached = _OSINT_CACHE.get(dom)
            if cached and cached[0] > now:
                live_info = cached[1]
            else:
                dns_resolves = _is_public_ip_safe(dom)
                rdap = _lookup_rdap_age(dom)
                mx = _lookup_mx_doh(dom)
                live_info = {"dns_resolves": dns_resolves, "rdap": rdap, "mx": mx}
                _OSINT_CACHE[dom] = (now + _CACHE_TTL_SECONDS, live_info)

            dom_report.update(live_info)

            if not live_info.get("dns_resolves"):
                flags.append({
                    "severity": "high",
                    "code": "domain_unresolved",
                    "message": f"Domain '{dom}' does not resolve to a valid public IP address.",
                })

            rdap = live_info.get("rdap") or {}
            if rdap.get("available") and rdap.get("age_days") is not None:
                age = rdap["age_days"]
                if age < 30:
                    flags.append({
                        "severity": "high",
                        "code": "newly_registered_domain",
                        "message": f"Domain '{dom}' was registered only {age} day(s) ago ({rdap.get('registered_at')}).",
                    })
                elif age < 90:
                    flags.append({
                        "severity": "medium",
                        "code": "young_domain",
                        "message": f"Domain '{dom}' is relatively new ({age} days old).",
                    })

            mx = live_info.get("mx") or {}
            if mx.get("checked") and not mx.get("has_mx"):
                flags.append({
                    "severity": "medium",
                    "code": "no_mx_record",
                    "message": f"Domain '{dom}' has no MX mail records configured.",
                })

        domain_reports.append(dom_report)

    risk_points = sum(2 if f["severity"] == "high" else 1 for f in flags)
    osint_risk = "HIGH" if risk_points >= 3 else "MEDIUM" if risk_points >= 1 else "LOW"

    return {
        "live_checked": live,
        "osint_risk": osint_risk,
        "extracted": extracted,
        "domains": domain_reports,
        "urls": url_reports,
        "flags": flags,
    }
