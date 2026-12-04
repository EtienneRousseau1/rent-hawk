import copy

from sqlalchemy import func, select

from scraper.adapters.fake import FAKE_LISTINGS, FakeAdapter
from scraper.pipeline import content_hash, run_source
from scraper.schema import Listing, ListingVersion, RawListingRow


def count(session_factory, model) -> int:
    with session_factory() as s:
        return s.scalar(select(func.count()).select_from(model))


def listings_with(**changes_by_id):
    """Copy of the fake listings with per-id field overrides applied."""
    items = copy.deepcopy(FAKE_LISTINGS)
    for item in items:
        item.update(changes_by_id.get(item["id"], {}))
    return items


def test_first_run_inserts_everything(session_factory):
    stats = run_source(FakeAdapter(), session_factory)

    assert (stats.fetched, stats.raw_new, stats.new, stats.failed) == (5, 5, 5, 0)
    assert count(session_factory, Listing) == 5
    assert count(session_factory, RawListingRow) == 5
    assert count(session_factory, ListingVersion) == 0

    with session_factory() as s:
        mission = s.scalar(select(Listing).where(Listing.external_id == "fake-1"))
    assert mission.price_cents == 319500
    assert mission.neighborhood == "Mission"
    assert mission.is_active


def test_rerun_is_idempotent(session_factory):
    run_source(FakeAdapter(), session_factory)
    with session_factory() as s:
        first_seen = s.scalar(select(Listing.last_seen_at).where(Listing.external_id == "fake-1"))

    stats = run_source(FakeAdapter(), session_factory)

    assert (stats.raw_new, stats.new, stats.updated, stats.unchanged) == (0, 0, 0, 5)
    assert count(session_factory, Listing) == 5
    assert count(session_factory, RawListingRow) == 5
    assert count(session_factory, ListingVersion) == 0
    with session_factory() as s:
        last_seen = s.scalar(select(Listing.last_seen_at).where(Listing.external_id == "fake-1"))
    assert last_seen > first_seen


def test_price_change_writes_one_version(session_factory):
    run_source(FakeAdapter(), session_factory)

    stats = run_source(FakeAdapter(listings_with(**{"fake-1": {"price": "$3,350"}})), session_factory)

    assert (stats.raw_new, stats.new, stats.updated, stats.unchanged) == (1, 0, 1, 4)
    with session_factory() as s:
        versions = s.scalars(select(ListingVersion)).all()
        listing = s.scalar(select(Listing).where(Listing.external_id == "fake-1"))
    assert len(versions) == 1
    assert versions[0].listing_id == listing.id
    assert versions[0].price_cents == 335000
    assert versions[0].changed_fields == {"price_cents": {"old": 319500, "new": 335000}}
    assert listing.price_cents == 335000


def test_env_override_simulates_price_change(session_factory, monkeypatch):
    run_source(FakeAdapter(), session_factory)
    monkeypatch.setenv("FAKE_PRICE_OVERRIDES", "fake-2=$4,200")

    stats = run_source(FakeAdapter(), session_factory)

    assert stats.updated == 1
    assert count(session_factory, ListingVersion) == 1


def test_non_price_field_change_is_versioned(session_factory):
    run_source(FakeAdapter(), session_factory)

    run_source(FakeAdapter(listings_with(**{"fake-5": {"bathrooms": "2"}})), session_factory)

    with session_factory() as s:
        version = s.scalar(select(ListingVersion))
    assert version.changed_fields == {"baths": {"old": "1.5", "new": "2"}}


def test_untracked_payload_change_stores_raw_but_no_version(session_factory):
    run_source(FakeAdapter(), session_factory)

    stats = run_source(FakeAdapter(listings_with(**{"fake-3": {"views": 42}})), session_factory)

    assert (stats.raw_new, stats.updated, stats.unchanged) == (1, 0, 5)
    assert count(session_factory, RawListingRow) == 6
    assert count(session_factory, ListingVersion) == 0


def test_bad_listing_does_not_crash_run(session_factory):
    items = listings_with(**{"fake-4": {"price": "call for price"}})

    stats = run_source(FakeAdapter(items), session_factory)

    assert (stats.fetched, stats.new, stats.failed) == (5, 4, 1)
    assert count(session_factory, Listing) == 4
    # The raw payload is still kept for debugging.
    assert count(session_factory, RawListingRow) == 5


def test_content_hash_ignores_key_order():
    assert content_hash({"a": 1, "b": 2}) == content_hash({"b": 2, "a": 1})
    assert content_hash({"a": 1}) != content_hash({"a": 2})
