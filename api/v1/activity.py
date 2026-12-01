from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_activity import ActivityOut
from core.deps import require_perm
from db import get_db
from db.db_models import User
from services.activity_log import list_activity

router = APIRouter()


@router.get(
    "/",
    response_model=list[ActivityOut] | None,
    summary="Журнал действий"
)
async def list_activity_rows(
    user_id: int = Query(default=None, description="Фильтр по пользователю"),
    action: str | None = Query(default=None, description="Фильтр по коду действия"),
    from_ts: datetime | None = Query(default=None, alias="from", description="Начало периода"),
    to_ts: datetime | None = Query(default=None, alias="to", description="Конец периода"),
    _: User = Depends(require_perm("perm_users_manage")),
    db: AsyncSession = Depends(get_db),
):
    return await list_activity(db, user_id=user_id, action=action, from_ts=from_ts, to_ts=to_ts)
