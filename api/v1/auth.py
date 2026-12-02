from calendar import error
from urllib.parse import urlsplit

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import RedirectResponse
from fastapi.security import HTTPAuthorizationCredentials

from api.v1.schema.schema_auth import BitrixCompleteBody, RefreshBody, TokenResponse
from core.config import settings
from core.deps import bearer, bearer_token, get_current_user
from core.security import issue_token_pair
from db.db_models import User
from services.auth_flow import AuthFlow
from services.bitrix import BitrixError
# from services.bitrix_oauth import OAuthRejected, authorize_url

router = APIRouter()
oauth_callback_router = APIRouter()


# def _tokens(access: str, refresh: str, expires_in: int) -> TokenResponse:
#     return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


# def _front(**params: str) -> RedirectResponse:
#     return RedirectResponse(frontend_target(**params), status_code=status.HTTP_302_FOUND)


async def _session(action):
    try:
        return await action
    except LookupError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Unauthorized")
    except PermissionError:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")


@oauth_callback_router.get("/callback", summary="Возврат из Битрикс24")
async def bitrix_callback(
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    server_domain: str | None = Query(default=None),
    member_id: str | None = Query(default=None),
    flow: AuthFlow = Depends()
):
    try:
        print(code, state, server_domain, member_id)
        # login_code = await flow.callback(
        #     code=code, state=state, domain=server_domain, member_id=member_id
        # )
        body = {
            "grant_type": "authorization_code",
            "code": code,
            "client_id": settings.bitrix_client_id,
            "client_secret": settings.bitrix_client_secret,
            "member_id": member_id,
        }
        # parts = urlsplit(settings.bitrix_portal.strip())
        response = httpx.get(
            settings.bitrix_portal, params=body, follow_redirects=False
        )
        if response.status_code != 200:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")

        bitrix_data = response.json()
        print(response)
        bitrix_id = int(bitrix_data.get("bitrix_id"))

        if not await flow.get_data(User, bitrix_id):
            body = {
                "auth": bitrix_data.get("access_token")
            }
            response = httpx.post(
                settings.profile_url, data=body
            )
            if response.status_code != 200:
                raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
            await flow.add_data(
                User(
                    id=response["result"]["ID"],
                    personal_photo=response["result"]["PERSONAL_PHOTO"],
                    name=response["result"]["NAME"],
                    last_name=response["result"]["LAST_NAME"],
                ))
        access, refresh, expires_in = issue_token_pair(bitrix_id)
        return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)

    except OAuthRejected:
        return _front(error="unauthorized")
    except PermissionError:
        return _front(error="forbidden")
    except BitrixError:
        return _front(error="unavailable")
    # return _front(/code=login_code)


@router.get("/bitrix", summary="Начало входа через Битрикс24")
async def bitrix_start(flow: AuthFlow = Depends()):
    try:
        state = await flow.start()
    except BitrixError:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Bitrix unavailable")
    return RedirectResponse(authorize_url(state), status_code=status.HTTP_302_FOUND)


@router.post("/bitrix/complete", response_model=TokenResponse, summary="Завершение входа через Битрикс24")
async def bitrix_complete(body: BitrixCompleteBody, request: Request, flow: AuthFlow = Depends()):
    access, refresh, expires_in = await _session(flow.complete(body.code, request))
    return TokenResponse(access_token=access, refresh_token=refresh, expires_in=expires_in)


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
