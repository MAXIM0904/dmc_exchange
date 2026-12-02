import os
import shutil
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT.parent))

_FILES = tempfile.mkdtemp(prefix="dmc_exchange_files_")
os.environ["EXCHANGE_POSTGRES_HOST"] = "127.0.0.1"
os.environ["EXCHANGE_POSTGRES_PORT"] = "55432"
os.environ["EXCHANGE_POSTGRES_USER"] = "postgres"
os.environ["EXCHANGE_POSTGRES_PASSWORD"] = "test"
os.environ["EXCHANGE_POSTGRES_DB"] = "dmc_exchange_test"
os.environ["EXCHANGE_JWT_SECRET"] = "test-secret-not-production"
os.environ["EXCHANGE_TOKEN_FERNET_KEY"] = "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="
os.environ["EXCHANGE_ADMIN_BITRIX_IDS"] = "1"
os.environ["EXCHANGE_FILES_DIR"] = _FILES
os.environ["EXCHANGE_MAX_FILE_SIZE_BYTES"] = "1048576"
os.environ["BITRIX_WEBHOOK"] = "https://example.invalid/rest/1/token/"
os.environ["EXCHANGE_BITRIX_PORTAL"] = "portal.example"
os.environ["EXCHANGE_BITRIX_CLIENT_ID"] = "app.test"
os.environ["EXCHANGE_BITRIX_CLIENT_SECRET"] = "secret-value"
os.environ["EXCHANGE_BITRIX_REDIRECT_URI"] = "https://exchange.dmc-mact.ru/oauth/callback"
os.environ["EXCHANGE_FRONTEND_URL"] = "https://front.example/login"

from alembic import command
from alembic.config import Config
from sqlalchemy import text

import httpx
import pytest

from core.config import database_url, settings
from db.db import engine


class OAuthMock:
    def __init__(self) -> None:
        self.reset()

    def reset(self) -> None:
        self.profile = {"ID": "1", "NAME": "Ivan", "LAST_NAME": "Ivanov"}
        self.inactive = False
        self.foreign = False
        self.fail: str | None = None
        self.expired_once = False
        self.refresh_calls = 0
        self.current_auths: list[str] = []
        self.access_token = "access-1"

    def handler(self, request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "oauth.bitrix24.tech" in url:
            if self.fail == "token":
                return httpx.Response(
                    200,
                    json={
                        "error": "PAYMENT_REQUIRED",
                        "error_description": "secret-value https://secret.example/rest/1/token",
                    },
                )
            if self.fail == "grant":
                return httpx.Response(200, json={"error": "invalid_grant", "error_description": "bad code"})
            if self.fail == "network":
                return httpx.Response(500)
            grant = request.url.params.get("grant_type")
            if grant == "refresh_token":
                self.refresh_calls += 1
                self.access_token = "access-2"
            else:
                self.access_token = "access-1"
            endpoint = "https://evil.example/rest/" if self.foreign else "https://portal.example/rest/"
            return httpx.Response(
                200,
                json={
                    "access_token": self.access_token,
                    "refresh_token": "refresh-b24",
                    "expires_in": 3600,
                    "client_endpoint": endpoint,
                    "member_id": "member-1",
                    "scope": "user",
                    "status": "L",
                },
            )
        if url.split("?", 1)[0].rstrip("/").endswith("profile"):
            if self.fail == "rest":
                return httpx.Response(
                    200,
                    json={
                        "error": "https://secret.example/rest/1/token",
                        "error_description": "secret-value",
                    },
                )
            if self.fail == "access":
                return httpx.Response(200, json={"error": "user_access_error"})
            if self.expired_once:
                self.expired_once = False
                return httpx.Response(200, json={"error": "expired_token"})
            if request.content:
                body = httpx.Response(200, content=request.content).json()
                if isinstance(body, dict) and isinstance(body.get("auth"), str):
                    self.current_auths.append(body["auth"])
            if self.inactive:
                return httpx.Response(200, json={"result": []})
            return httpx.Response(200, json={"result": self.profile})
        return httpx.Response(404)


oauth_mock = OAuthMock()


@pytest.fixture
def oauth() -> OAuthMock:
    return oauth_mock


@pytest.fixture(autouse=True)
def _bind_oauth(monkeypatch: pytest.MonkeyPatch) -> None:
    oauth_mock.reset()
    monkeypatch.setattr(
        "services.bitrix.http_client",
        lambda: httpx.AsyncClient(transport=httpx.MockTransport(oauth_mock.handler)),
    )


@pytest.fixture(scope="session", autouse=True)
def migrated() -> None:
    url = database_url()
    if ":55432/" not in url or not url.endswith("/dmc_exchange_test"):
        raise RuntimeError("тесты смотрят не в dmc_exchange_test")
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", (ROOT / "db" / "migrations").as_posix())
    command.upgrade(cfg, "head")


@pytest.fixture(autouse=True)
async def clean_database() -> None:
    oauth_mock.reset()
    shutil.rmtree(settings.files_dir, ignore_errors=True)
    Path(settings.files_dir).mkdir(parents=True, exist_ok=True)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE activity_log, news, files, folders, "
                "oauth_login_codes, bitrix_oauth, oauth_states, users RESTART IDENTITY CASCADE"
            )
        )
    yield
