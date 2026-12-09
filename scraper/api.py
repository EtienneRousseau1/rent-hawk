"""Read-only HTTP API for the map UI.

    uv run uvicorn scraper.api:app --reload --port 8000
"""

import json
import statistics
from decimal import Decimal
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from scraper.cleaning import NEIGHBORHOODS_GEOJSON
from scraper.db import make_engine, make_session_factory
from scraper.filters import ListingFilter, SortKey, search
from scraper.schema import Listing, Source

app = FastAPI(title="Rent Hawk API")
_session_factory = make_session_factory(make_engine())


def get_session():
    with _session_factory() as session:
        yield session


SessionDep = Annotated[Session, Depends(get_session)]
CsvList = Annotated[list[str], Query()]


@app.get("/api/listings")
def listings(
    session: SessionDep,
    min_price: int | None = None,
    max_price: int | None = None,
    min_beds: Decimal | None = None,
    max_beds: Decimal | None = None,
    min_baths: Decimal | None = None,
    min_sqft: int | None = None,
    neighborhood: CsvList = [],
    property_type: CsvList = [],
    source: CsvList = [],
    near_lat: float | None = None,
    near_lng: float | None = None,
    radius_miles: float | None = None,
    posted_within_days: int | None = None,
    sort: SortKey = "price",
    sf_only: bool = True,
    limit: int = Query(500, le=2000),
):
    """Listings matching the filters, as a GeoJSON FeatureCollection (unmappable ones are skipped)."""
    try:
        f = ListingFilter(
            min_price=min_price,
            max_price=max_price,
            min_beds=min_beds,
            max_beds=max_beds,
            min_baths=min_baths,
            min_sqft=min_sqft,
            neighborhood_names=neighborhood,
            property_types=property_type,
            sources=source,
            near_lat=near_lat,
            near_lng=near_lng,
            radius_miles=radius_miles,
            posted_within_days=posted_within_days,
            sort=sort,
            sf_only=sf_only,
            limit=limit,
        )
    except ValidationError as e:
        raise HTTPException(422, e.errors(include_url=False, include_context=False)) from e

    rows = search(session, f)
    return {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "id": r["id"],
                "geometry": {"type": "Point", "coordinates": [r["lng"], r["lat"]]},
                "properties": r,
            }
            for r in rows
            if r["lat"] is not None and r["lng"] is not None
        ],
    }


@app.get("/api/neighborhoods")
def neighborhoods(session: SessionDep):
    """SF neighborhood boundaries with active-listing count and median rent per neighborhood."""
    prices: dict[str, list[int]] = {}
    for name, cents in session.execute(
        select(Listing.neighborhood, Listing.price_cents).where(
            Listing.is_active, Listing.neighborhood.is_not(None), Listing.price_cents.is_not(None)
        )
    ):
        prices.setdefault(name, []).append(cents)

    geo = json.loads(NEIGHBORHOODS_GEOJSON.read_text())
    for feature in geo["features"]:
        p = prices.get(feature["properties"]["name"], [])
        feature["properties"]["listing_count"] = len(p)
        feature["properties"]["median_price"] = statistics.median(p) / 100 if p else None
    return geo


@app.get("/api/meta")
def meta(session: SessionDep):
    """Values for populating filter controls. Counts and ranges cover SF listings only."""
    price_min, price_max, total = session.execute(
        select(func.min(Listing.price_cents), func.max(Listing.price_cents), func.count()).where(
            Listing.is_active, Listing.neighborhood.is_not(None)
        )
    ).one()
    return {
        "total_active": total,
        "price_min": price_min / 100 if price_min is not None else None,
        "price_max": price_max / 100 if price_max is not None else None,
        "property_types": sorted(
            t for t in session.scalars(select(Listing.property_type).distinct()) if t
        ),
        "sources": sorted(session.scalars(select(Source.name))),
        "outside_sf": session.scalar(
            select(func.count()).where(Listing.is_active, Listing.neighborhood.is_(None))
        ),
    }
