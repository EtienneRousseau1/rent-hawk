from datetime import datetime, timezone
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class RawListing(BaseModel):
    """A listing exactly as the source returned it."""

    source: str
    external_id: str
    url: str
    payload: dict[str, Any]
    fetched_at: datetime = Field(default_factory=utcnow)


class NormalizedListing(BaseModel):
    """A listing mapped onto the common `listings` schema."""

    source: str
    external_id: str
    url: str
    title: str | None = None
    price_cents: int | None = None
    beds: Decimal | None = None
    baths: Decimal | None = None
    sqft: int | None = None
    address: str | None = None
    lat: float | None = None
    lng: float | None = None
    neighborhood: str | None = None
    zip_code: str | None = None
    property_type: str | None = None
    posted_at: datetime | None = None
