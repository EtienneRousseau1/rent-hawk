from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from scraper.adapters.appfolio import (
    CRAWL_DELAY_SECONDS,
    AppFolioAdapter,
    parse_bed_bath,
    parse_listings_page,
    parse_rent,
)
from scraper.cleaning import CleaningError
from scraper.filters import ListingFilter, search
from scraper.pipeline import run_source

PAGE = (Path(__file__).parent / "fixtures" / "appfolio_listings_sample.html").read_text()


def test_parse_page_joins_cards_with_map_markers():
    items = {i["uid"][:8]: i for i in parse_listings_page(PAGE, "demo")}

    assert len(items) == 4
    mission = items["11111111"]
    assert mission["title"] == "Sunny Mission 1BR with Deck"
    assert mission["rent"] == "$3,450"
    assert mission["sqft"] == "650"
    assert mission["available"] == "NOW"
    assert mission["pet_policy"] == "Cats allowed"
    assert (mission["lat"], mission["lng"]) == (37.7599, -122.4148)
    # Square footage can also come from the separate "Square Feet: N" span.
    assert items["22222222"]["sqft"] == "480"
    # A card with no matching marker still parses, just without coordinates.
    assert items["44444444"]["lat"] is None


@pytest.mark.parametrize(
    "text, expected",
    [
        ("1 bd / 1 ba", (Decimal(1), Decimal(1))),
        ("2 bd, 1.5 ba", (Decimal(2), Decimal("1.5"))),
        ("Studio / 1 ba", (Decimal(0), Decimal(1))),
        (None, (None, None)),
    ],
)
def test_parse_bed_bath(text, expected):
    assert parse_bed_bath(text) == expected


def test_parse_rent_takes_low_end_of_range():
    assert parse_rent("$2,895 - $3,095") == 289500
    with pytest.raises(CleaningError):
        parse_rent("Call for pricing")


def mock_client(pages: dict[str, str | int]):
    def handler(request: httpx.Request) -> httpx.Response:
        body = pages[request.url.host.split(".")[0]]
        return httpx.Response(body, text="error") if isinstance(body, int) else httpx.Response(200, text=body)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_fetch_waits_between_portals_and_survives_a_broken_one():
    sleeps = []
    adapter = AppFolioAdapter(
        portals=["one", "broken", "two"],
        client=mock_client({"one": PAGE, "broken": 404, "two": PAGE}),
        sleep=sleeps.append,
    )

    raws = adapter.fetch()

    assert len(raws) == 8
    assert adapter.failed_portals == ["broken"]
    assert sleeps == [CRAWL_DELAY_SECONDS, CRAWL_DELAY_SECONDS]
    # Same unit on two portals stays distinct.
    assert {r.external_id.split(":")[0] for r in raws} == {"one", "two"}
    assert raws[0].url == "https://one.appfolio.com/listings/detail/11111111-1111-4111-8111-111111111111"


def test_pipeline_end_to_end(session_factory):
    adapter = AppFolioAdapter(portals=["demo"], client=mock_client({"demo": PAGE}), sleep=lambda s: None)

    stats = run_source(adapter, session_factory)

    assert (stats.new, stats.failed) == (3, 1)  # "Call for pricing" is rejected
    with session_factory() as s:
        sf = search(s, ListingFilter(sf_only=True))
        everything = search(s, ListingFilter())
    assert {r["neighborhood"] for r in sf} == {"Mission", "Hayes Valley"}
    assert len(everything) == 3  # the Mill Valley unit is stored, just not "in SF"
    studio = next(r for r in sf if r["beds"] == 0)
    assert (studio["price"], studio["sqft"]) == (2895, 480)


def raw_with(**payload):
    from scraper.models import RawListing

    base = {"title": "Nice 1BR", "rent": "$3,000", "bed_bath": "1 bd / 1 ba", "address": "1 A St, San Francisco, CA 94110"}
    return RawListing(source="appfolio", external_id="x", url="u", payload={**base, **payload})


@pytest.mark.parametrize(
    "payload",
    [
        {"title": "Prime Grant Avenue retail space for lease", "bed_bath": "Retail, 2,293 Sq. Ft."},
        {"title": "Top-Floor Professional Office Suite", "bed_bath": "1,600 Sq. Ft."},
        {"title": "Private Office Space On Union", "bed_bath": "Office"},
        {"title": "Spacious Garage Parking", "bed_bath": ""},
        {"title": "Single Rooms Available", "bed_bath": "155 Sq. Ft."},
        {"title": "Room in North Beach", "bed_bath": "1 bd / 0 ba"},
    ],
)
def test_non_apartments_are_rejected(payload):
    with pytest.raises(CleaningError):
        AppFolioAdapter(portals=[]).normalize(raw_with(**payload))


def test_regular_apartment_passes():
    assert AppFolioAdapter(portals=[]).normalize(raw_with()).beds == Decimal(1)


def test_apartment_mentioning_parking_or_office_is_kept():
    raw = raw_with(title="Charming 1BR! Parking! Home office nook!", bed_bath="1 bd / 1 ba")
    assert AppFolioAdapter(portals=[]).normalize(raw).beds == Decimal(1)
