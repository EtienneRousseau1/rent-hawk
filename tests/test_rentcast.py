import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from scraper import cleaning
from scraper.adapters.rentcast import API_URL, PAGE_SIZE, RentCastAdapter
from scraper.models import RawListing
from scraper.pipeline import run_source

FIXTURE = Path(__file__).parent / "fixtures" / "rentcast_sf_sample.json"


def sample() -> list[dict]:
    return json.loads(FIXTURE.read_text())


@pytest.mark.parametrize(
    "raw, cents",
    [(3195, 319500), (3195.5, 319550), ("3195", 319500), ("$3,195", 319500), ("$3,195/mo", 319500)],
)
def test_parse_price_cents(raw, cents):
    assert cleaning.parse_price_cents(raw) == cents


@pytest.mark.parametrize("raw", [None, 1, "call for price", 999_999])
def test_parse_price_rejects_junk(raw):
    with pytest.raises(cleaning.CleaningError):
        cleaning.parse_price_cents(raw)


@pytest.mark.parametrize(
    "lat, lng, expected",
    [
        (37.7616, -122.4750, "Inner Sunset"),
        (37.8005, -122.4360, "Marina"),
        (37.7527, -122.4155, "Mission"),
        (37.8044, -122.2712, None),  # Oakland
    ],
)
def test_neighborhood_for_point(lat, lng, expected):
    assert cleaning.neighborhood_for_point(lat, lng) == expected


def test_resolve_neighborhood_falls_back_to_zip():
    assert cleaning.resolve_neighborhood(None, None, "94122") == "Inner Sunset"


def test_build_title():
    assert cleaning.build_title(Decimal(0), Decimal(1), "Condo", None) == "Studio/1BA Condo"
    assert (
        cleaning.build_title(Decimal(2), Decimal("1.5"), "Apartment", "Mission")
        == "2BR/1.5BA Apartment in Mission"
    )


def test_normalize_maps_and_cleans_fields():
    item = {
        "id": "123-Main-St",
        "formattedAddress": "  123 Main St,  San Francisco, CA 94110 ",
        "zipCode": "94110-1234",
        "latitude": 37.75,
        "longitude": -122.42,
        "propertyType": "Apartment",
        "bedrooms": 2,
        "bathrooms": 1.5,
        "squareFootage": 950,
        "price": 4100,
        "listedDate": "2026-12-01T00:00:00.000Z",
        "lastSeenDate": "2026-12-08T03:00:00.000Z",
    }
    raw = RawListing(source="rentcast", external_id=item["id"], url="u", payload=item)

    n = RentCastAdapter(params={}).normalize(raw)

    assert n.price_cents == 410000
    assert n.address == "123 Main St, San Francisco, CA 94110"
    assert n.zip_code == "94110"
    assert n.neighborhood == "Mission"  # from coordinates, not the zip code
    assert n.title == "2BR/1.5BA Apartment in Mission"
    assert (n.beds, n.baths, n.sqft) == (Decimal(2), Decimal("1.5"), 950)
    assert n.posted_at.isoformat() == "2026-12-01T00:00:00+00:00"


def test_fetch_drops_volatile_fields_and_rows_without_id():
    raws = RentCastAdapter(from_file=FIXTURE).fetch()

    assert len(raws) == len(sample()) - 1  # the row with id=None is skipped
    assert all("lastSeenDate" not in r.payload and "daysOnMarket" not in r.payload for r in raws)


def test_fetch_paginates_until_short_page():
    pages = [[{"id": f"a{i}"} for i in range(PAGE_SIZE)], [{"id": "b1"}, {"id": "b2"}]]
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url).startswith(API_URL)
        seen.append(dict(request.url.params))
        return httpx.Response(200, json=pages[len(seen) - 1])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    raws = RentCastAdapter(client=client, params={"city": "San Francisco"}, max_pages=5).fetch()

    assert len(raws) == PAGE_SIZE + 2
    assert [p["offset"] for p in seen] == ["0", str(PAGE_SIZE)]
    assert seen[0]["city"] == "San Francisco"


def test_fetch_respects_max_pages():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=[{"id": f"x{len(calls)}-{i}"} for i in range(PAGE_SIZE)])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    RentCastAdapter(client=client, params={}, max_pages=2).fetch()

    assert len(calls) == 2


def test_pipeline_loads_sample_and_rejects_junk(session_factory):
    stats = run_source(RentCastAdapter(from_file=FIXTURE), session_factory)

    assert stats.failed == 2  # placeholder $1 price and missing price
    assert stats.new == len(sample()) - 3

    again = run_source(RentCastAdapter(from_file=FIXTURE), session_factory)
    assert (again.raw_new, again.new, again.updated) == (0, 0, 0)
