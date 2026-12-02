from fastapi import APIRouter, Depends, HTTPException, Request

from api.v1.schema.schema_users import PermissionsBody, UserPermsOut
from core.deps import get_current_user, require_perm
from db.db_models import User
from services.users import Users

router = APIRouter()


@router.get("/me/permissions", response_model=UserPermsOut, summary="Права текущего пользователя")
async def my_permissions(user: User = Depends(get_current_user)):
    return user


@router.patch("/{user_id}/permissions", response_model=UserPermsOut, summary="Изменить права пользователя")
async def set_permissions(
    user_id: int,
    body: PermissionsBody,
    request: Request,
    actor: User = Depends(require_perm("perm_users_manage")),
    users: Users = Depends(),
):
    target = await users.set_permissions(actor, user_id, body.model_dump(), request)
    if target is None:
        raise HTTPException(status_code=404, detail="Not found")
    return target
