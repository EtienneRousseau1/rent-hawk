"""Rental listings from property managers' public AppFolio portals.

Many SF property managers publish their vacancies at https://<portal>.appfolio.com/listings,
all built from the same template. Each page embeds a JSON array of map markers (coordinates,
address, rent, beds/baths, detail URL) alongside HTML cards with the title, square footage
and availability. We read both and join them on the listing's detail-page UUID.

AppFolio's robots.txt allows crawling with a 10 second crawl delay, which we respect
between portals.
"""

import json
import logging
import re
import time
from collections.abc import Callable
from decimal import Decimal
from typing import Any

import httpx
from bs4 import BeautifulSoup

from scraper import cleaning
from scraper.adapters.base import SourceAdapter
from scraper.config import settings
from scraper.models import NormalizedListing, RawListing

log = logging.getLogger(__name__)

CRAWL_DELAY_SECONDS = 10
USER_AGENT = "rent-hawk/0.1 (personal apartment search; +https://github.com/EtienneRousseau1/rent-hawk)"
DETAIL_UID = re.compile(r"/listings/detail/([0-9a-f-]{36})")


def portal_url(portal: str) -> str:
    return f"https://{portal}.appfolio.com"


def _text(el) -> str | None:
    return " ".join(el.get_text(" ").split()) if el else None


def _extract_markers(html: str) -> list[dict[str, Any]]:
    """The `markers: [...]` array passed to the page's GoogleMap() call."""
    start = html.find("markers:")
    if start == -1:
        return []
    array_start = html.find("[", start)
    try:
        markers, _ = json.JSONDecoder().raw_decode(html, array_start)
    except ValueError:
        log.warning("Couldn't parse AppFolio map markers")
        return []
    return markers if isinstance(markers, list) else []


def parse_listings_page(html: str, portal: str) -> list[dict[str, Any]]:
    """Turn one portal's /listings page into raw listing dicts (one per unit)."""
    soup = BeautifulSoup(html, "html.parser")
    markers = {}
    for m in _extract_markers(html):
        match = DETAIL_UID.search(m.get("detail_page_url") or "")
        if match:
            markers[match.group(1)] = m

    if soup.select_one(".listings__page-buttons a"):
        log.warning("Portal %s has more than one page of listings; only the first is read", portal)

    items = []
    for card in soup.select(".js-listing-item"):
        link = card.select_one("a[href*='/listings/detail/']")
        match = DETAIL_UID.search(link["href"]) if link else None
        if not match:
            continue
        uid = match.group(1)
        marker = markers.get(uid, {})

        facts = {}
        for item in card.select(".detail-box__item"):
            label, value = _text(item.select_one("dt")), _text(item.select_one("dd"))
            if label and value:
                facts[label.lower()] = value

        sqft = facts.get("square feet") or facts.get("sq. ft.")
        if not sqft:
            sqft_el = _text(card.select_one(".js-listing-square-feet"))
            sqft = sqft_el.split(":")[-1].strip() if sqft_el else None

        pets = _text(card.select_one(".js-listing-pet-policy"))
        items.append(
            {
                "portal": portal,
                "uid": uid,
                "title": _text(card.select_one(".js-listing-title")),
                "address": _text(card.select_one(".js-listing-address")) or marker.get("address"),
                "rent": facts.get("rent") or marker.get("rent_range"),
                "bed_bath": facts.get("bed / bath") or marker.get("unit_specs"),
                "sqft": sqft,
                "available": facts.get("available"),
                "pet_policy": pets.removeprefix("Pet Policy:").strip() if pets else None,
                "lat": marker.get("latitude"),
                "lng": marker.get("longitude"),
            }
        )
    return items


def parse_bed_bath(value: str | None) -> tuple[Decimal | None, Decimal | None]:
    """"2 bd / 1.5 ba", "2 bd, 1 ba", "Studio / 1 ba" -> (beds, baths)."""
    if not value:
        return None, None
    text = value.lower()
    beds = Decimal(0) if "studio" in text else None
    if (m := re.search(r"(\d+(?:\.\d+)?)\s*(?:bd|bed)", text)):
        beds = Decimal(m.group(1))
    baths = Decimal(m.group(1)) if (m := re.search(r"(\d+(?:\.\d+)?)\s*(?:ba|bath)", text)) else None
    return beds, baths


def parse_rent(value: str | None) -> int:
    """"$3,095" or a range like "$3,095 - $3,295" (we take the low end) -> cents."""
    if not value:
        raise cleaning.CleaningError("missing rent")
    return cleaning.parse_price_cents(value.split("-")[0])


class AppFolioAdapter(SourceAdapter):
    name = "appfolio"
    base_url = "https://www.appfolio.com"

    def __init__(
        self,
        portals: list[str] | None = None,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ):
        self.portals = portals if portals is not None else settings.appfolio_portal_list()
        self.client = client
        self.sleep = sleep
        self.failed_portals: list[str] = []

    def fetch(self) -> list[RawListing]:
        client = self.client or httpx.Client(
            headers={"User-Agent": USER_AGENT}, timeout=30, follow_redirects=True
        )
        raws: list[RawListing] = []
        try:
            for i, portal in enumerate(self.portals):
                if i:
                    self.sleep(CRAWL_DELAY_SECONDS)
                try:
                    resp = client.get(f"{portal_url(portal)}/listings/listings")
                    resp.raise_for_status()
                    items = parse_listings_page(resp.text, portal)
                except Exception:
                    # One broken or renamed portal shouldn't stop the others.
                    log.exception("AppFolio portal %s failed", portal)
                    self.failed_portals.append(portal)
                    continue
                log.info("AppFolio %s: %d listings", portal, len(items))
                raws.extend(
                    RawListing(
                        source=self.name,
                        external_id=f"{portal}:{item['uid']}",
                        url=f"{portal_url(portal)}/listings/detail/{item['uid']}",
                        payload=item,
                    )
                    for item in items
                )
        finally:
            if self.client is None:
                client.close()
        return raws

    def normalize(self, raw: RawListing) -> NormalizedListing:
        p = raw.payload
        beds, baths = parse_bed_bath(p.get("bed_bath"))
        if beds is None:
            # Portals mix in retail, offices, parking and single rooms. Apartments always state
            # a bedroom count (or "Studio"); those don't. Title keywords are no good for this:
            # "Parking!" or "home office" shows up in plenty of real apartment titles.
            raise cleaning.CleaningError(f"no bedroom count, likely not an apartment: {p.get('title')!r}")
        if baths == 0:
            # Single rooms (SROs) are often posted as "1 bd / 0 ba": a room with a shared bathroom.
            raise cleaning.CleaningError(f"0 bathrooms, likely a room with shared bath: {p.get('title')!r}")
        lat, lng = p.get("lat"), p.get("lng")
        address = cleaning.clean_address(p.get("address"))
        zip_code = cleaning.clean_zip((re.findall(r"\b\d{5}\b", address or "") or [None])[-1])
        return NormalizedListing(
            source=raw.source,
            external_id=raw.external_id,
            url=raw.url,
            title=p.get("title"),
            price_cents=parse_rent(p.get("rent")),
            beds=beds,
            baths=baths,
            sqft=cleaning.parse_int(re.sub(r"[^\d.]", "", p.get("sqft") or "")),
            address=address,
            lat=lat,
            lng=lng,
            neighborhood=cleaning.resolve_neighborhood(lat, lng, zip_code),
            zip_code=zip_code,
        )
