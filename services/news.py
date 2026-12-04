from fastapi import Depends, Request
from sqlalchemy import select

from db.db import Db, get_db
from db.db_models import News, User
from services.activity_log import write_activity


async def list_published(db: Db) -> list[News]:
    query = select(News).where(News.is_published.is_(True)).order_by(News.created_at.desc())
    return await db.scalars(query)


async def get_published(db: Db, news_id: int) -> News | None:
    row = await db.get(News, news_id)
    if row is None or not row.is_published:
        return None
    return row


async def create_news(
    db: Db,
    *,
    user: User,
    request: Request,
    title: str,
    body: str,
    is_published: bool,
) -> News:
    row = News(title=title, body=body, author_id=user.id, is_published=is_published)
    await db.add(row)
    await db.flush()
    await write_activity(
        db,
        user=user,
        action="news.create",
        request=request,
        object_type="news",
        object_id=str(row.id),
        object_name=row.title,
    )
    await db.commit()
    return row


async def update_news(
    db: Db,
    *,
    user: User,
    request: Request,
    news_id: int,
    title: str | None,
    body: str | None,
    is_published: bool | None,
) -> News | None:
    row = await db.get(News, news_id)
    if row is None:
        return None
    if title is not None:
        row.title = title
    if body is not None:
        row.body = body
    if is_published is not None:
        row.is_published = is_published
    await write_activity(
        db,
        user=user,
        action="news.update",
        request=request,
        object_type="news",
        object_id=str(row.id),
        object_name=row.title,
    )
    await db.commit()
    return row


class NewsItems:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def published(self) -> list[News]:
        return await list_published(self.db)

    async def published_one(self, news_id: int) -> News | None:
        return await get_published(self.db, news_id)

    async def create(self, **kwargs) -> News:
        return await create_news(self.db, **kwargs)

    async def update(self, **kwargs) -> News | None:
        return await update_news(self.db, **kwargs)
