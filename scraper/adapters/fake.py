import copy
import os
from datetime import datetime
from decimal import Decimal
from typing import Any

from scraper import cleaning
from scraper.adapters.base import SourceAdapter
from scraper.models import NormalizedListing, RawListing

# Payloads deliberately look "source-shaped" (string prices, mixed keys) so that
# normalize() has real work to do, like a real adapter would.
FAKE_LISTINGS: list[dict[str, Any]] = [
    {
        "id": "fake-1",
        "title": "Sunny 1BR in the Mission",
        "price": "$3,195",
        "bedrooms": "1",
        "bathrooms": "1",
        "sqft": "620",
        "address": "3100 24th St, San Francisco, CA",
        "lat": 37.7527,
        "lng": -122.4155,
        "hood": "Mission",
        "posted": "2026-11-28T09:15:00-08:00",
    },
    {
        "id": "fake-2",
        "title": "Victorian 2BR flat near Alamo Square",
        "price": "$4,450",
        "bedrooms": "2",
        "bathrooms": "1",
        "sqft": "1050",
        "address": "800 Hayes St, San Francisco, CA",
        "lat": 37.7764,
        "lng": -122.4310,
        "hood": "Alamo Square",
        "posted": "2026-11-30T14:02:00-08:00",
    },
    {
        "id": "fake-3",
        "title": "Studio with bay views, Russian Hill",
        "price": "$2,650",
        "bedrooms": "0",
        "bathrooms": "1",
        "sqft": "430",
        "address": "1200 Hyde St, San Francisco, CA",
        "lat": 37.7942,
        "lng": -122.4170,
        "hood": "Russian Hill",
        "posted": "2026-12-01T08:45:00-08:00",
    },
    {
        "id": "fake-4",
        "title": "3BR/2BA house in the Sunset with garage",
        "price": "$5,800",
        "bedrooms": "3",
        "bathrooms": "2",
        "sqft": "1600",
        "address": "1500 Judah St, San Francisco, CA",
        "lat": 37.7616,
        "lng": -122.4750,
        "hood": "Inner Sunset",
        "posted": "2026-12-02T11:30:00-08:00",
    },
    {
        "id": "fake-5",
        "title": "Remodeled 2BR/1.5BA in Noe Valley",
        "price": "$4,995",
        "bedrooms": "2",
        "bathrooms": "1.5",
        "sqft": "980",
        "address": "4000 24th St, San Francisco, CA",
        "lat": 37.7510,
        "lng": -122.4330,
        "hood": "Noe Valley",
        "posted": "2026-12-02T17:20:00-08:00",
    },
]


def _parse_price_cents(price: str) -> int:
    dollars = Decimal(price.replace("$", "").replace(",", "").strip())
    return int(dollars * 100)


def _parse_overrides(spec: str) -> dict[str, str]:
    """Parse FAKE_PRICE_OVERRIDES like "fake-1=$3,400;fake-2=$4,000"."""
    overrides = {}
    for part in filter(None, (p.strip() for p in spec.split(";"))):
        external_id, _, price = part.partition("=")
        overrides[external_id.strip()] = price.strip()
    return overrides


class FakeAdapter(SourceAdapter):
    """Returns hardcoded SF listings. Used to exercise the pipeline end to end.

    Set FAKE_PRICE_OVERRIDES="fake-1=$3,400" to simulate a price change.
    """

    name = "fake"
    base_url = "https://example.com"

    def __init__(self, listings: list[dict[str, Any]] | None = None):
        self.listings = copy.deepcopy(listings if listings is not None else FAKE_LISTINGS)
        overrides = _parse_overrides(os.environ.get("FAKE_PRICE_OVERRIDES", ""))
        for item in self.listings:
            if item.get("id") in overrides:
                item["price"] = overrides[item["id"]]

    def fetch(self) -> list[RawListing]:
        return [
            RawListing(
                source=self.name,
                external_id=item["id"],
                url=f"{self.base_url}/listings/{item['id']}",
                payload=item,
            )
            for item in self.listings
        ]

    def normalize(self, raw: RawListing) -> NormalizedListing:
        p = raw.payload
        return NormalizedListing(
            source=raw.source,
            external_id=raw.external_id,
            url=raw.url,
            title=p.get("title"),
            price_cents=_parse_price_cents(p["price"]),
            beds=Decimal(p["bedrooms"]) if p.get("bedrooms") is not None else None,
            baths=Decimal(p["bathrooms"]) if p.get("bathrooms") is not None else None,
            sqft=int(p["sqft"]) if p.get("sqft") else None,
            address=p.get("address"),
            lat=p.get("lat"),
            lng=p.get("lng"),
            neighborhood=cleaning.neighborhood_for_point(p.get("lat"), p.get("lng")) or p.get("hood"),
            posted_at=datetime.fromisoformat(p["posted"]) if p.get("posted") else None,
        )
