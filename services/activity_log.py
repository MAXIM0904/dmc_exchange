from datetime import datetime

from fastapi import Depends, Request
from sqlalchemy import select
from db.db import Db, get_db
from db.db_models import ActivityLog, User


async def write_activity(
    db: Db,
    *,
    user: User | None,
    action: str,
    request: Request | None = None,
    object_type: str | None = None,
    object_id: str | None = None,
    object_name: str | None = None,
    details: dict | None = None,
) -> None:
    ip = None
    user_agent = None
    if request is not None:
        if request.client:
            ip = request.client.host
        user_agent = request.headers.get("user-agent")
    row = ActivityLog(
        user_id=user.id if user else None,
        user_login=user.login if user else None,
        action=action,
        object_type=object_type,
        object_id=object_id,
        object_name=object_name,
        details=details,
        ip=ip,
        user_agent=user_agent,
    )
    db.add(row)


async def list_activity(
    db: Db,
    *,
    user_id: int | None = None,
    action: str | None = None,
    from_ts: datetime | None = None,
    to_ts: datetime | None = None,
) -> list[ActivityLog]:
    q = select(ActivityLog).order_by(ActivityLog.created_at.desc()).limit(500)
    if user_id is not None:
        q = q.where(ActivityLog.user_id == user_id)
    if action is not None:
        q = q.where(ActivityLog.action == action)
    if from_ts is not None:
        q = q.where(ActivityLog.created_at >= from_ts)
    if to_ts is not None:
        q = q.where(ActivityLog.created_at <= to_ts)
    return list((await db.execute(q)).scalars().all())


class Activity:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def list_rows(self, **kwargs) -> list[ActivityLog]:
        return await list_activity(self.db, **kwargs)
