from fastapi import Depends, Request

from core.security import issue_token_pair, read_refresh_user
from db.db import Db, get_db
from db.db_models import User
from services.activity_log import write_activity
from services.bitrix_oauth import begin_login, consume_login_code, ensure_bitrix_active, finish_callback
from services.users import get_user_by_id


class AuthFlow:
    def __init__(self, db: Db = Depends(get_db)):
        self.db = db

    async def add_data(self, data) -> str:
        state = self.db.add(data)
        await self.db.commit()
        return state

    async def get_data(self, model, user_id) -> str:
        state = await begin_login(self.db)
        await self.db.get(model, user_id)
        return state

    async def callback(self, **kwargs) -> str:
        login_code = await finish_callback(self.db, **kwargs)
        await self.db.commit()
        return login_code

    async def complete(self, code: str, request: Request) -> tuple[str, str, int]:
        user = await consume_login_code(self.db, code)
        await self._require_active(user)
        access, refresh, expires_in = issue_token_pair(user.id)
        await write_activity(self.db, user=user, action="auth.login", request=request)
        await self.db.commit()
        return access, refresh, expires_in

    async def refresh(self, access_token: str, refresh_token: str) -> tuple[str, str, int]:
        try:
            user_id = read_refresh_user(access_token, refresh_token)
        except Exception:
            raise LookupError("tokens invalid")
        user = await get_user_by_id(self.db, user_id)
        if user is None:
            raise LookupError("user missing")
        await self._require_active(user)
        access, refresh, expires_in = issue_token_pair(user.id)
        await self.db.commit()
        return access, refresh, expires_in

    async def logout(self, user: User, request: Request) -> None:
        await write_activity(self.db, user=user, action="auth.logout", request=request)
        await self.db.commit()

    async def _require_active(self, user: User) -> None:
        try:
            await ensure_bitrix_active(self.db, user)
        except PermissionError:
            await self.db.commit()
            raise
