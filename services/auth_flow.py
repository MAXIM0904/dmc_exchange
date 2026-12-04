from datetime import datetime, timedelta, timezone

import httpx
from fastapi import Depends, Request

from core.config import settings
from core.security import issue_token_pair, read_refresh_user
from db.db import Db, get_db
from db.db_models import User
from services import bitrix
from services.activity_log import write_activity


class AuthFlow:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def login(self, code: str | None, request: Request) -> tuple[str, str, int]:
        if not code:
            raise LookupError("tokens invalid")
        token_url = settings.bitrix_portal
        try:
            print("@@@##########rerrrrrrrrr22222222222222222")
            print(
                token_url,
                {
                    "grant_type": "authorization_code",
                    "code": code,
                    "client_id": settings.bitrix_client_id,
                    "client_secret": settings.bitrix_client_secret,
                }
            )
            async with httpx.AsyncClient() as client:
                token = await client.get(
                    token_url,
                    params={
                        "grant_type": "authorization_code",
                        "code": code,
                        "client_id": settings.bitrix_client_id,
                        "client_secret": settings.bitrix_client_secret,
                    },
                    follow_redirects=False,
                )
                print(token_url)
                print('23#############tokentokentokentokentokentoken')
                print(token.json())
        except httpx.HTTPError as err:
            print(err)
            raise bitrix.BitrixError("bitrix request failed") from None
        if token.status_code != 200:
            raise LookupError("tokens invalid")
        try:
            data = token.json()
            access_token = data["access_token"]
            user_id = data["user_id"]
        except (KeyError, TypeError, ValueError):
            raise LookupError("tokens invalid")
        user = await self.db.get(User, user_id)
        if not user or user.updated_at < datetime.now(timezone.utc) - timedelta(days=5):
            try:
                result = await self._profile(access_token)
            except httpx.HTTPError:
                raise bitrix.BitrixError("bitrix request failed") from None
            if not result:
                raise PermissionError("bitrix user inactive")
            if not isinstance(result, dict):
                raise bitrix.BitrixError("bitrix request failed")
            user = {
                "id": user_id,
                "name": result.get("NAME"),
                "last_name": result.get("LAST_NAME"),
                "personal_photo": result.get("PERSONAL_PHOTO"),
                "updated_at": datetime.now(timezone.utc)
            }
            user_ins = User(**user)
            await self.db.merge(user_ins)
            await self.db.flush()
            user = user_ins
        access, refresh, expires_in = issue_token_pair(user_id)
        await self.db.flush()
        await write_activity(self.db, user=user, action="auth.login", request=request)
        await self.db.commit()
        return access, refresh, expires_in


    async def _profile(self, access_token: str):
        async with httpx.AsyncClient() as client:
            profile = await client.post(settings.profile_url, data={"auth": access_token})
        if profile.status_code != 200:
            raise bitrix.BitrixError("bitrix request failed")
        try:
            return profile.json()["result"]
        except (KeyError, TypeError, ValueError):
            raise bitrix.BitrixError("bitrix request failed")

    async def refresh(self, access_token: str, refresh_token: str) -> tuple[str, str, int]:
        try:
            user_id = read_refresh_user(access_token, refresh_token)
        except Exception:
            raise LookupError("tokens invalid")
        user = await self.db.get(User, user_id)
        if user is None:
            raise LookupError("user missing")
        return issue_token_pair(user.id)

    async def logout(self, user: User, request: Request) -> None:
        await write_activity(self.db, user=user, action="auth.logout", request=request)
        await self.db.commit()