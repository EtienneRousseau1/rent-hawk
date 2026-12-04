from abc import ABC, abstractmethod

from scraper.models import NormalizedListing, RawListing


class SourceAdapter(ABC):
    """Interface every listing source implements.

    `fetch` pulls listings from the source and returns them untouched as RawListings.
    `normalize` maps one RawListing onto the common NormalizedListing schema and may
    raise on malformed data; the pipeline counts that listing as failed and moves on.
    """

    name: str
    base_url: str | None = None

    @abstractmethod
    def fetch(self) -> list[RawListing]: ...

    @abstractmethod
    def normalize(self, raw: RawListing) -> NormalizedListing: ...
