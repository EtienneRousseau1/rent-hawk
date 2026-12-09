"""Query listings by price, size, location and recency. Shared by the CLI and the API."""

from datetime import timedelta
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator
from sqlalchemy import ColumnElement, Select, func, literal, or_, select
from sqlalchemy.orm import Session

from scraper.models import utcnow
from scraper.schema import Listing, Source

EARTH_RADIUS_MILES = 3958.8

SortKey = Literal["price", "-price", "price_per_sqft", "newest", "distance"]


class ListingFilter(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_price: int | None = None  # dollars
    max_price: int | None = None
    min_beds: Decimal | None = None
    max_beds: Decimal | None = None
    min_baths: Decimal | None = None
    min_sqft: int | None = None
    neighborhoods: list[str] = []  # case-insensitive substring match, any of
    neighborhood_names: list[str] = []  # exact official names, any of (used by the map)
    zip_codes: list[str] = []
    property_types: list[str] = []
    sources: list[str] = []
    near_lat: float | None = None
    near_lng: float | None = None
    radius_miles: float | None = None
    posted_within_days: int | None = None
    active_only: bool = True
    sf_only: bool = False  # only listings inside an SF neighborhood boundary
    sort: SortKey = "price"
    limit: int = 100

    @model_validator(mode="after")
    def _check_location(self):
        if (self.near_lat is None) != (self.near_lng is None):
            raise ValueError("near_lat and near_lng must be given together")
        if self.radius_miles is not None and self.near_lat is None:
            raise ValueError("radius_miles needs near_lat/near_lng")
        if self.sort == "distance" and self.near_lat is None:
            raise ValueError("sort=distance needs near_lat/near_lng")
        return self


def distance_miles(lat: float, lng: float) -> ColumnElement[float]:
    """Haversine great-circle distance from (lat, lng) to each listing, in SQL."""
    dlat = func.radians(Listing.lat - lat)
    dlng = func.radians(Listing.lng - lng)
    a = func.power(func.sin(dlat / 2), 2) + func.cos(func.radians(literal(lat))) * func.cos(
        func.radians(Listing.lat)
    ) * func.power(func.sin(dlng / 2), 2)
    return 2 * EARTH_RADIUS_MILES * func.asin(func.sqrt(a))


def build_query(f: ListingFilter) -> Select:
    distance = distance_miles(f.near_lat, f.near_lng) if f.near_lat is not None else literal(None)
    price_per_sqft = Listing.price_cents / func.nullif(Listing.sqft, 0)
    q = select(
        Listing,
        Source.name.label("source"),
        distance.label("distance_miles"),
        price_per_sqft.label("price_per_sqft_cents"),
    ).join(Source, Source.id == Listing.source_id)

    if f.active_only:
        q = q.where(Listing.is_active)
    if f.sf_only:
        q = q.where(Listing.neighborhood.is_not(None))
    if f.min_price is not None:
        q = q.where(Listing.price_cents >= f.min_price * 100)
    if f.max_price is not None:
        q = q.where(Listing.price_cents <= f.max_price * 100)
    if f.min_beds is not None:
        q = q.where(Listing.beds >= f.min_beds)
    if f.max_beds is not None:
        q = q.where(Listing.beds <= f.max_beds)
    if f.min_baths is not None:
        q = q.where(Listing.baths >= f.min_baths)
    if f.min_sqft is not None:
        q = q.where(Listing.sqft >= f.min_sqft)
    if f.neighborhoods:
        q = q.where(or_(*(Listing.neighborhood.ilike(f"%{n}%") for n in f.neighborhoods)))
    if f.neighborhood_names:
        q = q.where(Listing.neighborhood.in_(f.neighborhood_names))
    if f.zip_codes:
        q = q.where(Listing.zip_code.in_(f.zip_codes))
    if f.property_types:
        q = q.where(func.lower(Listing.property_type).in_([t.lower() for t in f.property_types]))
    if f.sources:
        q = q.where(Source.name.in_(f.sources))
    if f.posted_within_days is not None:
        q = q.where(Listing.posted_at >= utcnow() - timedelta(days=f.posted_within_days))
    if f.radius_miles is not None:
        q = q.where(Listing.lat.is_not(None), distance <= f.radius_miles)

    order = {
        "price": Listing.price_cents.asc(),
        "-price": Listing.price_cents.desc(),
        "price_per_sqft": price_per_sqft.asc().nulls_last(),
        "newest": Listing.posted_at.desc().nulls_last(),
        "distance": distance.asc(),
    }[f.sort]
    return q.order_by(order, Listing.id).limit(f.limit)


def search(session: Session, f: ListingFilter) -> list[dict]:
    results = []
    for listing, source, dist, ppsf in session.execute(build_query(f)):
        results.append(
            {
                "id": listing.id,
                "source": source,
                "external_id": listing.external_id,
                "url": listing.url,
                "title": listing.title,
                "price": listing.price_cents / 100 if listing.price_cents is not None else None,
                "beds": float(listing.beds) if listing.beds is not None else None,
                "baths": float(listing.baths) if listing.baths is not None else None,
                "sqft": listing.sqft,
                "price_per_sqft": round(float(ppsf) / 100, 2) if ppsf is not None else None,
                "address": listing.address,
                "neighborhood": listing.neighborhood,
                "zip_code": listing.zip_code,
                "property_type": listing.property_type,
                "lat": listing.lat,
                "lng": listing.lng,
                "distance_miles": round(dist, 2) if dist is not None else None,
                "posted_at": listing.posted_at.isoformat() if listing.posted_at else None,
                "last_seen_at": listing.last_seen_at.isoformat(),
            }
        )
    return results
