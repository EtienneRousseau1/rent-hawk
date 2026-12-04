import argparse
import logging
from dataclasses import asdict

from scraper.adapters import ADAPTERS
from scraper.db import make_engine, make_session_factory
from scraper.pipeline import run_source


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="scraper", description="Rent Hawk listing scraper")
    sub = parser.add_subparsers(dest="command", required=True)
    run = sub.add_parser("run", help="Run one source through the pipeline")
    run.add_argument("--source", required=True, choices=sorted(ADAPTERS))
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

    if args.command == "run":
        engine = make_engine()
        stats = run_source(ADAPTERS[args.source](), make_session_factory(engine))
        print(" ".join(f"{k}={v}" for k, v in asdict(stats).items()))
    return 0
