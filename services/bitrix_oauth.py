import logging
import secrets
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from sqlalchemy.ext.asyncio import AsyncSession

from core.config import settings
from core.security import hash_refresh_token
from db import DuplicateRecordError
from db.db_models import BitrixOAuth, OAuthLoginCode, OAuthState, User
import services.bitrix as bitrix_api
from services.bitrix import (
    BitrixClient,
    BitrixError,
    BitrixTokenExpired,
    oauth_configured,
    portal_host,
)
from services.users import provision_from_bitrix

logger = logging.getLogger(__name__)

OAUTH_TOKEN_URL = "https://oauth.bitrix24.tech/oauth/token/"
_STATE_MINUTES = 10
_CODE_SECONDS = 60


class OAuthRejected(Exception):
    pass


def authorize_url(state: str) -> str:
    query = urlencode({"client_id": settings.bitrix_client_id, "state": state})
    return f"https://{portal_host()}/oauth/authorize/?{query}"


def frontend_target(**params: str) -> str:
    parts = urlsplit(settings.frontend_url.strip())
    query = dict(parse_qsl(parts.query, keep_blank_values=True))
    query.update(params)
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


async def begin_login(db: AsyncSession) -> str:
    if not oauth_configured():
        raise BitrixError("bitrix request failed")
    state = secrets.token_urlsafe(32)
    db.add(
        OAuthState(
            state_hash=hash_refresh_token(state),
            expires_at=datetime.now(timezone.utc) + timedelta(minutes=_STATE_MINUTES),
        )
    )
    await db.flush()
    return state


async def finish_callback(
    db: AsyncSession,
    *,
    code: str | None,
    state: str | None,
    domain: str | None,
    member_id: str | None,
) -> str:
    if not oauth_configured():
        raise BitrixError("bitrix request failed")
    if not code or not state or not _domain_matches(domain):
        raise OAuthRejected()
    saved = await db.get(OAuthState, hash_refresh_token(state))
    if saved is None or saved.expires_at < datetime.now(timezone.utc):
        raise OAuthRejected()
    await db.delete(saved)
    await db.flush()

    tokens = await _authorization_code(code)
    endpoint = tokens.get("client_endpoint")
    access = tokens.get("access_token")
    refresh = tokens.get("refresh_token")
    if not isinstance(endpoint, str) or not isinstance(access, str) or not isinstance(refresh, str):
        raise BitrixError("bitrix request failed")
    if not _domain_matches(endpoint):
        raise OAuthRejected()
    try:
        profile = await BitrixClient(endpoint, access).current_user()
    except BitrixTokenExpired:
        raise BitrixError("bitrix request failed") from None
    if not BitrixClient.is_active(profile):
        raise PermissionError("bitrix user inactive")
    try:
        bitrix_user_id = int(str(profile["ID"]))
    except (KeyError, TypeError, ValueError):
        raise BitrixError("bitrix request failed") from None
    try:
        user = await provision_from_bitrix(db, bitrix_user_id=bitrix_user_id, email=_email(profile))
    except DuplicateRecordError:
        raise OAuthRejected() from None
    stored_member = tokens.get("member_id") or member_id or ""
    if not isinstance(stored_member, str):
        stored_member = str(stored_member)
    await _save_tokens(db, user, tokens, member_id=stored_member[:128])
    return await _issue_login_code(db, user)


async def consume_login_code(db: AsyncSession, code: str) -> User:
    if not code:
        raise LookupError("login code missing")
    row = await db.get(OAuthLoginCode, hash_refresh_token(code))
    now = datetime.now(timezone.utc)
    if row is None or row.expires_at < now:
        raise LookupError("login code missing")
    user = await db.get(User, row.user_id)
    await db.delete(row)
    await db.flush()
    if user is None:
        raise LookupError("login code missing")
    return user


async def ensure_bitrix_active(db: AsyncSession, user: User) -> None:
    row = await db.get(BitrixOAuth, user.id)
    if row is None:
        raise PermissionError("bitrix user inactive")
    profile = await _profile(db, row)
    if not BitrixClient.is_active(profile):
        raise PermissionError("bitrix user inactive")


