import json
import logging
from datetime import timedelta
from pathlib import Path
from typing import Any

import httpx

from scraper import cleaning
from scraper.adapters.base import SourceAdapter
from scraper.cache import RequestBudget, ResponseCache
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
    RENTCAST_MAX_PAGES caps requests per run (each page is up to 500 listings), and
    responses are cached on disk for RENTCAST_CACHE_TTL_HOURS (default 72). Pass
    `refresh=True` to ignore the cache, or `from_file` to process a saved API response.
    A monthly budget (RENTCAST_MONTHLY_BUDGET, default 45) is a hard stop on real requests.
    """

    name = "rentcast"
    base_url = "https://www.rentcast.io"

    def __init__(
        self,
        client: httpx.Client | None = None,
        from_file: str | Path | None = None,
        params: dict[str, Any] | None = None,
        max_pages: int | None = None,
        cache: ResponseCache | None = None,
        refresh: bool = False,
        budget: RequestBudget | None = None,
    ):
        self.client = client
        self.from_file = Path(from_file) if from_file else None
        self.params = params if params is not None else settings.rentcast_search_params()
        self.max_pages = max_pages if max_pages is not None else settings.rentcast_max_pages
        self.cache = cache or ResponseCache(
            settings.rentcast_cache_path(), timedelta(hours=settings.rentcast_cache_ttl_hours)
        )
        self.refresh = refresh
        self.budget = budget or RequestBudget(
            settings.rentcast_usage_path(), settings.rentcast_monthly_budget
        )
        self.requests_made = 0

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
        client = self.client
        items: list[dict[str, Any]] = []
        try:
            for page in range(self.max_pages):
                params = {**self.params, "limit": PAGE_SIZE, "offset": page * PAGE_SIZE}
                batch = None if self.refresh else self.cache.get(API_URL, params)
                if batch is None:
                    client = client or self._make_client()
                    # Counted before sending: a request that errors may still be billed.
                    self.budget.spend()
                    resp = client.get(API_URL, params=params)
                    resp.raise_for_status()  # errors are never cached
                    self.requests_made += 1
                    batch = resp.json()
                    self.cache.put(API_URL, params, batch)
                log.info("RentCast page %d: %d listings", page + 1, len(batch))
                items.extend(batch)
                if len(batch) < PAGE_SIZE:
                    break
            else:
                log.warning("Stopped at RENTCAST_MAX_PAGES=%d; more listings may exist", self.max_pages)
        finally:
            if client is not None and self.client is None:
                client.close()
        log.info(
            "RentCast API requests this run: %d (%d of %d left this month)",
            self.requests_made, self.budget.remaining(), self.budget.limit,
        )
        return items

    def _make_client(self) -> httpx.Client:
        if not settings.rentcast_api_key:
            raise RuntimeError("RENTCAST_API_KEY is not set. Add it to .env (see README).")
        # The key goes in a header, never in params, so it isn't written to the cache.
        return httpx.Client(
            headers={"X-Api-Key": settings.rentcast_api_key, "Accept": "application/json"},
            timeout=30,
        )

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
