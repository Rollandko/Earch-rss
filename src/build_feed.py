#!/usr/bin/env python3
"""Build a combined RSS feed from the EARCH.cz Magazín sections."""

from __future__ import annotations

import json
import logging
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timezone
from email.utils import format_datetime
from pathlib import Path
from urllib.parse import urljoin, urlsplit, urlunsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup, Tag

BASE_URL = "https://www.earch.cz"
OUTPUT = Path("public/feed.xml")
MAX_ITEMS = 40
PAGES_PER_LISTING = 2
DELAY = 0.2
USER_AGENT = "EARCH-Magazin-RSS/1.0 (+https://github.com/Rollandko/Earch-rss)"
LOCAL_TZ = ZoneInfo("Europe/Prague")

SECTIONS = {
    "architektura": "Architektura",
    "technologie": "Technologie",
    "design": "Design",
    "revue": "Novinky a názory",
    "udalosti": "Události",
}
DATE_RE = re.compile(r"\b(\d{1,2})\.\s*(\d{1,2})\.\s*(\d{4})\b")
WS_RE = re.compile(r"\s+")


@dataclass
class Candidate:
    url: str
    category: str
    title: str
    listing_text: str


@dataclass
class Item:
    url: str
    title: str
    description: str
    category: str
    published: datetime | None


def clean(value: str | None) -> str:
    return WS_RE.sub(" ", value or "").strip()


def canonical(url: str) -> str:
    parts = urlsplit(url)
    return urlunsplit((parts.scheme, parts.netloc, parts.path.rstrip("/"), "", ""))


def parse_date(value: str | None) -> datetime | None:
    if not value:
        return None
    value = value.strip()
    try:
        result = datetime.fromisoformat(value.replace("Z", "+00:00"))
        return result if result.tzinfo else result.replace(tzinfo=LOCAL_TZ)
    except ValueError:
        pass
    match = DATE_RE.search(value)
    if match:
        day, month, year = map(int, match.groups())
        try:
            return datetime(year, month, day, 12, 0, tzinfo=LOCAL_TZ)
        except ValueError:
            return None
    return None


def category_for_url(url: str) -> str | None:
    path = urlsplit(url).path.lower()
    if path.startswith("/udalosti/") and path != "/udalosti/":
        return SECTIONS["udalosti"]
    for slug, label in SECTIONS.items():
        if slug != "udalosti" and f"/{slug}/clanek/" in path:
            return label
    return None


def get_meta(soup: BeautifulSoup, key: str, attr: str = "property") -> str:
    tag = soup.find("meta", attrs={attr: key})
    return clean(str(tag.get("content", ""))) if tag else ""


def get_jsonld_date(soup: BeautifulSoup) -> datetime | None:
    def walk(value):
        if isinstance(value, dict):
            for key in ("datePublished", "dateCreated"):
                if isinstance(value.get(key), str):
                    parsed = parse_date(value[key])
                    if parsed:
                        return parsed
            for child in value.values():
                found = walk(child)
                if found:
                    return found
        elif isinstance(value, list):
            for child in value:
                found = walk(child)
                if found:
                    return found
        return None

    for script in soup.select('script[type="application/ld+json"]'):
        try:
            found = walk(json.loads(script.string or script.get_text()))
            if found:
                return found
        except (json.JSONDecodeError, TypeError):
            continue
    return None


def card_text(anchor: Tag) -> str:
    text = clean(anchor.get_text(" ", strip=True))
    if text:
        return text
    for parent in anchor.parents:
        if isinstance(parent, Tag) and parent.name in ("article", "li"):
            text = clean(parent.get_text(" ", strip=True))
            if text:
                return text
    return ""


def title_from_listing(anchor: Tag, text: str, url: str) -> str:
    title = clean(str(anchor.get("title", ""))) or text
    title = DATE_RE.sub("", title)
    title = re.sub(r"\s*[|–—-]\s*EARCH\.cz\s*$", "", title, flags=re.I)
    title = re.sub(r"\s*/\s*ADVERTORIAL\b.*$", "", title, flags=re.I)
    if not title:
        title = urlsplit(url).path.rstrip("/").split("/")[-1].replace("-", " ")
    return clean(title).strip(" |–—-·")


def fetch(session: requests.Session, url: str) -> BeautifulSoup:
    response = session.get(url, timeout=(10, 25))
    response.raise_for_status()
    response.encoding = response.apparent_encoding or response.encoding
    time.sleep(DELAY)
    return BeautifulSoup(response.text, "html.parser")


