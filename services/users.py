from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import admin_email_set
from db import DuplicateRecordError
from db.db import flush_or_duplicate
from db.db_models import RegistrationSource, User


async def provision_from_bitrix(
    db: AsyncSession,
    *,
    bitrix_user_id: int,
    email: str | None,
) -> User:
    existing = await get_user_by_bitrix_id(db, bitrix_user_id)
    if existing is not None:
        if email and existing.email != email:
            existing.email = email
        return existing

    login = await _free_login(db, email, bitrix_user_id)
    is_admin = bool(email and email.lower() in admin_email_set())
    user = User(
        login=login,
        password_hash=None,
        bitrix_user_id=bitrix_user_id,
        email=email,
        registration_source=RegistrationSource.bitrix,
        perm_users_manage=is_admin,
    )
    db.add(user)
    await flush_or_duplicate(db)
    return user


async def _free_login(db: AsyncSession, email: str | None, bitrix_user_id: int) -> str:
    candidates: list[str] = []
    if email:
        candidates.append(email[:128])
    fallback = f"bx{bitrix_user_id}"[:128]
    if fallback not in candidates:
        candidates.append(fallback)
    for candidate in candidates:
        if await get_user_by_login(db, candidate) is None:
            return candidate
    raise DuplicateRecordError


async def get_user_by_login(db: AsyncSession, login: str) -> User | None:
    q = select(User).where(User.login == login)
    return (await db.execute(q)).scalar_one_or_none()


async def get_user_by_bitrix_id(db: AsyncSession, bitrix_user_id: int) -> User | None:
    q = select(User).where(User.bitrix_user_id == bitrix_user_id)
    return (await db.execute(q)).scalar_one_or_none()


async def get_user_by_id(db: AsyncSession, user_id: int) -> User | None:
    return await db.get(User, user_id)
