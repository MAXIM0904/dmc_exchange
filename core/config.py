from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

_EXCHANGE_ENV = Path(__file__).resolve().parents[1] / ".env"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=_EXCHANGE_ENV, extra="ignore")

    postgres_host: str = Field("postgres_exchange", alias="EXCHANGE_POSTGRES_HOST")
    postgres_port: int = Field(5432, alias="EXCHANGE_POSTGRES_PORT")
    postgres_user: str = Field("postgres", alias="EXCHANGE_POSTGRES_USER")
    postgres_password: str = Field("", alias="EXCHANGE_POSTGRES_PASSWORD")
    exchange_db: str = Field("dmc_exchange", alias="EXCHANGE_POSTGRES_DB")

    jwt_secret: str = Field("", alias="EXCHANGE_JWT_SECRET")
    access_token_expire_minutes: int = Field(15, alias="EXCHANGE_ACCESS_TOKEN_MINUTES")
    refresh_token_expire_days: int = Field(14, alias="EXCHANGE_REFRESH_TOKEN_DAYS")

    bitrix_webhook: str = Field("", alias="BITRIX_WEBHOOK")
    bitrix_portal: str = Field("", alias="EXCHANGE_BITRIX_PORTAL")
    bitrix_client_id: str = Field("", alias="EXCHANGE_BITRIX_CLIENT_ID")
    bitrix_client_secret: str = Field("", alias="EXCHANGE_BITRIX_CLIENT_SECRET")
    bitrix_redirect_uri: str = Field("", alias="EXCHANGE_BITRIX_REDIRECT_URI")
    frontend_url: str = Field("", alias="EXCHANGE_FRONTEND_URL")
    admin_emails: str = Field("", alias="EXCHANGE_ADMIN_EMAILS")

    files_dir: str = Field("/data/files", alias="EXCHANGE_FILES_DIR")
    max_file_size_bytes: int = Field(100 * 1024 * 1024, alias="EXCHANGE_MAX_FILE_SIZE_BYTES")


settings = Settings()


def admin_email_set() -> set[str]:
    if not settings.admin_emails.strip():
        return set()
    return {e.strip().lower() for e in settings.admin_emails.split(",") if e.strip()}


def database_url(async_driver: bool = True) -> str:
    driver = "postgresql+asyncpg" if async_driver else "postgresql+psycopg2"
    return (
        f"{driver}://{settings.postgres_user}:{settings.postgres_password}"
        f"@{settings.postgres_host}:{settings.postgres_port}/{settings.exchange_db}"
    )