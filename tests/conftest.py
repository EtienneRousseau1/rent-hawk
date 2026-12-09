import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text

from scraper.config import settings
from scraper.db import make_engine, make_session_factory


@pytest.fixture(autouse=True)
def isolated_rentcast_cache(tmp_path, monkeypatch):
    """Never read or write the real API response cache from tests."""
    monkeypatch.setattr(settings, "rentcast_cache_dir", str(tmp_path / "rentcast-cache"))


@pytest.fixture(scope="session")
def engine():
    """Migrate the test database once per session using the real Alembic migrations."""
    cfg = Config("alembic.ini")
    cfg.cmd_opts = type("Opts", (), {"x": [f"db_url={settings.test_database_url}"]})()
    command.upgrade(cfg, "head")
    engine = make_engine(settings.test_database_url)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine):
    with engine.begin() as conn:
        conn.execute(
            text("TRUNCATE listing_versions, listings, raw_listings, sources RESTART IDENTITY CASCADE")
        )
    return make_session_factory(engine)
