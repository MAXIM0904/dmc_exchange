import secrets

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.responses import RedirectResponse

from api.v1.schema.schema_auth import RefreshBody, TokenResponse
from core.config import settings
from core.deps import bearer, bearer_token, get_current_user
from db.db_models import User
from services.auth_flow import AuthFlow

router = APIRouter()
oauth_callback_router = APIRouter()

# Временное хранилище: ticket -> jwt, с TTL
ticket_store: dict[str, dict] = {}


async def _session(action):
    try:
        return await action
    except LookupError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@oauth_callback_router.get("/callback", response_model=TokenResponse, summary="Вход через Битрикс24")
async def bitrix_callback(
    request: Request,
    code: str | None = Query(default=None),
    flow: AuthFlow = Depends(),
):
    access, refresh, expires_in = await _session(flow.login(code, request))
    ticket = secrets.token_urlsafe(32)
    ticket_store[ticket] = {"access": access, "refresh": refresh, "expires_in": expires_in}
    frontend_url = f"{settings.frontend_url}?ticket={ticket}"
    return RedirectResponse(url=frontend_url, status_code=302)

    # return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


@router.post("/auth/exchange")
async def exchange_ticket(ticket: str):
    jwt_token = ticket_store.pop(ticket, None)  # одноразовое использование
    if not jwt_token:
        raise HTTPException(status_code=400, detail="Invalid or expired ticket")
    return TokenResponse(
        access_token=jwt_token["access"], refresh_token=jwt_token["refresh"], expires_in=jwt_token["expires_in"]
    )


@router.post("/refresh", response_model=TokenResponse, summary="Обновление пары токенов")
async def refresh_tokens(
    body: RefreshBody,
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    flow: AuthFlow = Depends(),
):
    access, refresh, expires_in = await _session(flow.refresh(bearer_token(creds), body.refresh_token))
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT, summary="Выход")
async def logout(request: Request, user: User = Depends(get_current_user), flow: AuthFlow = Depends()):
    await flow.logout(user, request)
