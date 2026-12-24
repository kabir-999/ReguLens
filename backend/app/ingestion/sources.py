"""Official regulator source connectors.

Discovery uses each regulator's *published RSS feed* (an interface intended for automated
consumption) and follows only links to documents on the regulator's own domains. Every
request goes through SafeFetcher (allowlist, SSRF checks, robots.txt, politeness delay).

* RBI   – https://rbi.org.in/notifications_rss.xml -> notification page -> rbidocs PDF.
          RBI's robots.txt currently answers HTTP 418 to non-browser clients. Per RFC 9309 a
          4xx robots response means "no restrictions"; we nonetheless restrict ourselves to
          documents linked from the official feed, at a conservative request rate.
* SEBI  – https://www.sebi.gov.in/sebirss.xml -> circular / regulation pages -> attachdocs PDF.
          The feed carries only the ~30 newest items across all sections, so discovery also reads
          SEBI's public "Circulars" listing page (first page only). robots.txt permits these paths.
          RBI's PDF host (rbidocs) currently answers automated clients with a JavaScript bot
          challenge; ReguLens does not bypass it, so such documents must be uploaded manually.
* IRDAI – robots.txt disallows all automated access ("Disallow: /"). Automated discovery is
          therefore disabled; IRDAI documents can only be added by administrator upload.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass
from datetime import datetime
from email.utils import parsedate_to_datetime
from urllib.parse import urljoin

from defusedxml import ElementTree as SafeET

from app.core.logging import get_logger
from app.security.ssrf import SafeFetcher

log = get_logger("sources")


@dataclass
class DiscoveredDocument:
    authority: str
    title: str
    page_url: str
    pdf_url: str | None
    published: str | None
    document_type: str | None


class SourceDisabledError(RuntimeError):
    pass


SOURCES = {
    "RBI": {"feed": "https://rbi.org.in/notifications_rss.xml", "automated": True},
    "SEBI": {"feed": "https://www.sebi.gov.in/sebirss.xml", "automated": True},
    "IRDAI": {"feed": None, "automated": False,
              "reason": "IRDAI robots.txt disallows automated access; use administrator upload."},
}

_SEBI_SECTIONS = ("/legal/circulars/", "/legal/master-circulars/", "/legal/regulations/", "/legal/guidelines/")


def _parse_rss(xml_bytes: bytes) -> list[dict]:
    text = xml_bytes.decode("utf-8-sig", "replace")
    root = SafeET.fromstring(text)
    items = []
    for item in root.iter("item"):
        def g(tag: str, _item=item) -> str:
            el = _item.find(tag)
            return (el.text or "").strip() if el is not None and el.text else ""
        items.append({"title": html.unescape(g("title")), "link": html.unescape(g("link")),
                      "description": g("description"), "pubDate": g("pubDate")})
    return items


def _iso(pub: str) -> str | None:
    try:
        return datetime.strptime((pub or "").strip(), "%b %d, %Y").date().isoformat()  # SEBI listing format
    except ValueError:
        pass
    try:
        return parsedate_to_datetime(pub).date().isoformat()
    except Exception:
        m = re.search(r"(\d{1,2}) (\w{3}) (\d{4})", pub or "")
        if m:
            from app.ingestion.metadata import parse_date

            d = parse_date(m.group(0))
            return d.isoformat() if d else None
        return None


def _rbi_type(title: str) -> str:
    t = title.lower()
    if "master direction" in t:
        return "master_direction"
    if "directions" in t or "amendment" in t:
        return "notification"
    return "circular"


SEBI_CIRCULARS_LISTING = "https://www.sebi.gov.in/sebiweb/home/HomeAction.do?doListing=yes&sid=1&ssid=7&smid=0"
_SEBI_ROW = re.compile(
    r'<td[^>]*>\s*([A-Z][a-z]{2} \d{2}, \d{4})\s*</td>\s*<td[^>]*>\s*<a href=[\'"]'
    r'(https://www\.sebi\.gov\.in/legal/(?:circulars|master-circulars)/[A-Za-z0-9_\-/]+\.html)[\'"][^>]*>([^<]{5,900})<',
)


def _sebi_listing(fetcher: SafeFetcher) -> list[dict]:
    """Parse the first page of SEBI's public circulars listing into feed-like items."""
    try:
        page = fetcher.get(SEBI_CIRCULARS_LISTING, max_bytes=4 * 1024 * 1024)
    except Exception as exc:  # the feed alone still works; the listing is supplementary
        log.warning("sebi_listing_failed", error_type=type(exc).__name__)
        return []
    if page.status_code != 200:
        return []
    body = page.content.decode("utf-8", "replace")
    return [{"title": html.unescape(t).strip(), "link": link, "pubDate": d} for d, link, t in _SEBI_ROW.findall(body)]


def discover(authority: str, fetcher: SafeFetcher, limit: int = 20) -> list[DiscoveredDocument]:
    cfg = SOURCES.get(authority)
    if cfg is None:
        raise SourceDisabledError(f"No connector for {authority}")
    if not cfg["automated"]:
        raise SourceDisabledError(cfg["reason"])
    feed = fetcher.get(cfg["feed"], max_bytes=5 * 1024 * 1024)
    if feed.status_code != 200:
        raise RuntimeError(f"Feed returned HTTP {feed.status_code}")
    items = _parse_rss(feed.content)
    if authority == "SEBI":
        items = items + _sebi_listing(fetcher)
    found: list[DiscoveredDocument] = []
    seen: set[str] = set()
    for it in items:
        if len(found) >= limit:
            break
        link = it["link"].replace("http://", "https://", 1)
        if authority == "SEBI" and not any(sec in link for sec in _SEBI_SECTIONS):
            continue
        if link in seen:
            continue
        seen.add(link)
        found.append(DiscoveredDocument(
            authority=authority, title=it["title"][:900], page_url=link, pdf_url=None,
            published=_iso(it["pubDate"]),
            document_type=_rbi_type(it["title"]) if authority == "RBI" else
            ("master_circular" if "master-circulars" in link else "regulation" if "/regulations/" in link
             else "circular"),
        ))
    return found


def resolve_pdf(doc: DiscoveredDocument, fetcher: SafeFetcher) -> str | None:
    """Fetch the regulator's HTML page and extract the official PDF link (same-regulator domains only)."""
    page = fetcher.get(doc.page_url, max_bytes=4 * 1024 * 1024)
    if page.status_code != 200:
        return None
    body = page.content.decode("utf-8", "replace")
    if doc.authority == "RBI":
        m = re.search(r'https://rbidocs\.rbi\.org\.in/rdocs/notification/PDFs/[A-Za-z0-9_\-]+\.pdf', body, re.I)
        return m.group(0) if m else None
    if doc.authority == "SEBI":
        m = re.search(r'https://www\.sebi\.gov\.in/sebi_data/attachdocs/[A-Za-z0-9_\-/]+\.pdf', body, re.I)
        if m:
            return m.group(0)
        m = re.search(r'["\'](/sebi_data/attachdocs/[A-Za-z0-9_\-/]+\.pdf)', body, re.I)
        return urljoin("https://www.sebi.gov.in", m.group(1)) if m else None
    return None
