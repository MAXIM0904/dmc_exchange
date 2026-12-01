from pydantic import BaseModel, Field


class BitrixCompleteBody(BaseModel):
    code: str = Field(description="Одноразовый код возврата с входа через Битрикс24")


class RefreshBody(BaseModel):
    refresh_token: str = Field(description="Действующий refresh-токен")


class TokenResponse(BaseModel):
    access_token: str = Field(description="Токен доступа")
    refresh_token: str = Field(description="Токен обновления")
    token_type: str = Field(default="bearer", description="Тип токена")
    expires_in: int = Field(description="Срок жизни access-токена, секунды")
