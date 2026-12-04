# Rent Hawk

Scrapes rental listings from multiple sources (Craigslist, property-manager portals,
Zumper/PadMapper, the RentCast API, ...), normalizes them into one schema, tracks
price and field changes over time, and will later dedupe cross-posted units and flag
underpriced listings.

**Status:** Step 1. This is the foundation: database, adapter interface, and an end-to-end
pipeline driven by a fake adapter. There's no real scraping yet.

## How it works

```
adapter.fetch() ──► raw_listings ──► adapter.normalize() ──► listings ──► listing_versions
                    (stored if the                           (upsert;      (row written when
                     payload is new)                          last_seen_at) price/key fields change)
```

| Table              | Purpose                                                                 |
|--------------------|-------------------------------------------------------------------------|
| `sources`          | One row per adapter, created automatically on first run                 |
| `raw_listings`     | Untouched payloads; unique on `(source_id, external_id, content_hash)` |
| `listings`         | One normalized row per listing per source; unique on `(source_id, external_id)` |
| `listing_versions` | History of changes to price, title, beds, baths, sqft, address, neighborhood |

Each listing is processed in its own savepoint, so one bad listing is counted as
`failed` and logged without stopping the run. Every run prints
`fetched / raw_new / new / updated / unchanged / failed` counts.

## Setup

Requires [uv](https://docs.astral.sh/uv/) and Docker.

```bash
cp .env.example .env           # DATABASE_URL + TEST_DATABASE_URL
uv sync                        # installs Python 3.12 + deps into .venv
docker compose up -d --wait    # Postgres 16 on localhost:5433 (also creates renthawk_test)
uv run alembic upgrade head    # create tables
```

## Usage

```bash
uv run python -m scraper run --source fake
# fetched=5 raw_new=5 new=5 updated=0 unchanged=0 failed=0

uv run python -m scraper run --source fake
# fetched=5 raw_new=0 new=0 updated=0 unchanged=5 failed=0

# Simulate a price change on one fake listing
FAKE_PRICE_OVERRIDES='fake-1=$3,350' uv run python -m scraper run --source fake
# fetched=5 raw_new=1 new=0 updated=1 unchanged=4 failed=0
```

## Tests

```bash
uv run pytest
```

Tests run against the `renthawk_test` database (`TEST_DATABASE_URL`). They apply
the real Alembic migrations and truncate the tables before each test.

## Adding a new adapter

1. Create `scraper/adapters/<name>.py` with a subclass of `SourceAdapter`:

   ```python
   from scraper.adapters.base import SourceAdapter
   from scraper.models import NormalizedListing, RawListing

   class CraigslistAdapter(SourceAdapter):
       name = "craigslist"                      # unique; becomes the sources.name row
       base_url = "https://sfbay.craigslist.org"

       def fetch(self) -> list[RawListing]:
           # Return listings exactly as the source gives them. Put everything in
           # `payload`, because it's what gets hashed and stored in raw_listings.
           ...

       def normalize(self, raw: RawListing) -> NormalizedListing:
           # Map raw.payload onto the common schema. Prices go in integer cents.
           # Raise on malformed data; the pipeline counts it as failed and moves on.
           ...
   ```

2. Register it in `scraper/adapters/__init__.py`:

   ```python
   ADAPTERS = {FakeAdapter.name: FakeAdapter, CraigslistAdapter.name: CraigslistAdapter}
   ```

3. Run it with `uv run python -m scraper run --source craigslist`.

Tips:
- `external_id` must be stable for a listing across runs, such as the site's post ID.
  Otherwise every run looks like a new listing.
- Keep volatile, meaningless fields (view counters, timestamps of the scrape itself)
  out of `payload`. Otherwise each run stores a new raw row even when nothing changed.
- Use `scraper/adapters/fake.py` as a reference and add tests alongside it.

## Project layout

```
scraper/
  adapters/base.py   SourceAdapter ABC
  adapters/fake.py   5 hardcoded SF listings
  models.py          Pydantic RawListing / NormalizedListing
  schema.py          SQLAlchemy tables
  db.py              engine / session setup
  config.py          settings from .env
  pipeline.py        run_source(): fetch → store raw → normalize → upsert
  cli.py             python -m scraper run --source <name>
migrations/          Alembic
tests/               pytest (pipeline upsert/versioning)
```
