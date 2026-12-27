import pytest
from sqlalchemy import create_engine, text

from ffproj.config import get_settings
from ffproj.db.models import Base
from ffproj.db.session import normalize_db_url


def pytest_collection_modifyitems(items):
    """Database tests share one database, so a parallel run (pytest -n auto --dist loadgroup)
    keeps them all on the same worker."""
    for item in items:
        if item.get_closest_marker("db"):
            item.add_marker(pytest.mark.xdist_group("db"))


@pytest.fixture
def db_engine():
    """Fresh schema in the test database; skips if Postgres isn't reachable."""
    engine = create_engine(normalize_db_url(get_settings().test_database_url))
    try:
        with engine.connect() as conn:
            conn.execute(text("select 1"))
    except Exception:
        pytest.skip("test database not available")
    Base.metadata.drop_all(engine)
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture(autouse=True)
def fresh_rate_limits():
    """Every test starts with full rate-limit buckets: they live in the API process, which
    the tests share."""
    from ffproj.api.ratelimit import limiter
    limiter.reset()


@pytest.fixture(autouse=True, scope="session")
def no_live_scoreboard():
    """Results must not depend on which NFL games happen to be on."""
    from ffproj.ingest import scoreboard
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(scoreboard, "games_left", lambda season, week: None)
        yield
