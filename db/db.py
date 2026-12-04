from collections.abc import AsyncIterator

from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from core.config import database_url

engine = create_async_engine(database_url(), pool_pre_ping=True)
SessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class DuplicateRecordError(Exception):
    pass


class Db:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def get(self, model, key):
        return await self.session.get(model, key)

    async def add(self, instance):
        self.session.add(instance)

    async def merge(self, instance):
        return await self.session.merge(instance)

    async def delete(self, instance) -> None:
        await self.session.delete(instance)

    async def execute(self, statement):
        return await self.session.execute(statement)

    async def scalars(self, statement) -> list:
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def flush(self) -> None:
        await self.session.flush()

    async def commit(self) -> None:
        await self.session.commit()

    async def rollback(self) -> None:
        await self.session.rollback()

    async def flush_or_duplicate(self) -> None:
        try:
            await self.session.flush()
        except IntegrityError as exc:
            await self.session.rollback()
            raise DuplicateRecordError from exc


async def get_db() -> AsyncIterator[Db]:
    async with SessionLocal() as session:
        yield Db(session)
