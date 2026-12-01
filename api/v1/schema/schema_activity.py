from datetime import datetime

from pydantic import BaseModel, Field


class ActivityOut(BaseModel):
    id: int = Field(description="Идентификатор записи")
    created_at: datetime = Field(description="Время действия")
    user_id: int | None = Field(description="Пользователь")
    user_login: str | None = Field(description="Логин на момент действия")
    action: str = Field(description="Код действия")
    object_type: str | None = Field(description="Тип объекта")
    object_id: str | None = Field(description="Идентификатор объекта")
    object_name: str | None = Field(description="Имя объекта")
    details: dict | None = Field(description="Дополнительные данные")
    ip: str | None = Field(description="IP-адрес")
    user_agent: str | None = Field(description="User-Agent")

    model_config = {"from_attributes": True}
