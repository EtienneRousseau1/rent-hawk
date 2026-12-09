# Rent Hawk

Scrapes rental listings from multiple sources (Craigslist, property-manager portals,
Zumper/PadMapper, the RentCast API, ...), normalizes them into one schema, tracks
price and field changes over time, and will later dedupe cross-posted units and flag
underpriced listings.

**Status:** Real listings from SF property managers' AppFolio portals, a RentCast API adapter
(cached, quota-capped), data cleaning, search filters, and a map UI of San Francisco.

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

## Run it locally (map UI)

Two processes: the API (FastAPI, port 8000) and the web app (Vite + React, port 5173).

```bash
# 1. Load some data (no API key needed: synthetic SF sample)
uv run python -m scraper run --source rentcast --from-file tests/fixtures/rentcast_sf_sample.json

# 2. Terminal A: API
uv run uvicorn scraper.api:app --reload --port 8000

# 3. Terminal B: web app
cd web && npm install && npm run dev
```

Open http://localhost:5173. You'll see:

- **SF neighborhood boundaries.** These are the 41 official DataSF "Analysis Neighborhoods".
  Click one, or several, to filter to them.
- **Listings as dots** colored by price per sqft, relative to your current results:
  green is cheap and red is pricey.
- **A sidebar** with rent range, beds, baths, property type, how recently it was listed,
  and sorting. Click a listing to fly to it on the map.

API endpoints (used by the UI, handy with curl too):

| Endpoint | Returns |
|---|---|
| `GET /api/listings?min_beds=2&max_price=4500&neighborhood=Mission` | GeoJSON of matching listings |
| `GET /api/neighborhoods` | Neighborhood polygons with listing count and median rent |
| `GET /api/meta` | Values for the filter controls |

## Real data: AppFolio portals (free, no key)

Many SF property managers list vacancies on public AppFolio portals
(`https://<portal>.appfolio.com/listings`), all built from the same template.

```bash
uv run python -m scraper run --source appfolio
```

- Portals to crawl are set in `APPFOLIO_PORTALS` (comma-separated subdomains); defaults are in
  `scraper/config.py`. To add a property manager, find their `*.appfolio.com/listings` page and
  add the subdomain.
- AppFolio's robots.txt allows crawling with a 10s crawl delay; the adapter waits 10s
  between portals, so 10 portals take about 1.5 minutes. A broken portal is logged and skipped.
- Portals mix in non-apartments. Listings with no bedroom count (retail, offices, parking,
  single rooms) or 0 bathrooms (rooms with a shared bath) are rejected as `failed`, but their
  raw payloads are still kept.
- Some property managers also list Marin and East Bay units. Those are stored, but they get
  no neighborhood and the map hides them (`sf_only`).

## Real data: RentCast

1. Get an API key at https://app.rentcast.io/app/api and put it in `.env` as `RENTCAST_API_KEY`.
2. `uv run python -m scraper run --source rentcast`

Each page of results is one API request (up to 500 listings) and counts against your
monthly quota (the free plan includes 50). Three things keep you inside it:

| Guard | Setting | What it does |
|---|---|---|
| Response cache | `RENTCAST_CACHE_TTL_HOURS=72` | Re-runs within 3 days reuse the saved response and cost **0 requests**. Stored in `.cache/rentcast/`. |
| Page cap | `RENTCAST_MAX_PAGES=1` | Max requests per run. |
| Monthly budget | `RENTCAST_MONTHLY_BUDGET=45` | Hard stop. Real requests are counted per calendar month in `.cache/rentcast-usage.json`; at the cap the loader refuses to call the API (cached data still works). |

`--refresh` ignores the cache and re-fetches, but still counts against the budget.
Requests made outside this tool (another machine, the RentCast dashboard) aren't counted,
which is why the budget sits below 50.

Optional `RENTCAST_PRICE` / `RENTCAST_BEDROOMS` / `RENTCAST_PROPERTY_TYPE` filter on
RentCast's side. Prefer leaving them empty and filtering locally: every distinct
combination is a separate cache entry, so changing them costs new requests.

### How the data gets cleaned

| Problem in the raw data | What we do |
|---|---|
| Prices as `3195`, `"$3,195"`, `"$3,195/mo"` | Parse to integer cents |
| Placeholder or junk prices ($1, sale prices) | Reject outside $800–$30,000/mo; the listing counts as `failed` but its raw payload is kept |
| No neighborhood field | Point-in-polygon on the official SF boundaries, with the zip code as a fallback |
| Listings outside SF | Neighborhood left empty and hidden from the map |
| Fields that change on every fetch (`lastSeenDate`, `daysOnMarket`) | Dropped before hashing, so unchanged listings aren't re-stored |
| No title | Generated, e.g. "2BR/1.5BA Apartment in Mission" |

## CLI usage

```bash
uv run python -m scraper run --source fake
# fetched=5 raw_new=5 new=5 updated=0 unchanged=0 failed=0

uv run python -m scraper run --source fake
# fetched=5 raw_new=0 new=0 updated=0 unchanged=5 failed=0

# Simulate a price change on one fake listing
FAKE_PRICE_OVERRIDES='fake-1=$3,350' uv run python -m scraper run --source fake
# fetched=5 raw_new=1 new=0 updated=1 unchanged=4 failed=0
```

Search from the terminal with the same filters the UI uses:

```bash
# 2+ beds under $4,500 within 1.5 miles of Dolores Park, nearest first
uv run python -m scraper search --beds 2 --max-price 4500 --near 37.7596,-122.4269 --radius 1.5 --sort distance

# Best price per sqft in two neighborhoods
uv run python -m scraper search --neighborhood "mission,inner sunset" --sort price_per_sqft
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
  adapters/rentcast.py  RentCast API adapter
  cleaning.py        shared parsing/cleanup helpers, SF neighborhood lookup
  filters.py         ListingFilter + search() used by the CLI and API
  api.py             FastAPI app for the UI
  data/              SF neighborhood boundaries (DataSF, simplified)
  pipeline.py        run_source(): fetch → store raw → normalize → upsert
  cli.py             python -m scraper run|search
web/                 Vite + React + MapLibre map UI
scripts/             synthetic sample data generator
migrations/          Alembic
tests/               pytest
```
