from pathlib import Path
from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


PROJECT_ROOT = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    database_url: str = "postgresql+psycopg://renthawk:renthawk@localhost:5433/renthawk"
    test_database_url: str = "postgresql+psycopg://renthawk:renthawk@localhost:5433/renthawk_test"

    # RentCast: where to search, and server-side filters (RentCast range syntax, e.g. "2-4").
    rentcast_api_key: str = ""
    rentcast_city: str = "San Francisco"
    rentcast_state: str = "CA"
    rentcast_price: str = ""
    rentcast_bedrooms: str = ""
    rentcast_property_type: str = ""
    rentcast_max_pages: int = 1
    rentcast_cache_ttl_hours: float = 72
    rentcast_cache_dir: str = ""  # default: <project>/.cache/rentcast
    # Hard cap on real API requests per calendar month. Free plan = 50; keep some margin.
    rentcast_monthly_budget: int = 45

    # AppFolio portal subdomains (<portal>.appfolio.com) of property managers with SF rentals.
    appfolio_portals: str = (
        "progressivesf,amore,apg,ggproperties,improperties,luminor,towerrents,cybus,"
        "chandlerproperties,twobliving"
    )

    def appfolio_portal_list(self) -> list[str]:
        return [p.strip() for p in self.appfolio_portals.split(",") if p.strip()]

    def rentcast_cache_path(self) -> Path:
        return Path(self.rentcast_cache_dir) if self.rentcast_cache_dir else PROJECT_ROOT / ".cache" / "rentcast"

    def rentcast_usage_path(self) -> Path:
        # Deliberately outside the cache directory, so clearing the cache doesn't reset the count.
        return self.rentcast_cache_path().parent / "rentcast-usage.json"

    def rentcast_search_params(self) -> dict[str, Any]:
        params = {
            "city": self.rentcast_city,
            "state": self.rentcast_state,
            "status": "Active",
            "price": self.rentcast_price,
            "bedrooms": self.rentcast_bedrooms,
            "propertyType": self.rentcast_property_type,
        }
        return {k: v for k, v in params.items() if v}


settings = Settings()
