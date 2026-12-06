from collections.abc import AsyncIterator

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from apps.api.app.config import get_settings

_engine = create_async_engine(get_settings().database_url, pool_pre_ping=True)
SessionFactory = async_sessionmaker(_engine, expire_on_commit=False)


async def get_session() -> AsyncIterator[AsyncSession]:
    async with SessionFactory() as session:
        # Domain services own their transaction boundaries. Keeping the request
        # session unscoped prevents a read-only authorization query from
        # conflicting with a later service transaction in the same request.
        yield session
