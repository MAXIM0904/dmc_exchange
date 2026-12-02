import logging
from typing import Any

import httpx

from core.config import settings

logger = logging.getLogger(__name__)
_http: httpx.AsyncClient | None = None


# def http_client() -> httpx.AsyncClient:
#     # global _http
#     if _http is None or _http.is_closed:
#         _http = httpx.AsyncClient(timeout=30.0)
#     return _http


class BitrixError(Exception):
    def __init__(self, message: str):
        super().__init__(message)


class BitrixTokenExpired(BitrixError):
    pass


class BitrixNoAccess(BitrixError):
    pass


class BitrixClient:
    def __init__(self, endpoint: str, access_token: str | None = None):
        self.endpoint = endpoint if endpoint.endswith("/") else f"{endpoint}/"
        self.access_token = access_token

    async def call(self, method: str, params: dict | None = None) -> Any:
        url = f"{self.endpoint}{method}"
        body = dict(params or {})
        if self.access_token:
            body["auth"] = self.access_token
        try:
            response = await http_client().post(url, json=body, follow_redirects=False)
        except httpx.HTTPError:
            logger.warning("bitrix method %s failed", method)
            raise BitrixError("bitrix request failed") from None
        if 300 <= response.status_code < 400:
            logger.warning("bitrix method %s failed", method)
            raise BitrixError("bitrix request failed")
        try:
            data = response.json()
        except ValueError:
            logger.warning("bitrix method %s failed", method)
            raise BitrixError("bitrix request failed") from None
        if isinstance(data, dict) and "error" in data:
            code = data.get("error")
            if code == "expired_token":
                raise BitrixTokenExpired("bitrix request failed")
            if code == "user_access_error":
                logger.warning("bitrix method %s failed: %s", method, code)
                raise BitrixNoAccess("bitrix request failed")
            if not isinstance(code, str) or "http" in code.lower() or len(code) > 80:
                code = "unknown"
            logger.warning("bitrix method %s failed: %s", method, code)
            raise BitrixError("bitrix request failed")
        if response.status_code >= 400 or not isinstance(data, dict):
            raise BitrixError("bitrix request failed")
        return data.get("result", data)

    async def profile(self) -> dict:
        try:
            result = await self.call("profile")
        except BitrixNoAccess:
            raise PermissionError("bitrix user inactive") from None
        if isinstance(result, list):
            if not result:
                raise PermissionError("bitrix user inactive")
            raise BitrixError("bitrix request failed")
        if not isinstance(result, dict):
            raise BitrixError("bitrix request failed")
        return result


def oauth_configured() -> bool:
    return all(
        (
            settings.bitrix_portal.strip(),
            settings.bitrix_client_id.strip(),
            settings.bitrix_client_secret.strip(),
            settings.bitrix_redirect_uri.strip(),
            settings.frontend_url.strip(),
        )
    )


def portal_host() -> str:
    return _host(settings.bitrix_portal)


def _host(value: str) -> str:
    raw = value.strip().lower()
    if "://" in raw:
        raw = raw.split("://", 1)[1]
    return raw.split("/")[0].split("?")[0]