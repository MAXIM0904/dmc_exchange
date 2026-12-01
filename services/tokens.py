from datetime import datetime, timedelta, timezone

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.security import create_access_token, hash_refresh_token, new_refresh_token
from db.db_models import RefreshToken, UsedRefreshToken, User


async def issue_token_pair(db: AsyncSession, user: User) -> tuple[str, str, int]:
    access, expires_in = create_access_token(user.id)
    raw = new_refresh_token()
    db.add(
        RefreshToken(
            user_id=user.id,
            token_hash=hash_refresh_token(raw),
            expires_at=datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days),
        )
    )
    await db.flush()
    return access, raw, expires_in


async def get_used_refresh(db: AsyncSession, token_hash: str) -> UsedRefreshToken | None:
    return await db.get(UsedRefreshToken, token_hash)


async def revoke_refresh_tokens(db: AsyncSession, user_id: int) -> None:
    await db.execute(delete(RefreshToken).where(RefreshToken.user_id == user_id))


async def get_refresh_token(db: AsyncSession, token_hash: str) -> RefreshToken | None:
    q = select(RefreshToken).where(RefreshToken.token_hash == token_hash)
    return (await db.execute(q)).scalar_one_or_none()


async def rotate_refresh_token(db: AsyncSession, refresh_row: RefreshToken, token_hash: str) -> User:
    user = await db.get(User, refresh_row.user_id)
    if user is None:
        raise LookupError("user missing")
    db.add(UsedRefreshToken(token_hash=token_hash, user_id=user.id))
    await db.delete(refresh_row)
    await db.flush()
    return user
