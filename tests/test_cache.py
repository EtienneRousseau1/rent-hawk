from datetime import datetime, timedelta, timezone

import httpx
import pytest

from scraper.adapters.rentcast import PAGE_SIZE, RentCastAdapter
from scraper.cache import ResponseCache

URL = "https://api.example.com/things"


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 1, tzinfo=timezone.utc)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def cache(tmp_path, clock):
    return ResponseCache(tmp_path, ttl=timedelta(days=3), now=clock)


def test_hit_within_ttl_miss_after(cache, clock):
    cache.put(URL, {"a": 1}, [{"id": "x"}])

    clock.advance(days=2, hours=23)
    assert cache.get(URL, {"a": 1}) == [{"id": "x"}]

    clock.advance(hours=2)  # now just over 3 days old
    assert cache.get(URL, {"a": 1}) is None


def test_key_depends_on_params_not_their_order(cache):
    cache.put(URL, {"a": 1, "b": 2}, "body")
    assert cache.get(URL, {"b": 2, "a": 1}) == "body"
    assert cache.get(URL, {"a": 1, "b": 3}) is None
    assert cache.get(URL + "/other", {"a": 1, "b": 2}) is None


def test_corrupt_entry_is_a_miss(cache, tmp_path):
    cache.put(URL, {}, "body")
    next(tmp_path.glob("*.json")).write_text("{not json")
    assert cache.get(URL, {}) is None


def test_clear(cache):
    cache.put(URL, {"p": 1}, 1)
    cache.put(URL, {"p": 2}, 2)
    assert cache.clear() == 2
    assert cache.get(URL, {"p": 1}) is None


def counting_client(pages):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json=pages[min(len(calls), len(pages)) - 1])

    return httpx.Client(transport=httpx.MockTransport(handler)), calls


def adapter(client, cache, **kw):
    return RentCastAdapter(client=client, params={"city": "San Francisco"}, max_pages=3, cache=cache, **kw)


def test_rerun_within_ttl_makes_no_requests(cache, clock):
    client, calls = counting_client([[{"id": "a"}, {"id": "b"}]])

    first = adapter(client, cache)
    assert len(first.fetch()) == 2
    assert first.requests_made == 1

    clock.advance(days=1)
    second = adapter(client, cache)
    assert len(second.fetch()) == 2
    assert second.requests_made == 0
    assert len(calls) == 1


def test_expired_cache_refetches(cache, clock):
    client, calls = counting_client([[{"id": "a"}]])
    adapter(client, cache).fetch()

    clock.advance(days=3, minutes=1)
    again = adapter(client, cache)
    again.fetch()

    assert again.requests_made == 1 and len(calls) == 2


def test_refresh_bypasses_cache_and_updates_it(cache, clock):
    client, calls = counting_client([[{"id": "old"}], [{"id": "new"}]])
    adapter(client, cache).fetch()

    refreshed = adapter(client, cache, refresh=True).fetch()
    assert [r.external_id for r in refreshed] == ["new"]

    # The refreshed response is what later runs reuse.
    assert [r.external_id for r in adapter(client, cache).fetch()] == ["new"]
    assert len(calls) == 2


def test_each_page_cached_separately(cache):
    full = [{"id": f"p1-{i}"} for i in range(PAGE_SIZE)]
    client, calls = counting_client([full, [{"id": "p2-0"}]])

    assert len(adapter(client, cache).fetch()) == PAGE_SIZE + 1
    assert len(calls) == 2
    assert len(adapter(client, cache).fetch()) == PAGE_SIZE + 1
    assert len(calls) == 2


def test_errors_are_not_cached(cache):
    calls = []

    def handler(request):
        calls.append(request)
        if len(calls) == 1:
            return httpx.Response(429, json={"error": "rate limited"})
        return httpx.Response(200, json=[{"id": "a"}])

    client = httpx.Client(transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        adapter(client, cache).fetch()

    assert len(adapter(client, cache).fetch()) == 1
    assert len(calls) == 2


def test_cached_run_needs_no_api_key(cache, monkeypatch):
    client, _ = counting_client([[{"id": "a"}]])
    adapter(client, cache).fetch()

    from scraper.config import settings

    monkeypatch.setattr(settings, "rentcast_api_key", "")
    no_client = RentCastAdapter(params={"city": "San Francisco"}, max_pages=3, cache=cache)
    assert len(no_client.fetch()) == 1


from scraper.cache import BudgetExceeded, RequestBudget  # noqa: E402


@pytest.fixture
def budget(tmp_path, clock):
    return RequestBudget(tmp_path / "usage.json", limit=2, now=clock)


def test_budget_blocks_at_limit_and_resets_next_month(budget, clock):
    budget.spend()
    budget.spend()
    assert budget.remaining() == 0
    with pytest.raises(BudgetExceeded):
        budget.spend()
    assert budget.used() == 2  # a refused request isn't counted

    clock.t = datetime(2027, 1, 1, tzinfo=timezone.utc)
    assert budget.remaining() == 2


def test_budget_stops_adapter_but_cache_still_serves(cache, budget, clock):
    client, calls = counting_client([[{"id": "a"}]])
    adapter(client, cache, budget=budget).fetch()
    adapter(client, cache, budget=budget, refresh=True).fetch()
    assert len(calls) == 2

    # Over budget: --refresh can't make a request...
    with pytest.raises(BudgetExceeded):
        adapter(client, cache, budget=budget, refresh=True).fetch()
    assert len(calls) == 2
    # ...but a normal run still works from cache.
    assert len(adapter(client, cache, budget=budget).fetch()) == 1


def test_errored_requests_still_count(cache, budget):
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    with pytest.raises(httpx.HTTPStatusError):
        adapter(client, cache, budget=budget).fetch()
    assert budget.used() == 1


def test_clearing_cache_does_not_reset_budget(tmp_path, monkeypatch):
    from scraper.config import settings

    monkeypatch.setattr(settings, "rentcast_cache_dir", str(tmp_path / "rentcast"))
    a = RentCastAdapter(params={})
    assert not a.budget.path.is_relative_to(a.cache.directory)
