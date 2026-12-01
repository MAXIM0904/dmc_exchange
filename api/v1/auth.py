from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from api.v1.schema.schema_auth import BitrixCompleteBody, RefreshBody, TokenResponse
from core.config import settings
from core.deps import get_current_user
from core.security import hash_refresh_token
from db import get_db
from db.db_models import User
from services.activity_log import write_activity
from services.bitrix import BitrixError, oauth_configured
from services.bitrix_oauth import (
    OAuthRejected,
    authorize_url,
    begin_login,
    consume_login_code,
    ensure_bitrix_active,
    finish_callback,
    frontend_target,
)
from services.tokens import (
    get_refresh_token,
    get_used_refresh,
    issue_token_pair,
    revoke_refresh_tokens,
    rotate_refresh_token,
)

router = APIRouter()


def _tokens(access: str, refresh: str, expires_in: int) -> TokenResponse:
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


def _front(**params: str) -> RedirectResponse:
    return RedirectResponse(frontend_target(**params), status_code=status.HTTP_302_FOUND)


@router.get("/bitrix", summary="Начало входа через Битрикс24")
async def bitrix_start(db: AsyncSession = Depends(get_db)):
    if not oauth_configured():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Bitrix unavailable")
    try:
        state = await begin_login(db)
        await db.commit()
    except BitrixError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Bitrix unavailable")
    return RedirectResponse(authorize_url(state), status_code=status.HTTP_302_FOUND)


@router.get("/bitrix/callback", summary="Возврат из Битрикс24")
async def bitrix_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    domain: str | None = Query(default=None),
    member_id: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
):
    if not settings.frontend_url.strip():
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Bitrix unavailable")
    try:
        login_code = await finish_callback(
            db,
            code=code,
            state=state,
            domain=domain,
            member_id=member_id,
        )
        await db.commit()
    except OAuthRejected:
        await db.rollback()
        return _front(error="unauthorized")
    except PermissionError:
        await db.rollback()
        return _front(error="forbidden")
    except BitrixError:
        await db.rollback()
        return _front(error="unavailable")
    return _front(code=login_code)


@router.post("/bitrix/complete", response_model=TokenResponse, summary="Завершение входа через Битрикс24")
async def bitrix_complete(
    body: BitrixCompleteBody,
    request: Request,
    db: AsyncSession = Depends(get_db),
):
    try:
        user = await consume_login_code(db, body.code)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    try:
        await ensure_bitrix_active(db, user)
    except PermissionError:
        await revoke_refresh_tokens(db, user.id)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
    access, refresh, expires_in = await issue_token_pair(db, user)
    await write_activity(db, user=user, action="auth.login", request=request)
    await db.commit()
    return _tokens(access, refresh, expires_in)


@router.post("/refresh", response_model=TokenResponse, summary="Обновление пары токенов")
async def refresh_tokens(
    body: RefreshBody,
    db: AsyncSession = Depends(get_db),
):
    token_hash = hash_refresh_token(body.refresh_token)
    used_row = await get_used_refresh(db, token_hash)
    if used_row:
        await revoke_refresh_tokens(db, used_row.user_id)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    row = await get_refresh_token(db, token_hash)
    if row is None or row.expires_at < datetime.now(timezone.utc):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    try:
        user = await rotate_refresh_token(db, row, token_hash)
    except LookupError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")

    try:
        await ensure_bitrix_active(db, user)
    except PermissionError:
        await revoke_refresh_tokens(db, user.id)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

    access, refresh, expires_in = await issue_token_pair(db, user)
    await db.commit()
    return _tokens(access, refresh, expires_in)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Выход и отзыв refresh-токенов")
async def logout(
    request: Request,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    await revoke_refresh_tokens(db, user.id)
    await write_activity(db, user=user, action="auth.logout", request=request)
    await db.commit()
