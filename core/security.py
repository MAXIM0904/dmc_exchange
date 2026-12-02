import hashlib
from datetime import datetime, timedelta, timezone

from cryptography.fernet import Fernet, InvalidToken
from jose import JWTError, jwt

from core.config import settings


def sha256_hex(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _fernet() -> Fernet:
    if not settings.jwt_secret:
        raise RuntimeError("EXCHANGE_JWT_SECRET не задан")
    if not settings.token_fernet_key.strip():
        raise RuntimeError("EXCHANGE_TOKEN_FERNET_KEY не задан")
    return Fernet(settings.token_fernet_key.strip().encode())


def _seal(user_id: int, typ: str, expire: datetime) -> str:
    raw = jwt.encode(
        {"sub": str(user_id), "typ": typ, "exp": expire},
        settings.jwt_secret,
        algorithm="HS256",
    )
    return _fernet().encrypt(raw.encode()).decode()


def _open(token: str, typ: str, *, verify_exp: bool) -> int:
    try:
        raw = _fernet().decrypt(token.encode())
        payload = jwt.decode(
            raw.decode(),
            settings.jwt_secret,
            algorithms=["HS256"],
            options={"verify_exp": verify_exp},
        )
    except (InvalidToken, JWTError, UnicodeError, ValueError):
        raise ValueError("invalid token")
    if not isinstance(payload, dict) or payload.get("typ") != typ:
        raise ValueError("invalid token")
    return int(payload["sub"])


def create_access_token(user_id: int) -> tuple[str, int]:
    minutes = settings.access_token_expire_minutes
    expire = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    return _seal(user_id, "access", expire), minutes * 60


def create_refresh_token(user_id: int) -> str:
    expire = datetime.now(timezone.utc) + timedelta(days=settings.refresh_token_expire_days)
    return _seal(user_id, "refresh", expire)


def issue_token_pair(user_id: int) -> tuple[str, str, int]:
    access, expires_in = create_access_token(user_id)
    return access, create_refresh_token(user_id), expires_in


def decode_access_token(token: str) -> int:
    return _open(token, "access", verify_exp=True)


def read_refresh_user(access_token: str, refresh_token: str) -> int:
    access_user_id = _open(access_token, "access", verify_exp=False)
    refresh_user_id = _open(refresh_token, "refresh", verify_exp=True)
    if access_user_id != refresh_user_id:
        raise ValueError("token mismatch")
    return access_user_id
