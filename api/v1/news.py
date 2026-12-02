from fastapi import APIRouter, Depends, HTTPException, Request

from api.v1.schema.schema_news import NewsCreate, NewsOut, NewsPatch
from core.deps import get_current_user, require_perm
from db.db_models import User
from services.news import NewsItems

router = APIRouter()


@router.get("", response_model=list[NewsOut], summary="Список опубликованных новостей")
async def list_news(
    user: User = Depends(get_current_user),
    news: NewsItems = Depends(),
):
    return await news.published()


@router.get("/{news_id}", response_model=NewsOut, summary="Опубликованная новость")
async def get_news(
    news_id: int,
    user: User = Depends(get_current_user),
    news: NewsItems = Depends(),
):
    row = await news.published_one(news_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return row


@router.post("", response_model=NewsOut, status_code=201, summary="Создать новость")
async def create_news(
    body: NewsCreate,
    request: Request,
    user: User = Depends(require_perm("perm_news_publish")),
    news: NewsItems = Depends(),
):
    return await news.create(
        user=user,
        request=request,
        title=body.title,
        body=body.body,
        is_published=body.is_published,
    )


@router.patch("/{news_id}", response_model=NewsOut, summary="Изменить новость")
async def patch_news(
    news_id: int,
    body: NewsPatch,
    request: Request,
    user: User = Depends(require_perm("perm_news_publish")),
    news: NewsItems = Depends(),
):
    row = await news.update(
        user=user,
        request=request,
        news_id=news_id,
        title=body.title,
        body=body.body,
        is_published=body.is_published,
    )
    if row is None:
        raise HTTPException(status_code=404, detail="Not found")
    return row
