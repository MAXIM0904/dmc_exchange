import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.requests import Request

from api.routing_v1 import router_v1
from api.v1.auth import oauth_callback_router
from services.bitrix import BitrixError

app = FastAPI(
    title="Сервис обмена",
    docs_url="/docs",
    description="Файлы, новости и журнал действий"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router_v1, prefix="/exchange/api/v1")
app.include_router(oauth_callback_router, prefix="/oauth", tags=["Авторизация через битрикс"])



@app.exception_handler(BitrixError)
async def bitrix_unavailable(_request: Request, _exc: BitrixError) -> JSONResponse:
    return JSONResponse(status_code=503, content={"detail": "Bitrix unavailable"})


@app.get("/exchange/health", summary="Проверка доступности сервиса")
async def health():
    return {"status": "ok"}


if __name__ == "__main__":
    """uvicorn main:app --host=127.0.0.1 --port=8038"""
    uvicorn.run(app)