def discover(session: requests.Session) -> list[Candidate]:
    # The homepage combines fresh stories from the editorial sections.
    listings = [BASE_URL] + [f"{BASE_URL}/{slug}" for slug in SECTIONS]
    found: dict[str, Candidate] = {}
    for base in listings:
        for page in range(PAGES_PER_LISTING):
            url = base + (("?page=1") if page else "")
            try:
                soup = fetch(session, url)
            except requests.RequestException as exc:
                logging.warning("Listing %s failed: %s", url, exc)
                continue
            for anchor in soup.select("a[href]"):
                href = canonical(urljoin(BASE_URL, str(anchor.get("href", ""))))
                if not href.startswith(BASE_URL + "/"):
                    continue
                category = category_for_url(href)
                if not category:
                    continue
                text = card_text(anchor)
                found.setdefault(href, Candidate(
                    href, category, title_from_listing(anchor, text, href), text
                ))
    return list(found.values())


def parse_article(session: requests.Session, candidate: Candidate) -> Item:
    soup = fetch(session, candidate.url)
    canonical_tag = soup.find("link", rel="canonical")
    final_url = candidate.url
    if canonical_tag and canonical_tag.get("href"):
        final_url = canonical(urljoin(candidate.url, str(canonical_tag["href"])))

    heading = soup.find("h1")
    title = clean(heading.get_text(" ", strip=True)) if heading else ""
    title = title or get_meta(soup, "og:title") or candidate.title
    title = re.sub(r"\s*[|–—-]\s*EARCH\.cz\s*$", "", title, flags=re.I)

    description = (
        get_meta(soup, "og:description")
        or get_meta(soup, "description", "name")
    )
    if not description:
        for paragraph in soup.select("main p, article p, .article-content p"):
            text = clean(paragraph.get_text(" ", strip=True))
            if len(text) > 60:
                description = text
                break
    description = description or candidate.listing_text
    if len(description) > 700:
        description = description[:697].rsplit(" ", 1)[0] + "…"

    published = parse_date(get_meta(soup, "article:published_time"))
    published = published or get_jsonld_date(soup)
    if not published:
        time_tag = soup.find("time", attrs={"datetime": True})
        if time_tag:
            published = parse_date(str(time_tag.get("datetime")))
    published = published or parse_date(candidate.listing_text)

    return Item(final_url, title, clean(description), candidate.category, published)


def build_xml(items: list[Item]) -> bytes:
    ET.register_namespace("atom", "http://www.w3.org/2005/Atom")
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "EARCH.cz – Magazín"
    ET.SubElement(channel, "link").text = BASE_URL
    ET.SubElement(channel, "description").text = (
        "Magazín EARCH.cz: architektura, technologie, design, novinky a názory a události."
    )
    ET.SubElement(channel, "language").text = "cs-CZ"
    ET.SubElement(channel, "{http://www.w3.org/2005/Atom}link", {
        "href": "https://rollandko.github.io/Earch-rss/feed.xml",
        "rel": "self",
        "type": "application/rss+xml",
    })
    ET.SubElement(channel, "lastBuildDate").text = format_datetime(
        datetime.now(timezone.utc), usegmt=True
    )
    ET.SubElement(channel, "generator").text = "EARCH Magazín RSS / GitHub Actions"

    for item in items[:MAX_ITEMS]:
        node = ET.SubElement(channel, "item")
        ET.SubElement(node, "title").text = item.title
        ET.SubElement(node, "link").text = item.url
        ET.SubElement(node, "guid", {"isPermaLink": "true"}).text = item.url
        ET.SubElement(node, "category").text = item.category
        if item.published:
            stamp = item.published
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=LOCAL_TZ)
            ET.SubElement(node, "pubDate").text = format_datetime(
                stamp.astimezone(timezone.utc), usegmt=True
            )
        ET.SubElement(node, "description").text = item.description
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
    session = requests.Session()
    session.headers.update({
        "User-Agent": USER_AGENT,
        "Accept": "text/html,application/xhtml+xml",
    })

    candidates = discover(session)
    candidates.sort(
        key=lambda c: parse_date(c.listing_text)
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    if not candidates:
        logging.error("No article links found; leaving any existing feed untouched.")
        return 1

    items: list[Item] = []
    for candidate in candidates[: MAX_ITEMS * 2]:
        try:
            item = parse_article(session, candidate)
            if item.url not in {existing.url for existing in items}:
                items.append(item)
            logging.info("Fetched: %s", item.url)
        except requests.RequestException as exc:
            logging.warning("Skipping %s: %s", candidate.url, exc)
        if len(items) >= MAX_ITEMS:
            break

    if not items:
        logging.error("No articles could be fetched; feed not overwritten.")
        return 1

    items.sort(
        key=lambda item: item.published
        or datetime.min.replace(tzinfo=timezone.utc),
        reverse=True,
    )
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    OUTPUT.write_bytes(build_xml(items))
    logging.info("Wrote %d RSS items to %s", len(items), OUTPUT)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
