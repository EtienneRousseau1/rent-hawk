import pytest
from pydantic import ValidationError

from scraper.adapters.rentcast import RentCastAdapter
from scraper.filters import ListingFilter, search
from scraper.pipeline import run_source
from tests.test_rentcast import FIXTURE

DOLORES_PARK = (37.7596, -122.4269)


@pytest.fixture
def loaded(session_factory):
    run_source(RentCastAdapter(from_file=FIXTURE), session_factory)
    return session_factory


def find(session_factory, **kwargs):
    with session_factory() as s:
        return search(s, ListingFilter(limit=1000, **kwargs))


def test_price_and_beds(loaded):
    rows = find(loaded, min_beds=2, max_price=4500)
    assert rows
    assert all(r["beds"] >= 2 and r["price"] <= 4500 for r in rows)
    assert [r["price"] for r in rows] == sorted(r["price"] for r in rows)


def test_studios_only(loaded):
    rows = find(loaded, max_beds=0)
    assert rows and all(r["beds"] == 0 for r in rows)


def test_neighborhood_and_zip(loaded):
    rows = find(loaded, neighborhoods=["inner sunset"])
    assert rows and all(r["neighborhood"] == "Inner Sunset" for r in rows)
    assert {r["zip_code"] for r in find(loaded, zip_codes=["94110", "94114"])} == {"94110", "94114"}


def test_radius_and_distance_sort(loaded):
    lat, lng = DOLORES_PARK
    rows = find(loaded, near_lat=lat, near_lng=lng, radius_miles=1.0, sort="distance")
    distances = [r["distance_miles"] for r in rows]
    assert rows and all(d <= 1.0 for d in distances)
    assert distances == sorted(distances)
    # Outer Richmond is ~4 miles away.
    assert not any(r["zip_code"] == "94121" for r in rows)


def test_price_per_sqft_sort(loaded):
    ppsf = [r["price_per_sqft"] for r in find(loaded, sort="price_per_sqft")]
    assert ppsf == sorted(ppsf)


def test_property_type_case_insensitive(loaded):
    rows = find(loaded, property_types=["condo"])
    assert rows and all(r["property_type"] == "Condo" for r in rows)


def test_invalid_filters_rejected():
    with pytest.raises(ValidationError):
        ListingFilter(radius_miles=1)  # no center point
    with pytest.raises(ValidationError):
        ListingFilter(neighborhood=["mission"])  # typo'd field name must not be silently ignored
