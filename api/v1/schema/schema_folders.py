from pydantic import BaseModel, Field


class FolderOut(BaseModel):
    id: int = Field(description="Идентификатор папки")
    parent_id: int | None = Field(description="Родительская папка. Пусто — корень")
    name: str = Field(description="Имя папки")

    model_config = {"from_attributes": True}


class FolderCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255, description="Имя папки")
    parent_id: int | None = Field(default=None, description="Родительская папка. Без поля — корень")


class FolderPatch(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=255, description="Новое имя")
    parent_id: int | None = Field(
        default=None,
        description="Новый родитель. Поле null переносит папку в корень. Без поля родитель не меняется",
    )
