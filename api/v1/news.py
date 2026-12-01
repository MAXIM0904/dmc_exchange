from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_news import NewsCreate, NewsOut, NewsPatch
from core.deps import get_current_user, require_perm
from db import get_db
from db.db_models import News, User
from services.activity_log import write_activity

router = APIRouter()


@router.get("", response_model=list[NewsOut], summary="Список опубликованных новостей")
async def list_news(
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    q = select(News).where(News.is_published.is_(True)).order_by(News.created_at.desc())
    return list((await db.execute(q)).scalars().all())


@router.get("/{news_id}", response_model=NewsOut, summary="Опубликованная новость")
async def get_news(
    news_id: int,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(News, news_id)
    if row is None or not row.is_published:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@router.post("", response_model=NewsOut, status_code=201, summary="Создать новость")
async def create_news(
    body: NewsCreate,
    request: Request,
    user: User = Depends(require_perm("perm_news_publish")),
    db: AsyncSession = Depends(get_db),
):
    row = News(title=body.title, body=body.body, author_id=user.id, is_published=body.is_published)
    db.add(row)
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


@router.patch("/{news_id}", response_model=NewsOut, summary="Изменить новость")
async def patch_news(
    news_id: int,
    body: NewsPatch,
    request: Request,
    user: User = Depends(require_perm("perm_news_publish")),
    db: AsyncSession = Depends(get_db),
):
    row = await db.get(News, news_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    if body.title is not None:
        row.title = body.title
    if body.body is not None:
        row.body = body.body
    if body.is_published is not None:
        row.is_published = body.is_published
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