async def _profile(db: AsyncSession, row: BitrixOAuth) -> dict:
    try:
        return await BitrixClient(row.client_endpoint, row.access_token).current_user()
    except BitrixTokenExpired:
        await _refresh_row(db, row)
        return await BitrixClient(row.client_endpoint, row.access_token).current_user()


async def _refresh_row(db: AsyncSession, row: BitrixOAuth) -> None:
    try:
        tokens = await _token_request(
            {
                "grant_type": "refresh_token",
                "client_id": settings.bitrix_client_id,
                "client_secret": settings.bitrix_client_secret,
                "refresh_token": row.refresh_token,
            }
        )
        _apply_tokens(row, tokens, member_id=row.member_id)
    except OAuthRejected:
        raise PermissionError("bitrix user inactive") from None
    await db.flush()


async def _authorization_code(code: str) -> dict:
    return await _token_request(
        {
            "grant_type": "authorization_code",
            "client_id": settings.bitrix_client_id,
            "client_secret": settings.bitrix_client_secret,
            "code": code,
        }
    )


async def _token_request(params: dict) -> dict:
    try:
        response = await bitrix_api.http_client().get(OAUTH_TOKEN_URL, params=params, follow_redirects=False)
    except httpx.HTTPError:
        logger.warning("bitrix oauth failed")
        raise BitrixError("bitrix request failed") from None
    if 300 <= response.status_code < 400:
        logger.warning("bitrix oauth failed")
        raise BitrixError("bitrix request failed")
    try:
        data = response.json()
    except ValueError:
        logger.warning("bitrix oauth failed")
        raise BitrixError("bitrix request failed") from None
    if not isinstance(data, dict):
        raise BitrixError("bitrix request failed")
    if "error" in data or response.status_code >= 400:
        code = data.get("error")
        if code == "invalid_grant":
            raise OAuthRejected()
        if not isinstance(code, str) or "http" in code.lower() or len(code) > 80:
            code = "unknown"
        logger.warning("bitrix oauth failed: %s", code)
        raise BitrixError("bitrix request failed")
    return data


async def _save_tokens(db: AsyncSession, user: User, tokens: dict, *, member_id: str) -> None:
    row = await db.get(BitrixOAuth, user.id)
    if row is None:
        row = BitrixOAuth(
            user_id=user.id,
            access_token="",
            refresh_token="",
            access_expires_at=datetime.now(timezone.utc),
            client_endpoint="",
            member_id=member_id,
        )
        db.add(row)
    _apply_tokens(row, tokens, member_id=member_id)
    await db.flush()


def _apply_tokens(row: BitrixOAuth, tokens: dict, *, member_id: str) -> None:
    endpoint = tokens.get("client_endpoint")
    access = tokens.get("access_token")
    refresh = tokens.get("refresh_token")
    if (
        not isinstance(endpoint, str)
        or not isinstance(access, str)
        or not isinstance(refresh, str)
        or len(endpoint) > 512
    ):
        raise BitrixError("bitrix request failed")
    if not _domain_matches(endpoint):
        raise OAuthRejected()
    try:
        expires_in = int(tokens.get("expires_in") or 3600)
    except (TypeError, ValueError):
        expires_in = 3600
    row.access_token = access
    row.refresh_token = refresh
    row.client_endpoint = endpoint
    row.member_id = member_id
    row.access_expires_at = datetime.now(timezone.utc) + timedelta(seconds=expires_in)


async def _issue_login_code(db: AsyncSession, user: User) -> str:
    raw = secrets.token_urlsafe(32)
    db.add(
        OAuthLoginCode(
            code_hash=hash_refresh_token(raw),
            user_id=user.id,
            expires_at=datetime.now(timezone.utc) + timedelta(seconds=_CODE_SECONDS),
        )
    )
    await db.flush()
    return raw


def _domain_matches(value: str | None) -> bool:
    if not value or not portal_host():
        return False
    raw = value.strip().lower()
    if "://" in raw:
        raw = raw.split("://", 1)[1]
    host = raw.split("/")[0].split("?")[0]
    return host == portal_host()


def _email(profile: dict) -> str | None:
    email = profile.get("EMAIL")
    if not isinstance(email, str):
        return None
    email = email.strip()
    if not email:
        return None
    return email[:320]
