"""Shared helpers adapters use to turn messy source data into clean listing fields."""

import json
import re
from datetime import datetime
from decimal import Decimal, InvalidOperation
from functools import cache
from pathlib import Path
from typing import Any

from shapely.geometry import Point, shape
from shapely.prepared import prep

NEIGHBORHOODS_GEOJSON = Path(__file__).parent / "data" / "sf_neighborhoods.geojson"

# Monthly rents outside this range are almost always data errors (a $1 placeholder,
# a sale price posted as a rental, a weekly rate). Adjust if you widen the search area.
MIN_RENT_CENTS = 800_00
MAX_RENT_CENTS = 30_000_00

# Fallback when a listing has no coordinates: approximate primary neighborhood per zip.
# Zips span several neighborhoods, so neighborhood_for_point() is preferred.
SF_ZIP_NEIGHBORHOODS = {
    "94102": "Hayes Valley / Tenderloin",
    "94103": "SoMa",
    "94104": "Financial District",
    "94105": "Rincon Hill / SoMa",
    "94107": "Potrero Hill / Dogpatch",
    "94108": "Nob Hill / Chinatown",
    "94109": "Russian Hill / Polk Gulch",
    "94110": "Mission / Bernal Heights",
    "94111": "Financial District / Embarcadero",
    "94112": "Excelsior / Ingleside",
    "94114": "Castro / Noe Valley",
    "94115": "Pacific Heights / Western Addition",
    "94116": "Parkside / Outer Sunset",
    "94117": "Haight-Ashbury / Cole Valley",
    "94118": "Inner Richmond",
    "94121": "Outer Richmond",
    "94122": "Inner Sunset",
    "94123": "Marina / Cow Hollow",
    "94124": "Bayview / Hunters Point",
    "94127": "West Portal / St. Francis Wood",
    "94129": "Presidio",
    "94130": "Treasure Island",
    "94131": "Glen Park / Diamond Heights",
    "94132": "Lakeshore / Stonestown",
    "94133": "North Beach / Telegraph Hill",
    "94134": "Visitacion Valley",
    "94158": "Mission Bay",
}


class CleaningError(ValueError):
    """Raised when a listing is too broken to keep. The pipeline counts it as failed."""


def parse_price_cents(value: Any) -> int:
    """Accept 3195, 3195.0, "3195", "$3,195", "$3,195/mo" and return cents."""
    if value is None or isinstance(value, bool):
        raise CleaningError("missing price")
    text = re.sub(r"(/\s*mo(nth)?|[$,\s])", "", str(value), flags=re.IGNORECASE)
    try:
        cents = int(Decimal(text) * 100)
    except InvalidOperation as e:
        raise CleaningError(f"unparseable price {value!r}") from e
    if not MIN_RENT_CENTS <= cents <= MAX_RENT_CENTS:
        raise CleaningError(f"implausible monthly rent {value!r}")
    return cents


def parse_decimal(value: Any) -> Decimal | None:
    if value is None or value == "":
        return None
    try:
        return Decimal(str(value))
    except InvalidOperation:
        return None


def parse_int(value: Any) -> int | None:
    d = parse_decimal(value)
    return int(d) if d is not None and d > 0 else None


def parse_datetime(value: Any) -> datetime | None:
    if not value:
        return None
    return datetime.fromisoformat(str(value).replace("Z", "+00:00"))


def clean_address(value: Any) -> str | None:
    if not value:
        return None
    return re.sub(r"\s+", " ", str(value)).strip(" ,")


def clean_zip(value: Any) -> str | None:
    match = re.match(r"\d{5}", str(value or "").strip())
    return match.group(0) if match else None


def neighborhood_for_zip(zip_code: str | None) -> str | None:
    return SF_ZIP_NEIGHBORHOODS.get(zip_code or "")


@cache
def _neighborhood_polygons():
    features = json.loads(NEIGHBORHOODS_GEOJSON.read_text())["features"]
    return [(f["properties"]["name"], prep(shape(f["geometry"]))) for f in features]


def neighborhood_for_point(lat: float | None, lng: float | None) -> str | None:
    """Official SF neighborhood (DataSF Analysis Neighborhoods) containing the point.

    Returns None for points outside San Francisco.
    """
    if lat is None or lng is None:
        return None
    point = Point(lng, lat)
    return next((name for name, poly in _neighborhood_polygons() if poly.contains(point)), None)


def resolve_neighborhood(lat: float | None, lng: float | None, zip_code: str | None) -> str | None:
    """Neighborhood from coordinates if we have them, else a best guess from the zip code."""
    if lat is not None and lng is not None:
        return neighborhood_for_point(lat, lng)
    return neighborhood_for_zip(zip_code)


def build_title(
    beds: Decimal | None, baths: Decimal | None, property_type: str | None, neighborhood: str | None
) -> str:
    """e.g. "2BR/1BA Apartment in Mission / Bernal Heights", or "Studio Condo"."""
    parts = []
    if beds is not None:
        size = "Studio" if beds == 0 else f"{beds.normalize():f}BR"
        if baths is not None:
            size += f"/{baths.normalize():f}BA"
        parts.append(size)
    parts.append(property_type or "Rental")
    title = " ".join(parts)
    return f"{title} in {neighborhood}" if neighborhood else title
