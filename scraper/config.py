from typing import Any

from pydantic_settings import BaseSettings, SettingsConfigDict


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
