import argparse
import logging
from dataclasses import asdict
from decimal import Decimal

from scraper.adapters import ADAPTERS, RentCastAdapter
from scraper.cache import BudgetExceeded
from scraper.db import make_engine, make_session_factory
from scraper.filters import ListingFilter, search
from scraper.pipeline import run_source


def _csv(value: str) -> list[str]:
    return [v.strip() for v in value.split(",") if v.strip()]


def _latlng(value: str) -> tuple[float, float]:
    lat, lng = (float(v) for v in value.split(","))
    return lat, lng


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="scraper", description="Rent Hawk listing scraper")
    sub = parser.add_subparsers(dest="command", required=True)

    run = sub.add_parser("run", help="Run one source through the pipeline")
    run.add_argument("--source", required=True, choices=sorted(ADAPTERS))
    run.add_argument(
        "--from-file", help="rentcast only: process a saved API response instead of calling the API"
    )
    run.add_argument(
        "--refresh", action="store_true", help="rentcast only: ignore cached API responses and re-fetch"
    )

    s = sub.add_parser("search", help="Filter stored listings")
    s.add_argument("--min-price", type=int, help="dollars/month")
    s.add_argument("--max-price", type=int, help="dollars/month")
    s.add_argument("--beds", type=Decimal, dest="min_beds", help="minimum bedrooms (0 = studio)")
    s.add_argument("--max-beds", type=Decimal)
    s.add_argument("--baths", type=Decimal, dest="min_baths", help="minimum bathrooms")
    s.add_argument("--min-sqft", type=int)
    s.add_argument("--neighborhood", type=_csv, default=[], dest="neighborhoods", help='e.g. "mission,castro"')
    s.add_argument("--zip", type=_csv, default=[], dest="zip_codes")
    s.add_argument("--type", type=_csv, default=[], dest="property_types", help='e.g. "Apartment,Condo"')
    s.add_argument("--source", type=_csv, default=[], dest="sources")
    s.add_argument("--near", type=_latlng, help='"lat,lng" e.g. "37.7596,-122.4269" (Dolores Park)')
    s.add_argument("--radius", type=float, dest="radius_miles", help="miles from --near")
    s.add_argument("--posted-within", type=int, dest="posted_within_days", help="days")
    s.add_argument("--include-inactive", action="store_true")
    s.add_argument("--sf-only", action="store_true", help="only listings inside SF neighborhood boundaries")
    s.add_argument("--sort", default="price", choices=["price", "-price", "price_per_sqft", "newest", "distance"])
    s.add_argument("--limit", type=int, default=25)
    return parser


def print_results(rows: list[dict]) -> None:
    if not rows:
        print("No listings match.")
        return
    header = f"{'PRICE':>7}  {'BD/BA':<7} {'SQFT':>5} {'$/SQFT':>6}  {'MI':>4}  {'NEIGHBORHOOD':<28} ADDRESS"
    print(header)
    print("-" * len(header))
    for r in rows:
        beds = "Studio" if r["beds"] == 0 else f"{r['beds']:g}" if r["beds"] is not None else "?"
        baths = f"{r['baths']:g}" if r["baths"] is not None else "?"
        print(
            f"${r['price']:>6,.0f}  {beds + '/' + baths:<7} {r['sqft'] or '':>5} "
            f"{r['price_per_sqft'] or '':>6}  {r['distance_miles'] if r['distance_miles'] is not None else '':>4}  "
            f"{(r['neighborhood'] or '')[:28]:<28} {r['address']}"
        )
    print(f"\n{len(rows)} listing(s)")


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    session_factory = make_session_factory(make_engine())

    if args.command == "run":
        if (args.from_file or args.refresh) and args.source != RentCastAdapter.name:
            raise SystemExit("--from-file and --refresh are only supported for --source rentcast")
        if args.source == RentCastAdapter.name:
            adapter = RentCastAdapter(from_file=args.from_file, refresh=args.refresh)
        else:
            adapter = ADAPTERS[args.source]()
        try:
            stats = run_source(adapter, session_factory)
        except BudgetExceeded as e:
            raise SystemExit(str(e)) from None
        print(" ".join(f"{k}={v}" for k, v in asdict(stats).items()))

    elif args.command == "search":
        near_lat, near_lng = args.near if args.near else (None, None)
        f = ListingFilter(
            **{k: v for k, v in vars(args).items() if k not in ("command", "near", "include_inactive")},
            near_lat=near_lat,
            near_lng=near_lng,
            active_only=not args.include_inactive,
        )
        with session_factory() as session:
            print_results(search(session, f))
    return 0
