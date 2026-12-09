"""A small on-disk cache for paid API responses, so re-runs don't spend quota."""

import hashlib
import json
import logging
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from scraper.models import utcnow

log = logging.getLogger(__name__)


class ResponseCache:
    """Stores JSON response bodies keyed by URL + query params, valid for `ttl`.

    Never put secrets (API keys) in `params`: they're part of the key material and
    written to the cache file. Send them as headers instead.
    """

    def __init__(self, directory: Path, ttl: timedelta, now: Callable[[], datetime] = utcnow):
        self.directory = directory
        self.ttl = ttl
        self.now = now

    def _path(self, url: str, params: dict[str, Any]) -> Path:
        key = json.dumps({"url": url, "params": params}, sort_keys=True, default=str)
        return self.directory / f"{hashlib.sha256(key.encode()).hexdigest()[:32]}.json"

    def get(self, url: str, params: dict[str, Any]) -> Any | None:
        """The cached body, or None if there's no entry or it's older than the TTL."""
        path = self._path(url, params)
        try:
            entry = json.loads(path.read_text())
            fetched_at = datetime.fromisoformat(entry["fetched_at"])
        except (FileNotFoundError, ValueError, KeyError):
            return None
        age = self.now() - fetched_at
        if age > self.ttl:
            return None
        log.info("Cache hit (%.1fh old, expires in %.1fh): %s", age / timedelta(hours=1),
                 (self.ttl - age) / timedelta(hours=1), path.name)
        return entry["body"]

    def put(self, url: str, params: dict[str, Any], body: Any) -> None:
        self.directory.mkdir(parents=True, exist_ok=True)
        entry = {"fetched_at": self.now().isoformat(), "url": url, "params": params, "body": body}
        path = self._path(url, params)
        # Write then rename so an interrupted run never leaves a half-written entry.
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(entry))
        tmp.replace(path)

    def clear(self) -> int:
        removed = 0
        for path in self.directory.glob("*.json"):
            path.unlink()
            removed += 1
        return removed


class BudgetExceeded(RuntimeError):
    pass


class RequestBudget:
    """Counts paid API requests per calendar month (UTC) and refuses to go over `limit`.

    State lives in a small JSON file next to the cache. Requests made from anywhere other
    than this tool (another machine, the RentCast dashboard) aren't counted, so keep
    the limit a little under your plan's quota.
    """

    def __init__(self, path: Path, limit: int, now: Callable[[], datetime] = utcnow):
        self.path = path
        self.limit = limit
        self.now = now

    def _month(self) -> str:
        return self.now().strftime("%Y-%m")

    def _load(self) -> dict[str, int]:
        try:
            return json.loads(self.path.read_text())
        except (FileNotFoundError, ValueError):
            return {}

    def used(self) -> int:
        return self._load().get(self._month(), 0)

    def remaining(self) -> int:
        return max(0, self.limit - self.used())

    def spend(self) -> None:
        """Record one request, or raise BudgetExceeded without recording it."""
        counts = self._load()
        month = self._month()
        if counts.get(month, 0) >= self.limit:
            raise BudgetExceeded(
                f"Monthly RentCast budget reached ({self.limit} requests in {month}). "
                "Cached data is still used; raise RENTCAST_MONTHLY_BUDGET to allow more."
            )
        counts[month] = counts.get(month, 0) + 1
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(counts, indent=1, sort_keys=True))
        tmp.replace(self.path)
