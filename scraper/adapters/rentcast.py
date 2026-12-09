import json
import logging
from pathlib import Path
from typing import Any

import httpx

from scraper import cleaning
from scraper.adapters.base import SourceAdapter
from scraper.config import settings
from scraper.models import NormalizedListing, RawListing

log = logging.getLogger(__name__)

API_URL = "https://api.rentcast.io/v1/listings/rental/long-term"
PAGE_SIZE = 500  # RentCast's maximum

# These change on every fetch even when the listing itself hasn't, so they're dropped
# from the stored payload. Otherwise each run would store a "new" raw row per listing.
VOLATILE_FIELDS = ("lastSeenDate", "daysOnMarket")


class RentCastAdapter(SourceAdapter):
    """Long-term rental listings from the RentCast API.

    Every request counts against your RentCast plan's monthly quota, so
    RENTCAST_MAX_PAGES caps requests per run (each page is up to 500 listings).
    Pass `from_file` to process a saved API response without making any requests.
    """

    name = "rentcast"
    base_url = "https://www.rentcast.io"

    def __init__(
        self,
        client: httpx.Client | None = None,
        from_file: str | Path | None = None,
        params: dict[str, Any] | None = None,
        max_pages: int | None = None,
    ):
        self.client = client
        self.from_file = Path(from_file) if from_file else None
        self.params = params if params is not None else settings.rentcast_search_params()
        self.max_pages = max_pages if max_pages is not None else settings.rentcast_max_pages

    def fetch(self) -> list[RawListing]:
        items = self._load_file() if self.from_file else self._fetch_api()
        return [
            RawListing(
                source=self.name,
                external_id=str(item["id"]),
                url=f"{self.base_url}/listing/{item['id']}",
                payload={k: v for k, v in item.items() if k not in VOLATILE_FIELDS},
            )
            for item in items
            if item.get("id")
        ]

    def _load_file(self) -> list[dict[str, Any]]:
        return json.loads(self.from_file.read_text())

    def _fetch_api(self) -> list[dict[str, Any]]:
        if self.client is None and not settings.rentcast_api_key:
            raise RuntimeError("RENTCAST_API_KEY is not set. Add it to .env (see README).")
        client = self.client or httpx.Client(
            headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"},
            timeout=30,
        )
        items: list[dict[str, Any]] = []
        try:
            for page in range(self.max_pages):
                resp = client.get(
                    API_URL, params={**self.params, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE}
                )
                resp.raise_for_status()
                batch = resp.json()
                items.extend(batch)
                log.info("RentCast page %d: %d listings", page + 1, len(batch))
                if len(batch) < PAGE_SIZE:
                    break
            else:
                log.warning("Stopped at RENTCAST_MAX_PAGES=%d; more listings may exist", self.max_pages)
        finally:
            if self.client is None:
                client.close()
        return items

    def normalize(self, raw: RawListing) -> NormalizedListing:
        p = raw.payload
        zip_code = cleaning.clean_zip(p.get("zipCode"))
        lat, lng = p.get("latitude"), p.get("longitude")
        neighborhood = cleaning.resolve_neighborhood(lat, lng, zip_code)
        beds = cleaning.parse_decimal(p.get("bedrooms"))
        baths = cleaning.parse_decimal(p.get("bathrooms"))
        property_type = p.get("propertyType") or None
        return NormalizedListing(
            source=raw.source,
            external_id=raw.external_id,
            url=raw.url,
            title=cleaning.build_title(beds, baths, property_type, neighborhood),
            price_cents=cleaning.parse_price_cents(p.get("price")),
            beds=beds,
            baths=baths,
            sqft=cleaning.parse_int(p.get("squareFootage")),
            address=cleaning.clean_address(p.get("formattedAddress")),
            lat=lat,
            lng=lng,
            neighborhood=neighborhood,
            zip_code=zip_code,
            property_type=property_type,
            posted_at=cleaning.parse_datetime(p.get("listedDate")),
        )
