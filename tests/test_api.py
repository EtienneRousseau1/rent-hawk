import pytest
from fastapi.testclient import TestClient

from scraper import api
from scraper.adapters.rentcast import RentCastAdapter
from scraper.pipeline import run_source
from tests.test_rentcast import FIXTURE


@pytest.fixture
def client(session_factory):
    run_source(RentCastAdapter(from_file=FIXTURE), session_factory)

    def session_override():
        with session_factory() as s:
            yield s

    api.app.dependency_overrides[api.get_session] = session_override
    yield TestClient(api.app)
    api.app.dependency_overrides.clear()


def test_listings_geojson_with_filters(client):
    body = client.get("/api/listings", params={"min_beds": 2, "max_price": 5000}).json()

    assert body["type"] == "FeatureCollection" and body["features"]
    for f in body["features"]:
        lng, lat = f["geometry"]["coordinates"]
        assert 37.6 < lat < 37.9 and -122.6 < lng < -122.3
        assert f["properties"]["beds"] >= 2 and f["properties"]["price"] <= 5000


def test_listings_exact_neighborhood(client):
    feats = client.get("/api/listings", params={"neighborhood": ["Mission", "Marina"]}).json()["features"]
    assert feats and {f["properties"]["neighborhood"] for f in feats} <= {"Mission", "Marina"}


def test_bad_filter_is_422(client):
    assert client.get("/api/listings", params={"radius_miles": 1}).status_code == 422


def test_neighborhoods_have_stats(client):
    feats = client.get("/api/neighborhoods").json()["features"]
    assert len(feats) == 41
    with_listings = [f for f in feats if f["properties"]["listing_count"]]
    assert with_listings and all(f["properties"]["median_price"] > 0 for f in with_listings)


def test_meta(client):
    m = client.get("/api/meta").json()
    assert m["total_active"] == 56
    assert "Apartment" in m["property_types"]
    assert m["price_min"] < m["price_max"]
