from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_users import PermissionsBody, UserPermsOut
from core.deps import get_current_user, require_perm
from db import get_db
from db.db_models import User
from services.activity_log import write_activity
from services.users import get_user_by_id

router = APIRouter()

_PERM_FIELDS = ("perm_files_upload", "perm_news_publish", "perm_users_manage")


def _perm_snapshot(user: User) -> dict:
    return {name: getattr(user, name) for name in _PERM_FIELDS}


@router.get("/me/permissions", response_model=UserPermsOut, summary="Права текущего пользователя")
async def my_permissions(user: User = Depends(get_current_user)):
    return user


@router.patch("/{user_id}/permissions", response_model=UserPermsOut, summary="Изменить права пользователя")
async def set_permissions(
    user_id: int,
    body: PermissionsBody,
    request: Request,
    actor: User = Depends(require_perm("perm_users_manage")),
    db: AsyncSession = Depends(get_db),
):
    target = await get_user_by_id(db, user_id)
    if target is None:
        raise HTTPException(status_code=404, detail="Not found")
    before = _perm_snapshot(target)
    for name in _PERM_FIELDS:
        value = getattr(body, name)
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
        details={"before": before, "after": _perm_snapshot(target)},
    )
    await db.commit()
    return target
