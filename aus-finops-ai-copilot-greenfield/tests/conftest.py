from collections.abc import AsyncIterator

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app import models  # noqa: F401
from apps.api.app.db.base import Base


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--run-compose-e2e",
        action="store_true",
        default=False,
        help="run Docker Compose end-to-end acceptance tests",
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if config.getoption("--run-compose-e2e"):
        return
    selected = [item for item in items if item.get_closest_marker("compose_e2e") is None]
    deselected = [item for item in items if item.get_closest_marker("compose_e2e") is not None]
    if deselected:
        config.hook.pytest_deselected(items=deselected)
        items[:] = selected


@pytest.fixture
async def session() -> AsyncIterator[AsyncSession]:
    """Isolated default session for repository and domain unit tests."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as value:
        yield value
    await engine.dispose()
