import hashlib
import json
import logging
from dataclasses import asdict, dataclass
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, sessionmaker

from scraper.adapters.base import SourceAdapter
from scraper.models import NormalizedListing, RawListing, utcnow
from scraper.schema import Listing, ListingVersion, RawListingRow, Source

log = logging.getLogger(__name__)

# Changes to these fields write a listing_versions row.
TRACKED_FIELDS = ("price_cents", "title", "beds", "baths", "sqft", "address", "neighborhood")
# Copied onto the listing row on every upsert.
UPDATABLE_FIELDS = (*TRACKED_FIELDS, "url", "lat", "lng", "posted_at", "zip_code", "property_type")


@dataclass
class RunStats:
    fetched: int = 0
    raw_new: int = 0
    new: int = 0
    updated: int = 0
    unchanged: int = 0
    failed: int = 0


def content_hash(payload: dict[str, Any]) -> str:
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _json_safe(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return value


def get_or_create_source(session: Session, adapter: SourceAdapter) -> Source:
    source = session.scalar(select(Source).where(Source.name == adapter.name))
    if source is None:
        source = Source(name=adapter.name, base_url=adapter.base_url)
        session.add(source)
        session.flush()
    return source


def store_raw(session: Session, source_id: int, raw: RawListing) -> bool:
    """Insert the raw payload unless this exact content is already stored. Returns True if new."""
    stmt = (
        insert(RawListingRow)
        .values(
            source_id=source_id,
            external_id=raw.external_id,
            url=raw.url,
            payload=raw.payload,
            content_hash=content_hash(raw.payload),
            fetched_at=raw.fetched_at,
        )
        .on_conflict_do_nothing(constraint="uq_raw_listing_content")
        .returning(RawListingRow.id)
    )
    return session.execute(stmt).scalar_one_or_none() is not None


def upsert_listing(session: Session, source_id: int, item: NormalizedListing) -> str:
    """Insert or update a listing. Returns "new", "updated" or "unchanged"."""
    now = utcnow()
    listing = session.scalar(
        select(Listing)
        .where(Listing.source_id == source_id, Listing.external_id == item.external_id)
        .with_for_update()
    )

    if listing is None:
        session.add(
            Listing(
                source_id=source_id,
                external_id=item.external_id,
                first_seen_at=now,
                last_seen_at=now,
                is_active=True,
                **{f: getattr(item, f) for f in UPDATABLE_FIELDS},
            )
        )
        session.flush()
        return "new"

    changed = {
        f: {"old": _json_safe(getattr(listing, f)), "new": _json_safe(getattr(item, f))}
        for f in TRACKED_FIELDS
        if getattr(listing, f) != getattr(item, f)
    }

    for f in UPDATABLE_FIELDS:
        setattr(listing, f, getattr(item, f))
    listing.last_seen_at = now
    listing.is_active = True

    if changed:
        session.add(
            ListingVersion(listing_id=listing.id, price_cents=item.price_cents, changed_fields=changed)
        )
    session.flush()
    return "updated" if changed else "unchanged"


def run_source(adapter: SourceAdapter, session_factory: sessionmaker[Session]) -> RunStats:
    """fetch → store raw → normalize → upsert listing, for every listing the adapter returns."""
    stats = RunStats()
    raws = adapter.fetch()
    stats.fetched = len(raws)

    with session_factory() as session:
        source_id = get_or_create_source(session, adapter).id
        session.commit()

        for raw in raws:
            # Each step runs in its own savepoint so one bad listing can't poison the run.
            # The raw row is kept even if normalization fails, for later debugging.
            try:
                with session.begin_nested():
                    if store_raw(session, source_id, raw):
                        stats.raw_new += 1
                with session.begin_nested():
                    outcome = upsert_listing(session, source_id, adapter.normalize(raw))
                setattr(stats, outcome, getattr(stats, outcome) + 1)
            except Exception:
                stats.failed += 1
                log.exception("Failed to process %s listing %s", adapter.name, raw.external_id)
        session.commit()

    log.info("Run complete for %s: %s", adapter.name, asdict(stats))
    return stats
