from scraper.adapters.base import SourceAdapter
from scraper.adapters.fake import FakeAdapter

# Register new adapters here so the CLI can find them by name.
ADAPTERS: dict[str, type[SourceAdapter]] = {
    FakeAdapter.name: FakeAdapter,
}

__all__ = ["ADAPTERS", "FakeAdapter", "SourceAdapter"]
