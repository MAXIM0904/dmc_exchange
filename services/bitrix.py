# import httpx
#
# _http: httpx.AsyncClient | None = None
#
#
# def http_client() -> httpx.AsyncClient:
#     global _http
#     if _http is None or _http.is_closed:
#         _http = httpx.AsyncClient(timeout=30.0)
#     return _http
#
#
class BitrixError(Exception):
    def __init__(self, message: str):
        super().__init__(message)