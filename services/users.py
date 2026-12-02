from sqlalchemy import select
from fastapi import Depends, Request

from db.db import Db, get_db
from db.db_models import User
from services.activity_log import write_activity


async def require_known_bitrix_user(db: Db, bitrix_user_id: int) -> User:
    q = select(User).where(User.bitrix_user_id == bitrix_user_id)
    user = (await db.execute(q)).scalar_one_or_none()
    if user is None:
        raise PermissionError("bitrix user not allowed")
    return user


async def get_user_by_id(db: Db, user_id: int) -> User | None:
    return await db.get(User, user_id)


_PERM_FIELDS = ("perm_files_upload", "perm_news_publish", "perm_users_manage")


def permission_snapshot(user: User) -> dict:
    return {name: getattr(user, name) for name in _PERM_FIELDS}


async def set_permissions(db: Db, actor: User, user_id: int, changes: dict, request: Request) -> User | None:
    target = await get_user_by_id(db, user_id)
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
        object_name=target.login,
        details={"before": before, "after": permission_snapshot(target)},
    )
    await db.commit()
    return target


class Users:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def set_permissions(self, actor: User, user_id: int, changes: dict, request: Request) -> User | None:
        return await set_permissions(self.db, actor, user_id, changes, request)
