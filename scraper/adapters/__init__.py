from scraper.adapters.appfolio import AppFolioAdapter
from scraper.adapters.base import SourceAdapter
from scraper.adapters.fake import FakeAdapter
from scraper.adapters.rentcast import RentCastAdapter

# Register new adapters here so the CLI can find them by name.
ADAPTERS: dict[str, type[SourceAdapter]] = {
    AppFolioAdapter.name: AppFolioAdapter,
    FakeAdapter.name: FakeAdapter,
    RentCastAdapter.name: RentCastAdapter,
}

__all__ = ["ADAPTERS", "AppFolioAdapter", "FakeAdapter", "RentCastAdapter", "SourceAdapter"]
