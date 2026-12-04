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
os.environ["EXCHANGE_FILES_DIR"] = _FILES
os.environ["EXCHANGE_MAX_FILE_SIZE_BYTES"] = "1048576"
os.environ["EXCHANGE_BITRIX_PORTAL"] = "https://portal.example/oauth/token"
os.environ["EXCHANGE_BITRIX_CLIENT_ID"] = "app.test"
os.environ["EXCHANGE_BITRIX_CLIENT_SECRET"] = "secret-value"
os.environ["EXCHANGE_PROFILE_URL"] = "https://portal.example/rest/profile"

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
        self.profile = {"ID": "1", "NAME": "Ivan", "LAST_NAME": "Ivanov", "PERSONAL_PHOTO": ""}
        self.fail: str | None = None
        self.profile_calls = 0
        self.user_id = 1
        self.access_token = "access-1"

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path.rstrip("/")
        if path.endswith("profile") or path.endswith("user.current"):
            self.profile_calls += 1
            if self.fail == "profile":
                return httpx.Response(500)
            profile = self.profile if isinstance(self.profile, list) else {**self.profile, "ID": str(self.user_id)}
            return httpx.Response(200, json={"result": profile})
        if request.url.params.get("grant_type"):
            if self.fail == "grant":
                return httpx.Response(400)
            return httpx.Response(
                200,
                json={
                    "access_token": self.access_token,
                    "refresh_token": "refresh-b24",
                    "client_endpoint": "https://portal.example/rest/",
                },
            )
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
                "TRUNCATE activity_log, news, files, folders, users RESTART IDENTITY CASCADE"
            )
        )
    yield
