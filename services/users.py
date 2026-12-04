from fastapi import Depends, Request

from db.db import Db, get_db
from db.db_models import User
from services.activity_log import write_activity

_PERM_FIELDS = ("perm_files_upload", "perm_news_publish", "perm_users_manage")


def permission_snapshot(user: User) -> dict:
    return {name: getattr(user, name) for name in _PERM_FIELDS}


async def set_permissions(db: Db, actor: User, user_id: int, changes: dict, request: Request) -> User | None:
    target = await db.get(User, user_id)
    if target is None:
        return None
    before = permission_snapshot(target)
    for name in _PERM_FIELDS:
        value = changes.get(name)
        if value is not None:
            setattr(target, name, value)
    await write_activity(
        db,
        user=actor,
        action="user.permissions_update",
        request=request,
        object_type="user",
        object_id=str(target.id),
        object_name=str(target.id),
        details={"before": before, "after": permission_snapshot(target)},
    )
    await db.commit()
    return target


class Users:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def set_permissions(self, actor: User, user_id: int, changes: dict, request: Request) -> User | None:
        return await set_permissions(self.db, actor, user_id, changes, request)
